"""
Sites de leiloeiros feitos na Superbid Exchange (lojas "fastStore" dentro do marketplace Superbid).

Como funciona
-------------
Cada site é uma loja da Superbid. A configuração do site diz qual é a loja:
    https://siteconfig.superbid.net/<host>/style.config.json     storeId, portalId, título
e as ofertas vêm da API pública de busca (JSON, sem login):
    https://offer-query.superbid.net/offers/?portalId=[2,15]
        &filter=stores.id:[<storeId>];product.productType.description:imoveis;
        &searchType=opened&pageNumber=N&pageSize=100
Cada oferta já traz tudo: valores (lance inicial, lance mínimo atual, incremento), data de
encerramento, praça (judicialPracaDescription), processo/vara, descrição, cidade/UF com coordenadas,
fotos, vendedor (comitente) e quantidade de lances/visitas.
Link do lote: https://<host>/oferta/<título>-<id>.

offerDetail.reservedPrice é gravado como valor_avaliacao: o nome não diz, mas o lance inicial é
60% dele nos lotes da Justiça do Trabalho (o original continua no json_original).

1. --descobrir: página com "Superbid Exchange" e loja achada no siteconfig.
   Resultado: dados/superbid_sites.csv (com storeId).
2. Coleta: por site, todas as páginas da busca de imóveis abertos. Pausa de 0,5 s entre pedidos.

O marketplace (superbid.net) e a loja SOLD (sold.superbid.net) têm a página protegida contra robôs, mas os imóveis vêm da
mesma busca pública acima (offer-query.superbid.net, sem robots.txt), que nunca barrou o coletor. Eles não têm siteconfig:
a loja está em LOJAS_FIXAS. Para não repetir imóveis, cada oferta é de um site só: as das lojas dos outros sites ficam com
eles, as da SOLD com sold.superbid.net, e superbid.net fica com o resto (lojas sem site próprio na lista). Escrito a
partir do HAR que ela gravou no navegador em 20/12/2026.
"""
from __future__ import annotations

import csv
import json
import re
import time
import unicodedata
from datetime import datetime
from urllib.parse import urlsplit

import requests

from .comum import (RAIZ, Gravador, cidade_do_titulo, descobrir_por_marca, completar_pelo_texto, limpar_html,
                    linha_vazia, lote_de_teste)

PLATAFORMA = "superbid"
SITES_PLATAFORMA = RAIZ / "dados" / "superbid_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 0.5
POR_PAGINA = 100
MAX_PAGINAS = 100
MARCA = re.compile(r"Superbid Exchange", re.I)
CONFIG = "https://siteconfig.superbid.net/{host}/style.config.json"
OFERTAS = "https://offer-query.superbid.net/offers/"
LOJA_SOLD = 1161
LOJAS_FIXAS = {"sold.superbid.net": LOJA_SOLD, "superbid.net": None}     # None: o marketplace inteiro


# --- pedidos ---------------------------------------------------------------------------------

class Sessao:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA, "Accept": "application/json"})

    def json(self, url: str, params: dict | None = None, tentativas: int = 4) -> dict:
        erro = ""
        for t in range(tentativas):
            try:
                r = self.s.get(url, params=params, timeout=90)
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


def config_do_site(origin: str, sessao: Sessao | None = None) -> dict:
    """data do style.config.json da loja ({} se o site não tem loja)."""
    host = urlsplit(origin).netloc
    try:
        j = (sessao or Sessao()).json(CONFIG.format(host=host), tentativas=2)
    except RuntimeError:
        return {}
    return j.get("data", j) if isinstance(j, dict) else {}


# --- 1. descobrir os sites -------------------------------------------------------------------

def descobrir(dominios: list[str] | None = None):
    return descobrir_por_marca(MARCA, SITES_PLATAFORMA, PLATAFORMA, dominios,
                               confirmar=lambda origin: bool(config_do_site(origin).get("storeId")))


# --- 2. uma oferta -> uma linha --------------------------------------------------------------

def _slug(t: str | None) -> str:
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-") or "oferta"


def _data(v: str | None) -> str | None:
    """'2026-12-11 08:33:00' (hora de Brasília) -> '2026-12-11T08:33:00'."""
    m = re.match(r"(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})", v or "")
    return f"{m.group(1)}T{m.group(2)}" if m else None


def _pos(v) -> float | None:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def _int(v) -> int | None:
    try:
        return int(float(str(v).replace(",", ".")))
    except (TypeError, ValueError):
        return None


