"""
Sites de leiloeiros feitos pela Leilões Judiciais (leiloesjudiciais.com.br, sistema "vlance").

Como funciona
-------------
Cada site tem uma API JSON própria (a página monta a lista pelo navegador):
    GET  /core/api/get-dados-filtros          tipos de bem com a contagem (Imóveis = id 3 em geral)
    POST /core/api/get-lotes  pg=N&tipo=T     lotes ABERTOS do tipo, 40 por página: título, descrição,
                                              cidade/UF, subcategoria, avaliação (vl_lanceminimo),
                                              lance da 1ª e 2ª praça, fotos, anexos (edital, matrícula)
    GET  /core/api/get-leiloes?pg=N&itens_pagina=40
                                              leilões abertos: datas das praças, judicial/extrajudicial,
                                              modalidade (Judicial Online, Venda Direta...), descrição (vara)
Link do lote (montado como no site): /leilao/index/leilao_id/<leilao>/lote/<lote>.

No código do site: "Avaliação" = vl_lanceminimo; "Lance mínimo" = menor entre vl_lanceinicial e
vl_lanceinicialsegundoleilao. A comissão não vem na API (fica no edital). O processo e a vara
saem do texto (descrição do lote e do leilão). Latitude/longitude saem do Street View, quando há.

Só há lotes abertos na API de lotes: --incluir-encerrados não muda nada nesta plataforma
(o histórico não traz os lotes).

1. --descobrir: reconhece a plataforma pela página inicial (/v3/js/vlance/ ou o atendimento
   leiloesjudiciais). Resultado: dados/leiloesjudiciais_sites.csv.
2. Coleta: por site, todos os lotes do tipo Imóveis. Pausa de 0,5 s entre pedidos.

O portal www.leiloesjudiciais.com.br junta os leilões de todos os leiloeiros da empresa, inclusive dos que não
estão na nossa lista. Ele não tem essa API: lê-se o mapa do site e os dados que cada página traz (__NUXT_DATA__),
pulando os leilões dos leiloeiros que já têm leitor (nm_url_leiloeiro).
"""
from __future__ import annotations

import csv
import json
import re
import time
from datetime import datetime

import requests

from .comum import (RAIZ, Gravador, cidade_do_titulo, descobrir_por_marca, completar_pelo_texto, limpar_html,
                    linha_vazia, lote_de_teste, num_br, rotulo_saiu, texto_da_pagina)
from .html_util import Sessao as SessaoHtml


PLATAFORMA = "leiloesjudiciais"
PORTAL = "leiloesjudiciais.com.br"
SITES_PLATAFORMA = RAIZ / "dados" / "leiloesjudiciais_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 0.5
MAX_PAGINAS = 300
MARCA = re.compile(r'src="/v3/js/vlance/|atendimento\.leiloesjudiciais\.com\.br', re.I)
_CNJ = re.compile(r"\b\d{7}-\d{2}\.\d{4}\.\d\.\d{2}\.\d{4}\b")


# --- pedidos ---------------------------------------------------------------------------------

class Sessao:
    def __init__(self, origin: str):
        self.origin = origin.rstrip("/")
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA

    def json(self, caminho: str, dados: dict | None = None, tentativas: int = 4):
        """GET (ou POST, se houver dados) com novas tentativas (espera 5, 20, 60 s)."""
        url = f"{self.origin}/{caminho.lstrip('/')}"
        erro = ""
        for t in range(tentativas):
            try:
                r = (self.s.post(url, data=dados, timeout=90) if dados is not None
                     else self.s.get(url, timeout=90))
                if r.status_code == 200:
                    return r.json()
                erro = f"HTTP {r.status_code}"
            except (requests.RequestException, ValueError) as e:
                erro = type(e).__name__
            if t < tentativas - 1:
                espera = (5, 20, 60)[t]
                print(f"    {url}: {erro}; nova tentativa em {espera} s", flush=True)
                time.sleep(espera)
        raise RuntimeError(f"{url}: {erro}")


# --- 1. descobrir os sites -------------------------------------------------------------------

