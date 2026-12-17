"""
Sites na plataforma BOSS da Triacca ("BOSS 4.0 Plataforma para Leilões ... triacca.com.br"): Lunelli, Alexsandro e Lara Forster.

Como funciona
-------------
Tudo sai do HTML:
    /leiloes                  (Lunelli) lista dos leilões atuais: praças, avaliação e valor da 2ª praça
    /                         página inicial; no Alexsandro é a única lista, e não traz valores
    /leilao-virtual/<nome>    página do bem: praças, valores, documentos, fotos e descrição
Cuidado: na página do bem o campo "avaliação" vira o preço atual quando começa a 2ª praça (R$ 395.000 no
lugar dos R$ 790.000 avaliados). Vale, nesta ordem: "Avaliado em R$" da descrição, a lista e, por fim, a página.
A 1ª praça "00/00/0000" quer dizer que não há (venda direta).
"""
from __future__ import annotations

import html as html_lib
import json
import re
import time
from datetime import date, datetime

import requests

from .comum import (RAIZ, Gravador, cidade_do_titulo, completar_pelo_texto, limpar_html, linha_vazia, lote_de_teste,
                    num_br, rotulo_saiu, sem_pregao, texto_da_pagina, texto_de_imovel, titulo_de_nao_imovel)
from .rotulos import sem_falso_onus

PLATAFORMA = "boss"
SITES_PLATAFORMA = RAIZ / "dados" / "boss_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 0.5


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


def _txt(h: str | None) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<!--.*?-->", " ", h or "", flags=re.S)))).strip()


def _data(t: str | None) -> str | None:
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})\s*(?:-\s*)?(?:(\d{2}):(\d{2}))?", t or "")
    if not m or m.group(3) == "0000":
        return None
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}T{m.group(4) or '00'}:{m.group(5) or '00'}:00"


def _reais(t: str | None) -> float | None:
    m = re.search(r"R\$\s*([\d.]+,\d{2})", t or "")
    return (num_br(m.group(1)) or None) if m else None


def cartoes(h: str) -> dict[str, dict]:
    """Da lista: link -> título, situação, praças, avaliação e valor da 2ª praça."""
    out = {}
    for u, b in re.findall(r'(?s)<a href="(leilao-virtual/[^"]+)"[^>]*>(.*?)</a>', h or ""):
        t = _txt(b)
        m = re.search(r"(?s)<h[35][^>]*>(.*?)</h[35]>", b)
        s = re.search(r'(?s)<h6>(.*?)</h6>\s*$|<span class="tag[^"]*">(.*?)</span>', b.strip())
        out.setdefault(u, {
            "titulo": _txt(m.group(1)) if m else None, "situacao": _txt(s.group(1) or s.group(2)) if s else None,
            "data_1": _data((re.search(r"1ª Praça:(.{0,25})", t) or [None, ""])[1]),
            "data_2": _data((re.search(r"2ª Praça:(.{0,25})", t) or [None, ""])[1]),
            "avaliacao": _reais((re.search(r"avaliação:(.{0,25})", t) or [None, ""])[1]),
            "valor_2": _reais((re.search(r"segunda praça:(.{0,25})", t) or [None, ""])[1])})
    return out


