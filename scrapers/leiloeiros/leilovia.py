"""
Sites de leiloeiros feitos pela Leilovia (ASP.NET; logotipo leilovia.com.br no rodapé).
Exemplos: leiloesonlinems, vialeiloes, casadeleiloes, reginaaudeleiloes, hcleiloes (quase todos de MS).

Como funciona
-------------
Não há API aberta: tudo sai das páginas HTML.
    /                                     "Próximos leilões": cartões com /leilao/<slug>/<id>, situação
                                          (EM ANDAMENTO, EM LOTEAMENTO, SUSPENSO, CANCELADO...) e resumo
    /leilao/<slug>/<id>                   página do leilão: links dos lotes /lote/lote-<n>/<slug>/<id>
    /lote/lote-<n>/<slug>/<id>            página do lote: categoria ("IMÓVEL URBANO » TERRENO"), resumo,
                                          lance inicial, incremento, encerramento, visitas, situação,
                                          descrição completa (datas e valores de cada praça, avaliação,
                                          matrícula), dados do leilão (vara, abertura, encerramento, praça
                                          atual, modalidade) e documentos (edital, laudo, matrícula)
"EM LOTEAMENTO" = o leilão acabou e os lotes que sobraram são vendidos direto (fica como venda direta).
As fotos são montadas pelo navegador: não vêm na página.

1. --descobrir: reconhece a plataforma pela página inicial (leilovia.com.br).
   Resultado: dados/leilovia_sites.csv.
2. Coleta: por site, os leilões da página inicial, a página de cada leilão e a de cada lote que pode
   ser imóvel. Pausa de 0,5 s entre pedidos.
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

PLATAFORMA = "leilovia"
SITES_PLATAFORMA = RAIZ / "dados" / "leilovia_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 0.5
MARCA = re.compile(r"leilovia\.com\.br", re.I)
LEILAO_FORA = re.compile(r"suspens|cancelad|encerrad|finalizad|realizad", re.I)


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


def _num(t: str) -> float | None:
    """num_br que também aceita o erro de digitação '34.526.872.20' (centavos depois de ponto)."""
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+\.\d{2}", t):
        t = t[:-3] + "," + t[-2:]
    return num_br(t)


def _reais(t: str | None) -> float | None:
    m = re.search(r"R\$\s*([\d.,]+\d)", t or "")
    v = _num(m.group(1)) if m else None
    return v if v else None


def _data_br(t: str | None) -> str | None:
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})(?:\D{1,25}?(\d{1,2})\s*[h:]\s*(\d{2})?)?", t or "")
    if not m:
        return None
    d, mes, a, h, mi = m.groups()
    return f"{a}-{mes}-{d}T{int(h or 0):02d}:{mi or '00'}:00"


# --- página inicial e do leilão -------------------------------------------------------------------

def leiloes_da_home(h: str) -> list[dict]:
    """Cartões dos próximos leilões: url, id, situação, título e resumo."""
    out = []
    for m in re.finditer(r"href='(/leilao/[^']+/(\d+))'>\s*<span class='circulo[^>]*>([^&<]+)", h or ""):
        corpo = h[m.end():m.end() + 3000]
        t = re.search(r'<div class="box-titulo">(.*?)</div>', corpo, re.S)
        s = re.search(r'<div class="box-subtitulo subtitulo">(.*?)</div>\s*<div class="row">', corpo, re.S)
        out.append({"url": m.group(1), "id": m.group(2), "situacao": m.group(3).strip(),
                    "titulo": _texto(t.group(1)) if t else None, "resumo": _texto(s.group(1)) if s else None})
    return list({c["id"]: c for c in out}.values())


def lotes_do_leilao(h: str) -> list[tuple[str, str]]:
    """[(url do lote, slug)] dos links /lote/lote-<n>/<slug>/<id>."""
    return list(dict.fromkeys(re.findall(r"""href=['"](/lote/[^/'"]+/([^/'"]*)/\d+)['"]""", h or "")))


# --- página do lote -> uma linha --------------------------------------------------------------------

def _dl(h: str) -> list[tuple[str, str]]:
    """Pares <dt>Rótulo:</dt><dd>valor</dd> de 'Dados do leilão' (na ordem: Abertura e Encerramento repetem)."""
    return [(_texto(r).rstrip(":"), _texto(v) or "") for r, v in re.findall(r"<dt[^>]*>(.*?)</dt>\s*<dd>(.*?)</dd>", h, re.S)]


def pracas_do_texto(t: str) -> tuple[dict, dict]:
    """'1º leilão: encerramento em 09/12/2026, a partir das 11h' / '1º PREGÃO: R$ 1.000.000,00' ->
    ({1: data}, {1: valor})."""
    datas, valores = {}, {}
    for m in re.finditer(r"(\d)\s*[ºª°o]\s*(?:leil[ãa]o|pra[çc]a|preg[ãa]o|hasta)\s*:?\s*(.{0,160})", t or "", re.I):
        n, resto = int(m.group(1)), m.group(2)
        resto = re.split(r"\d\s*[ºª°o]\s*(?:leil[ãa]o|pra[çc]a|preg[ãa]o|hasta)", resto, flags=re.I)[0]
        d = _data_br(resto)
        if d and n not in datas:
            datas[n] = d
        v = _reais(resto)
        if v and n not in valores:
            valores[n] = v
    return datas, valores


def linha_do_lote(html: str, site: dict, url: str, cartao: dict | None = None) -> dict:
    origin = site["origin"].rstrip("/")
    cartao = cartao or {}
    h = re.sub(r"<script\b.*?</script>|<style\b.*?</style>|<!--.*?-->", "", html, flags=re.S | re.I)
    m = re.search(r'<div class="box-lance">\s*<span[^>]*>([^&<]+).*?<strong>(.*?)</strong>\s*<p[^>]*>\s*<strong>\s*Lote:\s*([^<]+)</strong>'
                  r'\s*-?\s*(.*?)<br\s*/?>(.*?)</p>', h, re.S)
    status = titulo_curto = numero = categoria = resumo = None
    if m:
        status, titulo_curto, numero, categoria, resumo = (_texto(x) for x in m.groups())
    info = {}
    for r, v in re.findall(r"<strong>\s*([^<:]{2,30}):\s*</strong>\s*([^<]*)<br", h):
        info.setdefault(r.strip(), _texto(v))
    m = re.search(r"Status:\s*([^<]+)", h)
    status = status or (_texto(m.group(1)) if m else None)
    m = re.search(r"<h4>\s*Descri[çc][ãa]o:\s*</h4>(.*?)(?:Ver local|<h4>|<div class=\"separa)", h, re.S)
    descricao = None
    if m:
        d = re.sub(r"<br\s*/?>|</p>", "\n", m.group(1))
        descricao = "\n".join(x for x in (re.sub(r"\s+", " ", ln).strip()
                                          for ln in html_lib.unescape(re.sub(r"<[^>]+>", " ", d)).splitlines()) if x) or None
    m = re.search(r"Dados do leil[ãa]o.*?<h4>(.*?)</h4>(.*?)(?:Habilite-se|Relação completa|$)", h, re.S)
    vara = _texto(m.group(1)) if m else None
    pares = _dl(m.group(2)) if m else []
    dados = {}
    for r, v in pares:
        dados.setdefault(r, v)
    aberturas = [_data_br(v) for r, v in pares if r == "Abertura" and _data_br(v)]
    encerramentos = [_data_br(v) for r, v in pares if r == "Encerramento" and _data_br(v)]
    docs = [(_texto(n) or "documento", urljoin(origin + "/", u))
            for u, n in re.findall(r'<a id="[^"]*HyperLinkBaixar[^"]*"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', h, re.S)]
    m = re.search(r"href='(/envios/leiloes_condicoes\d+\.[^']*)'", h)
    condicoes_url = urljoin(origin + "/", m.group(1)) if m and not m.group(1).endswith(".") else None

    datas, valores = pracas_do_texto(descricao)
    leilao_atual = dados.get("Leilão") or ""
    praca_atual = 2 if re.search(r"segund", leilao_atual, re.I) else (3 if re.search(r"terceir", leilao_atual, re.I)
                                                                      else (1 if re.search(r"primeir", leilao_atual, re.I) else None))
    enc = _data_br(info.get("Encerramento")) or (encerramentos[-1] if encerramentos else None)
    if praca_atual and enc:
        datas.setdefault(praca_atual, enc)
    m = re.search(r"avalia[çc][ãa]o[^R$]{0,80}R\$\s*([\d.,]+\d)", descricao or "", re.I)
    avaliacao = _num(m.group(1)) if m else None
    lance = _reais(info.get("Lance inicial"))
    loteamento = bool(re.search(r"loteament|loteado", f"{status} {cartao.get('situacao') or ''}", re.I))
    m = re.search(r"/(\d+)$", url)
    lote_id = m.group(1) if m else None
    m = re.search(r"/leilao/[^/]+/(\d+)", cartao.get("url") or "")
    leilao_id = m.group(1) if m else cartao.get("id")
    editais = [u for n, u in docs if "edital" in n.lower()]
    matriculas = [u for n, u in docs if "matr" in n.lower()]
    outros = [u for n, u in docs if u not in editais and u not in matriculas] + ([condicoes_url] if condicoes_url else [])

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": lote_id, "numero_lote": numero, "url_lote": url, "leilao_id": leilao_id,
        "url_leilao": origin + cartao["url"] if cartao.get("url") else None,
        "leilao_titulo": cartao.get("titulo") or vara,
        "modalidade": "Venda direta (loteamento)" if loteamento else dados.get("Modalidade"),
        "venda_direta": loteamento or None,
        "judicial": True if re.search(r"\bvara\b|juizado|tribunal|trabalho|comarca", vara or "", re.I) else None,
        "status_leilao": cartao.get("situacao") or dados.get("Situação"), "status_lote": status,
        "praca_atual": praca_atual,
        "data_abertura_lances": aberturas[0] if aberturas else None,
        "data_1_praca": datas.get(1), "data_2_praca": datas.get(2), "data_3_praca": datas.get(3),
        "data_encerramento": (datas[max(datas)] if datas else None) or enc,
        "valor_avaliacao": avaliacao,
        "lance_inicial_1": valores.get(1) or (lance if praca_atual in (1, None) else None),
        "lance_inicial_2": valores.get(2) or (lance if praca_atual == 2 else None),
        "lance_inicial_3": valores.get(3),
        "lance_inicial_atual": lance, "incremento": _reais(info.get("Incremento")),
        "visitas": num_br(info.get("Visitas")),
        "categoria": categoria, "tipo_imovel": (categoria or "").split("»")[-1].strip() or None,
        "titulo": resumo or titulo_curto, "descricao": descricao,
        "vara": vara,
        "url_edital": " | ".join(dict.fromkeys(editais)) or None,
        "url_matricula": " | ".join(dict.fromkeys(matriculas)) or None,
        "outros_documentos": " | ".join(dict.fromkeys(outros)) or None,
        "json_original": json.dumps({"info": info, "dados_leilao": pares, "cartao": cartao, "titulo_curto": titulo_curto,
                                     "documentos": docs}, ensure_ascii=False),
        "texto_pagina": texto_da_pagina(html),
        "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    primeira = re.split(r"\.\s", resumo or titulo_curto or "")[0]
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(primeira)
    if not linha["cidade_titulo"]:
        linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(resumo or titulo_curto)
    # o fim da descrição costuma ter o contato da leiloeira (com o endereço do escritório): fica fora
    so_lote = re.split(r"D[ÚU]VIDAS E ESCLARECIMENTOS|Leiloeir[oa] oficial\s*:", descricao or "", flags=re.I)[0]
    completar_pelo_texto(linha, resumo or titulo_curto, so_lote)
    return linha


def categoria_de_imovel(categoria: str | None) -> bool | None:
    """'IMÓVEL RURAL » FAZENDA' / 'TERRENOS » LOTE' -> True; 'OBRA DE ARTE » ...' / 'VEÍCULOS » ...' -> False;
    sem categoria -> None (decide pelo texto)."""
    if not categoria:
        return None
    return bool(re.search(r"im[óo]ve|terren|rural|fazend|ch[áa]car|s[íi]tio|apartament|casa|sala|galp|loja|pr[ée]dio|gleba",
                          categoria, re.I))


def lote_aberto(linha: dict, hoje: str | None = None) -> bool:
    if re.search(r"loteado|em leil", linha.get("status_lote") or "", re.I):
        pass
    elif rotulo_saiu(linha.get("status_lote")):
        return False
    if sem_pregao(linha):
        return True                 # loteamento: sem data, vale enquanto o lote estiver na lista
    d = linha.get("data_encerramento")
    return not d or d >= (hoje or date.today().isoformat())


class LeiloviaColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print("[leilovia] --incluir-encerrados não implementado: coleta só os leilões abertos", flush=True)
        self.escopo = "abertos"

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        leiloes = leiloes_da_home(sessao.get("/"))
        linhas, lidas, vistos = [], 0, set()
        for c in leiloes:
            if LEILAO_FORA.search(c["situacao"]) or lote_de_teste(c.get("titulo")) or lote_de_teste(c.get("resumo")) \
                    or re.search(r"simulador", f"{c.get('titulo')} {c.get('resumo')}", re.I):
                continue
            time.sleep(PAUSA)
            for caminho, slug in lotes_do_leilao(sessao.get(c["url"])):
                if caminho in vistos or titulo_de_nao_imovel(slug.replace("-", " ")):
                    continue
                vistos.add(caminho)
                url = sessao.origin + caminho
                time.sleep(PAUSA)
                h = sessao.get(url)
                lidas += 1
                if not h:
                    continue
                linha = linha_do_lote(h, site, url, c)
                imovel = categoria_de_imovel(linha.get("categoria"))
                if imovel is None:
                    imovel = texto_de_imovel(linha["titulo"], linha["descricao"])
                if imovel and lote_aberto(linha) and not lote_de_teste(linha["titulo"]):
                    linhas.append(dict(linha, escopo_coleta=self.escopo))
        print(f"    {len(leiloes)} leilões na página inicial; {lidas} lotes lidos, {len(linhas)} imóveis", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
