"""
Grupo Lance (grupolance.com.br): site próprio (Yii), judicial, extrajudicial e venda direta.

Como funciona
-------------
Páginas HTML montadas no servidor:
    /imoveis?pagina=<n>     32 cartões por página com link, modalidade, status, praças (início, fim e valor)
    /<uf>/<cidade>/imoveis/<tipo>/<slug>-<id>
                            lote: título, ícones (área, quartos, vagas...), valor atual, incremento, avaliação,
                            início, encerramento e valor de cada praça, documentos, formas de pagamento do vendedor,
                            parcelas e entrada do simulador, informações adicionais (processo, autor, réu, vara,
                            comarca), descrição, endereço e mapa com a coordenada do imóvel
Os documentos, menos o edital, têm o endereço em base64 (data-url = /lote/baixar-documento/<id>/<tipo>).
Muitos lotes são vitrine do Comprei (PGFN): a descrição começa com uma explicação igual em todos, que fica fora do
texto de onde saem as condições (ver texto_do_bem).

Sites: dados/grupolance_sites.csv (um site).
"""
from __future__ import annotations

import base64
import html as html_lib
import re
import time
from datetime import datetime

import requests

from .comum import (RAIZ, Gravador, cidade_do_titulo, completar_pelo_texto, limpar_html, linha_vazia, lote_de_teste,
                    num_br, sem_pregao, texto_da_pagina)
from .rotulos import completar_pelos_rotulos, sem_falso_onus

PLATAFORMA = "grupolance"
SITES_PLATAFORMA = RAIZ / "dados" / "grupolance_sites.csv"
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
    s = re.sub(r"(?s)<(script|style).*?</\1>|<!--.*?-->", " ", s or "")
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def _data(t: str | None) -> str | None:
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})(?:\D{1,5}(\d{1,2}):(\d{2}))?", t or "")
    if not m:
        return None
    d, mes, a, h, mi = m.groups()
    return f"{a}-{mes}-{d}T{int(h or 0):02d}:{mi or '00'}:00"


def _valor(t: str | None) -> float | None:
    m = re.search(r"R\$\s*(\d[\d.]*(?:,\d+)?)", t or "")
    return (num_br(m.group(1)) or None) if m else None


# --- lista ---------------------------------------------------------------------------------

def cartoes(h: str) -> list[dict]:
    """[{id, url, modalidade, status, numero_lote, visitas, habilitados, lances}]"""
    out = []
    for c in re.split(r'<div class="card-item', h)[1:]:
        i = re.search(r'data-key="(\d+)"', c)
        u = re.search(r'class="card-title" href="([^"]+)"', c)
        if not i or not u:
            continue
        def conta(titulo):
            m = re.search(rf'title="{titulo}"[^>]*></i>(?:</i>)?\s*([\d.]+)', c)
            return int(m.group(1).replace(".", "")) if m else None
        info = re.search(r'class="card-info">(.*?)class="card-locality"', c, re.S)
        status = re.search(r'class="card-status[^"]*">\s*([^<]+)', c)
        lote = re.search(r"LOTE\s+([\w-]+)</a>", c)
        modalidade = re.search(r'href="/leiloes/[^"]*"[^>]*>([^<]+)', info.group(1)) if info else None
        out.append({"id": i.group(1), "url": html_lib.unescape(u.group(1)),
                    "modalidade": html_lib.unescape(modalidade.group(1)).strip() if modalidade else None,
                    "status": html_lib.unescape(status.group(1)).strip() if status else None,
                    "numero_lote": lote.group(1) if lote else None,
                    "visitas": conta("Visualizações"), "habilitados": conta("Habilitados"), "lances": conta("Lances")})
    return out


def ultima_pagina(h: str) -> int:
    return max((int(n) for n in re.findall(r"/imoveis\?pagina=(\d+)", h)), default=1)


# --- página do lote ------------------------------------------------------------------------

def detalhes(h: str) -> dict[str, str]:
    """'product-detail' de um valor só: {'Incremento': 'R$ 1.000,00', 'Processo': '0003179-...', ...}"""
    out = {}
    for rotulo, valor in re.findall(r'<div class="product-detail">\s*([^<]+?)\s*<span[^>]*>(.*?)</span>', h, re.S):
        out.setdefault(html_lib.unescape(rotulo).strip(" :"), _txt(valor))
    return out


def pracas(h: str) -> list[dict]:
    """[{nome, data, valor, feita}] na ordem da página."""
    out = []
    for classe, corpo in re.findall(r'<div class="product-detail product-instance([^"]*)"[^>]*>(.*?)\(Valor inicial\)', h, re.S):
        t = _txt(corpo)
        nome = re.search(r"Encerramento\s*(.*?)\s*\d{2}/\d{2}/\d{4}", t)
        out.append({"nome": nome.group(1) if nome else "", "data": _data(t), "valor": _valor(t), "feita": " done" in classe})
    return out


