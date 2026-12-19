"""
Leilão VIP (leilaovip.com.br): site próprio (ASP.NET), imóveis judiciais e de bancos.

Como funciona
-------------
As listas são pedaços de HTML que o próprio site busca por POST (o mesmo formulário da tela):
    /agenda?handler=pesquisarEventos                       24 leilões por página (Filtro.Segmento)
    /agenda?pageNumber=<n>&handler=pesquisarForaDaDisputa  da 2ª página em diante
    /evento/detalhes/<código>?handler=pesquisar            lotes do leilão (12 por página)
    /evento/anuncio/<slug>-<id>                            lote; a caixa "ir para..." tem o link de TODOS os lotes
                                                           do leilão, por isso basta o 1º da lista
No lote: incremento, status, tipo de leilão, "Condicional", comitente, documentos (an-document), datas e valores
("1º Leilão"/"2º Leilão" ou "Data"/"Lance Inicial"), endereço, processo, leiloeiro e a descrição em ficha
(ocupação, matrícula, cartório, IPTU anual, condições de pagamento).
O segmento "IMÓVEIS" traz quase todos; "imoveis" (minúsculo, digitado à mão) traz os que faltam.

Sites: dados/leilaovip_sites.csv (um site).
"""
from __future__ import annotations

import html as html_lib
import re
import time
from datetime import datetime

import requests

from .comum import (RAIZ, Gravador, completar_pelo_texto, limpar_html, linha_vazia, lote_de_teste, num_br,
                    sem_pregao, texto_da_pagina, texto_de_imovel)
from .rotulos import completar_pelos_rotulos, sem_falso_onus

PLATAFORMA = "leilaovip"
SITES_PLATAFORMA = RAIZ / "dados" / "leilaovip_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 1.0
SEGMENTOS = ("IMÓVEIS", "imoveis")


class Sessao:
    def __init__(self, origin: str):
        self.origin = origin.rstrip("/")
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA})

    def _pedir(self, metodo: str, caminho: str, tentativas: int = 4, **kw) -> str:
        url, erro = f"{self.origin}/{caminho.lstrip('/')}", ""
        for t in range(tentativas):
            try:
                r = self.s.request(metodo, url, timeout=90, **kw)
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

    def get(self, caminho: str) -> str:
        return self._pedir("GET", caminho)

    def post(self, caminho: str, dados) -> str:
        return self._pedir("POST", caminho, data=dados, headers={"X-Requested-With": "XMLHttpRequest"})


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


# --- listas --------------------------------------------------------------------------------

def eventos_da_agenda(h: str) -> dict[str, dict]:
    """código -> {'titulo', 'status'}"""
    out = {}
    for card in re.split(r'<div class="card-evento', h)[1:]:
        c = re.search(r'<a href="/evento/detalhes/([^"]+)"', card)
        t = re.search(r"<h1[^>]*>(.*?)</h1>", card, re.S)
        s = re.search(r'class="situacao[^"]*">(.*?)</div>', card, re.S)
        if c:
            out[html_lib.unescape(c.group(1))] = {"titulo": _txt(t.group(1)) if t else None, "status": _txt(s.group(1)) if s else None}
    return out


def ultima_pagina(h: str) -> int:
    return max((int(n) for n in re.findall(r"pageNumber=(\d+)", h)), default=1)


def formulario(h: str) -> list[tuple[str, str]]:
    """Campos do formulário do leilão, para o POST da lista de lotes."""
    m = re.search(r'<form method="post" id="formPost".*?</form>', h, re.S)
    campos = []
    for tag in re.findall(r"<(?:input|select)\b[^>]*>", m.group(0) if m else ""):
        nome, valor = re.search(r'name="([^"]+)"', tag), re.search(r'value="([^"]*)"', tag)
        if nome:
            campos.append((nome.group(1), html_lib.unescape(valor.group(1)) if valor else ""))
    return campos


def lotes_da_lista(h: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r'href="(/evento/anuncio/[^"?#]+)"', h)))


def lotes_do_evento(h: str) -> list[str]:
    """Links da caixa 'ir para...' de um lote: todos os lotes do leilão."""
    m = re.search(r'data-location-url="/evento/anuncio/uriparam">(.*?)</select>', h, re.S)
    return ["/evento/anuncio/" + v for v in re.findall(r'value="([^"]+)"', m.group(1) if m else "")]