def descobrir(dominios: list[str] | None = None):
    """Mesmo teste do Leilão Pro (página inicial de cada domínio), com a marca desta plataforma."""
    return descobrir_por_marca(MARCA, SITES_PLATAFORMA, PLATAFORMA, dominios)


# --- 2. um lote -> uma linha -----------------------------------------------------------------

def _data(v: str | None) -> str | None:
    """'2027-02-01 13:00:00-03' -> '2027-02-01T13:00:00' (hora de Brasília, como as outras plataformas)."""
    m = re.match(r"(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})(:\d{2})?", v or "")
    return f"{m.group(1)}T{m.group(2)}{m.group(3) or ':00'}" if m else None


def _data_br(d: str | None, h: str | None = None) -> str | None:
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})", d or "")
    if not m:
        return None
    hm = re.match(r"(\d{1,2}):(\d{2})", h or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}T{int(hm.group(1)) if hm else 0:02d}:{hm.group(2) if hm else '00'}:00"


def _pos(v) -> float | None:
    v = num_br(v) if isinstance(v, str) and "," in v else v
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def datas_do_leilao(lei: dict | None) -> list[str]:
    """Datas das praças em ordem: a lista 'datas' e, se faltar, a 2ª data do cabeçalho."""
    if not lei:
        return []
    ds = sorted(d for d in (_data(x.get("dt")) for x in lei.get("datas") or []) if d)
    if not ds and _data(lei.get("dt")):
        ds = [_data(lei["dt"])]
    seg = _data_br(lei.get("dt_segundoleilao_data"), lei.get("dt_segundoleilao_hora"))
    if seg and len(ds) < 2 and seg not in ds:
        ds.append(seg)
    return sorted(ds)


def _vara(texto: str | None) -> str | None:
    m = re.search(r"(\d+\s*[ªaº°]?\s*VARA\b[^.\n|]{0,120})", texto or "", re.I)
    return re.split(r"\s{2,}|\s+[-–]\s+(?=PROCESSO|AUTOS|EXEQU)", m.group(1).strip(), flags=re.I)[0] if m else None


def _parte(texto: str | None, rotulo: str) -> str | None:
    m = re.search(rf"\b{rotulo}(?:\(?s\)?|\(a\)|\(as\))?\s*:\s*([^\n;]{{3,150}}?)(?=\s*(?:,\s*(?:CPF|CNPJ|inscrit)|"
                  rf"\(?CPF|\(?CNPJ|\bEXECUTAD|\bEXEQUENTE|\bPROCESSO|\bBEM\b|\n|$))", texto or "", re.I)
    return m.group(1).strip(" ,.-") if m else None


def _streetview(iframe: str | None) -> tuple[float | None, float | None]:
    """Latitude e longitude do Google Maps embutido. No Street View vem "!1d<lat>!2d<lon>"; no mapa comum vem
    "!1d<zoom>!2d<lon>!3d<lat>" (o 1d é a distância da câmera, não a latitude)."""
    m = re.search(r"!2d(-?\d+\.\d+)!3d(-?\d+\.\d+)", iframe or "")
    lat, lon = (float(m.group(2)), float(m.group(1))) if m else \
        next(((float(a), float(b)) for a, b in re.findall(r"!1d(-?\d+\.\d+)!2d(-?\d+\.\d+)", iframe or "")), (None, None))
    return (lat, lon) if lat is not None and -34 <= lat <= 6 and -75 <= lon <= -28 else (None, None)   # fora do Brasil: não usa


