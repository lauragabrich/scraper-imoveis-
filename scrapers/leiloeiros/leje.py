"""
LEJE - Leilões Judiciais Eletrônicos (leje.com.br): site próprio em PHP.

Como funciona
-------------
Páginas HTML montadas no servidor:
    /                                     cartões de todos os leilões abertos (link index.php?acao=evento&cod=<n>)
    index.php?acao=evento&cod=<n>         leilão: status, visitas, 1º e 2º leilão (ou "LEILÃO ÚNICO") com data e
                                          valor, próximo lance, incremento, parcelas e entrada, vara, descrição em
                                          ficha (Tipo, áreas, Status, Matrícula, Cadastro Municipal, Processo,
                                          Formas de Pagamento), documentos, endereço, visitação, Street View
    ...&cod=<n>&lote=<id>                 os outros lotes do mesmo leilão ("Veja outros lotes")
O horário do cartão é o do fim previsto; os campos escondidos primeira/segunda/terceira-hasta-data trazem o
encerramento do relógio (20 min depois), usado em data_encerramento.
Leilão com vários lotes mostra "100% da avaliação" e "Lances com deságio" no lugar dos valores: eles vêm da
descrição de cada lote. O mesmo leilão pode ter lotes de veículos, que ficam de fora.

Sites: dados/leje_sites.csv (um site).
"""
from __future__ import annotations

import html as html_lib
import re
import time
from datetime import datetime

import requests

from .comum import (RAIZ, Gravador, cidade_do_titulo, completar_pelo_texto, limpar_html, linha_vazia, lote_de_teste,
                    num_br, sem_pregao, texto_da_pagina, texto_de_imovel)
from .rotulos import completar_pelos_rotulos, sem_falso_onus

PLATAFORMA = "leje"
SITES_PLATAFORMA = RAIZ / "dados" / "leje_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 1.0
MESES = {m: i for i, m in enumerate(("JAN", "FEV", "MAR", "ABR", "MAI", "JUN", "JUL", "AGO", "SET", "OUT", "NOV", "DEZ"), 1)}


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
    s = re.sub(r"(?s)<(script|style).*?</\1>|<!--.*?-->", " ", s or "")
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def _data(t: str | None) -> str | None:
    """'14/DEZ/2026 - 14:00hs', '14/DEZ/26 - 14:00' ou '14/12/2026 14:20:00'."""
    m = re.search(r"(\d{1,2})/(\w{2,3})/(\d{4}|\d{2})\D{1,5}(\d{1,2}):(\d{2})", t or "")
    if not m:
        return None
    d, mes, a, h, mi = m.groups()
    mes = int(mes) if mes.isdigit() else MESES.get(mes.upper())
    return f"{2000 + int(a) % 100}-{mes:02d}-{int(d):02d}T{int(h):02d}:{mi}:00" if mes else None


def _escondido(h: str, nome: str) -> str | None:
    """Valor de <input type=hidden id=nome>; o 1º que não for vazio."""
    return next((v for v in re.findall(rf'id="{nome}" value="([^"]*)"', h) if v.strip()), None)


def eventos_da_home(h: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"acao=evento&(?:amp;)?cod=(\d+)", h)))


def outros_lotes(h: str, cod: str) -> list[str]:
    return list(dict.fromkeys(re.findall(rf"cod={cod}&(?:amp;)?lote=(\d+)", h)))


def pracas(h: str, descricao: str) -> list[dict]:
    """[{n, data, valor}]. O valor vem do cartão; se ele só diz "100% da avaliação", vem da descrição."""
    a = h.find('id="auction-title-text"')
    bloco = _txt(h[a:h.find('id="auction-bid-area"', a)]) if a >= 0 else ""
    out = []
    for n, data, resto in re.findall(r"(\d)º Leil[ãa]o\s+(\d{1,2}/\w+/\d+\s*-\s*[\d:]+)(.*?)(?=\dº Leil[ãa]o|\Z)", bloco, re.S):
        v = re.search(r"R\$\s*([\d.,]+)", resto)
        out.append({"n": int(n), "data": _data(data), "valor": num_br(v.group(1)) if v else None})
    if not out and re.search(r"LEIL[ÃA]O [ÚU]NICO", bloco, re.I):
        m = re.search(r"Encerramento:\s*([\d/\w]+\s*-\s*[\d:]+)", bloco)
        v = re.search(r"A partir de:?\s*R\$\s*([\d.,]+)", bloco, re.I)
        out.append({"n": 1, "data": _data(m.group(1)) if m else None, "valor": num_br(v.group(1)) if v else None})
    for p in out:
        if p["valor"] is None:
            rotulo = r"Valor de avalia[çc][ãa]o" if p["n"] == 1 else rf"Valor de {p['n']}º leil[ãa]o"
            m = re.search(rotulo + r"\s*:\s*R\$\s*([\d.,]+)", descricao, re.I)
            p["valor"] = num_br(m.group(1)) if m else None
    return out


