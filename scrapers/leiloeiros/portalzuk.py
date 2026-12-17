"""
Portal Zuk (portalzuk.com.br): site próprio (Laravel), com imóveis de bancos, empresas e tribunais.

Como funciona
-------------
    /leilao-de-imoveis          lista dos imóveis em oferta (30 cartões) e, no JavaScript da página, o mapa
                                com TODOS os imóveis que têm coordenada ("var properties = [...]"): código do
                                leilão (il) e do lote (ilo), latitude/longitude, áreas (útil, privativa,
                                construída, terreno, total), dormitórios, banheiros, vagas, ocupado, judicial,
                                recebendo proposta, alienação fiduciária, vendedor (slug) e valor
    POST /leilao-de-imoveis/mais  mais 30 cartões ("Carregar mais"; precisa do _token da página): usado para
                                achar os imóveis que não estão no mapa (sem coordenada)
    /imovel/<il>-<ilo>          página do lote (o endereço completo é redirecionado): tipo, endereço, praças
                                (data, hora e lance mínimo de cada leilão), data de encerramento, maior lance,
                                incremento, metragens, ocupação, descrição, matrícula/cartório/contribuinte,
                                processo, observações, direito de preferência, visitação, formas de pagamento
                                (à vista, parcelas, propostas parceladas), documentos (links assinados que
                                expiram: edital, matrícula, avaliação...), fotos e vendedor
O site limita o ritmo (HTTP 429): pausa de 1,5 s entre páginas e espera de 1 a 3 minutos quando bloqueia.

Sites: dados/portalzuk_sites.csv (um site).
"""
from __future__ import annotations

import html as html_lib
import json
import re
import time
import unicodedata
from datetime import datetime

import requests

from .comum import (RAIZ, Gravador, cidade_do_titulo, completar_pelo_texto, limpar_html, linha_vazia,
                    lote_de_teste, num_br, texto_da_pagina)

PLATAFORMA = "portalzuk"
SITES_PLATAFORMA = RAIZ / "dados" / "portalzuk_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 1.5
PAUSA_MAIS = 8.0          # o "Carregar mais" é o que o site mais limita
LISTA = "/leilao-de-imoveis"
MAX_CARREGAR = 80


class Sessao:
    def __init__(self, origin: str):
        self.origin = origin.rstrip("/")
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA})

    def pedir(self, caminho: str, data: dict | None = None, headers: dict | None = None, tentativas: int = 5) -> str:
        url = caminho if caminho.startswith("http") else f"{self.origin}/{caminho.lstrip('/')}"
        erro = ""
        for t in range(tentativas):
            try:
                if data is None:
                    r = self.s.get(url, timeout=90)
                else:
                    r = self.s.post(url, data=data, headers=headers or {}, timeout=90)
                if r.status_code == 200:
                    return r.content.decode("utf-8", errors="replace")
                if r.status_code == 404:
                    return ""
                erro = f"HTTP {r.status_code}"
                espera = (60, 120, 180, 180)[t] if r.status_code == 429 else (5, 20, 60, 60)[t]
            except requests.RequestException as e:
                erro, espera = type(e).__name__, (5, 20, 60, 60)[t]
            if t < tentativas - 1:
                print(f"    {url}: {erro}; nova tentativa em {espera} s", flush=True)
                time.sleep(espera)
        raise RuntimeError(f"{url}: {erro}")


# --- lista ---------------------------------------------------------------------------------

def mapa_da_lista(h: str) -> dict[str, dict]:
    """'il-ilo' -> ponto do mapa (com as áreas e marcações do site)."""
    m = re.search(r"var properties\s*=\s*(\[.*?\]);\s*\n", h, re.S)
    if not m:
        return {}
    return {f"{p['il']}-{p['ilo']}": p for p in json.loads(m.group(1)) if p.get("il") and p.get("ilo")}


def codigos_dos_cartoes(h: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r'/imovel/[^"]*?/(\d+-\d+)"', h)))