# --- lote ----------------------------------------------------------------------------------

def quadro(h: str) -> list[str]:
    """Textos do quadro 'Descrição' em ordem: ['Data', '14/12/2026 11:00', 'Lance Inicial', 'R$ ...', ...]"""
    m = re.search(r'<div class="an-desc">(.*?)</div>', h, re.S)
    return [_txt(x) for x in re.findall(r'<span class="an-descitm(?:-fll)?">(.*?)</span>', m.group(1) if m else "", re.S)]


def quadro_do_texto(texto: str | None) -> list[str]:
    """O mesmo quadro, tirado do texto visível da página: o HTML dele muda de um lote para outro."""
    m = re.search(r"\nArquivos Importantes\n(?:.*\n)*?Descrição\n((?:.*\n)*?)Descrição\n", (texto or "") + "\n")
    return [x.strip() for x in m.group(1).split("\n") if x.strip()] if m else []


def pracas(itens: list[str]) -> list[dict]:
    """Os leilões do quadro: '1º Leilão' e '2º Leilão', ou um só ('Data' + valor), ou 'Venda Direta' + preço."""
    out = []
    for n, x in enumerate(itens):
        m = re.match(r"(\d)º Leil[ãa]o$", x)
        if m:
            resto = []
            for y in itens[n + 1:n + 3]:
                if re.match(r"\d{2}/\d{2}/\d{4}|R\$", y):
                    resto.append(y)
            out.append({"n": int(m.group(1)), "data": _data(" ".join(resto)), "valor": _valor(" ".join(resto))})
    if not out:
        d = dict(zip(itens, itens[1:]))
        depois_da_data = next((y for x, y in zip(itens, itens[2:]) if x == "Data"), None)
        data = _data(d.get("Data"))
        valor = next((v for v in (_valor(d.get("Lance Inicial")), _valor(depois_da_data) if data else None,
                                  _valor(d.get("Data")), _valor(d.get("Venda Direta"))) if v), None)
        if data or valor:
            out.append({"n": 1, "data": data, "valor": valor})
    return out


