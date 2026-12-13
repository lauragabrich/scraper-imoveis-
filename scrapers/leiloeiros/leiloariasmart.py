"""
Leiloaria Smart (leiloariasmart.com.br): site próprio, só de imóveis.

Como funciona
-------------
Páginas HTML montadas no servidor:
    /busca            todos os imóveis em oferta (uma página só): cartões com link /imovel/<id>, comitente,
                      título, praças com data e valor, ocupação; no fim, os pontos do mapa
                      (lat, lng, title, id) de cada imóvel
    /imovel/<id>      lote: último lance, incremento, praças (Praça única / Primeira / Segunda praça, com
                      data, hora e valor; a praça que já passou vem riscada), visitas, habilitados, lances,
                      tipo, título, descrição, "Detalhes do Imóvel" (Tipo, Situação, Matrícula, Comitente),
                      documentos (MATRÍCULA, LAUDO, EDITAL), endereço; depois o texto do edital do leilão
                      inteiro (todos os lotes), que fica só no texto_pagina
Os documentos que pedem login aparecem como /login?redirect=_admin_/upload/<arquivo>.pdf: o endereço
gravado é o do arquivo (https://leiloariasmart.com.br/_admin_/upload/<arquivo>.pdf).

Sites: dados/leiloariasmart_sites.csv (um site).
"""
from __future__ import annotations

import html as html_lib
import re
import time
from datetime import datetime
from urllib.parse import unquote

import requests

from .comum import (RAIZ, Gravador, cidade_do_titulo, completar_pelo_texto, limpar_html, linha_vazia,
                    lote_de_teste, num_br, texto_da_pagina)

PLATAFORMA = "leiloariasmart"
SITES_PLATAFORMA = RAIZ / "dados" / "leiloariasmart_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 1.0


class Sessao:
    def __init__(self, origin: str):
        self.origin = origin.rstrip("/")
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA})

    def get(self, caminho: str, tentativas: int = 4) -> str:
        url = caminho if caminho.startswith("http") else f"{self.origin}/{caminho.lstrip('/')}"
        erro = ""
        for t in range(tentativas):
            try:
                r = self.s.get(url, timeout=90)
                if r.status_code == 200:
                    return r.content.decode("utf-8", errors="replace")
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


def _txt(s: str | None) -> str:
    if not s:
        return ""
    s = re.sub(r"(?s)<(script|style).*?</\1>", " ", s)
    s = re.sub(r"<br\s*/?>|</p>|</div>", "\n", s, flags=re.I)
    s = html_lib.unescape(re.sub(r"<[^>]+>", " ", s))
    return re.sub(r"[ \t\xa0]+", " ", re.sub(r"\n\s*\n+", "\n", s)).strip()


def _data(t: str | None) -> str | None:
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})\D{1,8}?(\d{1,2}):(\d{1,2})", t or "")
    if not m:
        return None
    d, mes, a, h, mi = m.groups()
    return f"{a}-{mes}-{d}T{int(h):02d}:{int(mi):02d}:00"


# --- busca ---------------------------------------------------------------------------------

def itens_da_busca(h: str) -> dict[str, dict]:
    """id -> {id, comitente_cartao, titulo_cartao, ocupacao_cartao, lat, lng}."""
    itens = {}
    for card in re.split(r"<!-- card -->", h)[1:]:
        m = re.search(r'href="/imovel/(\d+)"', card)
        if not m:
            continue
        partes = [p.strip() for p in _txt(card).split("\n") if p.strip()]
        itens.setdefault(m.group(1), {"id": m.group(1), "cartao": " | ".join(partes)})
    for lat, lng, i in re.findall(r"lat:\s*(-?[\d.]+),\s*lng:\s*(-?[\d.]+),\s*title:.{0,300}?id:\s*'?(\d+)", h):
        if i in itens:
            itens[i].update(lat=float(lat), lng=float(lng))
    return itens


# --- página do imóvel ----------------------------------------------------------------------