def todos_os_codigos(sessao: Sessao) -> dict[str, dict]:
    h = sessao.pedir(LISTA)
    itens = mapa_da_lista(h)
    total = re.search(r'list-header-opportunities"><strong>(\d+)</strong>', h)
    total = int(total.group(1)) if total else 0
    cartoes = codigos_dos_cartoes(h)
    tok = re.search(r'name="_token" value="([^"]+)"', h)
    # "Carregar mais" só enquanto faltar imóvel (os que não têm coordenada não estão no mapa)
    url = sessao.origin + LISTA
    for _ in range(MAX_CARREGAR):
        if not tok or len(set(itens) | set(cartoes)) >= total:
            break
        time.sleep(PAUSA_MAIS)
        try:
            r = sessao.pedir(LISTA + "/mais", data={"limit": len(cartoes), "count_imovel_zuk": len(cartoes), "path": url,
                                                    "order": "data_leilao", "div_parceiro_count": 0, "_token": tok.group(1)},
                             headers={"X-Requested-With": "XMLHttpRequest", "X-CSRF-TOKEN": tok.group(1), "Referer": url},
                             tentativas=3)
        except RuntimeError as e:
            print(f"    'Carregar mais' parou ({e}): segue com os imóveis do mapa", flush=True)
            break
        novos = [c for c in codigos_dos_cartoes(r) if c not in cartoes]
        if not novos:
            break
        cartoes += novos
    for c in cartoes:
        itens.setdefault(c, {})
    print(f"    {total} imóveis segundo o site; {len(itens)} códigos ({len(set(cartoes) - set(mapa_da_lista(h)))} fora do mapa)",
          flush=True)
    return itens


# --- página do lote ------------------------------------------------------------------------

def _t(s: str | None) -> str | None:
    if s is None:
        return None
    s = html_lib.unescape(re.sub(r"<[^>]+>", " ", s))
    return re.sub(r"\s+", " ", s).strip() or None


def _data(t: str | None) -> str | None:
    """'14/12/26 às 10h00' -> '2026-12-14T10:00:00'."""
    m = re.search(r"(\d{2})/(\d{2})/(\d{2,4})\D{1,10}?(\d{1,2})\s*[h:]\s*(\d{2})?", t or "")
    if not m:
        return None
    d, mes, a, h, mi = m.groups()
    a = a if len(a) == 4 else "20" + a
    return f"{a}-{mes}-{d}T{int(h):02d}:{mi or '00'}:00"


def _secao(h: str, titulo: str) -> str | None:
    """Texto do bloco <h3 class="property-info-title">Título</h3> ... até o próximo bloco."""
    m = re.search(r'property-info-title">\s*' + titulo + r'.*?</h3>(.*?)(?=<div class="property-info[ "]|<div id=\'section-|'
                  r'<div class="glossary"|$)', h, re.S | re.I)
    return _t(m.group(1)) if m else None


def pracas(h: str) -> list[dict]:
    """1º/2º/3º Leilão; nos lotes com uma data só, o rótulo é "Data" (conta como 1ª praça)."""
    out = []
    for m in re.finditer(r'card-action-item-text[^"]*">\s*(?:(\d)\S*\s*Leil[ãa]o|Data)\s*</span>\s*<span class="card-action-item-date">'
                         r'(.*?)</span>(.*?)</li>', h, re.S):
        n, data, resto = m.groups()
        valor = re.findall(r"R\$\s*([\d.,]+)", _t(resto) or "")
        out.append({"n": int(n or 1), "data": _data(_t(data)), "valor": num_br(valor[-1]) if valor else None})
    return out


def caracteristicas(h: str) -> dict[str, str]:
    return {re.sub(r"\s+", " ", k).strip().lower(): v.strip() for k, v in
            re.findall(r'property-featured-item-label">\s*([^<]+?)\s*</span>\s*<span\s+class="property-featured-item-value">'
                       r'\s*([^<]+?)\s*</span>', h)}


def documentos(h: str) -> list[tuple[str, str]]:
    a = h.find("id='section-documents'")
    bloco = h[a:h.find("</div>\n</div>", a) if a >= 0 else 0] if a >= 0 else ""
    out = []
    for href, nome in re.findall(r'<a[^>]+class="property-documents-item[^"]*"[^>]*?href="\s*([^"]*?)\s*"[^>]*>.*?'
                                 r'property-documents-item-label">([^<]+)<', bloco, re.S):
        if href.startswith("http"):
            out.append((html_lib.unescape(nome).strip(), html_lib.unescape(href)))
    return out


def _area(v: str | None) -> float | None:
    """'464,00m²' -> 464.0; '15,00ha' -> 150000.0 (no mapa da lista o site converte hectare errado)."""
    m = re.search(r"([\d.,]+)\s*(ha\b|m|$)", v or "", re.I)
    if not m:
        return None
    x = num_br(m.group(1))
    return x * 10_000 if x and m.group(2).lower() == "ha" else x