def linha_do_lote(h: str, caminho: str, codigo: str, evento: dict, site: dict) -> dict:
    origin = site["origin"].rstrip("/")
    info = {_txt(k).strip(" :"): _txt(v) for k, v in re.findall(
        r'<span class="an-inflabel">(.*?)</span>\s*<span class="an-inffill"[^>]*>(.*?)</span>', h, re.S)}
    m = re.search(r'<div class="anuncio-title[^>]*>.*?<h1>(.*?)</h1>', h, re.S)
    bruto = m.group(1) if m else ""
    numero = re.search(r"LOTE\s+([\w-]+)\s*:", bruto)
    titulo = _txt(re.sub(r'<span class="detalhe-titulo-local.*?</span>|<span>\s*LOTE.*?</span>', " ", bruto, flags=re.S)) or None
    a = h.find('class="an-obs"')
    b = h.find("Quem tentar fraudar", a)
    obs = h[h.find(">", a) + 1:b if b > 0 else h.find("</main>", a)] if a >= 0 else ""
    descricao = limpar_html(re.sub(r"</h\d>|</li>|<br[^>]*>", "\n", obs)) or None
    texto = texto_da_pagina(h)
    itens = quadro_do_texto(texto) or quadro(h)
    pares, pr = dict(zip(itens, itens[1:])), pracas(itens)
    por_n = {p["n"]: p for p in pr}
    agora = datetime.now().isoformat(timespec="seconds")
    atual = next((p for p in pr if (p["data"] or "") > agora), pr[-1] if pr else {})

    def rotulo(nome):                       # "Endereço: ...", "Cidade: ..." acima da descrição
        m = re.search(rf"<span[^>]*>\s*{nome}:\s*</span>\s*(?:<span[^>]*>)?\s*([^<]+)", h)
        return _txt(m.group(1)) or None if m else None
    endereco, cidade, uf = rotulo("Endereço"), rotulo("Cidade"), rotulo("Estado")
    cep = re.sub(r"\D", "", rotulo("CEP") or "")
    partes = [p.strip() for p in (endereco or "").split(",") if p.strip()]
    bairro = partes[-1] if len(partes) > 2 else None
    m = re.search(r"Comitente:\s*(?:</?\w+[^>]*>\s*)*([^<]+)", h)
    comitente = _txt(m.group(1)) if m else None
    visitas = re.search(r"Visitas:\s*<span>\s*([\d.]+)", h)
    tipo_leilao = info.get("Tipo de Leilão") or ""
    m = re.search(r'<span class="an-pro">(.*?)</div>', h, re.S)
    m = re.search(r"\d{7}-\d{2}\.\d{4}\.\d\.\d{2}\.\d{4}", _txt(m.group(1)) if m else "")
    processo = m.group(0) if m else None
    ficha = re.sub(r"\s+", " ", descricao or "")

    def campo(rx):                          # "Status da Ocupação: OCUPADO Aceita Visitação: ..."
        m = re.search(rx + r"\s*:\s*(.*?)(?=\s+[A-ZÀ-Ú][\wÀ-ú/]+(?: [\wÀ-ú/]+){0,4}:|\Z)", ficha, re.I)
        return m.group(1).strip(" .,") or None if m else None
    ocupacao = (campo(r"Status da Ocupa[çc][ãa]o") or "").lower()
    visitacao = (campo(r"Aceita Visita[çc][ãa]o") or "").lower()
    pagamento = re.search(r"(?:Condi[çc][õo]es|Formas?) de Pagamento\s*:?\s*(.*)", ficha, re.I)
    pagamento = pagamento.group(1)[:3000].strip() if pagamento else None
    iptu_anual = _valor(campo(r"IPTU Anual"))
    def conta(rx):
        m = re.search(rx + r"\s*:\s*(\d+)", ficha, re.I)
        return int(m.group(1)) if m else None
    edital, matriculas, outros = [], [], []
    for u, nome in re.findall(r'<a href="([^"]+)" class="an-document"[^>]*>(.*?)</a>', h, re.S):
        nome = _txt(nome)
        (edital if re.match(r"edital", nome, re.I) else matriculas if re.match(r"matr[íi]cula", nome, re.I)
         else outros).append(html_lib.unescape(u))
    carrossel = re.search(r'<div class="carousel-inner">(.*?)<button', h, re.S)
    fotos = list(dict.fromkeys(re.findall(r'<img src="([^"]+)"', carrossel.group(1)))) if carrossel else []

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": caminho.rstrip("/").rsplit("-", 1)[-1], "numero_lote": numero.group(1) if numero else None,
        "url_lote": origin + caminho, "leilao_id": codigo, "leilao_codigo": codigo, "leilao_titulo": evento.get("titulo"),
        "modalidade": tipo_leilao or None,
        "judicial": False if re.search(r"extrajudicial", tipo_leilao, re.I) else
        (True if re.search(r"judicial", tipo_leilao, re.I) or processo else None),
        "venda_direta": bool(re.search(r"venda direta|compre j[áa]", tipo_leilao, re.I)) or "Venda Direta" in itens,
        "lance_condicional": True if re.search(r"condicional", tipo_leilao, re.I) or "Venda Condicional" in ficha else None,
        "status_lote": info.get("Status"), "status_leilao": evento.get("status"), "praca_atual": atual.get("n"),
        "data_encerramento": next((p["data"] for p in reversed(pr) if p["data"]), None),
        "valor_avaliacao": _valor(pares.get("Valor de Avaliação") or pares.get("Avaliação")),
        "lance_inicial_atual": atual.get("valor"), "incremento": _valor(info.get("Incremento")),
        "visitas": int(visitas.group(1).replace(".", "")) if visitas else None,
        "codigo_imovel_vendedor": campo(r"Dossi[êe]"), "condicoes_pagamento": pagamento,
        "categoria": "Imóveis", "tipo_imovel": pares.get("Categoria"), "titulo": titulo, "descricao": descricao,
        "uf": uf, "cidade": cidade, "bairro": bairro, "cep": f"{cep[:5]}-{cep[5:]}" if len(cep) == 8 else None,
        "endereco": endereco,
        "banheiros": conta("Banheiros"), "vagas": conta("Vagas de Garagem"), "quartos": conta("(?:Quartos|Dormit[óo]rios)"),
        "cartorio": campo(r"Cart[óo]rio de Registro"), "inscricao_iptu": campo(r"Inscri[çc][ãa]o na Prefeitura"),
        # a coluna guarda o valor do mês
        "iptu_valor": round(iptu_anual / 12, 2) if iptu_anual else None,
        "ocupado": None if not ocupacao else False if re.match(r"desoc|vag", ocupacao) else True if
        re.match(r"ocup|alug|locad", ocupacao) else None,
        "permite_visita": {"sim": True, "não": False, "nao": False}.get(visitacao.split(" ")[0]) if visitacao else None,
        "processo": processo, "comitente": comitente,
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "url_edital": " | ".join(edital) or None, "url_matricula": " | ".join(matriculas) or None,
        "outros_documentos": " | ".join(outros) or None,
        "texto_pagina": texto, "data_coleta": agora,
    })
    for n, p in por_n.items():
        if n <= 3:
            linha[f"data_{n}_praca"], linha[f"lance_inicial_{n}"] = p["data"], p["valor"]
    completar_pelo_texto(linha, titulo, sem_falso_onus(ficha)[0])
    return completar_pelos_rotulos(linha, ficha)


class LeilaoVipColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print("[leilaovip] --incluir-encerrados não implementado: coleta só os abertos", flush=True)
        self.escopo = "abertos"

    @staticmethod
    def _eventos(sessao: Sessao) -> dict[str, dict]:
        eventos: dict[str, dict] = {}
        for segmento in SEGMENTOS:
            dados = {"Filtro.LocalEstadoId": "", "Filtro.LocalCidade": "", "Filtro.ComitenteId": "",
                     "Filtro.Segmento": segmento, "Filtro.EventoCodigo": "", "Filtro.CurrentPage": "1"}
            h = sessao.post("/agenda?handler=pesquisarEventos", dados)
            eventos.update(eventos_da_agenda(h))
            pagina, ultima = 2, ultima_pagina(h)
            while pagina <= ultima:
                time.sleep(PAUSA)
                h = sessao.post(f"/agenda?pageNumber={pagina}&handler=pesquisarForaDaDisputa", dados)
                novos = eventos_da_agenda(h)
                if not novos:
                    break
                eventos.update(novos)
                ultima = max(ultima, ultima_pagina(h))
                pagina += 1
            time.sleep(PAUSA)
        return eventos

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        sessao.get("/agenda")
        eventos = self._eventos(sessao)
        if not eventos:
            raise RuntimeError("nenhum leilão na agenda: o site mudou?")
        linhas, total, fora, agora = [], 0, 0, datetime.now().isoformat(timespec="seconds")
        for codigo, evento in eventos.items():
            time.sleep(PAUSA)
            campos = formulario(sessao.get(f"/evento/detalhes/{codigo}"))
            if not campos:
                continue
            pendentes = lotes_da_lista(sessao.post(f"/evento/detalhes/{codigo}?handler=pesquisar", campos))
            vistos: set[str] = set()
            while pendentes:
                caminho = pendentes.pop(0)
                if caminho in vistos:
                    continue
                vistos.add(caminho)
                time.sleep(PAUSA)
                h = sessao.get(caminho)
                if 'class="an-desc' not in h:
                    continue
                if len(vistos) == 1:
                    pendentes += lotes_do_evento(h)
                total += 1
                linha = linha_do_lote(h, caminho, codigo, evento, site)
                fim = linha["data_encerramento"]
                if lote_de_teste(linha["titulo"]) or (fim and fim < agora and not sem_pregao(linha)) or re.search(
                        r"vendid|arrematad|cancelad|retirad|encerrad", linha["status_lote"] or "", re.I) \
                        or not texto_de_imovel(f"{linha['tipo_imovel'] or ''} {linha['titulo'] or ''}", linha["descricao"]):
                    fora += 1
                    continue
                linhas.append(dict(linha, escopo_coleta=self.escopo))
        print(f"    {len(eventos)} leilões, {total} lotes; {len(linhas)} imóveis abertos "
              f"({fora} encerrados ou de outros bens)", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