def linha_da_oferta(o: dict, site: dict) -> dict:
    origin = site["origin"].rstrip("/")
    prod, leilao = o.get("product") or {}, o.get("auction") or {}
    det, st = o.get("offerDetail") or {}, o.get("offerStatus") or {}
    loc = prod.get("location") or {}
    geo = loc.get("locationGeo") or {}
    jud = prod.get("judicial") or {}
    sub = prod.get("subCategory") or {}
    titulo = limpar_html((o.get("offerDescription") or {}).get("offerDescription")) or prod.get("shortDesc")
    descricao = limpar_html(prod.get("detailedDescription"))
    cidade, uf = None, None
    if loc.get("city"):
        partes = [x.strip() for x in loc["city"].rsplit(" - ", 1)]
        cidade, uf = partes[0], (partes[1] if len(partes) > 1 else None)
    mercados = [m.get("subMarketplaceDesc") or "" for m in leilao.get("subMarketplaces") or []]
    judicial = bool(jud.get("processNumber")) or any("judicial" in m.lower() for m in mercados)
    praca = leilao.get("judicialPracaDescription")
    m_praca = re.match(r"(\d)", praca or "")
    fim = _data(o.get("endDate")) or _data(leilao.get("endDate"))
    fotos = [g.get("link") for g in prod.get("galleryJson") or [] if g.get("link")]
    status = ("Vendido" if st.get("sold") else "Encerrado" if st.get("closed") else
              "Retirado" if st.get("removed") else "Sub judice" if st.get("subjudice") else "Aberto")
    vendedor = (o.get("seller") or {}).get("name")
    cc = o.get("commercialCondition") or {}
    # quadro de características do imóvel (id do campo -> valor)
    props = {}
    for gr in (prod.get("template") or {}).get("groups") or []:
        for pr in gr.get("properties") or []:
            if pr.get("value") not in (None, "", []):
                props.setdefault(pr.get("id"), pr.get("value"))
    sit = str(props.get("situacao") or "").lower()
    contrib = re.search(r"\d[\d.\-/]{3,}\d", str(props.get("numerodocontribuinte") or ""))

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": str(o["id"]), "numero_lote": str(o.get("lotNumber") or "") or None,
        "url_lote": f"{origin}/oferta/{_slug(prod.get('shortDesc'))}-{o['id']}",
        "leilao_id": str(leilao.get("id") or "") or None, "leilao_titulo": leilao.get("desc"),
        "modalidade": leilao.get("modalityDesc"), "judicial": judicial,
        "venda_direta": "venda direta" in (leilao.get("modalityDesc") or "").lower(),
        "status_lote": status, "status_lote_codigo": o.get("statusId"),
        "praca_atual": int(m_praca.group(1)) if m_praca else (1 if praca else None),
        "data_1_praca": fim if not m_praca or m_praca.group(1) == "1" else None,
        "data_2_praca": fim if m_praca and m_praca.group(1) == "2" else None,
        "data_encerramento": fim, "data_publicacao": _data(o.get("publishedAt")),
        "lance_inicial_1": _pos(det.get("initialBidValue")) if not m_praca or m_praca.group(1) == "1" else None,
        "lance_inicial_2": _pos(det.get("initialBidValue")) if m_praca and m_praca.group(1) == "2" else None,
        "valor_avaliacao": _pos(det.get("reservedPrice")),
        "lance_inicial_atual": _pos(det.get("currentMinBid")) or _pos(o.get("price")),
        "incremento": _pos((o.get("currentBidIncrement") or {}).get("currentBidIncrement")),
        "maior_lance": _pos(det.get("currentMaxBid")) if o.get("totalBids") else None,
        "qtd_lances": o.get("totalBids"), "visitas": o.get("visits"),
        "parcelas_max": cc.get("maxInstallments"), "aceita_parcelamento": cc["maxInstallments"] > 1 if cc.get("maxInstallments") else None,
        "entrada_min_pct": _pos(cc.get("minAdvanceRate")), "comissao_pct": _pos(cc.get("auctioneerCommissionPercent")),
        "categoria": (prod.get("productType") or {}).get("description") or "Imóveis",
        "tipo_imovel": " / ".join(x for x in ((sub.get("category") or {}).get("description"), sub.get("description")) if x)
                       or None,
        "titulo": titulo, "descricao": descricao,
        "uf": uf, "cidade": cidade,
        "latitude": geo.get("lat") or None, "longitude": geo.get("lon") or None,
        "endereco": props.get("endereco") or loc.get("address") or None,
        "area_total": _pos(props.get("areatotal")), "area_terreno": _pos(props.get("areadoterreno")),
        "area_construida": _pos(props.get("areaconstruida")),
        "area_privativa": _pos(props.get("areaprivativa") or props.get("areautil")),
        "quartos": _int(props.get("quartos")), "banheiros": _int(props.get("banheiros")),
        "vagas": _int(props.get("quantidadedevagas")),
        "ocupado": True if sit.startswith("ocupad") else False if sit.startswith("desocupad") else None,
        "inscricao_iptu": contrib.group(0) if contrib else None,
        "em_construcao": (not str(props["statusdaobra"]).lower().startswith("finaliz")) if props.get("statusdaobra") else None,
        "tipo_execucao": "alienação fiduciária" if "fiduciaria" in str(props.get("tipodevenda") or "").lower() else None,
        "valor_debitos": _pos(props.get("valortotaldosdebitos")),
        "condicoes_pagamento": (f"Condições de Pagamento: {props['condicoesdepagamento']}"
                                if props.get("condicoesdepagamento") else None),
        "processo": jud.get("processNumber") or None, "vara": jud.get("vara") or None,
        "comarca": jud.get("district") or None,
        "comitente": None if judicial else vendedor,
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "json_original": json.dumps(o, ensure_ascii=False, default=str),
        "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    completar_pelo_texto(linha, titulo, descricao, linha["condicoes_pagamento"])
    if not linha["matricula_texto"] and props.get("matricula"):
        linha["matricula_texto"] = re.sub(r"[^\d\-/]", "", str(props["matricula"])) or None
    return linha