def linha_do_lote(html: str, site: dict, url: str, item: dict | None = None) -> dict:
    item, origin = item or {}, site["origin"].rstrip("/")
    h = html.split("Outros Bens deste Leil")[0]
    h = re.sub(r"(?s)<script.*?</script>|<style.*?</style>|<select.*?</select>", "", h)
    t = _txt(h)
    m = re.search(r'(?s)class="(?:direita|doze-right)">\s*<h2[^>]*>(.*?)</h2>', h)
    titulo = _txt(m.group(1)) if m else item.get("titulo")
    # "R.01: PROCESSO Nº 5002171-96.2013.8.21.0010 ▬ Terreno urbano..."
    m = re.match(r"([\w.]+):\s*PROCESSO N[º°]\s*[\d.\-/]+\s*▬\s*(.+)", titulo or "")
    numero, titulo = (m.group(1), m.group(2)) if m else (None, titulo)
    m = re.search(r'(?s)id="descricao_detalhada">(.*?)</section>', h) or \
        re.search(r'(?s)class="doze-right">\s*<h2[^>]*>.*?</h2>(.*?)<h5>', h)
    descricao = limpar_html(re.sub(r"<!--.*?-->", "", m.group(1), flags=re.S)) if m else None
    descricao = re.sub(r"\s*\n\s*", "\n", descricao).strip() if descricao else None

    datas = {int(n): _data(_txt(d)) for n, d in re.findall(
        r'(?s)class="pill_praca">\s*(\d)[^<]*</span>\s*<span class="data_praca">(.*?)</span>', h)
        + re.findall(r'(?s)class="data_leilao">\s*(\d)ª praça(.*?)</span>', h)}
    d1, d2 = datas.get(1) or item.get("data_1"), datas.get(2) or item.get("data_2")
    m = re.search(r"(?i)Avaliad[oa]s? em[^R]{0,20}(R\$\s*[\d.]+,\d{2})", descricao or "")
    avaliacao = (_reais(m.group(1)) if m else None) or item.get("avaliacao") or \
        _reais((re.search(r"avaliação:(.{0,25})", t) or [None, ""])[1])
    valor2 = _reais((re.search(r"segunda praça:(.{0,25})", t) or [None, ""])[1]) or item.get("valor_2")
    agora = datetime.now().isoformat(timespec="minutes")
    atual = 1 if d1 and d1 >= agora else 2 if d2 else None
    cab = _txt((re.search(r'(?s)<h2><img id="forma"[^>]*>(.*?)</h2>', h) or [None, ""])[1])
    m = re.search(r'(?s)class="(?:em-btn2?)">(.*?)</div>', h)
    selo = _txt(m.group(1)) if m else None
    venda_direta = bool(re.search(r"venda direta", f"{cab} {selo} {titulo} {item.get('titulo')}", re.I))
    m = re.search(r"\d{7}-?\d{2}\.\d{4}\.\d\.\d{2}\.\d{4}", t)
    processo = m.group(0) if m else None
    m = re.search(r"que\s+(?:[oa]\s+)?(.{3,200}?)\s+move(?:m)?\s+contra\s+(.{3,400}?)\.(?:\s|$)", _txt(descricao))
    exequente, executado = m.groups() if m else (None, None)
    docs = [(_txt(n), origin + "/" + u) for u, n in re.findall(r'(?s)<a href="(arquivos/[^"]+)"[^>]*>(.*?)</a>', h)
            if "nomea" not in u]
    docs += [("Edital", origin + "/" + u) for u in dict.fromkeys(re.findall(r'href="(fotos/editais/[^"]+\.pdf)"', h))]
    docs = [("Matrícula" if "/matriculas/" in u else n, u) for n, u in docs]
    matriculas = [u for n, u in docs if re.search(r"matr[íi]cula", n, re.I)]
    fotos = list(dict.fromkeys(origin + "/" + u for u in re.findall(r'data-src="(fotos/produtos/[^"]+)"', h)
                               or re.findall(r'<img src="(fotos/produtos/[^"]+)"', h)))
    ultimo = _reais((re.search(r"último lance:(.{0,25})", t) or [None, ""])[1])
    geo = re.search(r"maps/place/(-?\d+\.\d+),\s*(-?\d+\.\d+)", h)
    m = re.search(r'name="id_produtos" value="(\d+)"', h)
    ident = m.group(1) if m else url.rsplit("/", 1)[-1]
    visitas = re.search(r"([\d.]+) visualizações", t)
    m = re.search(r"Localização dos? im[óo]ve(?:l|is):\s*([^\n▬]+)", descricao or "")
    endereco = m.group(1).strip(" .") if m else None
    # no título é sempre a do bem; na descrição pode vir antes a do terreno vizinho
    m = re.search(r"matr[íi]culas?\s+n[º°]s?\s*([\d.]*\d)", titulo or "", re.I)
    matricula = m.group(1).replace(".", "") if m else None
    parcelas = [int(x) for x in re.findall(r"<option[^>]*>\s*(\d+) parcelas", html)]
    m = re.search(r"F[óo]rum d[eoa] (.+)", cab)
    comarca = m.group(1) if m else None

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"), "lote_id": ident, "numero_lote": numero, "url_lote": url,
        "modalidade": "Venda Direta" if venda_direta else "Judicial" if processo else None,
        "judicial": True if processo else None, "venda_direta": venda_direta,
        "status_lote": item.get("situacao") or selo, "praca_atual": atual,
        "data_1_praca": d1, "data_2_praca": d2, "data_encerramento": d2 or d1,
        "valor_avaliacao": avaliacao, "lance_inicial_1": avaliacao if d1 else None, "lance_inicial_2": valor2, "maior_lance": ultimo,
        "lance_inicial_atual": valor2 if atual == 2 else avaliacao,
        "visitas": int(visitas.group(1).replace(".", "")) if visitas else None,
        "aceita_parcelamento": True if parcelas else None, "parcelas_max": max(parcelas, default=None),
        "categoria": "Imóveis", "titulo": titulo, "descricao": descricao, "endereco": endereco,
        "latitude": float(geo.group(1)) if geo else None, "longitude": float(geo.group(2)) if geo else None,
        "processo": processo, "exequente": exequente, "executado": executado,
        "vara": cab if comarca else None, "comarca": comarca,
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "url_edital": next((u for n, u in docs if re.search("edital", n, re.I)), None),
        "url_matricula": matriculas[0] if matriculas else None,
        "outros_documentos": " | ".join(u for n, u in docs if u not in matriculas[:1]
                                        and not re.search("edital", n, re.I)) or None,
        "json_original": json.dumps({"lista": item, "cabecalho": cab, "selo": selo, "documentos": docs,
                                     "datas": datas}, ensure_ascii=False),
        "texto_pagina": texto_da_pagina(h), "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    d, _ = sem_falso_onus(descricao, None)
    completar_pelo_texto(linha, titulo, d)
    m = re.search(r"\b(?:em|de)\s+([A-ZÀ-Ú][\wÀ-ú' ]+?)\s*[-/]\s*([A-Z]{2})\b", endereco or "")
    if m and not linha.get("cidade"):            # "Bairro Ferroviário em Garibaldi-RS"
        linha["cidade"], linha["uf"] = m.group(1).strip(), m.group(2)
    linha["matricula_texto"] = matricula or linha["matricula_texto"]
    return linha


