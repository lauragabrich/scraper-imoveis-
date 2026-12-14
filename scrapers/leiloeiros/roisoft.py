"""
Sites de leiloeiros feitos pela Roisoft (<meta name="Author" content="Roisoft - Softwares Web">).

Como funciona
-------------
Não há API aberta, mas a lista de lotes vem em JSON:
    POST /lotes/listar-imoveis-dados  pagina=N [LLCA_ID=<categoria>]
         -> {"total", "dados": HTML dos lotes (20 por página), "categorias": {"options": HTML}, ...}
            Só os leilões atuais (os anteriores pedem LEILOES_ANTERIORES=1). Apesar do nome, traz todas
            as categorias do site: veículos (VTS_ID-n), máquinas, "Não Definido" (NA), imóveis.
    GET  /lote/<id>/unico             página do lote: informações do leilão (número, categoria, praça,
                                      data, status), descrição do leilão, edital e matrícula, valores
                                      (avaliação, mínimo, à vista, incremento, sugerido), forma e
                                      condições de pagamento, informações judiciais, descrição
                                      detalhada, ficha do imóvel (áreas, quartos, ocupação, visita,
                                      condomínio, IPTU), anexos e fotos.
Cada praça é um leilão separado no site (a 2ª praça aparece como outro leilão com o mesmo bem): a
linha traz a praça e a data que a página mostra.

Imóvel ou não: a categoria do lote (perguntando a lista por categoria). Categoria de imóvel entra;
veículo e categoria claramente de outra coisa (máquinas, eletrônicos...) ficam de fora; categoria
genérica ("Não Definido", "Diversos", "Outros") decide pelo título e pela descrição da página.

1. --descobrir: reconhece a plataforma pela página inicial (autor "Roisoft").
   Resultado: dados/roisoft_sites.csv.
2. Coleta: por site, todas as páginas da lista, a lista por categoria e a página de cada lote que
   pode ser imóvel. Pausa de 0,5 s entre pedidos.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import time
from datetime import date, datetime

import pandas as pd
import requests

from .comum import (RAIZ, Gravador, completar_pelo_texto, cidade_do_titulo, descobrir_por_marca, limpar_html,
                    linha_vazia, lote_de_teste, num_br, rotulo_saiu, sem_pregao, texto_da_pagina, texto_de_imovel,
                    titulo_de_nao_imovel)

PLATAFORMA = "roisoft"
SITES_PLATAFORMA = RAIZ / "dados" / "roisoft_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 0.5
MAX_PAGINAS = 200
MARCA = re.compile(r"Roisoft", re.I)
NAO_INFORMADO = re.compile(r"^(n[ãa]o informad[oa]|nenhuma informa[çc][ãa]o|sem informa[çc][õo]es no momento\.?)$", re.I)

# categoria do site -> imóvel / outra coisa / genérica (decide pelo texto)
CAT_IMOVEL = re.compile(r"im[óo]ve|apart|\bcasas?\b(?!\s*(e|,)\s)|sobrado|terreno|\blotes?\b|gleba|[áa]rea|rural|"
                        r"s[íi]tio|ch[áa]cara|fazenda|\bsalas?\b|loja|galp[ãa]o|pr[ée]dio|comercia|residen|"
                        r"edif[íi]cio|kitnet|cobertura|flat|garagem|box", re.I)
CAT_OUTRA = re.compile(r"^VTS_ID|ve[íi]cul|moto|carro|caminh|[ôo]nibus|pesados|hatch|sedan|utilit|pick|"
                       r"m[áa]quina|equipamento|eletr[ôo]n|eletrodom|inform[áa]tica|m[óo]veis|decora|constru[çc]|"
                       r"ar-condicionado|aquecedor|sucata|mercadoria|materia|ferrament|celular|joia|arte|"
                       r"animal|bovino|equino|gado", re.I)


# --- pedidos ---------------------------------------------------------------------------------

class Sessao:
    def __init__(self, origin: str):
        self.origin = origin.rstrip("/")
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA

    def _pedir(self, metodo: str, caminho: str, tentativas: int = 4, **kw) -> requests.Response | None:
        url = caminho if caminho.startswith("http") else f"{self.origin}/{caminho.lstrip('/')}"
        erro = ""
        for t in range(tentativas):
            try:
                r = self.s.request(metodo, url, timeout=90, **kw)
                if r.status_code == 200:
                    return r
                if r.status_code == 404:
                    return None
                erro = f"HTTP {r.status_code}"
            except requests.RequestException as e:
                erro = type(e).__name__
            if t < tentativas - 1:
                espera = (5, 20, 60)[t]
                print(f"    {url}: {erro}; nova tentativa em {espera} s", flush=True)
                time.sleep(espera)
        raise RuntimeError(f"{url}: {erro}")

    def get(self, caminho: str) -> str:
        r = self._pedir("GET", caminho)
        return r.text if r is not None else ""

    def lista(self, pagina: int, categoria: str | None = None) -> dict:
        dados = {"pagina": str(pagina)}
        if categoria:
            dados["LLCA_ID"] = categoria
        r = self._pedir("POST", "lotes/listar-imoveis-dados", data=dados,
                        headers={"X-Requested-With": "XMLHttpRequest", "Referer": f"{self.origin}/lotes/imoveis"})
        try:
            return r.json() if r is not None else {}
        except ValueError:
            return {}


# --- 1. descobrir os sites -------------------------------------------------------------------

def _confirmar(origin: str) -> bool:
    """A página inicial diz Roisoft e a lista de lotes responde em JSON."""
    try:
        return "dados" in Sessao(origin).lista(1)
    except RuntimeError:
        return False


def descobrir(dominios: list[str] | None = None) -> pd.DataFrame:
    return descobrir_por_marca(re.compile(r'content="Roisoft', re.I), SITES_PLATAFORMA, PLATAFORMA, dominios,
                               confirmar=_confirmar)


# --- utilidades de leitura --------------------------------------------------------------------

def _texto(h: str | None) -> str | None:
    if not h:
        return None
    t = re.sub(r"\s+", " ", limpar_html(h) or "").strip()
    return None if not t or NAO_INFORMADO.match(t) else t


def _reais(t: str | None) -> float | None:
    m = re.search(r"R\$\s*([\d.,]+)", t or "")
    v = num_br(m.group(1)) if m else None
    return v if v else None


def _numero(t: str | None) -> float | None:
    """'1.197,64' / '250,00m²' / '0' -> float; 0 (campo não preenchido no site) vira None."""
    m = re.search(r"\d[\d.,]*", t or "")
    v = num_br(m.group(0)) if m else None
    return v if v else None


def _data_br(t: str | None) -> str | None:
    """'15/12/2026 - 10h00' / '15/12/2026 às 10h00min' / '15/12/2026 10:00:00' -> '2026-12-15T10:00:00'."""
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})(?:\D{1,8}?(\d{1,2})\s*[:h]\s*(\d{2}))?", t or "")
    if not m:
        return None
    d, mes, a, h, mi = m.groups()
    return f"{a}-{mes}-{d}T{int(h or 0):02d}:{mi or '00'}:00"


def _sim_nao(t: str | None) -> bool | None:
    t = (t or "").strip().lower()
    return True if t.startswith("sim") else False if t.startswith(("não", "nao")) else None


# --- 2. lista de lotes -------------------------------------------------------------------------

def categorias(options: str) -> dict[str, str]:
    """<option value='5'>CASA - (2) lotes</option> -> {'5': 'CASA'}."""
    out = {}
    for v, nome in re.findall(r"<option\s+value=['\"]([^'\"]+)['\"][^>]*>([^<]+)</option>", options or ""):
        out[v] = re.sub(r"\s*-\s*\(\d+\)\s*lotes?\s*$", "", html_lib.unescape(nome)).strip()
    return out


def tipo_categoria(valor: str, nome: str) -> str:
    """'imovel', 'outra' ou 'generica'."""
    if valor.startswith("VTS_ID"):
        return "outra"
    if CAT_OUTRA.search(nome) and not re.search(r"im[óo]ve", nome, re.I):
        return "outra"
    if CAT_IMOVEL.search(nome):
        return "imovel"
    return "generica"


def lotes_da_lista(dados: str) -> list[dict]:
    """Os lotes de uma página da lista (dois modelos: tabela <tr rel=...> e cartões)."""
    out = []
    partes = re.split(r"(?=<(?:tr|div)\b[^>]*\bdata-rowid=)", dados or "")
    for p in partes[1:]:
        m = re.search(r'data-rowid="(\d+)"', p)
        if not m:
            continue
        rel = re.search(r'\brel="([^"]+)"', p[:400])
        lei = re.search(r'data-lei_id="(\d+)"', p[:400])
        t = re.search(r"<h5[^>]*>(.*?)</h5>", p, re.S) \
            or re.search(r'<div class="col-12 text-body text-uppercase[^"]*"[^>]*>(.*?)</div>', p, re.S)
        lei_id = lei.group(1) if lei else (rel.group(1).split("/")[0] if rel else None)
        out.append({"id": m.group(1), "titulo": _texto(t.group(1)) if t else None, "leilao_id": lei_id})
    return out


# --- 3. página do lote -> uma linha --------------------------------------------------------------

def info_leilao(h: str) -> dict:
    """Quadro 'Informações do leilão': <span class="font-weight-bold">Rótulo</span><br /> valor."""
    i = h.find('id="info-leilao-conteudo"')
    b = h[i:i + 15000] if i >= 0 else ""
    out = {}
    for rot, val in re.findall(r'<span class="font-weight-bold[^"]*">\s*([^<]+?)\s*(?:<small.*?</small>)?:?\s*</span>'
                               r'(?:<br\s*/?>)?(.*?)</div>', b, re.S):
        rot = html_lib.unescape(rot).strip().rstrip(":").strip()
        if rot.startswith("Downloads"):
            continue
        out[rot] = _texto(val)
    m = re.search(r'title="([^"]+)"[^>]*>\s*<i[^>]*></i>\s*Eletr', b)
    if m and not out.get("Tipo Leilão"):
        out["Tipo Leilão"] = "Eletrônico"
    t = re.search(r'aria-controls="info-leilao-conteudo">\s*([^<]*?)\s*</span>\s*</div>', h)
    out["_nome"] = _texto(t.group(1)) if t else None
    m = re.search(r'id="ll-i-leilao-description"[^>]*>(.*?)</div>', h, re.S)
    out["_descricao"] = _texto(re.sub(r"<br\s*/?>|</p>", "\n", m.group(1))) if m else None
    return out


def pares(h: str) -> dict:
    """Tabelas 'Descrição do Lote' / 'Detalhes do Bem': <td ...>Rótulo:</td> <td>valor</td> e
    <b class="text-secondary">Rótulo:</b> <div>texto</div>."""
    out = {}
    for rot, val in re.findall(r'<td class="text-right font-weight-bold text-secondary[^"]*">\s*([^<]+?)\s*:?\s*</td>'
                               r'\s*<td[^>]*>(.*?)</td>', h, re.S):
        rot = html_lib.unescape(rot).strip().rstrip(":")
        out.setdefault(rot, val)
    for rot, val in re.findall(r'<b class="text-secondary">\s*([^<]+?)\s*:?\s*</b>(.*?)</td>', h, re.S):
        rot = html_lib.unescape(rot).strip().rstrip(":")
        out.setdefault(rot, val)
    return out


def judiciais(h_info: str | None) -> dict:
    """'Nº Processo: ... Link Processo: ... Exequente: ... Executado: ... Fiel Depositário: ...'."""
    t = _texto(re.sub(r"<br\s*/?>", "\n", h_info or "")) or ""
    rotulos = r"N[º°o]\.?\s*Processo|Link Processo|Exequente|Executad[oa]|Fiel Deposit[áa]rio|Local Guarda|Vara|A[çc][ãa]o"
    out = {}
    for m in re.finditer(rf"({rotulos})\s*:\s*(.*?)(?=\s*(?:{rotulos})\s*:|$)", t, re.S | re.I):
        v = m.group(2).strip(" -;")
        if v and not NAO_INFORMADO.match(v):
            out[m.group(1).lower()] = v
    return {"processo": next((v for k, v in out.items() if "processo" in k and "link" not in k), None),
            "link_processo": out.get("link processo"),
            "exequente": next((v for k, v in out.items() if k.startswith("exequente")), None),
            "executado": next((v for k, v in out.items() if k.startswith("executad")), None),
            "depositario": next((v for k, v in out.items() if "deposit" in k), None),
            "vara": out.get("vara")}


def documentos(h: str, origin: str) -> dict:
    """Edital do leilão (PDF), arquivos do leilão (matrícula...) e anexos do lote."""
    out = {"url_edital": [], "url_matricula": [], "outros_documentos": []}

    def por(nome: str, url: str):
        n = nome.lower()
        chave = "url_matricula" if "matr" in n else "url_edital" if "edital" in n else "outros_documentos"
        if url not in out[chave]:
            out[chave].append(url)

    i = h.find('id="info-downloads"')
    b = h[i:i + 4000] if i >= 0 else ""
    for url, nome in re.findall(r'<a[^>]+href="([^"]+\.pdf[^"]*)"[^>]*>.*?<u[^>]*>(.*?)</u>', b, re.S):
        por(_texto(nome) or "edital", url)
    for cod, nome in re.findall(r'class="[^"]*download-leilao-arquivo[^"]*"\s+rel="(\d+)"\s+title="([^"]*)"', h):
        por(html_lib.unescape(nome), f"{origin}/lotes/download-leilao-arquivo/cod/{cod}")
    for cod, titulo, nome in re.findall(r'class="download-arquivo[^"]*"\s+rel="(\d+)"\s+title="([^"]*)"[^>]*>.*?'
                                        r'<span[^>]*>(.*?)</span>', h, re.S):
        por(f"{_texto(nome) or ''} {html_lib.unescape(titulo)}", f"{origin}/lotes/download-veiculo-arquivo/cod/{cod}")
    return {k: " | ".join(v) or None for k, v in out.items()}


def linha_do_lote(html: str, site: dict, lote_id: str, categoria: str | None = None,
                  titulo_lista: str | None = None, leilao_id: str | None = None) -> dict:
    origin = site["origin"].rstrip("/")
    h = re.sub(r"<script\b.*?</script>|<style\b.*?</style>", "", html, flags=re.S | re.I)
    h = re.sub(r"<!--.*?-->", "", h, flags=re.S)
    inf = info_leilao(h)
    p = pares(h)
    pt = {k: _texto(v) for k, v in p.items()}
    jud = judiciais(p.get("Informações Judiciais"))

    m = re.search(r'<span class="font-weight-bold h3 mb-0">\s*(.*?)</span>', h, re.S)
    cab = _texto(m.group(1)) if m else None                       # 'ID 21591 - Lote: 1 - 202605000186 - IMÓVEL - ...'
    m = re.search(r"Lote:\s*(\d+)", cab or "")
    numero = m.group(1) if m else None
    titulo = pt.get("Descrição") or (re.split(r"Lote:\s*\d+\s*-\s*", cab or "", maxsplit=1)[-1] if cab else None) \
        or titulo_lista
    descricao = pt.get("Descrição Detalhada")
    laudo = pt.get("Laudo de Avaliação")
    observacao = pt.get("Observação")
    extras = pt.get("Considerações Extras")

    ordem = inf.get("Ordem - Data - Horário") or \
        " - ".join(x for x in (inf.get("Ordem Pública"), inf.get("Data - Horário")) if x)   # '2º Leilão - 15/12/2026 - 10h00'
    m = re.search(r"(\d)\s*[ºª°]?\s*(?:Leil|Pra)", ordem, re.I)
    praca = int(m.group(1)) if m else None
    data_leilao = _data_br(ordem)
    m = re.search(r"Encerramento:\s*(?:<[^>]+>\s*)*([\d/]+\s+[\d:]+)", h)
    encerramento = _data_br(m.group(1)) if m else None
    m = re.search(r"\bDe:\s*(\d{2}/\d{2}/\d{4}[^<\n]*)", inf.get("_descricao") or "")
    abertura = _data_br(m.group(1)) if m else None
    data = encerramento or data_leilao

    m = re.search(r'id="incremento">\s*([\d.,]+)', h)
    incremento = num_br(m.group(1)) if m else None
    m = re.search(r'class="lance-minimo">\s*([\d.,]+)', h)
    lance_minimo = num_br(m.group(1)) if m else None
    minimo = _reais(pt.get("Valor Mínimo")) or lance_minimo
    m = re.search(r'title="Total de visualiza[^"]*"[^>]*>(?:\s*<i[^>]*></i>)?\s*([\d.]+)', h)
    visitas = int(m.group(1).replace(".", "")) if m else None
    m = re.search(r'class="js_LEL_COUNT_LANCES">\s*(\d+)', h)
    qtd_lances = int(m.group(1)) if m else None
    m = re.search(r'Total Aceites Edital\s*</span>(?:<br\s*/?>)?\s*(?:<i[^>]*></i>)?\s*(\d+)', h)
    habilitados = int(m.group(1)) if m else None

    fotos = list(dict.fromkeys(re.findall(r'<li>\s*<img src="([^"]+)"', h[h.find('id="lot-pics'):] if 'id="lot-pics'
                                                                         in h else "")))
    forma = pt.get("Forma Pagamento")
    cond = pt.get("Condições Pagamento")
    condicoes = " | ".join(x for x in (forma, cond) if x) or None
    parcelado = True if re.search(r"parcel", condicoes or "", re.I) else \
        (False if forma and re.fullmatch(r"(?i)[àa] vista", forma.strip()) else None)

    cat_leilao = inf.get("Categoria") or ""
    judicial_ = True if (jud.get("processo") or re.search(r"judicia", cat_leilao, re.I)) else None
    if judicial_ is None and re.search(r"extrajudicial|venda direta|alien", cat_leilao, re.I):
        judicial_ = False
    situacao = pt.get("Situação Lote")
    if situacao:
        situacao = re.sub(r"(.+?)\s+\1$", r"\1", situacao)          # 'Liberado Leilão Liberado Leilão'
    ocup = (pt.get("Situação Ocupação") or "").lower()

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": lote_id, "numero_lote": numero, "url_lote": f"{origin}/lote/{lote_id}/unico",
        "url_leilao": _texto(re.search(r'id="linkLeilao">(.*?)</span>', h, re.S).group(1))
        if re.search(r'id="linkLeilao">', h) else None,
        "leilao_id": leilao_id or inf.get("Número"),
        "leilao_titulo": inf.get("_nome"),
        "modalidade": cat_leilao or None, "judicial": judicial_,
        "venda_direta": bool(re.search(r"venda direta", f"{cat_leilao} {inf.get('_nome') or ''}", re.I)),
        "status_lote": situacao, "status_leilao": inf.get("Status"),
        "praca_atual": praca,
        f"data_{praca}_praca" if praca in (1, 2, 3) else "data_1_praca": data,
        "data_encerramento": data, "data_abertura_lances": abertura,
        "data_publicacao": _data_br(inf.get("Publicado em")),
        "valor_avaliacao": _reais(pt.get("Valor Avaliação")),
        f"lance_inicial_{praca}" if praca in (1, 2, 3) else "lance_inicial_1": minimo,
        "lance_inicial_atual": minimo, "incremento": incremento,
        "qtd_lances": qtd_lances, "visitas": visitas, "habilitados": habilitados,
        "aceita_parcelamento": parcelado, "condicoes_pagamento": condicoes,
        "comitente": pt.get("Comitente"),
        "categoria": categoria, "tipo_imovel": categoria,
        "titulo": titulo, "descricao": descricao,
        "observacao": " | ".join(x for x in (observacao, extras) if x)[:5000] or None,
        "endereco": pt.get("Endereço"),
        "area_total": _numero(pt.get("Área Total")), "area_privativa": _numero(pt.get("Área Privativa")),
        "area_terreno": _numero(pt.get("Área Terreno")),
        "area_construida": _numero(pt.get("Área Útil")),
        "quartos": _numero(pt.get("Quartos")), "banheiros": _numero(pt.get("Banheiros")),
        "vagas": _numero(pt.get("Vagas Garagem")), "suites_texto": _numero(pt.get("Suítes")),
        "condominio_valor": _reais(pt.get("Taxa Condomínio")) or _numero(pt.get("Taxa Condomínio")),
        "iptu_valor": _reais(pt.get("Taxa IPTU")) or _numero(pt.get("Taxa IPTU")),
        "matricula_texto": pt.get("RGI"),
        "ocupado": True if ocup.startswith("ocupad") else False if ocup.startswith("desocupad") else None,
        "permite_visita": _sim_nao(pt.get("Aceita Visita")),
        "processo": jud.get("processo"), "exequente": jud.get("exequente"), "executado": jud.get("executado"),
        "vara": jud.get("vara") or (pt.get("Comitente") if re.search(r"\bvara\b", pt.get("Comitente") or "", re.I)
                                     else None),
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "json_original": json.dumps({"informacoes_leilao": {k: v for k, v in inf.items()},
                                     "pares": {k: v for k, v in pt.items() if v},
                                     "judiciais": jud, "categoria_site": categoria, "titulo_lista": titulo_lista},
                                    ensure_ascii=False),
        "texto_pagina": texto_da_pagina(html),
        "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    linha.update(documentos(h, origin))
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    completar_pelo_texto(linha, titulo, descricao, laudo, observacao, inf.get("_descricao"), cond, extras)
    return linha


def lote_aberto(linha: dict, hoje: str | None = None) -> bool:
    if rotulo_saiu(linha.get("status_lote")):
        return False
    d = linha.get("data_encerramento")
    return not d or sem_pregao(linha) or d >= (hoje or date.today().isoformat())


# --- 4. coleta -----------------------------------------------------------------------------------

class RoisoftColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print("[roisoft] --incluir-encerrados não se aplica: a lista só traz os leilões atuais", flush=True)
        self.escopo = "abertos"

    @staticmethod
    def _todos(sessao: Sessao, categoria: str | None = None) -> tuple[list[dict], dict]:
        lotes, primeira = [], {}
        for pg in range(1, MAX_PAGINAS + 1):
            j = sessao.lista(pg, categoria)
            if pg == 1:
                primeira = j
            ja = {y["id"] for y in lotes}
            novos = [x for x in {x["id"]: x for x in lotes_da_lista(j.get("dados"))}.values() if x["id"] not in ja]
            if not novos:
                break
            lotes += novos
            total = int(j.get("total") or 0)
            if total and len(lotes) >= total:
                break
            time.sleep(PAUSA)
        return lotes, primeira

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        sessao.get("/")                                   # a lista só traz as categorias com sessão aberta
        lotes, primeira = self._todos(sessao)
        cats = categorias((primeira.get("categorias") or {}).get("options"))
        cat_do_lote = {}
        for valor, nome in cats.items():
            if valor == "NA":                             # o site não filtra por "Não Definido": é o que sobra
                continue
            time.sleep(PAUSA)
            for x in self._todos(sessao, valor)[0]:
                cat_do_lote.setdefault(x["id"], (valor, nome))
        linhas, lidas = [], 0
        for lote in lotes:
            valor, nome = cat_do_lote.get(lote["id"], (None, None))
            tipo = tipo_categoria(valor, nome) if valor else "generica"     # sem categoria = "Não Definido"
            if tipo == "outra" or lote_de_teste(lote["titulo"]):
                continue
            if tipo == "generica" and titulo_de_nao_imovel(lote["titulo"]):
                continue
            h = sessao.get(f"lote/{lote['id']}/unico")
            lidas += 1
            time.sleep(PAUSA)
            if not h:
                continue
            linha = linha_do_lote(h, site, lote["id"], nome, lote["titulo"], lote["leilao_id"])
            if tipo == "generica" and not texto_de_imovel(linha["titulo"], linha["descricao"]):
                continue
            if lote_de_teste(linha["titulo"]) or not lote_aberto(linha):
                continue
            linhas.append(dict(linha, escopo_coleta=self.escopo))
            if lidas % 50 == 0:
                print(f"    {lidas} páginas lidas, {len(linhas)} imóveis", flush=True)
        print(f"    {len(lotes)} lotes na lista ({len(cats)} categorias); {lidas} páginas lidas, "
              f"{len(linhas)} imóveis", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