def linha_do_lote(lote: dict, site: dict, lei: dict | None = None, hoje: str | None = None) -> dict:
    origin = site["origin"].rstrip("/")
    titulo = (lote.get("nm_titulo_lote") or "").strip() or None
    descricao = limpar_html(lote.get("nm_descricao"))
    desc_leilao = limpar_html((lei or {}).get("nm_descricao"))
    datas = datas_do_leilao(lei)
    lances = [_pos(lote.get("vl_lanceinicial")), _pos(lote.get("vl_lanceinicialsegundoleilao"))]
    hoje = hoje or datetime.now().isoformat(timespec="seconds")
    praca_atual = next((i for i, d in enumerate(datas, 1) if d >= hoje), None)
    if praca_atual and praca_atual <= 2 and lances[praca_atual - 1]:
        lance_atual = lances[praca_atual - 1]
    else:                                     # como o site mostra: o menor dos dois
        lance_atual = min((x for x in lances if x), default=None)
    modalidade = (lei or {}).get("nm_statusleilao")
    tp = (lei or {}).get("tp_judicial_extrajudicial")
    judicial = {2: True, 1: False}.get(tp)
    if judicial is None and modalidade:
        judicial = "judicial" in modalidade.lower() and "extra" not in modalidade.lower()
    if judicial is None:
        judicial = bool(re.search(r"\bJUSTI[ÇC]A\b|\bVARA\b|\bTRIBUNAL\b", lote.get("nm_titulo_leilao") or ""))
    # processo: o do lote; o do leilão só se o leilão tem um lote (senão pode ser de outro bem)
    proc = _CNJ.search(descricao or "")
    if not proc and (lei or {}).get("nu_qtdelotes") == 1:
        proc = _CNJ.search(desc_leilao or "")
    docs = {"url_edital": [], "url_matricula": [], "outros_documentos": []}
    for a in lote.get("anexos") or []:
        url, nome = a.get("nm_path_completo"), (a.get("nm") or "").lower()
        if not url:
            continue
        docs["url_matricula" if "matr" in nome else "url_edital" if "edital" in nome else "outros_documentos"].append(url)
    fotos = [f"{f['nm_path_incompleto']}640x480/{f['nm_path']}" if f.get("nm_path_incompleto") and f.get("nm_path")
             else f.get("nm_path_completo") for f in sorted(lote.get("fotos") or [], key=lambda f: f.get("nu_ordem") or 0)]
    fotos = [f for f in fotos if f]
    lat, lon = _streetview(lote.get("iframe_streetview"))
    texto_partes = "\n".join(x for x in (descricao, desc_leilao) if x)

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": str(lote["lote_id"]), "numero_lote": str(lote.get("nu") or "") or None,
        "url_lote": f"{origin}/leilao/index/leilao_id/{lote['leilao_id']}/lote/{lote['lote_id']}",
        "url_leilao": f"{origin}/leilao/index/leilao_id/{lote['leilao_id']}",
        "leilao_id": str(lote["leilao_id"]),
        "leilao_titulo": (lei or {}).get("nm") or lote.get("nm_titulo_leilao"),
        "modalidade": modalidade, "judicial": judicial,
        "venda_direta": bool(modalidade and "venda direta" in modalidade.lower()),
        "status_lote": lote.get("nm_statuslote"), "status_lote_codigo": lote.get("statuslote_id"),
        "status_leilao": (lei or {}).get("nm_statusmontagem"),
        "praca_atual": praca_atual,
        "data_1_praca": datas[0] if datas else None, "data_2_praca": datas[1] if len(datas) > 1 else None,
        "data_3_praca": datas[2] if len(datas) > 2 else None,
        "data_encerramento": _data(lote.get("dt_fechamento")) or (datas[-1] if datas else None),
        "valor_avaliacao": _pos(lote.get("vl_lanceminimo")) if lote.get("bn_exibeavaliacao", True) else None,
        "lance_inicial_1": lances[0], "lance_inicial_2": lances[1], "lance_inicial_atual": lance_atual,
        "incremento": _pos(lote.get("vl_incremento")), "maior_lance": _pos(lote.get("vl_lance")),
        "qtd_lances": lote.get("nu_qtdelances"), "visitas": lote.get("nu_visitas"),
        "aceita_parcelamento": (lote.get("nu_parcelas") or 1) > 1,
        "parcelas_max": lote.get("nu_parcelas"),
        "entrada_min_pct": _pos(lote.get("vl_percentualentrada")) if (lote.get("nu_parcelas") or 1) > 1 else None,
        "condicoes_pagamento": (f"Parcelamento em até {lote.get('nu_parcelas')} parcelas; entrada de "
                                f"{lote.get('vl_percentualentrada')}%"
                                + (f"; correção: {lote['indice_correcao']}" if lote.get("indice_correcao") else "")
                                if (lote.get("nu_parcelas") or 1) > 1 else None),
        "habilitados": (lei or {}).get("nu_qtdeliberados"),
        "categoria": lote.get("nm_categoria") or "Imóveis", "tipo_imovel": lote.get("nm_subcategoria"),
        "titulo": titulo, "descricao": descricao,
        "uf": lote.get("nm_estado"), "cidade": lote.get("nm_cidade"),
        "latitude": lat, "longitude": lon,
        "processo": proc.group(0) if proc else None,
        "exequente": _parte(texto_partes, "exequente"), "executado": _parte(texto_partes, "executad[oa]"),
        "vara": _vara(lote.get("nm_titulo_leilao")) or _vara(desc_leilao),
        "comitente": _parte(texto_partes, "comitente"),
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "json_original": json.dumps({"lote": {k: v for k, v in lote.items()
                                              if k not in ("nm_descricao", "usuariovistorialotexstatusliberacaoextra")},
                                     "leilao": {k: v for k, v in (lei or {}).items() if k != "nm_descricao"}},
                                    ensure_ascii=False, default=str),
        "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    linha.update({k: " | ".join(v) or None for k, v in docs.items()})
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    completar_pelo_texto(linha, titulo, descricao)
    return linha