def pracas(h: str) -> list[dict]:
    """[{nome, data, valor, passou}] na ordem da página."""
    a = h.find("caixa-amarela-produto")
    b = h.find("O LEIL", a)
    bloco = h[a:b] if a >= 0 else ""
    out = []
    for m in re.finditer(r'<div class="subtit-produto([^"]*)">\s*([^<]*?pra[çc]a[^<]*?):?\s*</div>(.*?)(?=<div class="col-md-|\Z)',
                         bloco, re.S | re.I):
        classe, nome, resto = m.groups()
        valores = re.findall(r"R\$\s*([\d.,]+)", resto)
        out.append({"nome": html_lib.unescape(nome).strip().rstrip(":"), "data": _data(_txt(resto)),
                    "valor": num_br(valores[0]) if valores else None, "passou": "through" in classe})
    return out


def _bloco_valor(h: str, rotulo: str) -> str | None:
    m = re.search(rotulo + r"\s*</(?:p|div)>\s*(?:</div>\s*)?<(?:div|p)[^>]*>\s*([^<]+)", h, re.I)
    return html_lib.unescape(m.group(1)).strip() if m else None


def _contador(h: str, rotulo: str):
    m = re.search(rotulo + r"\s*</div>\s*<div[^>]*>\s*([\d.]+)", h, re.I)
    return int(m.group(1).replace(".", "")) if m else None


def detalhes(h: str) -> dict:
    a = h.find("Detalhes do Im")
    bloco = h[a:h.find("Documentos do lote", a)] if a >= 0 else ""
    return {html_lib.unescape(k).strip(): html_lib.unescape(v).strip()
            for k, v in re.findall(r'bold">\s*([^<:]+):\s*<span[^>]*>([^<]*)</span>', bloco)}


def documentos(h: str, origin: str) -> dict[str, list[str]]:
    a = h.find("Documentos do lote")
    bloco = h[a:h.find("Localiza", a)] if a >= 0 else ""
    out: dict[str, list[str]] = {}
    for href, nome in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>\s*([^<]+?)\s*</a>', bloco):
        m = re.search(r"redirect=([^&\"]+)", href)
        url = f"{origin}/{unquote(m.group(1)).lstrip('/')}" if m else (href if href.startswith("http") else origin + href)
        out.setdefault(html_lib.unescape(nome).strip().upper(), []).append(url)
    return out


