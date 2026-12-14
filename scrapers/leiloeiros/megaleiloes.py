"""
Mega Leilões (megaleiloes.com.br), plataforma própria. megaleiloesms.com.br mostra o mesmo catálogo
(fica em "espelhos" de dados/megaleiloes_sites.csv e não é lido de novo).

Como funciona
-------------
Páginas HTML (sem API aberta):
    /imoveis?pagina=N                                 lotes de imóvel abertos e em breve (~48 por página)
    /imoveis/<tipo>/<uf>/<cidade>/<slug>-<código>     página do lote; código J... = judicial, X... = extrajudicial
Na página do lote há pares "header"/"value" (Leilão, Código Lote, Visitas, Lances, Localização, Vara,
Processo, Autor, Réu, Comitente, Valor de Avaliação, Incremento), o bloco das praças (1ª/2ª Praça ou
Início/Data, com data e valor), a descrição (#tab-description), as fotos e os PDFs (Edital, Laudo,
Matrícula). O caminho (breadcrumb) dá o tipo do imóvel, o estado e a cidade.

1. --descobrir: grava a linha do catálogo (megaleiloes.com.br) com os espelhos achados na lista.
2. Coleta: lista + página de cada lote. Pausa de 0,5 s entre pedidos.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import time
from datetime import datetime

import pandas as pd
import requests

from .comum import (RAIZ, Gravador, cidade_do_titulo, completar_pelo_texto, data_habilitacao, texto_da_pagina, ler_sites, limpar_html, linha_vazia,
                    lote_de_teste, num_br, rotulo_saiu, sem_pregao)

PLATAFORMA = "megaleiloes"
SITES_PLATAFORMA = RAIZ / "dados" / "megaleiloes_sites.csv"
ORIGIN = "https://www.megaleiloes.com.br"
ESPELHOS = ("megaleiloesms.com.br",)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 0.5
MAX_PAGINAS = 200
_LINK_LOTE = re.compile(r'href="(https://www\.megaleiloes\.com\.br/imoveis/[^"?]+-([jx]\d+))[?"]', re.I)


# --- pedidos ---------------------------------------------------------------------------------

class Sessao:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA

    def get(self, url: str, params: dict | None = None, tentativas: int = 4) -> str:
        """GET com novas tentativas (espera 5, 20, 60 s). 404 devolve ''."""
        url = url if url.startswith("http") else f"{ORIGIN}/{url.lstrip('/')}"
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


# --- 1. descobrir ----------------------------------------------------------------------------

def descobrir(dominios: list[str] | None = None) -> pd.DataFrame:
    """Uma linha (o catálogo), com os dados dos domínios da Mega que estão na lista de sites."""
    sites = ler_sites()
    da_mega = sites[sites["dominio"].str.lower().isin(("megaleiloes.com.br",) + ESPELHOS)]
    juntar = lambda col: " | ".join(dict.fromkeys(x.strip() for v in da_mega[col] for x in str(v).split("|") if x.strip()))
    df = pd.DataFrame([{"dominio": "megaleiloes.com.br", "origin": ORIGIN,
                        "leiloeiros": juntar("leiloeiros"), "estados": juntar("estados"),
                        "plataforma_pista": "megaleiloes",
                        "espelhos": " | ".join(d for d in da_mega["dominio"] if d != "megaleiloes.com.br")}])
    df.to_csv(SITES_PLATAFORMA, index=False, encoding="utf-8")
    print(f"[{PLATAFORMA}] catálogo único (espelhos: {df.espelhos[0] or 'nenhum'}) -> {SITES_PLATAFORMA}", flush=True)
    return df


# --- 2. um lote -> uma linha -----------------------------------------------------------------

def _texto(h: str | None) -> str | None:
    if not h:
        return None
    t = html_lib.unescape(re.sub(r"<[^>]+>", " ", h))
    t = re.sub(r"\s+", " ", t).strip()
    return t or None


def _reais(t: str | None) -> float | None:
    m = re.search(r"R\$\s*([\d.,]+)", t or "")
    v = num_br(m.group(1)) if m else None
    return v if v else None


def _data_br(t: str | None) -> str | None:
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})(?:\D+(\d{1,2}):(\d{2}))?", t or "")
    if not m:
        return None
    d, mes, a, h, mi = m.groups()
    return f"{a}-{mes}-{d}T{int(h or 0):02d}:{mi or '00'}:00"


def campos(html: str) -> dict:
    """Pares header/value da página ('Processo' -> '0040989-81...'). O 1º de cada rótulo vale."""
    out = {}
    for rot, val in re.findall(r'<div class="header">\s*([^<]+?)\s*</div>\s*<div class="value">(.*?)</div>', html, re.S):
        out.setdefault(html_lib.unescape(rot).strip(), _texto(val))
    return out


def pracas(html: str) -> list[tuple[str, str | None, float | None]]:
    """(rótulo, data, valor) de cada praça do lote: o 1º bloco 'row-2' (os seguintes são de outros lotes).
    Cada '<div class="instance">' é uma praça; "Início:" (abertura) é pulado e vale a data seguinte."""
    i = html.find('class="row-2"')
    if i < 0:
        return []
    fim = html.find('class="timer"', i)
    bloco = html[i:fim if fim > 0 else i + 5000]
    out = []
    for inst in re.split(r'<div\s+class="instance[ "]', bloco)[1:]:
        datas = [(r.strip(" :"), _data_br(d)) for r, d in
                 re.findall(r'<span class="card-\w+-instance-date">\s*<b>([^<]+)</b>\s*([^<]+)</span>', inst)]
        datas = [x for x in datas if not x[0].lower().startswith("início")] or datas
        valor = re.search(r'card-instance-value">\s*([^<]+)<', inst)
        if datas:
            out.append((datas[-1][0], datas[-1][1], _reais(valor.group(1)) if valor else None))
    return out


def fim_do_relogio(html: str) -> str | None:
    """$('.countdown_end').countdown({until: new Date(2026, 11, 14, 10, 56)}) -> '2026-12-14T10:56:00' (mês JS 0-11)."""
    m = re.search(r"countdown_end'\)\.countdown\(\{until: new Date\((\d{4}), (\d{1,2}), (\d{1,2}), (\d{1,2}), (\d{1,2})", html)
    if not m:
        return None
    a, mes, d, h, mi = (int(x) for x in m.groups())
    return f"{a}-{mes + 1:02d}-{d:02d}T{h:02d}:{mi:02d}:00"


def caminho(html: str) -> list[str]:
    """Nomes do breadcrumb: ['Mega Leilões', 'Imóveis', 'Terrenos e Lotes', 'São Paulo', 'Águas de Santa Bárbara']."""
    i = html.find('<ol class="breadcrumb')
    fim = html.find("</ol>", i)
    return [html_lib.unescape(x).strip() for x in re.findall(r'itemprop="name">([^<]+)<', html[i:fim])] if i >= 0 else []


def documentos(html: str) -> dict:
    out = {"url_edital": [], "url_matricula": [], "outros_documentos": []}
    for url, nome in re.findall(r'class="btn-download" href="([^"]+)"[^>]*>\s*<span>([^<]+)', html):
        n = nome.lower()
        if "modelo de proposta" in n:
            continue
        out["url_matricula" if "matr" in n else "url_edital" if "edital" in n else "outros_documentos"].append(url)
    return {k: " | ".join(dict.fromkeys(v)) or None for k, v in out.items()}


def linha_do_lote(html: str, site: dict, url: str, hoje: str | None = None) -> dict:
    c = campos(html)
    codigo = c.get("Código Lote") or (re.search(r"-([jx]\d+)$", url, re.I) or [None, None])[1]
    codigo = codigo.upper() if codigo else None
    titulo = _texto((re.search(r'<h1 class="section-header">(.*?)</h1>', html, re.S) or [None, None])[1])
    m = re.search(r'id="tab-description"[^>]*>\s*<div class="content">(.*?)</div>', html, re.S)
    if not m:                                   # página da venda direta (lista /venda): outro desenho, sem abas
        m = re.search(r'class="section-header">\s*Descrição\s*</div>\s*<div class="description"[^>]*>(.*?)</div>', html, re.S)
    descricao = limpar_html(m.group(1)) if m else None
    tipo_venda = _texto((re.search(r'class="batch-type">([^<]+)<', html) or [None, None])[1])
    situacao = _texto((re.search(r'class="instance-text">([^<]+)<', html) or [None, None])[1])
    pr = pracas(html)
    datas = [d for _, d, _ in pr]
    valores = [v for _, _, v in pr]
    hoje = hoje or datetime.now().isoformat(timespec="seconds")
    praca_atual = next((i for i, d in enumerate(datas, 1) if d and d >= hoje), None)
    so_pracas = pr
    bc = caminho(html)
    p = re.search(r"/imoveis/[^/]+/([a-z]{2})/", url)
    fotos = fotos_do_lote(html, codigo)
    m = re.search(r'id="tab-payment-condition"[^>]*>(.*?)<div id="tab-', html, re.S)
    condicoes = _texto(re.sub(r"<br\s*/?>|</li>|</ul>", " • ", m.group(1))) if m else None
    condicoes = re.sub(r"(?:\s*•\s*)+", " • ", condicoes).strip(" •") or None if condicoes else None
    m = re.search(r'id="tab-contract"[^>]*>(.*?)<div id="tab-', html, re.S)
    contrato = _texto(m.group(1)) if m else None
    icones = {k.strip(): _texto(v) for k, v in re.findall(r"<b>([^<]{2,30})</b><br>([^<]{1,40})</span>", html)}
    proc = re.search(r"\b\d{7}-\d{2}\.\d{4}\.\d\.\d{2}\.\d{4}\b", c.get("Processo") or "")
    m_com = re.search(r"comiss[ãa]o[^%]{0,80}?(\d{1,2}(?:,\d+)?)\s*%", descricao or "", re.I)
    judicial = None if re.fullmatch(r"\s*venda(?:\s+direta)?\s*", tipo_venda or "", re.I) else \
        (tipo_venda or "").lower().startswith("judicial") if tipo_venda else (codigo or "").startswith("J")
    venda_direta = bool(re.match(r"venda\b", (tipo_venda or "").strip(), re.I))       # "Venda" (lista /venda) ou "Venda Direta"
    lote_n = re.search(r"\d+", c.get("Número Lote") or "")
    m_cep = re.search(r"\b(\d{5}-?\d{3})\b", c.get("Localização") or "")

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": codigo, "numero_lote": lote_n.group(0) if lote_n else None, "url_lote": url,
        "leilao_codigo": c.get("Leilão"), "leilao_id": c.get("Leilão"),
        "modalidade": tipo_venda, "judicial": judicial, "venda_direta": venda_direta,
        "status_lote": situacao,
        "praca_atual": praca_atual,
        "data_1_praca": so_pracas[0][1] if so_pracas else None,
        "data_2_praca": so_pracas[1][1] if len(so_pracas) > 1 else None,
        "data_3_praca": so_pracas[2][1] if len(so_pracas) > 2 else None,
        "data_encerramento": next((d for d in reversed(datas) if d), None) or fim_do_relogio(html),
        "valor_avaliacao": _reais(c.get("Valor de Avaliação")) or (
            _reais((re.search(r"AVALIAÇÃO:\s*(R\$\s*[\d.]+,\d{2})", descricao or "") or [None, None])[1]) if venda_direta else None),
        "lance_inicial_1": so_pracas[0][2] if so_pracas else None,
        "lance_inicial_2": so_pracas[1][2] if len(so_pracas) > 1 else None,
        "lance_inicial_3": so_pracas[2][2] if len(so_pracas) > 2 else None,
        "lance_inicial_atual": (valores[praca_atual - 1] if praca_atual else None) or _reais(c.get("Valor inicial")),
        "incremento": _reais(c.get("Incremento")), "maior_lance": _reais(c.get("Último Lance")),
        "qtd_lances": int(re.sub(r"\D", "", c.get("Lances") or "") or 0) if c.get("Lances") else None,
        "visitas": int(re.sub(r"\D", "", c.get("Visitas") or "") or 0) if c.get("Visitas") else None,
        "habilitados": int(re.sub(r"\D", "", c.get("Habilitados") or "") or 0) if c.get("Habilitados") else None,
        "condicoes_pagamento": condicoes,
        "aceita_parcelamento": (True if re.search(r"parcel", condicoes, re.I) else None) if condicoes else None,
        "data_limite_habilitacao": data_habilitacao(contrato),
        "vagas": int(re.sub(r"\D", "", icones.get("Vagas", "")) or 0) if re.search(r"\d", icones.get("Vagas", "")) else None,
        "comissao_pct": num_br(m_com.group(1)) if m_com else None,
        "categoria": "Imóveis", "tipo_imovel": bc[2] if len(bc) > 2 else None,
        "titulo": titulo, "descricao": descricao,
        "uf": p.group(1).upper() if p else None, "cidade": bc[4] if len(bc) > 4 else None,
        "cep": m_cep.group(1) if m_cep else None, "endereco": c.get("Localização"),
        "processo": proc.group(0) if proc else c.get("Processo"),
        "exequente": c.get("Autor") or c.get("Exequente"), "executado": c.get("Réu") or c.get("Executado"),
        "vara": c.get("Vara"), "comarca": c.get("Forum") if c.get("Forum") != c.get("Vara") else None,
        "comitente": c.get("Comitente"),
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "json_original": json.dumps({"campos": c, "pracas": pr, "caminho": bc, "tipo_venda": tipo_venda,
                                     "situacao": situacao}, ensure_ascii=False),
        "texto_pagina": texto_da_pagina(html),
        "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    linha.update(documentos(html))
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    completar_pelo_texto(linha, titulo, descricao, condicoes)
    m = re.search(r"([\d.,]+)\s*m", icones.get("Área", "") or icones.get("\u00c1rea", ""))
    if m and not linha["area_texto"]:          # ícone "Área" (sem dizer de quê)
        linha["area_texto"] = num_br(m.group(1))
    return linha


def fotos_do_lote(html: str, codigo: str | None) -> list[str]:
    """Fotos do próprio lote (pasta batches/<número do código>), no maior tamanho que houver:
    1024x768, senão 670x380, senão 320x240 (parte dos lotes só tem os menores)."""
    num = re.sub(r"\D", "", codigo or "")
    if not num:
        return []
    melhor = {}
    for base, tam, ext in re.findall(rf"(https://cdn1\.megaleiloes\.com\.br/batches/{num}/[0-9a-f]+)_(\d+x\d+)\.(jpe?g|png|webp)",
                                     html, re.I):
        ordem = {"1024x768": 0, "670x380": 1, "320x240": 2}.get(tam, 3)
        if base not in melhor or ordem < melhor[base][0]:
            melhor[base] = (ordem, f"{base}_{tam}.{ext}")
    return [v for _, v in melhor.values()]


def lote_aberto(linha: dict, hoje: str | None = None) -> bool:
    if rotulo_saiu(linha.get("status_lote")):
        return False
    if sem_pregao(linha):
        return True
    fim = linha.get("data_encerramento")
    return not fim or fim >= (hoje or datetime.now().isoformat(timespec="seconds"))


# --- 3. coleta --------------------------------------------------------------------------------

class MegaLeiloesColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print(f"[{PLATAFORMA}] o histórico da Mega não é lido por este coletor: coletando só os abertos", flush=True)
        self.escopo = "abertos"

    @staticmethod
    def listar(sessao: Sessao) -> dict[str, str]:
        """código -> link, de todas as páginas de /imoveis e de /venda (a venda direta não aparece em /imoveis)."""
        links = {}
        for lista in ("imoveis", "venda"):
            for p in range(1, MAX_PAGINAS + 1):
                novos = {cod.upper(): u for u, cod in _LINK_LOTE.findall(sessao.get(lista, {"pagina": p}))
                         if cod.upper() not in links}
                if not novos:
                    break
                links.update(novos)
                time.sleep(PAUSA)
        return links

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao()
        links = self.listar(sessao)
        print(f"    {len(links)} lotes de imóvel na lista", flush=True)
        linhas = []
        for n, (cod, url) in enumerate(links.items(), 1):
            h = sessao.get(url)
            time.sleep(PAUSA)
            if not h:
                continue
            linha = linha_do_lote(h, site, url)
            if lote_de_teste(linha["titulo"]) or not lote_aberto(linha):
                continue
            linhas.append(dict(linha, escopo_coleta=self.escopo))
            if n % 100 == 0:
                print(f"    {n}/{len(links)} lotes, {len(linhas)} imóveis", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        """Devolve 0 se o catálogo foi lido, 2 se falhou (rodar de novo tenta outra vez)."""
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