def lote_aberto(lote: dict, lei: dict | None) -> bool:
    """A API já só traz lotes abertos; tira os de leilão cancelado/suspenso."""
    return not rotulo_saiu(lote.get("nm_statuslote"), (lei or {}).get("nm_statusmontagem"))


# --- portal ------------------------------------------------------------------------------------

def dados_nuxt(h: str) -> dict:
    """Dados da página: uma lista achatada em que cada valor é a posição de outro."""
    m = re.search(r'(?s)<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', h)
    itens = json.loads(m.group(1)) if m else []

    def valor(i):
        v = itens[i] if isinstance(i, int) and 0 <= i < len(itens) else None
        if isinstance(v, list):                       # ["Reactive", 5] = só uma marca; o valor está em 5
            if v and isinstance(v[0], str):
                return valor(v[1]) if len(v) > 1 else None
            return [valor(x) for x in v]
        return {k: valor(x) for k, x in v.items()} if isinstance(v, dict) else v

    return (valor(0) or {}).get("data") or {} if itens else {}


def dominios_com_leitor() -> set[str]:
    out = set()
    for f in (RAIZ / "dados").glob("*_sites.csv"):
        if f.name != "leiloeiros_sites.csv":
            with open(f, encoding="utf-8-sig") as arq:
                out |= {x["dominio"] for x in csv.DictReader(arq) if x.get("dominio")}
    return out - {PORTAL}


def linha_do_portal(h: str, leilao_id: str, lote_id: str, site: dict) -> dict | None:
    """Página /lote/<leilão>/<lote> -> linha, ou None se não é imóvel aberto."""
    d = dados_nuxt(h)
    lote, lei = (d.get(f"dadosLotes-{leilao_id}-{lote_id}") or {}).get("lote"), d.get(f"dadosLeilao-{leilao_id}")
    if not lote or lote.get("nm_categoria") != "Imóveis" or not lote_aberto(lote, lei) \
            or lote_de_teste(lote.get("nm_titulo_lote")):
        return None
    linha = linha_do_lote(lote, site, lei)
    origin = site["origin"].rstrip("/")
    texto = texto_da_pagina(h) or ""
    inicio = max(texto.find("voltar para página principal"), 0)
    comitentes = (lei or {}).get("comitente") or []
    comitentes = [comitentes] if isinstance(comitentes, dict) else comitentes
    linha.update({
        "url_lote": f"{origin}/lote/{leilao_id}/{lote_id}", "url_leilao": f"{origin}/leilao/{leilao_id}",
        "leiloeiros_site": lote.get("nm_leiloeiro"), "estados_site": None,
        "comitente": linha["comitente"] or " | ".join(c["nm"] for c in comitentes if c and c.get("nm")) or None,
        "texto_pagina": texto[inicio:].split("Inscreva-se em Nossa Newsletter")[0].strip() or None})
    return linha