def _pos(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x > 0 else None


NAO_IMOVEL = re.compile(r"(?i)\s*(?:materia|ve[íi]cul|m[áa]quin|equipament|sucata)")


def linha_do_lote(h: str, codigo: str, ponto: dict, site: dict) -> dict:
    h = unicodedata.normalize("NFC", h)          # o site mistura "ê" inteiro e "e" + acento solto
    origin = site["origin"].rstrip("/")
    il, ilo = codigo.split("-")
    tipo = re.search(r'<h1 class="title">\s*(.*?)\s+à venda em leil', h, re.S)
    tipo = _t(tipo.group(1)) if tipo else None
    m = re.search(r'<p class="property-address">(.*?)</p>', h, re.S)
    endereco = _t(m.group(1)) if m else None
    # "Rua Firenze, 100 - Apartamento 301, Condomínio X - Bairro - Palhoça / SC" (complemento pode faltar)
    partes = [p.strip() for p in re.split(r"\s+-\s+", endereco or "") if p.strip()]
    m = re.fullmatch(r"(.+?)\s*/\s*([A-Z]{2})", partes[-1]) if partes else None
    cidade, uf = (m.group(1), m.group(2)) if m else (None, None)
    bairro = partes[-2] if m and len(partes) >= 3 else None
    complemento = " - ".join(partes[1:-2]) or None if m else None
    rua_num = partes[0] if partes else None

    cod_site = re.search(r"\bZ-(\d+-\d+)\b", h)
    pr = pracas(h)
    enc = re.search(r"card-action-header-title\">\s*Encerra em\s*([^<]+)", h)
    maior = re.search(r'id="maior-lance-vlr">\s*([\d.,]+)', h)
    inc = re.search(r"\+R\$\s*([\d.,]+)\s*</span>\s*<span class=\"box-action-bid-label\">Incremento", h)
    car = caracteristicas(h)
    def area(*nomes):
        for k, v in car.items():
            if any(n in k for n in nomes):
                return _area(v)
        return None
    def inteiro(*nomes):
        for k, v in car.items():
            if any(n in k for n in nomes):
                m = re.search(r"\d+", v)
                return int(m.group()) if m else None
        return None
    status = re.search(r'class="property-status property-status-([a-z-]+)"', h)
    m = re.search(r'Descri[çc][ãa]o do im[óo]vel</h3>\s*<div[^>]*>\s*<p[^>]*>(.*?)</p>', h, re.S)
    descricao = limpar_html(m.group(1)) if m else None
    m = re.search(r'id="itens_matricula"[^>]*>(.*?)</p>', h, re.S)
    matricula = _t(m.group(1)) if m else None
    m = re.search(r'id="itens_processo"[^>]*>(.*?)</p>', h, re.S)
    processo = _t(m.group(1)) if m else None
    obs = re.search(r'div-text-observacoes">(.*?)</div>', h, re.S)
    obs = re.sub(r"\s*Ver mais\s*$", "", limpar_html(obs.group(1)) or "") or None if obs else None
    visitacao = _secao(h, "Visita")
    pagamento = re.findall(r'property-payments-item-text">(.*?)</p>', h, re.S)
    pagamento = [_t(p) for p in pagamento if _t(p)]
    prop_parc = _secao(h, "Propostas parceladas")
    parcelas = [int(x) for x in re.findall(r"<strong>(\d+)x</strong>", h)]
    sinais = [num_br(x) for x in re.findall(r"sinal (?:de|n[ãa]o inferior a)\s*(\d{1,2}(?:,\d+)?)\s*%",
                                            " ".join(pagamento + [prop_parc or ""]), re.I)]
    parcelas += [int(x or y) for x, y in re.findall(r"\b(\d{1,3})\s*parcelas|\bem at[ée]\s*(\d{1,3})\s*x\b",
                                                    " ".join(pagamento), re.I)]
    dp = re.search(r'title_processo_imovel"[^>]*>Direito de Prefer[êe]ncia</h4>\s*</div>\s*<p[^>]*>(.*?)</p>', h, re.S)
    docs = documentos(h)
    fotos = list(dict.fromkeys(re.findall(r'https://imagens\.portalzuk\.com\.br/detalhe/[^"\' )]+', h)))
    banco = re.search(r'box-action-bank"><a href="[^"]*/v/([^"]+)"><img src="[^"]+" alt="([^"]+)"', h)
    # coordenada do lote: a do mapa (maps_lat/maps_lng). O data-lat da página é um ponto fixo em São Paulo.
    lat = re.search(r"maps_lat\s*=\s*(-?\d+\.\d+)", h)
    lng = re.search(r"maps_lng\s*=\s*(-?\d+\.\d+)", h)
    titulo = re.search(r"<title>(.*?)</title>", h, re.S)
    titulo = re.sub(r"\s*cod:\s*\d+\s*\|\s*Zuk\s*$", "", _t(titulo.group(1)) or "") or None if titulo else None

    def doc(*nomes):
        return " | ".join(u for n, u in docs if any(x in n.lower() for x in nomes)) or None
    url_edital, url_matricula = doc("edital"), doc("matr")
    outros = " | ".join(u for _, u in docs if u not in (url_edital or "") + (url_matricula or "")) or None
    atual = pr[-1] if pr else {}
    data_enc = _data(enc.group(1)) if enc else None
    if data_enc:
        atual = next((p for p in pr if p["data"] == data_enc), atual)

    fechado = re.search(r'class="card-action-closed"[^>]*>(.*?)</div>', h, re.S)
    status_lote = _t(fechado.group(1)) if fechado else None
    if status_lote and ponto.get("i_prop"):
        status_lote = "Recebendo proposta"          # o leilão passou sem venda; o imóvel segue à venda
    # financiamento e FGTS pelas formas de pagamento (e pelo trecho "Condições de pagamento" das observações)
    formas = " ".join(pagamento) + " " + " ".join(re.findall(r"Condições de pagamento(.{0,200})", obs or "", re.S | re.I))
    def aceita(padrao):
        if re.search(r"n[ãa]o\s+(?:\w+\s+){0,4}(?:" + padrao + ")", formas, re.I):
            return False
        return True if re.search(padrao, formas, re.I) else None

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": ilo, "leilao_id": il, "leilao_codigo": cod_site.group(1) if cod_site else None,
        "url_lote": f"{origin}/imovel/{codigo}",
        "judicial": bool(ponto.get("c_jud")) if ponto else None,
        "venda_direta": status_lote == "Recebendo proposta",          # o site chama esta lista de "Venda Direta"
        "modalidade": ("Judicial" if ponto.get("c_jud") else "Extrajudicial") if ponto else None,
        "status_lote": status_lote, "praca_atual": atual.get("n"),
        "data_1_praca": next((p["data"] for p in pr if p["n"] == 1), None),
        "data_2_praca": next((p["data"] for p in pr if p["n"] == 2), None),
        "data_3_praca": next((p["data"] for p in pr if p["n"] == 3), None),
        "data_encerramento": data_enc or atual.get("data"),
        "lance_inicial_1": next((p["valor"] for p in pr if p["n"] == 1), None),
        "lance_inicial_2": next((p["valor"] for p in pr if p["n"] == 2), None),
        "lance_inicial_3": next((p["valor"] for p in pr if p["n"] == 3), None),
        "lance_inicial_atual": atual.get("valor") or _pos(ponto.get("lv")),
        "maior_lance": _pos(num_br(maior.group(1))) if maior else None,
        "incremento": num_br(inc.group(1)) if inc else None,
        "aceita_proposta": bool(ponto.get("i_prop")) if ponto else None,
        "aceita_financiamento": aceita(r"cr[ée]dito imobili[áa]rio|financiamento|financiad[oa]"),
        "aceita_fgts": aceita(r"fgts"),
        "aceita_parcelamento": bool(parcelas) or None,
        "parcelas_max": max(parcelas) if parcelas else None,
        "entrada_min_pct": min(sinais) if sinais else None,
        "condicoes_pagamento": " | ".join(pagamento + ([prop_parc] if prop_parc else [])) or None,
        "categoria": "Imóveis", "tipo_imovel": tipo,
        "titulo": titulo,
        "descricao": descricao,
        "observacao": " | ".join(x for x in (obs, f"Visitação: {visitacao}" if visitacao else None) if x) or None,
        "endereco": endereco, "complemento": complemento, "bairro": bairro, "cidade": cidade, "uf": uf,
        "latitude": float(lat.group(1)) if lat and lng else (float(ponto["la"]) if ponto.get("la") else None),
        "longitude": float(lng.group(1)) if lat and lng else (float(ponto["lo"]) if ponto.get("lo") else None),
        "area_total": area("total") or _pos(ponto.get("a_tot")),
        "area_privativa": (area("privativa") or _pos(ponto.get("a_pri"))        # sem privativa: a útil
                           or area("útil", "util") or _pos(ponto.get("a_uti"))),
        "area_construida": area("constru") or _pos(ponto.get("a_con")),
        "area_terreno": area("terreno") or _pos(ponto.get("a_ter")),
        "quartos": inteiro("dormit", "quarto") or (ponto.get("if_dorm") if (ponto.get("if_dorm") or 0) > 0 else None),
        "banheiros": inteiro("banheiro") or (ponto.get("if_ban") if (ponto.get("if_ban") or 0) > 0 else None),
        "vagas": inteiro("vaga") or (ponto.get("if_vag") if (ponto.get("if_vag") or 0) > 0 else None),
        "ocupado": {"occupied": 1, "unoccupied": 0, "vacant": 0}.get(status.group(1) if status else "",
                                                                    ponto.get("i_ocu") if ponto else None),
        "processo": processo,
        "direito_preferencia": True if dp else None,
        "comitente": banco.group(2) if banco else ponto.get("lu"),
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "url_edital": url_edital, "url_matricula": url_matricula, "outros_documentos": outros,
        "texto_pagina": texto_da_pagina(h),
        "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    if matricula:
        m = re.match(r"([\d.]+)\s+do\s+(.+?)(?:\s+-\s+N[º°]\s*Contribuinte:\s*(.+))?$", matricula)
        if m:
            linha["matricula_texto"] = re.sub(r"\D", "", m.group(1)) or None
            linha["cartorio"] = m.group(2).strip()
            linha["inscricao_iptu"] = (m.group(3) or "").strip() or None
    if ponto.get("i_af"):
        linha["tipo_execucao"] = "alienação fiduciária"
    if rua_num:
        m = re.match(r"(.+?),\s*(\d[\w/-]*|s/?n)\b", rua_num, re.I)
        linha["rua"], linha["numero"] = (m.group(1), m.group(2)) if m else (rua_num, None)
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(linha["titulo"])
    # Para as colunas tiradas do texto: sem as notas padrão (Tema 1.134, Provimento CNJ 188), que falam de
    # penhora em todo lote judicial, e sem a dívida de condomínio, que não é o valor mensal do condomínio.
    obs_lote = re.split(r"\bNOTAS:\s", obs or "")[0]
    divida = [num_br(v) for v in re.findall(r"D[ée]bitos?[^:\n]{0,30}:\s*R\$\s*([\d.]+,\d{2})", obs_lote, re.I)]
    if divida:
        linha["valor_debitos"] = round(sum(divida), 2)
    obs_lote = re.sub(r"D[ée]bitos? (?:de )?Condom[íi]nio:\s*R\$\s*[\d.,]+", "", obs_lote, flags=re.I)
    completar_pelo_texto(linha, titulo, descricao, obs_lote)
    return linha


# --- coleta --------------------------------------------------------------------------------

class PortalZukColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print("[portalzuk] --incluir-encerrados não implementado: coleta só os abertos", flush=True)
        self.escopo = "abertos"

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        itens = todos_os_codigos(sessao)
        linhas = []
        for i, (codigo, ponto) in enumerate(itens.items(), 1):
            time.sleep(PAUSA)
            h = sessao.pedir(f"/imovel/{codigo}")
            if not h or "card-action-item" not in h:
                continue
            linha = linha_do_lote(h, codigo, ponto, site)
            if linha["status_lote"] and not ponto.get("i_prop"):
                continue                            # encerrado e sem receber proposta
            if lote_de_teste(linha.get("titulo")):
                continue
            if NAO_IMOVEL.match(linha.get("tipo_imovel") or ""):
                continue                            # o site põe tudo em "Imóveis", até leilão de materiais
            linhas.append(dict(linha, escopo_coleta=self.escopo))
            if i % 100 == 0:
                print(f"    {i}/{len(itens)} lotes lidos", flush=True)
        print(f"    {len(itens)} códigos; {len(linhas)} imóveis gravados", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