def lote_aberto(linha: dict, hoje: str | None = None) -> bool:
    if rotulo_saiu(linha.get("status_lote")):
        return False
    d = linha.get("data_encerramento")
    return not d or sem_pregao(linha) or d >= (hoje or date.today().isoformat())


class BossColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print("[boss] --incluir-encerrados não implementado: coleta só os leilões atuais", flush=True)
        self.escopo = "abertos"

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        # a lista do Lunelli (/leiloes) não traz os que estão só na página inicial, e vice-versa
        lista = {**cartoes(sessao.get("/")), **cartoes(sessao.get("/leiloes"))}
        linhas = []
        for u, item in lista.items():
            if lote_de_teste(item["titulo"]) or re.search(r"leil[ãa]o teste", item["titulo"] or "", re.I) \
                    or rotulo_saiu(item["situacao"]) or titulo_de_nao_imovel(item["titulo"]):
                continue
            fim = item["data_2"] or item["data_1"]
            if fim and fim < date.today().isoformat() and not re.search(r"venda direta|proposta", item["situacao"] or "", re.I):      # a página inicial guarda os leilões antigos
                continue
            time.sleep(PAUSA)
            h = sessao.get(u)
            if not h:
                continue
            linha = linha_do_lote(h, site, f"{sessao.origin}/{u}", item)
            if texto_de_imovel(linha["titulo"], linha["descricao"]) and lote_aberto(linha):
                linhas.append(dict(linha, escopo_coleta=self.escopo))
        print(f"    {len(lista)} bens na lista, {len(linhas)} imóveis abertos", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