def icones(h: str) -> dict[str, str]:
    """{'Área total': '71m2', 'Quartos': '2'}"""
    return {html_lib.unescape(k): _txt(v) for k, v in
            re.findall(r"<i class='icons8[^']*'[^>]*title='([^']+)'></i>\s*<span[^>]*>(.*?)</span>", h, re.S)}


def documentos(h: str, origin: str) -> dict[str, list[str]]:
    a = h.find("documents border")
    bloco = h[a:h.find("</ul>", a)] if a >= 0 else ""
    out: dict[str, list[str]] = {}
    for tag, nome in re.findall(r"(<a\b[^>]*>)(.*?)</a>", bloco, re.S):
        codigo, href = re.search(r'data-url="([^"]+)"', tag), re.search(r'href="([^"]+)"', tag)
        if codigo:
            try:
                u = origin + base64.b64decode(codigo.group(1)).decode("utf-8")
            except ValueError:
                continue
        elif href and href.group(1) != "#":
            u = html_lib.unescape(href.group(1))
            u = "https:" + u if u.startswith("//") else (origin + u if u.startswith("/") else u)
        else:
            continue
        out.setdefault(_txt(nome), []).append(u)
    return out


def texto_do_bem(descricao: str | None) -> str:
    """A descrição sem as explicações que são iguais nos lotes do Comprei e sem as condições gerais da venda."""
    t = descricao or ""
    if re.search(r"O que é o Comprei", t):
        m = re.search(r"DESCRI[ÇC][ÃA]O DO BEM(.*)", t, re.S)
        t = m.group(1) if m else re.sub(r"O que é o Comprei.*?devolvemos a comiss[ãa]o recebida\.?", " ", t, flags=re.S)
    return re.split(r"CONDI[ÇC][ÕO]ES GERAIS DE VENDA", t)[0]