# --- 3. coleta --------------------------------------------------------------------------------

class LeiloesJudiciaisColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print(f"[{PLATAFORMA}] a API desta plataforma só traz lotes abertos: coletando só os abertos", flush=True)
        self.escopo = "abertos"

    @staticmethod
    def _paginas(buscar) -> list[dict]:
        itens, p = [], 1
        while p <= MAX_PAGINAS:
            j = buscar(p)
            itens += j.get("items") or []
            if p >= int(j.get("totalPages") or 1):
                break
            p += 1
            time.sleep(PAUSA)
        return itens

    def coletar_portal(self, site: dict) -> list[dict]:
        s = SessaoHtml(site["origin"])
        leiloes = dict.fromkeys(re.findall(r"/leilao/(\d+)<", s.get("/sitemap/leiloes.xml")))
        lotes: dict[str, set] = {}
        for a, b in re.findall(r"/lote/(\d+)/(\d+)<", s.get("/sitemap/lotes.xml")):
            lotes.setdefault(a, set()).add(b)
        if not leiloes:
            raise RuntimeError("mapa do site sem leilões: o site pode ter mudado")
        cobertos, linhas, pulados = dominios_com_leitor(), [], 0
        for n in leiloes | dict.fromkeys(lotes):
            time.sleep(PAUSA)
            d = dados_nuxt(s.get(f"/leilao/{n}"))
            lei = d.get(f"dadosLeilao-{n}") or {}
            dominio = re.sub(r"^(?:https?://)?(?:www\.)?|/.*$", "", lei.get("nm_url_leiloeiro") or "")
            if dominio in cobertos:
                pulados += 1
                continue
            pagina = d.get(f"dadosLotes-{n}") or {}        # os 40 primeiros lotes, com a categoria
            vistos = {str(x["lote_id"]): x for x in pagina.get("items") or []}
            imoveis = [i for i, x in vistos.items() if x.get("nm_categoria") == "Imóveis" and lote_aberto(x, lei)]
            if imoveis:
                imoveis += sorted(lotes.get(n, set()) - set(vistos))
            for i in imoveis:
                time.sleep(PAUSA)
                linha = linha_do_portal(s.get(f"/lote/{n}/{i}"), n, i, site)
                if linha:
                    linhas.append(dict(linha, escopo_coleta=self.escopo))
        print(f"    {len(leiloes)} leilões, {pulados} de sites que já têm leitor, {len(linhas)} imóveis gravados", flush=True)
        return linhas

    def coletar_site(self, site: dict) -> list[dict]:
        if site["dominio"] == PORTAL:
            return self.coletar_portal(site)
        sessao = Sessao(site["origin"])
        filtros = sessao.json("core/api/get-dados-filtros")
        tipos = [t["id"] for t in (filtros.get("tipos") or []) if "imó" in t["nome"].lower() or "imo" in t["nome"].lower()]
        if not tipos:
            print("    sem imóveis no filtro do site", flush=True)
            return []
        leiloes = {x["id"]: x for x in self._paginas(
            lambda p: sessao.json(f"core/api/get-leiloes?pg={p}&itens_pagina=40"))}
        lotes = []
        for t in tipos:
            lotes += self._paginas(lambda p: sessao.json("core/api/get-lotes", {"pg": p, "tipo": t}))
        linhas, vistos = [], set()
        for lote in lotes:
            if lote["lote_id"] in vistos:
                continue
            vistos.add(lote["lote_id"])
            lei = leiloes.get(lote["leilao_id"])
            if lote_de_teste(lote.get("nm_titulo_lote")) or lote_de_teste((lei or {}).get("nm")):
                continue
            if not lote_aberto(lote, lei):
                continue
            linhas.append(dict(linha_do_lote(lote, site, lei), escopo_coleta=self.escopo))
        print(f"    {len(leiloes)} leilões, {len(lotes)} lotes de imóvel na API, {len(linhas)} gravados", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        """Devolve 0 se todos os sites foram, 2 se algum falhou (rodar de novo tenta outra vez)."""
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