def oferta_aberta(o: dict, hoje: str | None = None) -> bool:
    st = o.get("offerStatus") or {}
    if st.get("sold") or st.get("closed") or st.get("removed"):
        return False
    fim = _data(o.get("endDate"))
    return not fim or fim >= (hoje or datetime.now().isoformat(timespec="seconds"))


# --- 3. coleta --------------------------------------------------------------------------------

class SuperbidColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        self.incluir_encerrados = incluir_encerrados
        self.escopo = "todos" if incluir_encerrados else "abertos"
        self._lojas = None

    def lojas_dos_sites(self, sessao: Sessao) -> set:
        """Lojas que já têm site próprio na lista (uma vez por execução)."""
        if self._lojas is None:
            self._lojas = set()
            for site in csv.DictReader(open(SITES_PLATAFORMA, encoding="utf-8")):
                if site["dominio"] not in LOJAS_FIXAS:
                    loja = config_do_site(site["origin"], sessao).get("storeId")
                    if loja:
                        self._lojas.add(int(loja))
                    else:
                        print(f"    {site['dominio']}: loja não achada; os imóveis dela podem se repetir no marketplace", flush=True)
                    time.sleep(PAUSA)
        return self._lojas

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao()
        fora = set()                                       # ofertas destas lojas ficam com outro site
        if site["dominio"] in LOJAS_FIXAS:
            loja, portal = LOJAS_FIXAS[site["dominio"]], "[2,15]"
            fora = self.lojas_dos_sites(sessao) | ({LOJA_SOLD} if loja is None else set())
        else:
            cfg = config_do_site(site["origin"], sessao)
            loja = cfg.get("storeId")
            if not loja:
                raise RuntimeError("site sem loja no siteconfig da Superbid")
            portal = json.dumps(cfg.get("portalId") or [2, 15]).replace(" ", "")
        filtro = (f"stores.id:[{loja}];" if loja else "") + "product.productType.description:imoveis;"
        tipos = ["opened"] + (["closed"] if self.incluir_encerrados else [])
        linhas, vistos = [], set()
        for tipo in tipos:
            for p in range(1, MAX_PAGINAS + 1):
                j = sessao.json(OFERTAS, {"portalId": portal, "searchType": tipo, "pageNumber": p,
                                          "pageSize": POR_PAGINA, "locale": "pt_BR", "timeZoneId": "America/Sao_Paulo",
                                          "filter": filtro})
                ofertas = j.get("offers") or []
                for o in ofertas:
                    if o["id"] in vistos:
                        continue
                    vistos.add(o["id"])
                    if fora & {int(x["id"]) for x in o.get("stores") or [o.get("store") or {}] if x.get("id")}:
                        continue
                    if not self.incluir_encerrados and not oferta_aberta(o):
                        continue
                    linha = linha_da_oferta(o, site)
                    if not lote_de_teste(linha["titulo"]) and not lote_de_teste(linha["leilao_titulo"]):
                        linhas.append(dict(linha, escopo_coleta=self.escopo))
                time.sleep(PAUSA)
                if len(ofertas) < POR_PAGINA or p * POR_PAGINA >= (j.get("total") or 0):
                    break
        print(f"    loja {loja or 'marketplace'}: {len(vistos)} ofertas de imóvel, {len(linhas)} gravadas", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        """Devolve 0 se todos os sites foram, 2 se algum falhou (rodar de novo tenta outra vez)."""
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
