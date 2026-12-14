"""
Sites de leiloeiros feitos pela SoftGT (<meta name="author" content="SoftGT">; "Desenvolvido por SoftGT").

Como funciona
-------------
Não há API: tudo sai das páginas HTML. Há três variantes de site (a 3ª usa detalhe-edital/<n> no lugar de
lotes/<n>, com cartões no lugar da tabela: camilagaia, dalcanale, lelialenz):
    página inicial                       leilões atuais: links lotes/<n> (variante 1) ou leiloes/<n> (variante 2)
    venda-direta/                        bens em venda direta (variante 1)
    lotes/<n> ou leiloes/<n>             página do leilão: tabela com os lotes (título, edital e o link
                                         do detalhe: tela_lance(<leilão>, <ordem>) ou /detalhe-lote/...)
    /detalhe-lote/<leilão>/<ordem>/      página do lote: situação, data do leilão, avaliação e lance
                                         inicial, vara, edital, matrícula, fotos e a descrição completa
                                         (onde vêm as datas de abertura e encerramento de cada hasta)
O lote não tem categoria: é imóvel pelo título e pela descrição (comum.texto_de_imovel).

1. --descobrir: reconhece a plataforma pela página inicial (autor SoftGT). Resultado: dados/softgt_sites.csv.
2. Coleta: por site, os leilões da página inicial (e da venda direta), a tabela de cada leilão e o
   detalhe de cada lote que pode ser imóvel. Pausa de 0,5 s entre pedidos.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import time
from datetime import date, datetime
from urllib.parse import urljoin

import pandas as pd
import requests

from .comum import (RAIZ, Gravador, cidade_do_titulo, completar_pelo_texto, descobrir_por_marca, limpar_html,
                    linha_vazia, lote_de_teste, num_br, rotulo_saiu, sem_pregao, texto_da_pagina, texto_de_imovel,
                    titulo_de_nao_imovel)

PLATAFORMA = "softgt"
SITES_PLATAFORMA = RAIZ / "dados" / "softgt_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 0.5
MARCA = re.compile(r'content="SoftGT"|Desenvolvido por\s*(?:<[^>]+>\s*)*SoftGT', re.I)
_DATA = r"(\d{1,2})\s*/\s*(\d{1,2})\s*/\s*(\d{4})"
_HORA = r"(?:\D{0,25}?(\d{1,2})\s*[h:]\s*(\d{2}))?"


class Sessao:
    def __init__(self, origin: str):
        self.origin = origin.rstrip("/")
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA

    def get(self, caminho: str, tentativas: int = 4) -> str:
        url = caminho if caminho.startswith("http") else f"{self.origin}/{caminho.lstrip('/')}"
        erro = ""
        for t in range(tentativas):
            try:
                r = self.s.get(url, timeout=90)
                if r.status_code == 200:
                    if not r.encoding or r.encoding.lower() == "iso-8859-1":
                        r.encoding = r.apparent_encoding if "charset=utf-8" in r.text[:2000].lower() else r.encoding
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


def descobrir(dominios: list[str] | None = None) -> pd.DataFrame:
    return descobrir_por_marca(MARCA, SITES_PLATAFORMA, PLATAFORMA, dominios)


def _texto(h: str | None) -> str | None:
    if not h:
        return None
    t = re.sub(r"\s+", " ", limpar_html(h) or "").strip()
    return t or None


def _texto_linhas(h: str | None) -> str | None:
    if not h:
        return None
    t = re.sub(r"<br\s*/?>|</div>|</p>|</li>", "\n", h, flags=re.I)
    t = html_lib.unescape(re.sub(r"<[^>]+>", " ", t))
    t = "\n".join(re.sub(r"[ \t\xa0]+", " ", x).strip() for x in t.splitlines())
    return re.sub(r"\n{2,}", "\n", t).strip() or None


def _valor(rotulo: str, t: str) -> float | None:
    m = re.search(rotulo + r"\s*:?\s*R\$\s*-?\s*([\d.,]+)", t, re.I)
    v = num_br(m.group(1)) if m else None
    return v if v else None


def _data(d, mes, a, h=None, mi=None) -> str:
    return f"{a}-{int(mes):02d}-{int(d):02d}T{int(h or 0):02d}:{mi or '00'}:00"


# --- listas -----------------------------------------------------------------------------------------

def leiloes(h: str) -> list[str]:
    """Links dos leilões atuais na página inicial (lotes/<n> ou leiloes/<n>)."""
    return list(dict.fromkeys(m.group(1) for m in re.finditer(
        r'href=["\']?(?:https?://[^"\'/\s>]+)?/?((?:lotes|leiloes|detalhe-edital)/\d+)/?["\'\s>]', h or "")))


def paginas_de_venda_direta(h: str) -> list[str]:
    """Links do menu "Venda Direta" (lotes/consulta/4, home/2...), fora /venda-direta/, que é sempre lida."""
    out = []
    for u, rotulo in re.findall(r'(?s)<a\b[^>]*href=["\']([^"\'#]+)["\'][^>]*>(.{0,200}?)</a>', h or ""):
        u = re.sub(r"^https?://[^/]+", "", u).strip("/")
        if re.search(r"venda\s+direta", _texto(rotulo) or "", re.I) and re.match(r"(?:lotes/consulta|home)/\d+$", u):
            out.append(u)
    return list(dict.fromkeys(out))


def cartoes(h: str) -> dict[str, str]:
    """Texto do cartão de cada leilão na página inicial (datas 'ATÉ O DIA ...', '1ª HASTA: ...', situação).
    Variante 2: cada cartão é um <ul class="chamada-leilao">; variante 1: o texto vem depois do link."""
    out = {}
    rx = r'href=["\']?(?:https?://[^"\'/\s>]+)?/?((?:lotes|leiloes|detalhe-edital)/\d+)/?["\'\s>]'
    if 'class="chamada-leilao"' in (h or ""):
        for bloco in re.split(r'<ul class="chamada-leilao">', h)[1:]:
            m = re.search(rx, bloco)
            if m:
                out.setdefault(m.group(1), (_texto(bloco.split("</ul>")[0]) or "")[:600])
        return out
    if "detalhe-edital/" in (h or ""):          # variante 3: o link é o fim do cartão
        for bloco in re.split(r'<div class="div-block-4">|<span class="edital">', h)[1:]:
            m = re.search(rx, bloco)
            if m:                               # o texto do link, na dalcanale, é a situação ("Finalizado")
                out.setdefault(m.group(1), (_texto(bloco[:m.end() + 60].split("</a>")[0]) or "")[:600])
        return out
    achados = list(re.finditer(rx, h or ""))
    for k, m in enumerate(achados):
        fim = achados[k + 1].start() if k + 1 < len(achados) else m.end() + 3000
        t = _texto(h[m.end():fim]) or ""
        if len(t) > len(out.get(m.group(1), "")):
            out[m.group(1)] = t[:600]
    return out


def datas_do_cartao(t: str | None) -> dict:
    """'1ª HASTA: 02/02/2027 - 11:00 2ª HASTA: 18/02/2027' / 'ATÉ O DIA 12/12/2026 às 15:00h' / 'LANCES ATÉ 25/01/2027'."""
    out = {int(n): _data(d, mes, a, hh, mi) for n, d, mes, a, hh, mi in
           re.findall(rf"(\d)\s*[ªº°]\s*(?:HASTA|LEIL[ÃA]O|PRA[ÇC]A)\s*[:-]?\s*{_DATA}{_HORA}", t or "", re.I)}
    if not out:
        m = re.search(rf"AT[ÉE]\s*(?:O DIA\s*)?{_DATA}{_HORA}", t or "", re.I) \
            or re.search(rf"(?:Aliena[çc][ãa]o Particular|Data)\s*:\s*{_DATA}{_HORA}", t or "", re.I)
        if m:
            out[1] = _data(*m.groups())
    return out


def lotes_do_leilao(h: str) -> list[dict]:
    """Linhas da tabela do leilão: leilão, ordem, número, título, edital."""
    out = []
    for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", h or "", re.S):
        m = re.search(r"tela_lance\((\d+),\s*(\d+)\)", tr) or re.search(r"/detalhe-lote/(\d+)/(\d+)", tr)
        if not m:
            continue
        tds = re.findall(r"<td\b[^>]*>(.*?)</td>", tr, re.S)
        titulo = next((_texto(td) for td in tds[2:3]), None)
        numero = _texto(tds[1]) if len(tds) > 1 else None
        ed = re.search(r'href=["\']?([^"\'\s>]+\.pdf)', tr)
        out.append({"leilao": m.group(1), "ordem": m.group(2), "numero": numero, "titulo": titulo,
                    "edital": ed.group(1) if ed else None})
    if not out:                     # variante 3: cartões com a descrição curta no lugar da tabela
        for bloco in re.split(r'<div class="div-block-4">|<span class="data-lote">', h or "")[1:]:
            m = re.search(r'href=["\']?/?detalhe-lote/(\d+)/(\d+)', bloco)
            if not m:                           # lote encerrado não tem link
                continue
            t = re.search(r'class="(?:titulo-lote|descricao)"[^>]*>(.*?)</(?:span|p)>', bloco, re.S)
            cat = re.search(r'class="tipo-lote"[^>]*>\s*LOTE\s+\d+\s*-\s*(.*?)</span>', bloco, re.S | re.I)
            sit = re.search(r'class="(?:status-lote[^"]*|paragraph-5)"[^>]*>(.*?)</(?:span|p)>', bloco, re.S)
            tb = _texto(bloco) or ""
            m2 = re.search(r"Lance Inicial:\s*(?:R\$)?\s*([\d.]+,\d{2})", tb, re.I)
            out.append({"leilao": m.group(1), "ordem": m.group(2), "numero": m.group(2),
                        "titulo": _texto(t.group(1)) if t else None, "edital": None,
                        "categoria": _texto(cat.group(1)) if cat else None,
                        "valor_avaliado": _valor(r"Avalia[çc][ãa]o", tb), "valor_minimo": num_br(m2.group(1)) if m2 else None,
                        "situacao": _texto(sit.group(1)) if sit else None})
    if not out:                     # outro modelo: blocos <section class="meio"> com categoria e "VER LOTE"
        for bloco in re.split(r'<section class="meio"', h or "")[1:]:
            m = re.search(r'href="/?detalhe-lote/(\d+)/(\d+)', bloco)
            if not m:
                continue
            t = re.search(r'<h3 class="titulo-lote">(.*?)</h3>', bloco, re.S)
            cat = re.search(r"<small>\s*Categoria:\s*</small>\s*([^<]+)", bloco)
            ed = re.search(r'href="([^"]+\.pdf)"', bloco)
            titulo = _texto(t.group(1)) if t else None
            tb = _texto(bloco) or ""
            sit = re.search(r"Situa[çc][ãa]o:\s*(.+?)\s*(?:Lance Atual|$)", tb)
            out.append({"leilao": m.group(1), "ordem": m.group(2), "numero": m.group(2),
                        "titulo": re.sub(r"^\d+\s*-\s*", "", titulo or "") or None,
                        "categoria": _texto(cat.group(1)) if cat else None, "edital": ed.group(1) if ed else None,
                        "valor_avaliado": _valor(r"Valor Avaliado", tb), "valor_minimo": _valor(r"Valor M[íi]nimo", tb),
                        "situacao": sit.group(1) if sit else None})
    return out


# --- página do lote -> uma linha ---------------------------------------------------------------------

def hastas(t: str) -> dict:
    """'1ª Hasta Abertura em: 16/12/ 2026 a partir das 10 h00min 1ª Hasta Encerramento em: 25 /01 /2027 ...'"""
    out = {}
    for m in re.finditer(rf"(\d)\s*[ªº°a]?\s*(?:Hasta|Pra[çc]a|Leil[ãa]o)\s*(Abertura|Encerramento)?\s*(?:em|dia)?\s*:?\s*{_DATA}{_HORA}",
                         t, re.I):
        n, tipo, d, mes, a, h, mi = m.groups()
        out[(int(n), (tipo or "encerramento").lower())] = _data(d, mes, a, h, mi)
    return out


_UF_NOME = {"ACRE": "AC", "ALAGOAS": "AL", "AMAPA": "AP", "AMAZONAS": "AM", "BAHIA": "BA", "CEARA": "CE",
            "DISTRITO FEDERAL": "DF", "ESPIRITO SANTO": "ES", "GOIAS": "GO", "MARANHAO": "MA", "MATO GROSSO": "MT",
            "MATO GROSSO DO SUL": "MS", "MINAS GERAIS": "MG", "PARA": "PA", "PARAIBA": "PB", "PARANA": "PR",
            "PERNAMBUCO": "PE", "PIAUI": "PI", "RIO DE JANEIRO": "RJ", "RIO GRANDE DO NORTE": "RN",
            "RIO GRANDE DO SUL": "RS", "RONDONIA": "RO", "RORAIMA": "RR", "SANTA CATARINA": "SC", "SAO PAULO": "SP",
            "SERGIPE": "SE", "TOCANTINS": "TO"}


def _sem_acento(t: str) -> str:
    import unicodedata
    return unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().strip()


def numero_na_pagina(h: str) -> str | None:
    """Número do lote escrito na página do lote ('LOTE 011'), para conferir com o da lista."""
    m = re.search(r'id="descricao"[^>]*>\s*LOTE\s+0*(\d+)', h or "", re.I) \
        or re.search(r'class="texto-titulo3"[^>]*>\s*(?:<[^>]+>\s*)*Lote\s+0*(\d+)', h or "", re.I) \
        or re.search(r"N[ºo°]\.?\s*Lote:\s*<strong>\s*0*(\d+)", h or "", re.I)
    return m.group(1) if m else None


def _mesmo_numero(a, b) -> bool:
    return str(a or "").lstrip("0") == str(b or "").lstrip("0")


def linha_do_lote(html: str, site: dict, url: str, item: dict | None = None) -> dict:
    origin = site["origin"].rstrip("/")
    item = item or {}
    h = re.sub(r"<script\b.*?</script>|<style\b.*?</style>", "", html, flags=re.S | re.I)
    m = re.search(r'<h2 class="texto-titulo3">(.*?)</h2>', h, re.S) or re.search(r"<!--\s*<h2>(.*?)</h2>\s*-->", h, re.S) \
        or re.search(r'id="descricao"[^>]*>\s*LOTE\s+\d+\s*<p>(.*?)</p>', h, re.S | re.I)
    titulo = _texto(m.group(1)) if m else item.get("titulo")
    h = re.sub(r"<!--.*?-->", "", h, flags=re.S)
    m = re.search(r'id="status"[^>]*>(.*?)</span>', h, re.S)
    status = _texto(m.group(1)) if m else None
    if status and (len(status) > 40 or re.search(r"lance|R\$", status, re.I)):
        status = None
    status = status or item.get("situacao")
    controle = dict(re.findall(r'<div id="(codleilao|codbem|ordem)">\s*(\d+)\s*</div>', h))
    m = re.search(r'<span class="descricao">(.*?)</span>\s*</div>\s*(?:</div>|<div class="clear)', h, re.S) \
        or re.search(r'<div class="descricao-longa">(.*?)</div>', h, re.S) \
        or re.search(r"<h3>\s*DETALHE DO LOTE\s*</h3>(.*?)</section>", h, re.S) \
        or re.search(r'<span class="descricao">(.*)', h, re.S)
    descricao = _texto_linhas(m.group(1)) if m else None
    if descricao:
        descricao = descricao[:20000]
    t = _texto(h) or ""
    m = re.search(rf"Data do Leil[ãa]o:\s*{_DATA}", t)
    data_leilao = _data(*m.groups()) if m else None
    avaliacao = _valor(r"Valor (?:de )?Avalia[çc][ãa]o", t) or _valor(r"Valor Avaliado", t) or item.get("valor_avaliado")
    lance = _valor(r"Lance Inicial", t) or _valor(r"Lance M[íi]nimo", t) or _valor(r"Valor Inicial", t) \
        or item.get("valor_minimo")
    vara = None
    for cab in re.findall(r'<section class="info">\s*<h3>(.*?)</h3>', h, re.S):
        c = _texto(cab)
        if c and not re.search(r"detalhe", c, re.I):
            vara = c
            break
    m = None if vara else re.search(r'<div class="status arrematado">(.*?)</div>', h, re.S)
    vara = vara or (_texto(m.group(1)) if m else None)
    docs = {(_texto(n) or "").lower(): urljoin(origin + "/", u.strip("'\""))
            for u, n in re.findall(r'<a href=["\']?([^"\'\s>]+)["\']?[^>]*class="(?:botaoinfo|button w-button)"[^>]*>(.*?)</a>', h, re.S)}
    fotos = []
    for u in re.findall(r'(?:href|src)=["\']?([^"\'\s>]*arquivos/[^"\'\s>]+\.(?:jpe?g|png|webp))', h, re.I):
        u = urljoin(origin + "/", u)
        if u not in fotos:
            fotos.append(u)
    hs = hastas(descricao or "")
    datas = {n: hs.get((n, "encerramento")) for n in (1, 2, 3) if hs.get((n, "encerramento"))}
    if not datas:
        datas = datas_do_cartao(item.get("cartao"))
    if not datas and data_leilao:
        datas[1] = data_leilao
    lances = {}
    for m in re.finditer(r"(\d)\s*[ªº°a]\s*(?:Hasta|Pra[çc]a|Leil[ãa]o).{0,250}?Lance M[íi]nimo[^R]{0,40}R\$\s*([\d.,]+)",
                         descricao or "", re.I | re.S):
        lances.setdefault(int(m.group(1)), num_br(m.group(2)))
    if not lances:                  # "Lance Mínimo no 2º Leilão: 50% ... equivalente a R$ 224.798,25"
        for m in re.finditer(r"Lance M[íi]nimo no (\d)\s*[ªº°]\s*(?:Hasta|Pra[çc]a|Leil[ãa]o)[^$]{0,120}\$\s*([\d.]+,\d{2})",
                             descricao or "", re.I):
            lances.setdefault(int(m.group(1)), num_br(m.group(2)))
    m = re.search(r"\b(\d{7}-\s?\d{2}\.\d{4}\.\d\.\d{2}\.\d{4})\b", t)
    processo = re.sub(r"\s", "", m.group(1)) if m else None
    hoje = datetime.now().isoformat(timespec="minutes")
    com_data = sorted(datas)
    praca_atual = next((k for k in com_data if datas[k] >= hoje), None)
    venda_direta = bool(re.search(r"venda direta|aliena[çc][ãa]o particular", f"{titulo} {descricao or ''}"[:600], re.I)) \
        or bool(re.fullmatch(r"[àa] venda", (item.get("situacao") or "").strip(), re.I))
    leilao_id = controle.get("codleilao") or item.get("leilao")

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": f"{leilao_id}-{controle.get('ordem') or item.get('ordem')}" if leilao_id else None,
        "numero_lote": item.get("numero") or controle.get("ordem"), "url_lote": url, "leilao_id": leilao_id,
        "url_leilao": item.get("url_leilao"),
        "judicial": True if (processo or re.search(r"\bvara\b|trabalh|tribunal", vara or "", re.I)) else None,
        "venda_direta": venda_direta, "modalidade": "Venda Direta" if venda_direta else None,
        "status_lote": status, "praca_atual": praca_atual,
        "data_1_praca": datas.get(1), "data_2_praca": datas.get(2), "data_3_praca": datas.get(3),
        "data_encerramento": datas[com_data[-1]] if com_data else None,
        "data_abertura_lances": hs.get((1, "abertura")),
        "valor_avaliacao": avaliacao,
        "lance_inicial_1": lances.get(1) or (lance if len(com_data) <= 1 else None),
        "lance_inicial_2": lances.get(2), "lance_inicial_3": lances.get(3),
        "lance_inicial_atual": lances.get(praca_atual) if praca_atual in lances else lance,
        "categoria": item.get("categoria"),
        "titulo": titulo, "descricao": descricao, "processo": processo, "vara": vara,
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "url_edital": next((u for n, u in docs.items() if "edital" in n), None)
        or (urljoin(origin + "/", item["edital"]) if item.get("edital") else None),
        "url_matricula": next((u for n, u in docs.items() if "matr" in n), None),
        "outros_documentos": " | ".join(u for n, u in docs.items() if "edital" not in n and "matr" not in n) or None,
        "json_original": json.dumps({"controle": controle, "item": item, "documentos": docs, "hastas":
                                     {f"{k[0]}_{k[1]}": v for k, v in hs.items()}, "data_do_leilao": data_leilao},
                                    ensure_ascii=False),
        "texto_pagina": texto_da_pagina(html),
        "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    if linha["cidade_titulo"]:      # "município e Comarca de Guarapuava/PR"
        linha["cidade_titulo"] = re.sub(r"(?i)^(?:munic[íi]pio|comarca)(?: e comarca)? d[eoa] ", "", linha["cidade_titulo"])
    m = re.search(r"-\s*([A-ZÀ-Ú][A-ZÀ-Ú ]+?)\s*-\s*CIDADE:\s*([^-.]+?)\s*-", titulo or "", re.I)
    if m:                           # lista da CAIXA: 'Lote 002 - ALAGOAS - CIDADE: MACEIO - Apartamento...'
        linha["cidade"] = m.group(2).strip().title()
        linha["uf"] = _UF_NOME.get(_sem_acento(m.group(1)).upper())
    completar_pelo_texto(linha, titulo, descricao)
    return linha


def lote_aberto(linha: dict, hoje: str | None = None) -> bool:
    """'Fechado' na SoftGT quer dizer que os lances ainda não abriram: vale a data."""
    if rotulo_saiu(re.sub(r"(?i)fechado", "", linha.get("status_lote") or "")):
        return False
    d = linha.get("data_encerramento")
    return not d or sem_pregao(linha) or d >= (hoje or date.today().isoformat())


class SoftGTColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print("[softgt] --incluir-encerrados não implementado: coleta só os leilões atuais", flush=True)
        self.escopo = "abertos"

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        home = sessao.get("/")
        lista, textos = leiloes(home), cartoes(home)
        time.sleep(PAUSA)
        vd = sessao.get("venda-direta/")
        lista += [x for x in leiloes(vd) if x not in lista]
        textos = {**cartoes(vd), **textos}
        for u in paginas_de_venda_direta(home):      # em alguns sites a venda direta é uma lista de lotes, sem leilão
            time.sleep(PAUSA)
            h = sessao.get(u)
            lista += [x for x in leiloes(h) if x not in lista]
            if lotes_do_leilao(h):
                lista.append(u)
        linhas, vistos, lidas = [], set(), 0
        for lei in lista:
            if lei.startswith("detalhe-edital") and re.search(r"finalizado|encerrado|leil[ãa]o teste|teste simulador", textos.get(lei, ""), re.I):
                continue
            time.sleep(PAUSA)
            url_leilao = f"{sessao.origin}/{lei}"
            for item in lotes_do_leilao(sessao.get(url_leilao)):
                chave = (item["leilao"], item["ordem"])
                if chave in vistos or titulo_de_nao_imovel(item["titulo"]) or lote_de_teste(item["titulo"]):
                    continue
                if item.get("categoria") and not re.search(r"im[óo]ve", item["categoria"], re.I):
                    continue
                vistos.add(chave)
                url = f"{sessao.origin}/detalhe-lote/{item['leilao']}/{item['ordem']}/"
                time.sleep(PAUSA)
                h = sessao.get(url)
                lidas += 1
                if not h:
                    continue
                n = numero_na_pagina(h)
                if n and str(item.get("numero") or "").isdigit() and not _mesmo_numero(n, item["numero"]):
                    # Em alguns sites o link da lista abre o lote vizinho (o 002 abre o 001): procura o certo.
                    o = item["ordem"]
                    for delta in (1, -1, 2):
                        outra = str(int(o) + delta).zfill(len(o))
                        h2 = sessao.get(f"{sessao.origin}/detalhe-lote/{item['leilao']}/{outra}/")
                        if h2 and _mesmo_numero(numero_na_pagina(h2), item["numero"]):
                            url, h = f"{sessao.origin}/detalhe-lote/{item['leilao']}/{outra}/", h2
                            break
                    else:
                        print(f"    lote {item['numero']}: página do lote não encontrada; ficam os dados da lista", flush=True)
                        url, h = url_leilao, ""
                linha = linha_do_lote(h, site, url, dict(item, url_leilao=url_leilao, cartao=textos.get(lei)))
                imovel = re.search(r"im[óo]ve", item.get("categoria") or "", re.I) \
                    or texto_de_imovel(linha["titulo"], linha["descricao"])
                if not imovel or not lote_aberto(linha):
                    continue
                linhas.append(dict(linha, escopo_coleta=self.escopo))
        print(f"    {len(lista)} leilões; {lidas} lotes lidos, {len(linhas)} imóveis", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