def linha_do_lote(h: str, cod: str, site: dict, lote: str | None = None) -> dict:
    origin = site["origin"].rstrip("/")
    secao = re.search(r'<section id="description"[^>]*>(.*?)</section>', h, re.S)
    descricao = limpar_html(secao.group(1)) if secao else None
    ficha = re.sub(r"\s+", " ", descricao or "")
    a = h.find('id="auction-title-text"')
    titulo = _txt(h[h.find(">", a) + 1:h.find("</div>", a)]) if a >= 0 else None
    status = re.search(r'class="auction-status[^"]*">\s*([^<]+)', h)
    visitas = re.search(r'fa-eye"></i>\s*([\d.]+)', h)
    vara = _txt((re.search(r'id="auction-detail-owner"[^>]*>\s*<p>(.*?)</p>', h, re.S) or [None, ""])[1]).upper() or None
    extrajudicial = bool(re.search(r"extrajudicial", vara or "", re.I))
    pr = pracas(h, ficha)
    por_n = {p["n"]: p for p in pr}
    fins = {n: _data(_escondido(h, f"{nome}-hasta-data")) for n, nome in ((1, "primeira"), (2, "segunda"), (3, "terceira"))}
    agora = datetime.now().isoformat(timespec="seconds")
    atual = next((p for p in pr if (fins.get(p["n"]) or p["data"] or "") > agora), pr[-1] if pr else {})
    m = re.search(r"Valor de avalia[çc][ãa]o\s*:\s*R\$\s*([\d.,]+)", ficha, re.I)
    avaliacao = num_br(m.group(1)) if m else None
    if avaliacao is None and 1 in por_n and len(pr) > 1:        # no 1º leilão o lance mínimo é a avaliação
        avaliacao = por_n[1]["valor"]
    proximo = num_br(_escondido(h, "lot_valor_real_atual") and _escondido(h, "lot_valor_real_atual").replace(".", ","))
    campeao = num_br((_escondido(h, "lot_lance_campeao_valor_abs") or "").replace(".", ",")) if _escondido(h, "lot_lance_campeao_valor_abs") else None

    local = re.search(r'<section id="info".*?</section>', h, re.S)
    local = local.group(0) if local else ""
    endereco = _txt((re.search(r'class="detail-info-list force-show">(.*?)</div>', local, re.S) or [None, ""])[1]) or None
    m = re.search(r"CEP:?\s*(\d{2}\.?\d{3}-?\d{3})", endereco or "")
    cep = m.group(1).replace(".", "") if m else None
    m = re.search(r"([^,/–-]+)/\s*([A-Z]{2})\b", endereco or "")
    cidade, uf = (m.group(1).strip(), m.group(2)) if m else (None, None)
    rua = re.split(r"\s*[–-]\s*CEP|,\s*[^,]+/\s*[A-Z]{2}\b", endereco or "")[0] or None
    visitacao = _txt((re.search(r"<h4>Visita[çc][ãa]o</h4>(.*?)</div>", local, re.S) or [None, ""])[1]) or None
    outras = _txt((re.search(r"<h4>Outras Informa[çc][õo]es</h4>(.*?)</div>", local, re.S) or [None, ""])[1]) or None
    # Street View: !1d<lat>!2d<lng>; mapa comum: !2d<lng>!3d<lat>
    m = re.search(r"maps/embed\?pb=[^\"']*!2m2!1d(-?\d+\.\d+)!2d(-?\d+\.\d+)", h)
    lat, lng = (float(m.group(1)), float(m.group(2))) if m else (None, None)

    docs = re.search(r'<section id="docs".*?</section>', h, re.S)
    matriculas, outros = [], []
    for href, nome in re.findall(r'<a href="(docs\.php\?doc=\d+)"[^>]*>(.*?)</a>', docs.group(0) if docs else "", re.S):
        (matriculas if re.match(r"matr[íi]cula", _txt(nome), re.I) else outros).append(f"{origin}/{href}")
    edital = re.search(r"docs\.php\?edital=[^'\"]+", h)
    fotos = list(dict.fromkeys(f"{origin}{u}" for u in re.findall(
        r'<img\s+src="(/storage/public/imagem/[^"]+)"\s+class="d-block', h)))
    processo = re.search(r"\d{7}-\d{2}\.\d{4}\.\d\.\d{2}\.\d{4}", ficha)
    tipo = re.search(r"Tipo\s*:\s*([^•:]+?)\s*(?:•|Valor de|Matr[íi]cula|\Z)", ficha)
    pagamento = re.search(r"Formas de Pagamento\s*:\s*(.*?)(?=\s*ATEN[ÇC][ÃA]O\s*:|\Z)", ficha, re.S)
    parcelas, entrada = _escondido(h, "lot_qtde_parcelas"), _escondido(h, "lot_percentual_entrada")
    lote_id = _escondido(h, "lot_id_atual") or lote or cod
    numero = re.search(r"\blote (\d+)\b", titulo or "", re.I)

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": lote_id, "numero_lote": numero.group(1) if numero else None,
        "url_lote": f"{origin}/index.php?acao=evento&cod={cod}" + (f"&lote={lote}" if lote else ""),
        "leilao_id": cod, "modalidade": "Extrajudicial" if extrajudicial else ("Judicial" if vara or processo else None),
        "judicial": False if extrajudicial else (True if vara or processo else None),
        "status_lote": html_lib.unescape(status.group(1)).strip() if status else None,
        "praca_atual": atual.get("n"),
        "data_encerramento": next((fins[n] for n in (3, 2, 1) if fins.get(n)), None) or (pr[-1]["data"] if pr else None),
        "valor_avaliacao": avaliacao, "lance_inicial_atual": atual.get("valor") or (proximo if not campeao else None),
        "incremento": num_br((_escondido(h, "lot_incremento") or "").replace(".", ",")
                             if re.fullmatch(r"\d+\.\d{2}", _escondido(h, "lot_incremento") or "") else _escondido(h, "lot_incremento")),
        "maior_lance": campeao or None,
        "visitas": int(visitas.group(1).replace(".", "")) if visitas else None,
        "aceita_parcelamento": bool(parcelas and int(parcelas) > 1) if (parcelas or "").isdigit() else None,
        "parcelas_max": int(parcelas) if (parcelas or "").isdigit() and int(parcelas) > 1 else None,
        "entrada_min_pct": num_br(entrada) or None,
        "condicoes_pagamento": pagamento.group(1) if pagamento else None,
        "categoria": "Imóveis", "tipo_imovel": tipo.group(1).strip() if tipo and len(tipo.group(1)) < 60 else None,
        "titulo": titulo, "descricao": descricao,
        "observacao": " | ".join(x for x in (visitacao and f"Visitação: {visitacao}", outras) if x) or None,
        "uf": uf, "cidade": cidade, "cep": cep, "endereco": rua, "latitude": lat, "longitude": lng,
        "processo": processo.group(0) if processo else None, "vara": None if extrajudicial else vara,
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "url_edital": f"{origin}/{edital.group(0)}" if edital else None,
        "url_matricula": " | ".join(matriculas) or None, "outros_documentos": " | ".join(outros) or None,
        "texto_pagina": texto_da_pagina(h[:h.find('id="title-leiloes"')] if 'id="title-leiloes"' in h else h),
        "data_coleta": agora,
    })
    for n, p in por_n.items():
        if n <= 3:
            linha[f"data_{n}_praca"], linha[f"lance_inicial_{n}"] = p["data"], p["valor"]
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    if not cidade:
        linha["cidade"], linha["uf"] = linha["cidade_titulo"], linha["uf_titulo"]
    antes = ficha[:pagamento.start()] if pagamento else ficha
    completar_pelo_texto(linha, titulo, *sem_falso_onus(antes, pagamento.group(1) if pagamento else None))
    return completar_pelos_rotulos(linha, antes)


class LejeColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print("[leje] --incluir-encerrados não implementado: coleta só os abertos", flush=True)
        self.escopo = "abertos"

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        eventos = eventos_da_home(sessao.get("/"))
        if not eventos:
            raise RuntimeError("nenhum leilão na página inicial: o site mudou?")
        linhas, vistos, fora, agora = [], set(), 0, datetime.now().isoformat(timespec="seconds")
        for cod in eventos:
            pendentes: list[str | None] = [None]
            while pendentes:
                lote = pendentes.pop(0)
                time.sleep(PAUSA)
                h = sessao.get(f"/index.php?acao=evento&cod={cod}" + (f"&lote={lote}" if lote else ""))
                if 'id="auction-title-text"' not in h:
                    continue
                if lote is None:
                    pendentes += outros_lotes(h, cod)
                linha = linha_do_lote(h, cod, site, lote)
                if linha["lote_id"] in vistos:
                    continue
                vistos.add(linha["lote_id"])
                fim = linha["data_encerramento"]
                if lote_de_teste(linha["titulo"]) or not texto_de_imovel(linha["titulo"], linha["descricao"]) \
                        or (fim and fim < agora and not sem_pregao(linha)):
                    fora += 1
                    continue
                linhas.append(dict(linha, escopo_coleta=self.escopo))
        print(f"    {len(eventos)} leilões, {len(vistos)} lotes; {len(linhas)} imóveis abertos "
              f"({fora} encerrados ou de outros bens)", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
