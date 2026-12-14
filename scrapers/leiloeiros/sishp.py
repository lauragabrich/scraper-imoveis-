"""
Sites de leiloeiros feitos no sistema "sishp" (páginas leilao.php / lote.php; arquivos em ./sishp/).
Exemplos: wleiloes, sfrazao, lancenoleilao, fidalgoleiloes, granadoleiloes.

Como funciona
-------------
Não há API aberta: tudo sai das páginas HTML.
    /                                     página inicial: cartões dos leilões (goTo('leilao.php?idLeilao=N'))
                                          e de alguns lotes (goTo('lote.php?idLote=N')); alguns sites também
                                          mostram leilões de sites parceiros (goToUrl('https://outro/...')),
                                          que ficam de fora (são do outro site)
    /leilao.php?idLeilao=N&action=0&todos=1
                                          todos os lotes do leilão: título, avaliação, lance mínimo, incremento
    /lote.php?idLote=N                    página do lote: leilão (título, código, modalidade, judicial ou
                                          extrajudicial), abertura e encerramento de cada praça, situação,
                                          descrição, processo, vara, exequente, executado, observações
                                          (parcelamento), encerramento, lance mínimo, avaliação, incremento,
                                          visitas, lances, endereço do bem e fotos
    /leilaoAnexos.php?idLeilao=N&action=0 edital;  /loteAnexos.php?idLote=N  anexos do lote (matrícula, laudo...)
O lote não tem categoria: é imóvel pelo título e pela descrição (comum.texto_de_imovel).

1. --descobrir: reconhece o sistema pela página inicial ("sishp/" e leilao.php?idLeilao).
   Resultado: dados/sishp_sites.csv.
2. Coleta: por site, os leilões da página inicial, a lista de lotes de cada um e a página de cada lote
   que pode ser imóvel. Pausa de 0,5 s entre pedidos.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import time
from datetime import date, datetime
from urllib.parse import urljoin, urlsplit

import pandas as pd
import requests

from .comum import (RAIZ, Gravador, cidade_do_titulo, completar_pelo_texto, descobrir_por_marca, limpar_html,
                    linha_vazia, lote_de_teste, num_br, rotulo_saiu, sem_pregao, texto_da_pagina, texto_de_imovel,
                    titulo_de_nao_imovel)

PLATAFORMA = "sishp"
SITES_PLATAFORMA = RAIZ / "dados" / "sishp_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 0.5
MARCA = re.compile(r"sishp/(?:publicidade|leilao|imagens)/", re.I)
MESES = {"jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6, "jul": 7, "ago": 8, "set": 9, "out": 10,
         "nov": 11, "dez": 12}


class Sessao:
    def __init__(self, origin: str):
        self.origin = origin.rstrip("/")
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA

    def get(self, caminho: str, tentativas: int = 4) -> str:
        url = caminho if caminho.startswith("http") else f"{self.origin}/{caminho.lstrip('./')}"
        erro = ""
        for t in range(tentativas):
            try:
                r = self.s.get(url, timeout=90)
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


def descobrir(dominios: list[str] | None = None) -> pd.DataFrame:
    return descobrir_por_marca(MARCA, SITES_PLATAFORMA, PLATAFORMA, dominios)


def _texto(h: str | None) -> str | None:
    if not h:
        return None
    t = re.sub(r"\s+", " ", limpar_html(h) or "").strip()
    return t or None


def _reais(t: str | None) -> float | None:
    m = re.search(r"R\$\s*([\d.,]+)", t or "")
    v = num_br(m.group(1)) if m else None
    return v if v else None


def data_sishp(t: str | None) -> str | None:
    """'18/Fev/2027, 10h00' ou '18/02/2027 a partir das 10:00:00' -> '2027-02-18T10:00:00'."""
    t = t or ""
    m = re.search(r"(\d{1,2})/([A-Za-zç]{3})/(\d{4})(?:\D{1,22}?(\d{1,2})[h:](\d{2}))?", t)
    if m and m.group(2).lower()[:3] in MESES:
        d, mes, a, h, mi = m.groups()
        return f"{a}-{MESES[mes.lower()[:3]]:02d}-{int(d):02d}T{int(h or 0):02d}:{mi or '00'}:00"
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})(?:\D{1,22}?(\d{1,2})[h:](\d{2}))?", t)
    if m:
        d, mes, a, h, mi = m.groups()
        return f"{a}-{mes}-{d}T{int(h or 0):02d}:{mi or '00'}:00"
    return None


# --- página inicial e lista de lotes -------------------------------------------------------------

def leiloes_da_home(h: str, origin: str) -> list[str]:
    """Ids dos leilões do próprio site (os de sites parceiros, em outro domínio, ficam de fora)."""
    host = urlsplit(origin).netloc.lower().removeprefix("www.")
    ids = re.findall(r"goTo\('(?:\./)?leilao\.php\?idLeilao=(\d+)", h or "")
    for url, i in re.findall(r"goToUrl\('(https?://[^']+?)/leilao\.php\?idLeilao=(\d+)", h or ""):
        if urlsplit(url).netloc.lower().removeprefix("www.") == host:
            ids.append(i)
    return list(dict.fromkeys(ids))


def lotes_da_home(h: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"goTo\('(?:\./)?lote\.php\?idLote=(\d+)", h or "")))


def vendas_diretas_da_home(h: str) -> list[str]:
    """Lotes em venda direta: só aparecem na página inicial e têm página própria (loteVendaDireta.php)."""
    return list(dict.fromkeys(re.findall(r"goTo\('(?:\./)?loteVendaDireta\.php\?idLote=(\d+)", h or "")))


def lotes_do_leilao(h: str) -> list[dict]:
    """Cartões da lista do leilão: id, título (atributo title do link), avaliação, lance mínimo, incremento."""
    out = []
    partes = re.split(r'(?=<div class="lote-borda)', h or "")
    for p in partes[1:]:
        m = re.search(r'href="(?:\./)?lote\.php\?idLote=(\d+)"[^>]*title="([^"]*)"', p)
        if not m:
            continue
        val = {_texto(r).rstrip(":").lower(): _reais(v) for r, v in
               re.findall(r'<span class="font-weight-bold">([^<]+)</span>\s*<span>([^<]*)</span>', p)}
        out.append({"id": m.group(1), "titulo": html_lib.unescape(m.group(2)).strip() or None,
                    "avaliacao": val.get("avaliação"), "lance_minimo": val.get("lance mínimo"),
                    "incremento": val.get("incremento mínimo")})
    if not out:                     # outro modelo: linhas com goTo('lote.php?idLote=N'), categoria e descrição
        for p in re.split(r"(?=onClick=\"goTo\('lote\.php\?idLote=)", h or "")[1:]:
            m = re.match(r"onClick=\"goTo\('lote\.php\?idLote=(\d+)'\)", p)
            if not m:
                continue
            p = p[:6000]
            cat = re.search(r'CATEGORIA:</span>\s*([^<]+)', p)
            desc = re.search(r'<div class="lote-descricao">(.*?)</div>', p, re.S)
            val = {r.lower(): num_br(v) for r, v in re.findall(r"(Avaliação|Inicial|Incremento):\s*R\$\s*<span>([\d.,]+)</span>", p)}
            out.append({"id": m.group(1), "categoria": _texto(cat.group(1)) if cat else None,
                        "titulo": (_texto(desc.group(1)) or "")[:300] or None if desc else None,
                        "avaliacao": val.get("avaliação"), "lance_minimo": val.get("inicial"),
                        "incremento": val.get("incremento")})
        juntos = {}
        for o in out:                # o mesmo lote aparece mais de uma vez (foto e texto): junta os campos
            j = juntos.setdefault(o["id"], {})
            for k, v in o.items():
                if v is not None and j.get(k) is None:
                    j[k] = v
        out = list(juntos.values())
    if not out:                     # outro modelo de cartão: só os links
        out = [{"id": i, "titulo": None} for i in dict.fromkeys(re.findall(r'lote\.php\?idLote=(\d+)', h or ""))]
    return out


# --- página do lote -> uma linha -------------------------------------------------------------------

def _rotulos(h: str) -> dict:
    """Pares 'Rótulo:' -> valor: '<strong>Vara:</strong> X<br>' e a tabela de valores (span | span)."""
    out = {}
    for r, v in re.findall(r"<strong[^>]*>\s*([^<:]{2,40}):\s*</strong>\s*(.*?)(?=<br|<strong|</span>\s*</div>|</div>)",
                           h, re.S):
        out.setdefault(_texto(r), _texto(v))
    for r, v in re.findall(r'<span class="d-block py-1 px-3 font-weight-bold">\s*([^<]+?)\s*:?\s*</span>\s*</div>\s*'
                           r'<div[^>]*>\s*<span[^>]*>(.*?)</span>', h, re.S):
        out[_texto(r).rstrip(":")] = _texto(v)
    return out


def pracas(h: str) -> dict:
    """{1: {'abertura': ..., 'encerramento': ...}, 2: {...}} do cabeçalho do leilão."""
    out = {}
    for n, corpo in re.findall(r"<strong>\s*(\d)\s*[ªº°]\s*(?:Pra[çc]a|Leil[ãa]o|Etapa)\s*:?\s*</strong>(.*?)</span>", h, re.S | re.I):
        t = _texto(corpo) or ""
        ab = re.search(r"Abertura:\s*(.+?)(?=Encerramento|$)", t)
        en = re.search(r"Encerramento:\s*(.+)$", t)
        out[int(n)] = {"abertura": data_sishp(ab.group(1)) if ab else None,
                       "encerramento": data_sishp(en.group(1)) if en else data_sishp(t)}
    return out


def anexos(h: str, origin: str) -> list[tuple[str, str]]:
    """[(nome, url)] de leilaoAnexos.php / loteAnexos.php: anexoCarregar('./sishp/...pdf')."""
    return [(_texto(n) or "anexo", urljoin(origin + "/", u.lstrip("./")))
            for u, n in re.findall(r"anexoCarregar\('([^']+)'\);\"[^>]*>(.*?)</a>", h or "", re.S)]


def linha_do_lote(html: str, site: dict, url: str, item: dict | None = None,
                  docs_leilao: list | None = None, docs_lote: list | None = None) -> dict:
    origin = site["origin"].rstrip("/")
    item = item or {}
    h = re.sub(r"<script\b.*?</script>|<style\b.*?</style>|<!--.*?-->", "", html, flags=re.S | re.I)
    m = re.search(r"<h1[^>]*>(.*?)</h1>", h, re.S)
    leilao_titulo = _texto(m.group(1)) if m else None
    m = re.search(r"\(C[ÓO]DIGO\s+(\d+)\)", leilao_titulo or "")
    leilao_id = m.group(1) if m else None
    if leilao_titulo:
        leilao_titulo = re.sub(r"\s*\(C[ÓO]DIGO\s+\d+\)\s*$", "", leilao_titulo)
    m = re.search(r'idLote=(\d+)', url)
    lote_id = m.group(1) if m else None
    m = re.search(r'role="button"[^>]*>\s*Lote\s+([^<]+?)\s*</a>', h) or re.search(r'title="Lote atual"[^>]*>\s*LOTE\s+([^<]+?)\s*</a>', h)
    numero = m.group(1).strip() if m else None
    m = re.search(r'text-uppercase font-weight-bold(?: w-100)? back-\d+[^"]*">\s*([^<]+?)\s*</div>', h)
    status = _texto(m.group(1)) if m else None
    if not leilao_id:
        m = re.search(r"<strong[^>]*>\s*C[óo]digo:\s*</strong>\s*(\d+)", h)
        leilao_id = m.group(1) if m else None
    m = re.search(r'Descri[çc][ãa]o do lote</span>\s*<div class="card form-border[^"]*">\s*<div class="card-body[^"]*">(.*?)</div>',
                  h, re.S)
    titulo = descricao = None
    if m:
        corpo = m.group(1)
        t = re.search(r"<strong>(.*?)</strong>", corpo, re.S)
        titulo = _texto(t.group(1)) if t else None
        d = re.sub(r"<br\s*/?>|</p>", "\n", corpo[t.end():] if t else corpo)
        descricao = "\n".join(x for x in (re.sub(r"\s+", " ", ln).strip()
                                          for ln in html_lib.unescape(re.sub(r"<[^>]+>", " ", d)).splitlines()) if x) or None
    m = re.search(r'Observa[çc][õo]es</span>\s*<div class="card form-border">(.*?)</div>\s*</div>\s*</div>', h, re.S)
    observacoes = _texto(m.group(1)) if m else None
    if not titulo and descricao:
        titulo = re.sub(r"^DESCRI[ÇC][ÃA]O DO BEM:\s*", "", descricao, flags=re.I)[:200]
    inf = _rotulos(h)
    pr = pracas(h)
    if not pr:                      # praça única: '<strong>Data:</strong> Abertura: 13/Out/2026, 10h00<br>Encerramento: ...'
        m = re.search(r"<strong>\s*Data:\s*</strong>(.*?)</span>", h, re.S)
        if m:
            t = _texto(m.group(1)) or ""
            ab = re.search(r"Abertura:\s*(.+?)(?=Encerramento|$)", t)
            en = re.search(r"Encerramento:\s*(.+)$", t)
            pr = {1: {"abertura": data_sishp(ab.group(1)) if ab else None,
                      "encerramento": data_sishp(en.group(1)) if en else None}}
    fotos = [urljoin(origin + "/", u.lstrip("./"))
             for u in dict.fromkeys(re.findall(r'src="(\.?/?sishp/leilao/\d+/fotos/[^"]+)"', h)) if "snapshot" not in u]

    datas = {n: p.get("encerramento") for n, p in pr.items() if p.get("encerramento")}
    enc_atual = data_sishp(inf.get("Encerramento"))
    hoje = datetime.now().isoformat(timespec="minutes")
    abertas = [n for n in sorted(datas) if datas[n] >= hoje]
    praca_atual = abertas[0] if abertas else (max(datas) if datas else None)
    if enc_atual and datas:
        praca_atual = next((n for n, d in datas.items() if d == enc_atual), praca_atual)
    lance = _reais(inf.get("Lance Mínimo")) or item.get("lance_minimo")
    avaliacao = _reais(inf.get("Avaliação")) or item.get("avaliacao")
    docs = (docs_leilao or []) + (docs_lote or [])
    editais = [u for n, u in docs if "edital" in n.lower()]
    matriculas = [u for n, u in docs if "matr" in n.lower()]
    outros = [u for n, u in docs if u not in editais and u not in matriculas]
    tipo = inf.get("Tipo") or ""
    m = re.search(r"Endere[çc]o:\s*</strong>\s*(?:<a[^>]*>)?(.*?)(?:</a>|</div>)", h, re.S)
    endereco_bem = _texto(m.group(1)) if m else None

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": lote_id, "numero_lote": numero, "url_lote": url, "leilao_id": leilao_id,
        "url_leilao": f"{origin}/leilao.php?idLeilao={leilao_id}" if leilao_id else None,
        "leilao_titulo": leilao_titulo, "modalidade": inf.get("Modalidade"),
        "venda_direta": "loteVendaDireta" in url or bool(re.search(r"venda direta", inf.get("Modalidade") or "", re.I)),
        "judicial": True if re.search(r"^judicial", tipo, re.I) else (False if re.search(r"extra", tipo, re.I) else None),
        "status_lote": status, "praca_atual": praca_atual,
        "data_abertura_lances": (pr.get(1) or {}).get("abertura"),
        "data_1_praca": datas.get(1), "data_2_praca": datas.get(2), "data_3_praca": datas.get(3),
        "data_encerramento": datas[max(datas)] if datas else enc_atual,
        "valor_avaliacao": avaliacao,
        "lance_inicial_1": lance if praca_atual in (1, None) else None,
        "lance_inicial_2": lance if praca_atual == 2 else None,
        "lance_inicial_atual": lance,
        "incremento": _reais(inf.get("Incremento mínimo")) or item.get("incremento"),
        "visitas": num_br(inf.get("Nº de visitas")), "qtd_lances": num_br(inf.get("Nº de lances")),
        "titulo": titulo or item.get("titulo"), "descricao": descricao,
        "processo": inf.get("Processo"), "vara": inf.get("Vara"),
        "exequente": inf.get("Exequente"), "executado": inf.get("Executado"),
        "condicoes_pagamento": observacoes,
        "endereco": endereco_bem,
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "url_edital": " | ".join(dict.fromkeys(editais)) or None,
        "url_matricula": " | ".join(dict.fromkeys(matriculas)) or None,
        "outros_documentos": " | ".join(dict.fromkeys(outros)) or None,
        "json_original": json.dumps({"rotulos": inf, "pracas": pr, "item": item, "documentos": docs},
                                    ensure_ascii=False),
        "texto_pagina": texto_da_pagina(html),
        "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo or leilao_titulo)
    valor = re.search(r'Valor para proposta</span>\s*<div[^>]*>(.*?)</div>', h, re.S)          # só na venda direta
    completar_pelo_texto(linha, titulo, descricao, observacoes,
                         f"Valor para proposta: {_texto(valor.group(1))}" if valor else None)
    return linha


def lote_aberto(linha: dict, hoje: str | None = None) -> bool:
    if rotulo_saiu(linha.get("status_lote")):
        return False
    d = linha.get("data_encerramento")
    return not d or sem_pregao(linha) or d >= (hoje or date.today().isoformat())


class SishpColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print("[sishp] --incluir-encerrados não implementado: coleta só os lotes abertos", flush=True)
        self.escopo = "abertos"

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        home = sessao.get("/")
        itens = {}
        leiloes = leiloes_da_home(home, sessao.origin)
        for lei in leiloes:
            time.sleep(PAUSA)
            for it in lotes_do_leilao(sessao.get(f"leilao.php?idLeilao={lei}&action=0&todos=1")):
                itens.setdefault(it["id"], it)
        for i in lotes_da_home(home):
            itens.setdefault(i, {"id": i, "titulo": None})
        for i in vendas_diretas_da_home(home):
            itens[i] = {"id": i, "titulo": None, "pagina": "loteVendaDireta.php"}
        linhas, lidas, docs_leilao = [], 0, {}
        for it in itens.values():
            if it.get("categoria") and not re.search(r"im[óo]ve|terren|rural|apartam|casa|sala|galp|pr[ée]dio|fazend|ch[áa]car",
                                                     it["categoria"], re.I):
                continue
            if titulo_de_nao_imovel(it.get("titulo")) or lote_de_teste(it.get("titulo")):
                continue
            url = f"{sessao.origin}/{it.get('pagina') or 'lote.php'}?idLote={it['id']}"
            time.sleep(PAUSA)
            h = sessao.get(url)
            lidas += 1
            if not h:
                continue
            linha = linha_do_lote(h, site, url, it)
            if not texto_de_imovel(linha["titulo"], linha["descricao"]) or lote_de_teste(linha["titulo"]):
                continue
            if not lote_aberto(linha):
                continue
            lei = linha["leilao_id"]
            if lei and lei not in docs_leilao:
                time.sleep(PAUSA)
                docs_leilao[lei] = anexos(sessao.get(f"leilaoAnexos.php?idLeilao={lei}&action=0"), sessao.origin)
            time.sleep(PAUSA)
            linha = linha_do_lote(h, site, url, it, docs_leilao.get(lei),
                                  anexos(sessao.get(f"loteAnexos.php?idLote={it['id']}"), sessao.origin))
            linhas.append(dict(linha, escopo_coleta=self.escopo))
        print(f"    {len(leiloes)} leilões; {len(itens)} lotes; {lidas} lidos, {len(linhas)} imóveis", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
