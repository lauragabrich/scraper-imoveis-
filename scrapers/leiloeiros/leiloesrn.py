"""
RN Leilões (leiloesrn.com.br): site próprio em Next.js, com ~580 imóveis do Brasil todo (a maioria da
Alienação PGFN/Comprei e os leilões judiciais do RN).

Como funciona
-------------
O HTML já vem pronto do servidor, sem API:
    /imoveis?tipo=IMOVEL&page=N   24 imóveis por página ("Página 1 de 25"), só os que estão à venda
    /imovel/<nome>                página do imóvel: características, descrição, dados do processo, ônus,
                                  quadro de valores e datas, documentos (data-tipo-documento)
Dois tipos de página:
    judicial   "1º leilão · 15 de dez. de 2026 às 10:00 · R$ 74.480,00 · vigente", "Venda direta · ..."
    Comprei    venda da PGFN: "Compra imediata" (valor da avaliação) e "Proposta pelo valor mínimo";
               "Aguardando liberação" = ainda não abriu (data em "Previsão de liberação")
O texto fixo da equipe ("Por que comprar com a nossa equipe" ... "Gostou do imóvel?") é igual em todos e
fica fora da descrição: fala de ocupação e débitos em geral, não do imóvel. Está inteiro em texto_pagina.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import time
from datetime import date, datetime
from urllib.parse import unquote

import requests

from .comum import (RAIZ, Gravador, cidade_do_titulo, completar_pelo_texto, limpar_html, linha_vazia, lote_de_teste,
                    num_br, rotulo_saiu, sem_pregao, texto_da_pagina)
from .rotulos import sem_falso_onus

PLATAFORMA = "leiloesrn"
SITES_PLATAFORMA = RAIZ / "dados" / "leiloesrn_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 0.5
_MES = {m: i for i, m in enumerate("jan fev mar abr mai jun jul ago set out nov dez".split(), 1)}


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
    h = re.sub(r"<!--.*?-->", "", h or "", flags=re.S)      # o React separa os textos com <!-- -->
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", h))).strip()


def _data(t: str | None) -> str | None:
    """'15 de dez. de 2026 às 10:00' ou '28/12/2026 às 08h00'."""
    m = re.search(r"(\d{1,2}) de (\w{3})\w*\.? de (\d{4})(?: às (\d{1,2})[:h](\d{2}))?", t or "", re.I)
    if m and m.group(2).lower() in _MES:
        d, mes, a = int(m.group(1)), _MES[m.group(2).lower()], m.group(3)
    else:
        m = re.search(r"(\d{2})/(\d{2})/(\d{4})(?: às (\d{1,2})[:h](\d{2}))?", t or "")
        if not m:
            return None
        d, mes, a = int(m.group(1)), int(m.group(2)), m.group(3)
    return f"{a}-{mes:02d}-{d:02d}T{int(m.group(4) or 0):02d}:{m.group(5) or '00'}:00"


def _valor(rotulo: str, t: str) -> float | None:
    m = re.search(rotulo + r"\s*R\$\s*([\d.]+,\d{2})", t, re.I)
    return num_br(m.group(1)) if m else None


def lista(h: str) -> tuple[list[str], int]:
    """Links dos imóveis da página e o número de páginas."""
    m = re.search(r"Página \d+ de (\d+)", _txt(h))
    return list(dict.fromkeys(re.findall(r'href="(/imovel/[^"?#]+)"', h or ""))), int(m.group(1)) if m else 1


def linha_do_lote(html: str, site: dict, url: str) -> dict:
    ini = html.find("<main")
    h = re.sub(r"(?s)<svg.*?</svg>|<script.*?</script>", "", html[max(ini, 0):].split("Imóveis parecidos")[0])
    t = _txt(h)
    m = re.search(r"(?s)<h1[^>]*>(.*?)</h1>\s*(?:<p[^>]*>(.*?)</p>)?", h)
    titulo, tipo = (_txt(m.group(1)), _txt(m.group(2))) if m else (None, None)
    dados = {_txt(a): _txt(b) for a, b in re.findall(r"(?s)<dt[^>]*>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", h)}
    secoes = {_txt(n): c for n, c in re.findall(r"(?s)<h2[^>]*>(.*?)</h2>(.*?)(?=</section>|<h2)", h)}
    descricao = limpar_html(re.split(r"(?:<[^>]+>\s*)*Por que comprar com a nossa equipe", secoes.get("Descrição", ""))[0])
    descricao = re.sub(r"\s*Fale com nossa equipe para simular[^\n]*", "", descricao or "").strip() or None
    selos = [_txt(x) for x in re.findall(r"(?s)<span[^>]*>(.*?)</span>", h[:m.start()] if m else "")]
    comprei = "comprei&quot;" in h or any("PGFN" in s for s in selos)
    fora = re.compile(r"^(ALIENAÇÃO|Eletrônico|Presencial|Judicial|Extrajudicial|Venda direta|Parcelado|←|‹|›)", re.I)
    status = next((s for s in reversed(selos) if s and not fora.search(s) and len(s) < 60
                   and not re.match(r"Lote \d|[▾]", s)), None)
    m = re.search(r"<p[^>]*>\s*Lote (?:<!-- -->)?\s*([\w.-]+)\s*</p>", h)
    numero = m.group(1) if m else None
    i = t.find("Localização")
    quadro = t[i:] if i >= 0 else t                     # valores e datas (depois do mapa)

    # praças: "1º leilão · 15 de dez. de 2026 às 10:00 · R$ 74.480,00 · vigente"
    pracas, atual = {}, None
    for li in re.findall(r"(?s)<li[^>]*>(.*?)</li>", h):
        li = _txt(li)
        m = re.match(r"(\d)º leilão\b", li)
        if m:
            v = re.search(r"R\$\s*([\d.]+,\d{2})", li)
            pracas[int(m.group(1))] = (_data(li), num_br(v.group(1)) if v else None)
            if "vigente" in li:
                atual = int(m.group(1))
    m = re.search(r"Venda direta · (.{0,80})", quadro)
    venda_direta = comprei or "Venda direta" in selos or bool(m)
    fim = _data(m.group(1)) if m else None
    m = re.search(r"(?:Disponível até|Encerramento (?:em|a partir de))\s*(\d{2}/\d{2}/\d{4}(?: às \d{1,2}[:h]\d{2})?)", quadro)
    fim = fim or (_data(m.group(1)) if m else None) or max((d for d, _ in pracas.values() if d), default=None)
    m = re.search(r"Previsão de liberação:\s*(\S+(?: às \d{1,2}h\d{2})?)", quadro)
    abertura = _data(m.group(1)) if m else None
    minimo = _valor(r"(?:Proposta pelo valor mínimo|Valor mínimo|Lance mínimo(?: · \dº leilão)?)", quadro)
    imediata = _valor(r"Compra imediata(?: — arremate agora)?", quadro)
    avaliacao = _valor(r"Avaliação", quadro)
    if comprei and not avaliacao and minimo:            # "Arremate na hora pelo valor de avaliação."
        avaliacao = imediata
    if comprei and not avaliacao:                       # só compra imediata: o 1º valor do quadro é o da avaliação
        avaliacao = _valor(r"^Localização", quadro)
    proposta = re.search(r"Proposta[^.]{0,30}? de R\$\s*([\d.]+,\d{2})", quadro)
    pagamento = " | ".join(x for x in (_txt(secoes.get("Proposta parcelada")).split(" Entre e habilite-se")[0],
                                       (re.search(r"Forma de pagamento (.*?)(?: Fale com nossa equipe|$)", t) or [None, ""])[1])
                           if x) or None

    onus = limpar_html(secoes.get("Ônus", ""))
    docs = [(k, html_lib.unescape(u)) for u, k in
            re.findall(r'href="([^"]+)"[^>]*data-tipo-documento="([^"]+)"', h)]
    fotos = []
    for u in re.findall(r'_next/image\?url=([^&"]+)', h) + re.findall(r'<img src="(https?://[^"]+)"', h):
        u = unquote(u)
        if u.startswith("http") and u not in fotos:
            fotos.append(u)
    m = re.search(r"(?s)<h1.*?</p></div><div[^>]*><p[^>]*>\s*<span[^>]*>(.*?)</span>", h)
    endereco = _txt(m.group(1)) if m else None
    m = re.search(r"cidade_uf&quot;:&quot;([^&]+)/([A-Z]{2})&quot;", h)
    cidade, uf = (html_lib.unescape(m.group(1)), m.group(2)) if m else (None, None)
    m = re.search(r"maps\?q=(\d{7,8})&", h)
    cep = m.group(1).zfill(8) if m else None
    m = re.search(r'href="(/leilao/[^"]+)"', h)
    leilao = m.group(1) if m else None
    m = re.search(r"Leilão:\s*(.+?)\s*Ver todos os lotes", quadro)
    visitas = re.search(r"visualizações:\s*([\d.]+)", quadro)
    area = dados.get("Área") or ""
    va = re.search(r"([\d.,]+)\s*m²", area)
    va = (num_br(va.group(1)) if "," in va.group(1) else float(va.group(1))) if va else None
    campo = "area_terreno" if "terreno" in area else "area_construida" if "constru" in area else \
        "area_privativa" if "privativa" in area else "area_total"
    matricula = re.sub(r"\D", "", dados.get("Matrícula") or "") or None

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"), "lote_id": url.rstrip("/").rsplit("/", 1)[-1], "numero_lote": numero,
        "url_lote": url, "url_leilao": site["origin"].rstrip("/") + leilao if leilao else None,
        "leilao_id": leilao.rsplit("/", 1)[-1] if leilao else None, "leilao_titulo": m.group(1) if m else None,
        "modalidade": "Alienação PGFN (Comprei)" if comprei else "Venda Direta" if venda_direta
        else "Judicial" if "Judicial" in selos else "Extrajudicial" if "Extrajudicial" in selos else None,
        "judicial": True if comprei or "Judicial" in selos else False if "Extrajudicial" in selos else None,
        "venda_direta": venda_direta, "status_lote": status, "praca_atual": atual,
        "data_1_praca": pracas.get(1, (None,))[0], "data_2_praca": pracas.get(2, (None,))[0],
        "data_3_praca": pracas.get(3, (None,))[0], "data_encerramento": fim, "data_abertura_lances": abertura,
        "valor_avaliacao": avaliacao,
        "lance_inicial_1": pracas.get(1, (0, None))[1], "lance_inicial_2": pracas.get(2, (0, None))[1],
        "lance_inicial_3": pracas.get(3, (0, None))[1],
        "lance_inicial_atual": pracas.get(atual, (0, None))[1] or minimo or imediata,
        "maior_lance": num_br(proposta.group(1)) if proposta else None,
        "visitas": int(visitas.group(1).replace(".", "")) if visitas else None,
        "aceita_parcelamento": True if "Parcelado" in selos else None, "condicoes_pagamento": pagamento,
        "categoria": "Imóveis", "tipo_imovel": tipo or None, "titulo": titulo, "descricao": descricao,
        "uf": uf, "cidade": cidade, "cep": cep, "endereco": endereco if endereco and endereco.count(",") > 1 else None,
        campo: va,
        "processo": dados.get("Processo"), "vara": dados.get("Vara / Juízo"), "comarca": dados.get("Comarca"),
        "exequente": dados.get("Exequente"), "executado": dados.get("Executado"),
        "onus_texto": re.sub(r"\s*\n\s*", " | ", onus) if onus else None,
        "onus": True if onus and not re.match(r"(?i)\s*(eventuais|nada consta|n[ãa]o h[áa]|sem [ôo]nus|nenhum)", onus) else None,
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "url_edital": next((u for k, u in docs if k == "edital"), None),
        "url_matricula": next((u for k, u in docs if k == "matricula"), None),
        "outros_documentos": " | ".join(dict.fromkeys(u for k, u in docs if k not in ("edital", "matricula"))) or None,
        "json_original": json.dumps({"dados": dados, "selos": selos, "quadro": quadro[:1500], "documentos": docs,
                                     "anuncios_comprei": sorted(set(re.findall(r"comprei\.pgfn\.gov\.br/anuncio/detalhe/(\d+)", h)))},
                                    ensure_ascii=False),
        "texto_pagina": texto_da_pagina(h), "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    d, p = sem_falso_onus(descricao, pagamento)
    completar_pelo_texto(linha, titulo, d, p)
    linha["matricula_texto"] = matricula or linha["matricula_texto"]
    m = re.search(r"sinal não inferior a (\d+)\s*%", pagamento or "")
    if m and linha["entrada_min_pct"] is None:
        linha["entrada_min_pct"] = float(m.group(1))
    return linha


def lote_aberto(linha: dict, hoje: str | None = None) -> bool:
    if rotulo_saiu(linha.get("status_lote")):
        return False
    d = linha.get("data_encerramento")
    return not d or sem_pregao(linha) or d >= (hoje or date.today().isoformat())


class LeiloesRNColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print("[leiloesrn] --incluir-encerrados não implementado: o site só lista o que está à venda", flush=True)
        self.escopo = "abertos"

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        links, paginas = lista(sessao.get("/imoveis?tipo=IMOVEL"))
        if not links:
            raise RuntimeError(f"{site['origin']}/imoveis: nenhum imóvel na lista (o site mudou?)")
        for n in range(2, paginas + 1):
            time.sleep(PAUSA)
            links += [u for u in lista(sessao.get(f"/imoveis?tipo=IMOVEL&page={n}"))[0] if u not in links]
        linhas = []
        for u in links:
            time.sleep(PAUSA)
            h = sessao.get(u)
            if not h:
                continue
            linha = linha_do_lote(h, site, sessao.origin + u)
            if linha["titulo"] and not lote_de_teste(linha["titulo"]) and lote_aberto(linha):
                linhas.append(dict(linha, escopo_coleta=self.escopo))
        print(f"    {paginas} páginas, {len(links)} imóveis na lista, {len(linhas)} abertos", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
