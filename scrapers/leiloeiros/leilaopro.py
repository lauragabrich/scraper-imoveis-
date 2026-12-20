"""
Sites de leiloeiros feitos pela Leilão Pro (leilao.pro; <meta name="author" content="Leilão Pro">).

Como funciona
-------------
Não há API aberta: tudo sai das páginas HTML (com um bloco JSON-LD do schema.org).
    /sitemap.leilao.xml                  leilões atuais (os do Detran, /leilao-detran/, ficam de fora)
    /leilao/<slug>/lotes/lista           página do leilão: JSON-LD com TODOS os lotes (nome, link, preço)
                                         e o cabeçalho com 1ª/2ª data
    /leilao/<slug>/lote_id/<id>          página do lote: valores, descrição, observações, documentos,
                                         informações judiciais e (quando cadastrado como imóvel)
                                         o quadro "LOCALIZAÇÃO / INFORMAÇÕES DO IMÓVEL"
    /venda-direta                        venda direta (todos os bens numa página)
    /venda-direta/bem_id/<id>            página do bem à venda
    /leilao/encerrados?page=N            leilões encerrados (só com --incluir-encerrados)

O lote não tem categoria: é imóvel se a página tem o quadro de imóvel ou se o título/descrição
falam de imóvel (comum.texto_de_imovel). Lote cujo título já diz veículo/máquina nem é aberto.
O mapa das páginas é posto pelo navegador a partir do endereço (photon.komoot.io): não é dado do
site, então latitude/longitude ficam vazias.

1. --descobrir: reconhece a plataforma pela página inicial (autor "Leilão Pro" / leilaoprocore).
   Resultado: dados/leilaopro_sites.csv (endereço final, depois de redirecionamentos).
2. Coleta: por site, os leilões do sitemap e a venda direta. Pausa de 0,5 s entre pedidos.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import unicodedata
import time
from datetime import date, datetime

import pandas as pd
import requests

from .comum import (RAIZ, Gravador, cidade_do_titulo, descobrir_por_marca, completar_pelo_texto, texto_da_pagina, limpar_html,
                    linha_vazia, lote_de_teste, num_br, rotulo_saiu, sem_pregao, texto_de_imovel,
                    titulo_de_nao_imovel, UFS)

PLATAFORMA = "leilaopro"
SITES_PLATAFORMA = RAIZ / "dados" / "leilaopro_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 0.5
MAX_PAGINAS = 300
MARCA = re.compile(r'content="Leil[ãa]o Pro|/bundles/leilaoprocore/', re.I)


# --- pedidos ---------------------------------------------------------------------------------

class Sessao:
    def __init__(self, origin: str):
        self.origin = origin.rstrip("/")
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA

    def get(self, caminho: str, params: dict | None = None, tentativas: int = 4) -> str:
        """GET com novas tentativas (espera 5, 20, 60 s). 404 devolve ''."""
        url = caminho if caminho.startswith("http") else f"{self.origin}/{caminho.lstrip('/')}"
        erro = ""
        for t in range(tentativas):
            try:
                r = self.s.get(url, params=params, timeout=90)
                if r.status_code == 200:
                    return r.text
                if r.status_code == 404:
                    return ""
                erro = f"HTTP {r.status_code}"
            except requests.RequestException as e:
                erro = type(e).__name__
            if t < tentativas - 1:
                espera = (5, 20, 60)[t]
                print(f"    {url}: {erro}; nova tentativa em {espera} s", flush=True)
                time.sleep(espera)
        raise RuntimeError(f"{url}: {erro}")


# --- 1. descobrir os sites -------------------------------------------------------------------

def descobrir(dominios: list[str] | None = None) -> pd.DataFrame:
    return descobrir_por_marca(MARCA, SITES_PLATAFORMA, PLATAFORMA, dominios)


# --- utilidades de leitura --------------------------------------------------------------------

def _enxugar(html: str) -> str:
    """Tira o menu com todos os lotes (<select>), scripts e estilos: a página do lote tem ~700 KB."""
    return re.sub(r"<select.*?</select>|<script(?![^>]*ld\+json).*?</script>|<style.*?</style>|<svg.*?</svg>",
                  "", html, flags=re.S | re.I)


def _texto(h: str | None) -> str | None:
    if not h:
        return None
    t = re.sub(r"\s+", " ", limpar_html(h) or "").strip()
    return t or None


def jsonld(html: str) -> list[dict]:
    out = []
    for m in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S):
        try:
            j = json.loads(m)
        except ValueError:
            continue
        itens = j.get("@graph", [j]) if isinstance(j, dict) else j
        out += [x for x in itens if isinstance(x, dict)]
    return out


def _do_tipo(itens: list[dict], tipo: str) -> dict:
    return next((x for x in itens if x.get("@type") == tipo), {})


def _reais(t: str | None) -> float | None:
    m = re.search(r"R\$\s*([\d.,]+)", t or "")
    v = num_br(m.group(1)) if m else None
    return v if v else None


def _data_br(t: str | None) -> str | None:
    """'TER. - 09/03/2027 10:00' / '09/03/2027 | 10h00min' -> '2027-03-09T10:00:00'."""
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})(?:\D{1,12}?(\d{1,2})[:h](\d{2}))?", t or "")
    if not m:
        return None
    d, mes, a, h, mi = m.groups()
    return f"{a}-{mes}-{d}T{int(h or 0):02d}:{mi or '00'}:00"


def _bloco(html: str, ident: str) -> str:
    """Conteúdo de um quadro do acordeão (<div id="collapseX">) até o próximo quadro."""
    i = html.find(f'id="{ident}"')
    if i < 0:
        return ""
    fins = [x for x in (html.find('class="card card-collapse"', i), html.find('class="card-footer', i),
                        html.find("<footer", i)) if x > 0]
    return html[i:min(fins) if fins else i + 40000]          # sem o rodapé do site (endereço do leiloeiro)


# --- 2. página do leilão ------------------------------------------------------------------------

def leilao(html: str) -> dict:
    """Do cabeçalho e do JSON-LD da página do leilão: nome, datas (1ª/2ª/3ª), lotes."""
    g = jsonld(html)
    ev, il = _do_tipo(g, "Event"), _do_tipo(g, "ItemList")
    h = _enxugar(html)
    datas = {}
    for n, trecho in re.findall(r"(\d)ª DATA(.*?)</strong>", h, re.S):
        datas[int(n)] = _data_br(_texto(trecho))
    if not datas:                               # leilão de data única: "DATA" / "ENCERRAMENTO"
        m = re.search(r">\s*(?:<[^>]+>\s*)*(?:DATA|ENCERRAMENTO)\s*(?:<[^>]+>\s*)*</small>(.*?)</strong>", h, re.S)
        if m:
            datas[1] = _data_br(_texto(m.group(1)))
    if not any(datas.values()) and ev.get("startDate"):
        datas = {1: ev["startDate"][:19]}
    lotes = [{"url": e["item"].get("url"), "nome": e["item"].get("name"),
              "preco": num_br(((e["item"].get("offers") or {}).get("price"))),
              "sku": e["item"].get("sku")}
             for e in il.get("itemListElement") or [] if isinstance(e.get("item"), dict) and e["item"].get("url")]
    m = re.search(r'<h3 class="card-title[^"]*">(.*?)</h3>', h, re.S)
    return {"nome": _texto(m.group(1)) if m else ev.get("name"), "evento": ev.get("name"),
            "inicio": ev.get("startDate"), "fim": ev.get("endDate"),
            "situacao": (ev.get("eventStatus") or "").rsplit("/", 1)[-1] or None,
            "datas": datas, "lotes": lotes, "qtd_lotes": il.get("numberOfItems")}


# --- 3. página do lote / do bem -> uma linha -------------------------------------------------------

_VALORES = [  # (padrão do rótulo, coluna)
    (r"lance inicial\s*(1|2|3)\s*[ªº°]?\s*(?:data|leil|pra)", "lance_inicial_{}"),
    (r"^lance inicial$|^valor$", "lance_inicial_atual"),
    (r"avalia", "valor_avaliacao"),
    (r"incremento", "incremento"),
    (r"lance atual", "maior_lance"),
]


def valores(h: str) -> dict:
    """Quadros de valores: 'LANCE INICIAL', 'LANCE INICIAL 2ª DATA', 'AVALIAÇÃO', 'INCREMENTO MÍNIMO'..."""
    # cartão grande: título, valor e (às vezes) um subtítulo "5%" / "3% SOBRE O VALOR DE AVALIAÇÃO"
    pares = re.findall(r'class="valor-titulo[^"]*">(.*?)</div>\s*<div class="valor-preco[^"]*">(.*?)</div>'
                       r'(?:\s*<div class="valor-subtitulo[^"]*"[^>]*>(.*?)</div>)?', h, re.S)
    pares += [(a, b, "") for a, b in re.findall(r'<h5 class="titulo">(.*?)</h5>\s*<h4>(.*?)</h4>', h, re.S)]
    pares += [(a, b, "") for a, b in re.findall(r'<h4 class="titulo[^"]*">(.*?)</h4>\s*<p class="[^"]*">(.*?)</p>',
                                                 h, re.S)]
    out, brutos = {}, {}
    for rot, val, sub in pares:
        rot, val, sub = _texto(rot) or "", _texto(val) or "", _texto(sub) or ""
        brutos[rot] = " ".join(x for x in (val, sub) if x)
        r = rot.lower()
        if r.startswith("comiss"):
            m = re.search(r"([\d.,]+)\s*%", " ".join((rot, val, sub)))
            out.setdefault("comissao_pct", num_br(m.group(1)) if m else None)
            if re.search(r"R\$", val):
                out.setdefault("comissao_valor", _reais(val))
            if "avalia" in sub.lower():
                out.setdefault("_comissao_base", "avaliação")
            continue
        for pad, col in _VALORES:
            m = re.search(pad, r)
            if m:
                out.setdefault(col.format(*m.groups()) if m.groups() else col, _reais(val))
                break
    out["_valores"] = brutos
    out.pop("_comissao_base", None)
    return out


def judicial(h: str) -> dict:
    b = _bloco(h, "collapseJudiciais")
    if not b:
        return {}
    info = {(_texto(k) or "").lower(): _texto(v) for k, v in
            re.findall(r'info-judicial-label">(.*?)</span>\s*<span class="info-judicial-value">(.*?)</span>', b, re.S)}
    partes = {}
    for lado, corpo in re.findall(r'parte-processo (\w+)">(.*?)</div>\s*</div>\s*</div>', b, re.S):
        partes[lado] = " | ".join(x for x in (_texto(s) for s in re.findall(r"<span>(.*?)</span>", corpo, re.S)) if x)
    return {"processo": next((v for k, v in info.items() if "processo" in k), None),
            "vara": next((v for k, v in info.items() if "vara" in k), None),
            "acao": next((v for k, v in info.items() if "ação" in k or "acao" in k), None),
            "exequente": partes.get("exequente"), "executado": partes.get("executada") or partes.get("executado")}


def documentos(h: str, origin: str) -> dict:
    out = {"url_edital": [], "url_matricula": [], "outros_documentos": []}
    for item in re.findall(r'<div class="documento-item">(.*?)</div>\s*</div>\s*</div>', h, re.S):
        nome = (_texto((re.search(r'documento-titulo">(.*?)</h5>', item, re.S) or [None, ""])[1]) or "").lower()
        m = re.search(r'href="([^"]+)"[^>]*class="btn-documento visualizar"', item) \
            or re.search(r'class="btn-documento visualizar"[^>]*href="([^"]+)"', item) \
            or re.search(r'href="([^"]+)"', item)
        if not m:
            continue
        url = m.group(1) if m.group(1).startswith("http") else origin + "/" + m.group(1).lstrip("/")
        chave = "url_matricula" if "matr" in nome else "url_edital" if "edital" in nome else "outros_documentos"
        if url not in out[chave]:
            out[chave].append(url)
    return {k: " | ".join(v) or None for k, v in out.items()}


def quadro_imovel(h: str) -> dict:
    """'LOCALIZAÇÃO / INFORMAÇÕES DO IMÓVEL': cidade / UF + bairro, endereço, dimensões."""
    b = _bloco(h, "collapseInfoImovel")
    if not b:
        i = h.find("imovel-info-container")
        b = h[i:i + 20000] if i >= 0 else ""
    if not b:
        return {}
    out = {"_tem": True}
    for titulo, corpo in re.findall(r'info-imovel-titulo">(.*?)</h5>(.*?)</div>\s*</div>', b, re.S):
        t = (_texto(titulo) or "").lower()
        if t.startswith("localiza"):
            v = _texto((re.search(r'info-imovel-valor">(.*?)</p>', corpo, re.S) or [None, ""])[1])
            m = re.match(r"(.*?)\s*/\s*([A-Z]{2})\b", v or "")
            out["cidade"], out["uf"] = (m.group(1).strip(), m.group(2)) if m else (v, None)
            out["bairro"] = _texto((re.search(r'info-imovel-detalhe">(.*?)</p>', corpo, re.S) or [None, ""])[1])
        elif t.startswith("endere"):
            out["endereco"] = _texto((re.search(r'info-imovel-valor">(.*?)</p>', corpo, re.S) or [None, ""])[1])
        elif t.startswith("dimens"):
            for rot, val in re.findall(r'dimensao-label">(.*?)</span>\s*<span class="dimensao-valor">(.*?)</span>',
                                       corpo, re.S):
                r = (_texto(rot) or "").lower()
                m = re.search(r"[\d.,]+", val)
                v = num_br(m.group(0)) if m else None
                if "terreno" in r:
                    out["area_terreno"] = v
                elif "constru" in r:
                    out["area_construida"] = v
                else:
                    out.setdefault("dimensoes", {})[_texto(rot)] = _texto(val)
    return out


def _texto_do_bloco(h: str, ident: str) -> str | None:
    b = _bloco(h, ident)
    m = re.search(r'<div class="card-body">(.*)', b, re.S)
    return _texto(re.sub(r"<[^>]*$", "", m.group(1))) if m else None      # sem a tag cortada no fim


def linha_do_lote(html: str, site: dict, url: str, lei: dict | None = None) -> dict:
    """Página do lote (/leilao/.../lote_id/N) ou do bem em venda direta (/venda-direta/bem_id/N)."""
    origin = site["origin"].rstrip("/")
    g = jsonld(html)
    prod = _do_tipo(g, "Product")
    ev = _do_tipo(g, "Event")
    oferta = prod.get("offers") or {}
    h = _enxugar(html)
    venda_direta = "/venda-direta/" in url
    lei = lei or {}

    m = re.search(r'<h1 class="card-lote-title">(.*?)</h1>', h, re.S)
    numero = re.sub(r"(?i)^lote\s*", "", _texto(m.group(1)) or "") if m else None
    titulo = prod.get("name")
    if not titulo:
        m = re.search(r'<div class="bem-descricao[^"]*">\s*<h4[^>]*>(.*?)</h4>', h, re.S) \
            or re.search(r'<h4 class="card-title">(.*?)</h4>', h, re.S)
        titulo = _texto(m.group(1)) if m else None
    titulo = re.sub(r"\s+", " ", html_lib.unescape(titulo)).strip() if titulo else None
    val = valores(h)
    jud = judicial(h)
    imv = quadro_imovel(h)
    descricao = _texto_do_bloco(h, "collapseDescricao")
    observacao = _texto_do_bloco(h, "collapseObservacoes")
    m = re.search(r'lote-status-ribbon"\s*data-status="([^"]*)"', h)
    status = (m.group(1) if m else "") or None
    disponivel = (oferta.get("availability") or "").rsplit("/", 1)[-1] or None
    fotos = list(dict.fromkeys(
        [x for x in (prod.get("image") if isinstance(prod.get("image"), list) else [prod.get("image")]) if x]
        + re.findall(r'data-(?:zoom|big-img)="([^"]+)"', h)))
    fotos = [f if f.startswith("http") else origin + "/" + f.lstrip("/") for f in fotos]
    m = re.search(r"var address = '([^']*)'", html)
    endereco_mapa = html_lib.unescape(m.group(1)) if m else None
    m = re.search(r"([\d.]+)\s*(?:<[^>]+>\s*)*Visualiza[çc][õo]es", h)
    visitas = int(m.group(1).replace(".", "")) if m else None
    m = re.search(r"(\d+)\s*(?:<[^>]+>\s*)*Lances\s*<", h)
    qtd_lances = int(m.group(1)) if m else None
    m = re.search(r'info-adicional-titulo">\s*Data do Leil[ãa]o\s*</h5>(.*?)</div>', h, re.S)
    data_lote = _data_br(_texto(m.group(1))) if m else None
    m = re.search(r"Disponibilizado em:\s*</b>\s*([\d/: ]+)", h)
    disponibilizado = _data_br(m.group(1)) if m else None
    bc = [_texto(x) for x in re.findall(r'<li class="breadcrumb-item[^"]*">(.*?)</li>', h, re.S)]
    tipo = bc[-1] if venda_direta and len(bc) >= 3 else None

    datas = dict(lei.get("datas") or {})
    if not datas and data_lote:
        datas[1] = data_lote
    hoje = datetime.now().isoformat(timespec="minutes")
    com_data = sorted(k for k, v in datas.items() if v)
    praca_atual = next((k for k in com_data if datas[k] >= hoje), None)
    lance_atual = val.get("lance_inicial_atual") or num_br(oferta.get("price"))
    nome_leilao = lei.get("nome") or ev.get("name")
    nl = (nome_leilao or "").lower()
    judicial_ = True if jud else (False if "extrajudicial" in nl else (True if "judicial" in nl else None))
    cidade, uf = imv.get("cidade"), imv.get("uf")
    lote_id = re.search(r"/(?:lote_id|bem_id)/(\d+)", url)
    m = re.search(r"!2d(-?\d+\.\d+)!3d(-?\d+\.\d+)", html)          # mapa do Google: !2d longitude !3d latitude
    lon, lat = (float(m.group(1)), float(m.group(2))) if m else (None, None)
    # janela "Regras do Parcelamento - Art. 895 CPC": o lote aceita proposta parcelada
    i = html.find('id="modalRegrasParcelamento"')
    regras_parc = None
    if i >= 0:
        regras_parc = _texto(re.sub(r"<(script|style)\b.*?</\1>", " ", html[i:i + 20000], flags=re.S))
        regras_parc = re.split(r"(?i)\bfechar\b|\bentendi\b", regras_parc or "")[0][:3000] or None

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": ("vd-" if venda_direta else "") + lote_id.group(1) if lote_id else None,
        "numero_lote": numero, "url_lote": url,
        "url_leilao": url.split("/lote_id/")[0] + "/lotes/lista" if "/lote_id/" in url else None,
        "leilao_id": url.split("/leilao/")[1].split("/")[0] if "/leilao/" in url else None,
        "leilao_titulo": nome_leilao,
        "modalidade": "Venda Direta" if venda_direta else ("Judicial" if judicial_ else
                                                          "Extrajudicial" if judicial_ is False else None),
        "judicial": judicial_, "venda_direta": venda_direta or "venda direta" in nl,
        "status_lote": status or ("Vendido" if disponivel == "SoldOut" else None),
        "status_leilao": lei.get("situacao"),
        "praca_atual": praca_atual,
        "data_1_praca": datas.get(1), "data_2_praca": datas.get(2), "data_3_praca": datas.get(3),
        "data_encerramento": (datas.get(com_data[-1]) if com_data else None) or data_lote,
        "data_limite_propostas": None,
        "valor_avaliacao": val.get("valor_avaliacao"),
        "lance_inicial_1": val.get("lance_inicial_1") or (lance_atual if len(com_data) <= 1 and not venda_direta
                                                          else None),
        "lance_inicial_2": val.get("lance_inicial_2"), "lance_inicial_3": val.get("lance_inicial_3"),
        "lance_inicial_atual": lance_atual,
        "incremento": val.get("incremento"), "maior_lance": val.get("maior_lance"),
        "qtd_lances": qtd_lances, "visitas": visitas, "comissao_pct": val.get("comissao_pct"),
        "comissao_valor": val.get("comissao_valor"), "data_publicacao": disponibilizado,
        "aceita_parcelamento": True if regras_parc else None, "condicoes_pagamento": regras_parc,
        "latitude": lat, "longitude": lon,
        "categoria": "Imóveis" if imv else None, "tipo_imovel": tipo,
        "titulo": titulo, "descricao": descricao, "observacao": observacao[:5000] if observacao else None,
        "uf": uf, "cidade": cidade, "bairro": imv.get("bairro"), "endereco": imv.get("endereco") or endereco_mapa,
        "area_terreno": imv.get("area_terreno"), "area_construida": imv.get("area_construida"),
        "processo": jud.get("processo"), "exequente": jud.get("exequente"), "executado": jud.get("executado"),
        "vara": jud.get("vara"),
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "json_original": json.dumps({"jsonld_produto": prod, "valores": val.get("_valores"), "judicial": jud,
                                     "imovel": {k: v for k, v in imv.items() if not k.startswith("_")},
                                     "leilao": {k: v for k, v in lei.items() if k != "lotes"},
                                     "data_do_lote": data_lote, "disponibilizado_em": disponibilizado,
                                     "disponibilidade": disponivel, "endereco_mapa": endereco_mapa,
                                     "breadcrumb": bc}, ensure_ascii=False),
        "texto_pagina": texto_da_pagina(html),
        "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    linha.update(documentos(h, origin))
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    completar_pelo_texto(linha, titulo, descricao, observacao)
    if not linha.get("cidade"):
        linha["cidade"], linha["uf"] = cidade_pela_descricao(descricao, linha.get("leilao_titulo"), linha.get("texto_pagina"),
                                                             titulo)
    return linha


def _sem_acento(t: str) -> str:
    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()


_NOME = r"([A-ZÀ-Ú][\wÀ-ú']+(?: (?:d[aeo]s?|[A-ZÀ-Ú][\wÀ-ú']+)){0,4})"


def cidade_pela_descricao(descricao: str | None, leilao: str | None, texto: str | None = None,
                          titulo: str | None = None) -> tuple[str | None, str | None]:
    """Cidade escrita só na descrição: 'desta cidade de Horizontina', 'no município de Doutor Maurício Cardoso',
    ou 'situado nesta cidade' com o leilão 'COMARCA DE CACHOEIRINHA'. O nome tem de terminar em pontuação ou UF,
    para não cortar nome escrito errado ('município de Doutor Mauricio cardos RS'), e aparecer também no título
    ou no nome do leilão ('desta cidade' pode ser a do cartório, não a do imóvel)."""
    d = descricao or ""
    fim = r"(?=\s*(?:[,.;:)]|[/-]\s*[A-Z]{2}\b|\s[A-Z]{2}\b|$))"
    m = re.search(rf"\b(?:dest|nest)a cidade de {_NOME}{fim}", d) or re.search(rf"\bmunic[íi]pio de {_NOME}{fim}", d)
    cidade = m.group(1) if m else None
    if not cidade and re.search(r"\b(?:dest|nest)a cidade\b", d, re.I):
        m = re.search(r"\bCOMARCA DE ([A-ZÀ-Ú][A-ZÀ-Ú' ]{2,40}?)\s*(?:[-|/,]|$)", leilao or "", re.I)
        cidade = m.group(1).strip().title().replace(" De ", " de ").replace(" Da ", " da ").replace(" Do ", " do ") if m else None
    if not cidade or _sem_acento(cidade) not in _sem_acento(f"{titulo or ''} {leilao or ''}"):
        return None, None
    m = re.search(rf"{re.escape(cidade)}\s*[/-]?\s*([A-Z]{{2}})\b", f"{d} {texto or ''}", re.I)
    uf = m.group(1).upper() if m and m.group(1).upper() in UFS else None
    return cidade, uf


def eh_imovel(html: str, titulo: str | None) -> bool:
    h = _enxugar(html)
    if "collapseInfoImovel" in h or "imovel-info-container" in h:
        return True
    if "INFORMAÇÕES DO VEÍCULO" in h:
        return False
    return texto_de_imovel(titulo, _texto_do_bloco(h, "collapseDescricao"))


def lote_aberto(linha: dict, hoje: str | None = None) -> bool:
    """Não vendido/suspenso e com alguma data ainda por vir (venda direta: sempre)."""
    if rotulo_saiu(linha.get("status_lote")):
        return False
    if sem_pregao(linha):
        return True
    datas = [linha.get(c) for c in ("data_1_praca", "data_2_praca", "data_3_praca", "data_encerramento") if linha.get(c)]
    if not datas:
        return True
    return max(datas) >= (hoje or date.today().isoformat())


# --- 4. coleta -----------------------------------------------------------------------------------

class LeilaoProColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        self.incluir_encerrados = incluir_encerrados
        self.escopo = "todos" if incluir_encerrados else "abertos"

    @staticmethod
    def _leiloes_sitemap(sessao: Sessao) -> list[str]:
        xml = sessao.get("sitemap.leilao.xml")
        urls = [u for u in re.findall(r"<loc>([^<]+)</loc>", xml) if "/leilao/" in u and "/leilao-detran/" not in u]
        if not urls:                                # sem sitemap: os leilões da página inicial
            home = sessao.get("/")
            urls = [sessao.origin + u for u in dict.fromkeys(re.findall(r'href="(/leilao/[^"/]+/lotes/lista)"', home))]
        # o sitemap às vezes usa o domínio sem www: lê sempre pelo endereço do site
        return list(dict.fromkeys(sessao.origin + "/leilao/" + u.split("/leilao/", 1)[1] for u in urls))

    @staticmethod
    def _leiloes_encerrados(sessao: Sessao) -> list[str]:
        urls = []
        for p in range(1, MAX_PAGINAS + 1):
            h = sessao.get("leilao/encerrados", {"page": p})
            novos = [u for u in dict.fromkeys(re.findall(r'href="(/leilao/[^"/]+/lotes/lista)"', h))
                     if sessao.origin + u not in urls]
            if not novos:
                break
            urls += [sessao.origin + u for u in novos]
            time.sleep(PAUSA)
        return urls

    def _lotes_do_leilao(self, sessao: Sessao, url: str) -> tuple[dict, list[dict]]:
        h = sessao.get(url)
        lei = leilao(h)
        lotes = lei["lotes"]
        # o JSON-LD costuma trazer todos; se vier menos que o total, percorre as páginas
        p = 2
        while lei.get("qtd_lotes") and len(lotes) < lei["qtd_lotes"] and p <= MAX_PAGINAS:
            novos = [x for x in leilao(sessao.get(url, {"page": p}))["lotes"] if x["url"] not in {y["url"] for y in lotes}]
            if not novos:
                break
            lotes += novos
            p += 1
            time.sleep(PAUSA)
        return lei, lotes

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        leiloes = self._leiloes_sitemap(sessao)
        if self.incluir_encerrados:
            leiloes += [u for u in self._leiloes_encerrados(sessao) if u not in leiloes]
        linhas, vistos, abertos_lidos = [], set(), 0
        for n, url in enumerate(leiloes, 1):
            try:
                lei, lotes = self._lotes_do_leilao(sessao, url)
            except RuntimeError as e:
                print(f"    leilão {url}: {e}", flush=True)
                continue
            time.sleep(PAUSA)
            if lote_de_teste(lei.get("nome")):
                continue
            for lote in lotes:
                lurl = sessao.origin + "/leilao/" + lote["url"].split("/leilao/", 1)[1]
                if lurl in vistos or titulo_de_nao_imovel(lote.get("nome")):
                    continue
                vistos.add(lurl)
                h = sessao.get(lurl)
                abertos_lidos += 1
                time.sleep(PAUSA)
                if not h or not eh_imovel(h, lote.get("nome")):
                    continue
                linha = linha_do_lote(h, site, lurl, lei)
                if lote_de_teste(linha["titulo"]):
                    continue
                if not self.incluir_encerrados and not lote_aberto(linha):
                    continue
                linhas.append(dict(linha, escopo_coleta=self.escopo))
            if n % 25 == 0:
                print(f"    leilões {n}/{len(leiloes)}: {abertos_lidos} lotes abertos, {len(linhas)} imóveis", flush=True)
        # venda direta (uma página com todos os bens)
        vd = list(dict.fromkeys(re.findall(r'href="(/venda-direta/bem_id/\d+)"', sessao.get("venda-direta"))))
        for u in vd:
            h = sessao.get(u)
            abertos_lidos += 1
            time.sleep(PAUSA)
            m = re.search(r'<h4 class="card-title">(.*?)</h4>', h or "", re.S)
            if not h or not eh_imovel(h, _texto(m.group(1)) if m else None):
                continue
            linha = linha_do_lote(h, site, sessao.origin + u)
            if not lote_de_teste(linha["titulo"]):
                linhas.append(dict(linha, escopo_coleta=self.escopo))
        print(f"    {len(leiloes)} leilões + {len(vd)} bens em venda direta; {abertos_lidos} páginas lidas, "
              f"{len(linhas)} imóveis", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        """Devolve 0 se todos os sites foram, 2 se algum falhou (rodar de novo tenta outra vez)."""
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