def linha_do_imovel(h: str, item: dict, site: dict) -> dict:
    origin = site["origin"].rstrip("/")
    tipo = re.search(r'<h5 class="texto-lilas[^"]*">\s*([^<]+)', h)
    titulo = re.search(r'<h2 class="texto-gg">\s*([^<]+)', h)
    titulo = html_lib.unescape(titulo.group(1)).strip() if titulo else None
    m = re.search(r'<p class="subtit-produto">Descri[^<]*</p>\s*<p[^>]*>(.*?)</p>', h, re.S)
    descricao = limpar_html(m.group(1)) if m else None
    m = re.search(r"Localiza[çc][ãa]o</p>\s*<p[^>]*>\s*([^<]+)", h)
    endereco = html_lib.unescape(m.group(1)).strip() if m else None
    det = detalhes(h)
    docs = documentos(h, origin)
    fotos = list(dict.fromkeys(re.findall(r'<img src="(https?://[^"]+/_admin_/upload/[^"]+\.(?:jpe?g|png|webp))"', h, re.I)))
    pr = pracas(h)
    atual = next((p for p in pr if not p["passou"]), pr[-1] if pr else {})
    def praca(n):
        return pr[n - 1] if len(pr) >= n else {}
    ultimo = num_br((re.search(r"ltimo lance</div>.*?R\$\s*([\d.,]+)", h, re.S) or [None, None])[1])
    incremento = re.search(r"Incremento</p>\s*</div>\s*<div[^>]*>\s*R\$\s*([\d.,]+)", h)

    # endereço "Rua X, 78, Bairro, Cidade, UF, CEP" (número e bairro podem faltar)
    partes = [p.strip() for p in (endereco or "").split(",") if p.strip()]
    cep = next((p for p in partes if re.fullmatch(r"\d{5}-?\d{3}", p)), None)
    uf = next((p for p in partes if re.fullmatch(r"[A-Z]{2}", p)), None)
    i_uf = partes.index(uf) if uf else len(partes)
    cidade = partes[i_uf - 1] if uf and i_uf > 1 else None
    meio = partes[1:i_uf - 1] if cidade else partes[1:i_uf]
    numero = meio.pop(0) if meio and re.match(r"\d|s/?n", meio[0], re.I) else None
    rua, bairro = (partes[0] if partes else None), (", ".join(meio) or None)

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": item["id"], "url_lote": f"{origin}/imovel/{item['id']}",
        "praca_atual": (pr.index(atual) + 1) if atual in pr and len(pr) > 1 else (1 if pr else None),
        "data_1_praca": praca(1).get("data"), "data_2_praca": praca(2).get("data"),
        "data_encerramento": atual.get("data"),
        "lance_inicial_1": praca(1).get("valor"), "lance_inicial_2": praca(2).get("valor"),
        "lance_inicial_atual": atual.get("valor"),
        "incremento": num_br(incremento.group(1)) if incremento else None,
        "maior_lance": ultimo or None,
        "visitas": _contador(h, r"N[úu]mero de visitas"), "habilitados": _contador(h, r"Pessoas habilitadas"),
        "qtd_lances": _contador(h, r"N[úu]mero de lances"),
        "tipo_imovel": (det.get("Tipo") or (html_lib.unescape(tipo.group(1)).strip() if tipo else None)),
        "categoria": "Imóveis",
        "titulo": titulo, "descricao": descricao,
        "ocupado": {"ocupado": 1, "desocupado": 0}.get((det.get("Situação") or "").strip().lower()),
        "matricula_texto": re.sub(r"\D", "", det.get("Matrícula") or "") or None,
        "comitente": det.get("Comitente"),
        "endereco": endereco, "rua": rua, "numero": numero, "bairro": bairro, "cidade": cidade, "uf": uf, "cep": cep,
        "latitude": item.get("lat"), "longitude": item.get("lng"),
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "url_edital": " | ".join(docs.get("EDITAL", [])) or None,
        "url_matricula": " | ".join(docs.get("MATRÍCULA", []) + docs.get("MATRICULA", [])) or None,
        "outros_documentos": " | ".join(u for k, us in docs.items() if k not in ("EDITAL", "MATRÍCULA", "MATRICULA")
                                        for u in us) or None,
        "texto_pagina": texto_da_pagina(h),
        "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    # O site marca todos os lotes como "Extrajudicial", até os de vara judicial: o comitente decide.
    if re.search(r"\bvara\b|ju[ií]zo|tribunal|comarca|justi[çc]a", linha["comitente"] or "", re.I):
        linha["modalidade"], linha["judicial"] = "Judicial", True
    elif re.search(r"extrajudicial", item.get("cartao") or "", re.I):
        linha["modalidade"], linha["judicial"] = "Extrajudicial", False
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    completar_pelo_texto(linha, titulo, descricao)
    return linha


# --- coleta --------------------------------------------------------------------------------

class LeiloariaSmartColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print("[leiloariasmart] --incluir-encerrados não implementado: coleta só os abertos", flush=True)
        self.escopo = "abertos"

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        itens = itens_da_busca(sessao.get("/busca"))
        linhas = []
        for item in itens.values():
            time.sleep(PAUSA)
            h = sessao.get(f"/imovel/{item['id']}")
            if not h:
                continue
            linha = linha_do_imovel(h, item, site)
            if lote_de_teste(linha.get("titulo")):
                continue
            linhas.append(dict(linha, escopo_coleta=self.escopo))
        print(f"    {len(itens)} imóveis na busca; {len(linhas)} gravados", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