def linha_do_lote(h: str, cartao: dict, site: dict) -> dict:
    origin = site["origin"].rstrip("/")
    titulo = _txt((re.search(r"<h1[^>]*>(.*?)</h1>", h, re.S) or [None, ""])[1]) or None
    m = re.search(r"Descri[çc][ãa]o do lote</h2>(.*?)(?=<h2\b)", h, re.S)
    descricao = limpar_html(m.group(1)) if m else None
    m = re.search(r'Localiza[çc][ãa]o</h2>\s*<div[^>]*>(.*?)</div>', h, re.S)
    endereco = _txt(m.group(1)) if m else None
    m = re.search(r"maps/embed/v1/place\?[^\"]*q=(-?\d+\.\d+),(-?\d+\.\d+)", h)
    lat, lng = (float(m.group(1)), float(m.group(2))) if m else (None, None)
    det, ic, pr, docs = detalhes(h), icones(h), pracas(h), documentos(h, origin)
    partes = [p.strip() for p in (endereco or "").split(",") if p.strip()]
    uf = partes[-1] if partes and re.fullmatch(r"[A-Z]{2}", partes[-1]) else None
    cidade = partes[-2] if uf and len(partes) > 1 else None
    bairro = partes[-3] if uf and len(partes) > 3 and not re.match(r"\d|s/?n\b", partes[-3], re.I) else None
    tipo = re.search(r"/imoveis/([\w-]+)/", cartao["url"])
    i = next((n for n, p in enumerate(pr) if not p["feita"]), len(pr) - 1 if pr else None)
    atual = pr[i] if i is not None else {}
    modalidade = cartao.get("modalidade") or ""
    direta = bool(re.search(r"venda direta|aliena[çc][ãa]o particular", modalidade, re.I))
    m = re.search(r"In[íi]cio do leil[ãa]o[^<]*<br>\s*([^<]+)", h)
    abertura = _data(m.group(1)) if m else None
    m = re.search(r"btn-simulate-payment[^>]*>", h)
    simulador = dict(re.findall(r'data-([\w-]+)="([^"]*)"', m.group(0))) if m else {}
    formas = re.search(r"Formas de pagamento oferecida.*?(?=btn-simulate-payment)", h, re.S)
    formas = [_txt(x) for x in re.findall(r'class="flex-grow-1">(.*?)</div>', formas.group(0), re.S)] if formas else []
    # as formas do vendedor valem mais que os limites do simulador
    parcelas = max((int(n) for f in formas for n in re.findall(r"(\d+) parcela", f)), default=None)
    entrada = min((num_br(n) for f in formas for n in re.findall(r"Sinal de (\d+(?:,\d+)?)\s*%", f)), default=None)
    if not formas and (simulador.get("installments-max") or "").isdigit():
        parcelas, entrada = int(simulador["installments-max"]), num_br(simulador.get("signal-min"))
    def icone(rx):
        return next((v for k, v in ic.items() if re.search(rx, k, re.I)), None)
    def area(rx):
        v = icone(rx)
        m = re.search(r"(\d[\d.]*(?:,\d+)?)\s*(ha|m)", v or "", re.I)
        if not m or not num_br(m.group(1)):
            return None
        return num_br(m.group(1)) * (10000 if m.group(2).lower() == "ha" else 1)
    def inteiro(rx):
        m = re.search(r"\d+", icone(rx) or "")
        return int(m.group(0)) if m else None
    fotos = list(dict.fromkeys(("https:" + u if u.startswith("//") else u) for u in re.findall(
        rf'(?:https?:)?//cdn\.grupolance\.com\.br/batches/\w+/{cartao["id"]}/[0-9a-f]+\.(?:jpe?g|png|webp)', h)))

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": cartao["id"], "numero_lote": cartao.get("numero_lote"),
        "url_lote": cartao["url"] if cartao["url"].startswith("http") else origin + cartao["url"],
        "leilao_codigo": det.get("Leilão"), "modalidade": modalidade or None, "venda_direta": direta,
        "judicial": False if re.search(r"extrajudicial", modalidade, re.I) else
        (True if det.get("Processo") or re.search(r"judicia|trabalhist|falimentar", modalidade, re.I) else None),
        "status_lote": cartao.get("status"), "praca_atual": i + 1 if i is not None else None,
        "data_abertura_lances": abertura,
        "data_encerramento": next((p["data"] for p in reversed(pr) if p["data"]), None),
        "valor_avaliacao": _valor(det.get("Valor de avaliação")),
        "lance_inicial_atual": atual.get("valor"), "incremento": _valor(det.get("Incremento")),
        "maior_lance": _valor(det.get("Valor atual")) if cartao.get("lances") else None,
        "qtd_lances": cartao.get("lances"), "visitas": cartao.get("visitas"), "habilitados": cartao.get("habilitados"),
        "aceita_parcelamento": parcelas > 1 if parcelas else None, "parcelas_max": parcelas if parcelas and parcelas > 1 else None,
        "entrada_min_pct": entrada if parcelas and parcelas > 1 else None,
        "condicoes_pagamento": " | ".join(formas) or None,
        "categoria": "Imóveis", "tipo_imovel": tipo.group(1).replace("-", " ") if tipo else None,
        "titulo": titulo, "descricao": descricao,
        "uf": uf, "cidade": cidade, "bairro": bairro,
        "endereco": endereco if len(partes) > 2 else None, "latitude": lat, "longitude": lng,
        "area_total": area(r"área total|^área$"), "area_privativa": area(r"[úu]til|privativa"),
        "area_construida": area(r"constru"), "area_terreno": area(r"terreno"),
        "quartos": inteiro(r"quarto|dormit"), "banheiros": inteiro(r"banheiro"), "vagas": inteiro(r"vaga|garage"),
        "processo": det.get("Processo"), "exequente": det.get("Autor"), "executado": det.get("Réu"),
        "vara": det.get("Vara"), "comarca": det.get("Comarca"), "comitente": det.get("Comitente"),
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "url_edital": " | ".join(u for k, us in docs.items() if re.match(r"edital", k, re.I) for u in us) or None,
        "url_matricula": " | ".join(u for k, us in docs.items() if re.match(r"matr[íi]cula", k, re.I) for u in us) or None,
        "outros_documentos": " | ".join(u for k, us in docs.items()
                                        if not re.match(r"edital|matr[íi]cula", k, re.I) for u in us) or None,
        "texto_pagina": texto_da_pagina(h), "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    for n, p in enumerate(pr[:3], 1):
        linha[f"data_{n}_praca"], linha[f"lance_inicial_{n}"] = p["data"], p["valor"]
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    texto = texto_do_bem(descricao)
    completar_pelo_texto(linha, titulo, *sem_falso_onus(texto, " ".join(formas)))
    return completar_pelos_rotulos(linha, texto)


class GrupoLanceColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print("[grupolance] --incluir-encerrados não implementado: coleta só os abertos", flush=True)
        self.escopo = "abertos"

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        lista, pagina, ultima = {}, 1, 1
        while pagina <= ultima:
            h = sessao.get(f"/imoveis?pagina={pagina}")
            novos = [c for c in cartoes(h) if c["id"] not in lista]
            if not novos:
                break
            lista.update((c["id"], c) for c in novos)
            ultima = max(ultima, ultima_pagina(h))
            pagina += 1
            time.sleep(PAUSA)
        if not lista:
            raise RuntimeError("nenhum imóvel na lista: o site mudou?")
        linhas, fora, agora = [], 0, datetime.now().isoformat(timespec="seconds")
        for cartao in lista.values():
            time.sleep(PAUSA)
            h = sessao.get(cartao["url"])
            if not h:
                continue
            linha = linha_do_lote(h, cartao, site)
            fim = linha["data_encerramento"]
            if lote_de_teste(linha["titulo"]) or (fim and fim < agora and not sem_pregao(linha)):
                fora += 1
                continue
            linhas.append(dict(linha, escopo_coleta=self.escopo))
        print(f"    {len(lista)} imóveis na lista; {len(linhas)} abertos ({fora} encerrados)", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
