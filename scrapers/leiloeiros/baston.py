"""
Sites de leiloeiros feitos pela Baston (arquivos em static.bastonleiloes.com.br; "Baston Leilões" no rodapé).

Como funciona
-------------
Não há API aberta: tudo sai das páginas HTML.
    /leiloes-em-andamento?page=N          leilões abertos (cartões com data-url, praça, descrição,
                                          encerramento e situação)
    /leilao/<vara>/<cidade>/<tribunal>/<id>  página do leilão: lista dos lotes
    /leilao/<id>/lote/<n>/<slug>          página do lote: lance inicial (1º e 2º leilão), vara, abertura,
                                          encerramentos, incremento, modalidade, anexos (avaliação,
                                          matrícula...), edital, processo, descrição e fotos
O lote não tem categoria: é imóvel pelo título e pela descrição (comum.texto_de_imovel).

1. --descobrir: reconhece a plataforma pela página inicial (static.bastonleiloes.com.br / Baston).
   Resultado: dados/baston_sites.csv.
2. Coleta: por site, as páginas de leilões em andamento, a página de cada leilão e a de cada lote
   que pode ser imóvel. Pausa de 0,5 s entre pedidos.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import time
from datetime import date, datetime

import pandas as pd
import requests

from .comum import (RAIZ, Gravador, cidade_do_titulo, completar_pelo_texto, descobrir_por_marca, limpar_html,
                    linha_vazia, lote_de_teste, num_br, rotulo_saiu, sem_pregao, texto_da_pagina, texto_de_imovel,
                    titulo_de_nao_imovel)

PLATAFORMA = "baston"
SITES_PLATAFORMA = RAIZ / "dados" / "baston_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 0.5
MAX_PAGINAS = 50
MARCA = re.compile(r"static\.bastonleiloes\.com\.br|Baston Leil[õo]es", re.I)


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


def _reais(t: str | None) -> float | None:
    m = re.search(r"R\$\s*([\d.,]+)", t or "")
    v = num_br(m.group(1)) if m else None
    return v if v else None


def _data_br(t: str | None) -> str | None:
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})(?:\D{1,8}?(\d{1,2})[:h](\d{2}))?", t or "")
    if not m:
        return None
    d, mes, a, h, mi = m.groups()
    return f"{a}-{mes}-{d}T{int(h or 0):02d}:{mi or '00'}:00"


# --- lista de leilões e de lotes ------------------------------------------------------------------

def cartoes(h: str) -> list[dict]:
    """Cartões de /leiloes-em-andamento: url, comarca/tribunal, praça, descrição, situação."""
    out = []
    for m in re.finditer(r'<section class="leilao-card" data-url="([^"]+)">(.*?)</section>', h or "", re.S):
        corpo = m.group(2)
        desc = re.search(r'<div class="card-descricao">\s*<p title="([^"]*)"', corpo)
        ordem = re.search(r'<div class="card-ordinal-leilao">(.*?)</div>', corpo, re.S)
        status = re.search(r"<footer[^>]*>(.*?)</footer>", corpo, re.S)
        local = re.search(r'<b title="([^"]*)"', corpo)
        out.append({"url": html_lib.unescape(m.group(1)), "descricao": html_lib.unescape(desc.group(1)) if desc else None,
                    "praca": _texto(ordem.group(1)) if ordem else None,
                    "status": _texto(status.group(1)) if status else None,
                    "local": html_lib.unescape(local.group(1)) if local else None})
    return out


def lotes_do_leilao(h: str) -> list[tuple[str, str | None]]:
    """[(url do lote, título)] da 'Relação de Lotes'."""
    out = []
    for url in dict.fromkeys(re.findall(r'href="((?:https?://[^"/]+)?/leilao/\d+/lote/\d+/[^"]*)"', h or "")):
        m = re.search(re.escape(url) + r'"[^>]*>(.*?)</a>', h, re.S)
        out.append((html_lib.unescape(url), _texto(m.group(1)) if m else None))
    return out


# --- página do lote -> uma linha --------------------------------------------------------------------

def linha_do_lote(html: str, site: dict, url: str, cartao: dict | None = None) -> dict:
    origin = site["origin"].rstrip("/")
    h = re.sub(r"<script\b.*?</script>|<style\b.*?</style>|<!--.*?-->", "", html, flags=re.S | re.I)
    cartao = cartao or {}
    info = {}
    for rot, val in re.findall(r'<li class="list-group-item">\s*<b>\s*([^<]+?)\s*:?\s*</b>\s*(.*?)</li>', h, re.S):
        info[html_lib.unescape(rot).strip().rstrip(":")] = _texto(val)
    m = re.search(r'<li class="list-group-item text-center">\s*<b>(.*?)</b>', h, re.S)
    praca_txt = _texto(m.group(1)) if m else cartao.get("praca")
    m = re.search(r'<h2 class="lote-title">(.*?)</h2>', h, re.S)
    titulo = _texto(m.group(1)) if m else None
    m = re.search(r'<div class="lote-descricao">(.*?)</div>\s*(?:</div>|<div class="row|<footer|$)', h, re.S)
    descricao = None
    if m:
        d = re.sub(r"<br\s*/?>|</p>", "\n", m.group(1))
        descricao = re.sub(r"\n{2,}", "\n", "\n".join(re.sub(r"\s+", " ", x).strip()
                                                      for x in (html_lib.unescape(re.sub(r"<[^>]+>", " ", d))).splitlines())).strip()
        descricao = re.split(r"\blink curto:", descricao)[0].strip() or None
    m = re.search(r'data-processo="([^"]+)"', h)
    processo = m.group(1).strip() if m else None
    m = re.search(r'class="lance-inicial-segundo-leilao">.*?R\$\s*([\d.,]+)', h, re.S)
    lance_2 = num_br(m.group(1)) if m else None
    lance_1 = _reais(info.get("Lance Inicial"))
    anexos = [(_texto(n) or "anexo", html_lib.unescape(u))
              for u, n in re.findall(r'<a class="anexos-links" href="([^"]+)"[^>]*>(.*?)</a>', h, re.S)]
    m = re.search(r'href="([^"]*/edital/[^"]+)"', h)
    edital = html_lib.unescape(m.group(1)) if m else None
    fotos = [html_lib.unescape(u) for u in dict.fromkeys(re.findall(r'<img[^>]+class="[^"]*foto-lote[^"]*"[^>]+src="([^"]+)"', h)
                                                         + re.findall(r'src="([^"]*/imagens_lote/[^"]+)"', h))
             if "SEM_FOTO" not in u]
    matricula = [u for n, u in anexos if "matr" in n.lower()]
    outros = [u for n, u in anexos if "matr" not in n.lower() and "edital" not in n.lower()]
    editais = ([edital] if edital else []) + [u for n, u in anexos if "edital" in n.lower()]

    abertura = _data_br(info.get("Abertura"))
    enc1 = _data_br(info.get("Encerramento"))
    enc2 = _data_br(info.get("Encerramento 2º Leilão") or info.get("Encerramento 2° Leilão"))
    segunda = bool(re.search(r"segund", praca_txt or "", re.I))
    data_1 = enc1 if not segunda else None
    data_2 = enc2 or (enc1 if segunda else None)
    hoje = datetime.now().isoformat(timespec="minutes")
    praca_atual = 2 if segunda or (data_1 and data_1 < hoje and data_2) else (1 if data_1 else None)
    m = re.search(r"/leilao/(\d+)/lote/(\d+)/", url)
    leilao_id, numero = (m.group(1), m.group(2)) if m else (None, None)
    local = cartao.get("local") or ""
    m = re.match(r"\s*(.+?)\s*-\s*(Tribunal.*|TJ\w+.*)$", local)
    comarca = m.group(1).strip() if m else None
    tribunal = m.group(2).strip() if m else None
    judicial_ = bool(processo or re.search(r"tribunal|\bTJ|vara", f"{local} {info.get('Vara') or ''}", re.I)) or None

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": f"{leilao_id}-{numero}" if leilao_id else None, "numero_lote": numero, "url_lote": url,
        "leilao_id": leilao_id, "url_leilao": origin + cartao["url"] if cartao.get("url") else None,
        "leilao_titulo": cartao.get("descricao") or titulo,
        "modalidade": info.get("Modalidade"), "judicial": judicial_,
        "status_leilao": cartao.get("status"), "praca_atual": praca_atual,
        "data_abertura_lances": abertura, "data_1_praca": data_1, "data_2_praca": data_2,
        "data_encerramento": data_2 or data_1,
        "lance_inicial_1": None if segunda else lance_1,
        "lance_inicial_2": lance_2 or (lance_1 if segunda else None),
        "lance_inicial_atual": lance_1, "incremento": _reais(info.get("Incremento")),
        "titulo": titulo, "descricao": descricao,
        "processo": processo, "vara": info.get("Vara"), "comarca": comarca,
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "url_edital": " | ".join(dict.fromkeys(editais)) or None,
        "url_matricula": " | ".join(matricula) or None, "outros_documentos": " | ".join(outros) or None,
        "json_original": json.dumps({"informacoes": info, "praca": praca_txt, "cartao": cartao, "tribunal": tribunal,
                                     "anexos": anexos}, ensure_ascii=False),
        "texto_pagina": texto_da_pagina(html),
        "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    completar_pelo_texto(linha, titulo, descricao)
    return linha


def lote_aberto(linha: dict, hoje: str | None = None) -> bool:
    if rotulo_saiu(linha.get("status_leilao")) or rotulo_saiu(linha.get("status_lote")):
        return False
    d = linha.get("data_encerramento")
    return not d or sem_pregao(linha) or d >= (hoje or date.today().isoformat())


def bem_movel(titulo: str | None, descricao: str | None) -> bool:
    """Máquina cujo texto cita a fazenda onde ela está: o título não fala de imóvel e a descrição diz "bem móvel"."""
    return not texto_de_imovel(titulo) and bool(re.search(r"\bbe(?:m|ns) m[óo]ve(?:l|is)\b", descricao or "", re.I))


class BastonColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print("[baston] --incluir-encerrados não implementado: coleta só os leilões em andamento", flush=True)
        self.escopo = "abertos"

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        todos, vistos = [], set()
        for pg in range(1, MAX_PAGINAS):                 # ?page=0 dá erro 500; a 1 é a primeira
            novos = [c for c in cartoes(sessao.get(f"leiloes-em-andamento?page={pg}")) if c["url"] not in vistos]
            if not novos:
                break
            vistos.update(c["url"] for c in novos)
            todos += novos
            time.sleep(PAUSA)
        linhas, lidas = [], 0
        for c in todos:
            if lote_de_teste(c.get("local")) or lote_de_teste(c.get("descricao")) or rotulo_saiu(c.get("status")):
                continue
            time.sleep(PAUSA)
            lotes = lotes_do_leilao(sessao.get(c["url"]))
            for url, titulo in lotes:
                if titulo_de_nao_imovel(titulo or c.get("descricao")):
                    continue
                time.sleep(PAUSA)
                h = sessao.get(url)
                lidas += 1
                if not h:
                    continue
                linha = linha_do_lote(h, site, url if url.startswith("http") else sessao.origin + url, c)
                if not texto_de_imovel(linha["titulo"], linha["descricao"]) or lote_de_teste(linha["titulo"]) \
                        or bem_movel(linha["titulo"], linha["descricao"]):
                    continue
                if lote_aberto(linha):
                    linhas.append(dict(linha, escopo_coleta=self.escopo))
        print(f"    {len(todos)} leilões em andamento; {lidas} lotes lidos, {len(linhas)} imóveis", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
