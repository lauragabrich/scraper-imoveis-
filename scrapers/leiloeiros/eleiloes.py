"""
Sites de leiloeiros do sistema e-leiloes (e-leiloes.com.br, e-leiloeiro.leilao.br, confiancaleiloes.leilao.br).

Como funciona
-------------
O sistema é uma instalação própria do mesmo programa da suporteleiloes (mesmos campos), mas a API central
da suporteleiloes não reconhece estes sites. Cada site tem a sua API (a que o próprio site usa):
    GET /api/busca?limit=100&page=N   lotes em oferta: id, categoria ("Imóveis"...), situação, leilão
    GET /api/lotes/<id>               detalhe completo do lote, do bem e do leilão (formato da suporteleiloes,
                                      com os campos do bem "achatados": cidade, uf, bairro, endereco,
                                      localizacaoLatitude, processoNumero, processoVara, arquivos...)
O detalhe é convertido para o formato da API da suporteleiloes e lido pelo mesmo leitor
(suporteleiloes.linha_do_lote); depois entram os campos que só existem aqui (fotos, documentos do bem e do
leilão, áreas e quartos dos campos do bem, latitude/longitude, inscrição do IPTU, cartório).
Os três sites mostram os mesmos lotes em parte (o id é o mesmo; fica para marcar depois).

--descobrir: reconhece o sistema pelos arquivos em static.e-leiloes.com.br na página inicial.
Resultado: dados/eleiloes_sites.csv.
"""
from __future__ import annotations

import json
import re
import time

import requests

from . import suporteleiloes
from .comum import RAIZ, Gravador, descobrir_por_marca, lote_de_teste, num_br, rotulo_saiu

PLATAFORMA = "eleiloes"
SITES_PLATAFORMA = RAIZ / "dados" / "eleiloes_sites.csv"
UA = suporteleiloes.UA
PAUSA = 0.5
POR_PAGINA = 100
MAX_PAGINAS = 100
MARCA = re.compile(r"static\.e-leiloes\.com\.br|eleiloes-front", re.I)
MODELO_URL = "{site}/eventos/leilao/{leilao_slug}/lote/{id}/{slug}"


class Sessao:
    def __init__(self, origin: str):
        self.origin = origin.rstrip("/")
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA, "Accept": "application/json"})

    def api(self, caminho: str, tentativas: int = 4) -> dict:
        url = f"{self.origin}/api/{caminho.lstrip('/')}"
        erro = ""
        for t in range(tentativas):
            try:
                r = self.s.get(url, timeout=90)
                if r.status_code == 200:
                    return json.loads(r.content.decode("utf-8", errors="replace"))
                if r.status_code == 404:
                    return {}
                erro = f"HTTP {r.status_code}"
            except (requests.RequestException, ValueError) as e:
                erro = type(e).__name__
            if t < tentativas - 1:
                espera = (5, 20, 60)[t]
                print(f"    {url}: {erro}; nova tentativa em {espera} s", flush=True)
                time.sleep(espera)
        raise RuntimeError(f"{url}: {erro}")


def descobrir(dominios: list[str] | None = None):
    return descobrir_por_marca(MARCA, SITES_PLATAFORMA, PLATAFORMA, dominios)


# --- conversão para o formato da suporteleiloes -------------------------------------------

def _datas(x):
    """{'date': '2026-12-14 11:01:00.000000', 'timezone': 'America/Fortaleza'} -> '2026-12-14 11:01:00'.
    (Os fusos usados, Fortaleza e São Paulo, são ambos UTC-3.)"""
    if isinstance(x, dict):
        if "date" in x and "timezone_type" in x:
            return str(x["date"])[:19]
        return {k: _datas(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_datas(v) for v in x]
    return x


def _e_foto(a: dict) -> bool:
    return (a.get("mimeType") or "").startswith("image/") or (a.get("tipo") or {}).get("codigo") == "foto-site"


def _formato_suporte(d: dict) -> dict:
    """Detalhe do e-leiloes -> lote no formato da API da suporteleiloes (só o que o leitor de lá usa)."""
    lote = _datas(d)
    bem = dict(lote.get("bem") or {})
    arqs = bem.get("arquivos") or []
    bem["fotos"] = [{"full": a.get("url")} for a in arqs if a.get("url") and _e_foto(a)]
    # documentos do bem e do leilão; o tipo vem do nome do arquivo ("Matrícula", "Laudo de Avaliação", "Edital ...")
    docs = [a for a in arqs if a.get("url") and not _e_foto(a)]
    docs += (lote.get("leilao") or {}).get("documentos") or []
    bem["documentos"] = [{"url": a["url"], "tipo": {"nome": a.get("nome") or (a.get("tipo") or {}).get("nome") or ""}}
                         for a in docs if a.get("url")]
    bem["localizacao"] = {k: bem.get(k) for k in ("uf", "cidade", "bairro", "cep", "endereco", "numero")}
    bem["localizacao"]["complemento"] = bem.get("endComplemento")
    bem["processo"] = {"numero": bem.get("processoNumero") or (bem.get("processo") or {}).get("numero"),
                       "exequente": bem.get("processoExequente"), "executado": bem.get("processoExecutado"),
                       "vara": bem.get("processoVara"), "comarca": bem.get("processoComarca")}
    lote["bem"] = bem
    return lote


def _campos(bem: dict) -> dict:
    """Campos públicos do bem ("m² Total": "43,00", "Quarto(s)": "2"...) -> {nome minúsculo: valor}.
    Campo vazio vem com o próprio nome como valor ("Quarto(s)": "Quarto(s)"): fica fora."""
    out = {}
    for c in bem.get("campos") or []:
        info = c.get("campo") or {}
        nome, valor = (info.get("nome") or "").strip(), c.get("valor")
        if info.get("publico") and valor not in (None, "") and str(valor).strip() != nome:
            out[nome.lower()] = str(valor).strip()
    return out


def _n(v) -> float | None:
    x = num_br(v) if isinstance(v, str) else v
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if x > 0 else None


def _inteiro(v) -> int | None:
    m = re.search(r"\d+", str(v or ""))
    return int(m.group()) if m else None


def linha_do_lote(d: dict, site: dict) -> dict:
    lote = _formato_suporte(d)
    bem, lei = lote["bem"], lote.get("leilao") or {}
    linha = suporteleiloes.linha_do_lote(lote, dict(site, modelo_url=MODELO_URL))
    linha["plataforma"] = PLATAFORMA
    linha["json_original"] = json.dumps(d, ensure_ascii=False)

    campos = _campos(bem)
    def campo(*partes):
        for nome, v in campos.items():
            if all(p in nome for p in partes):
                return v
        return None
    linha["area_total"] = _n(campo("m²", "total"))
    linha["area_privativa"] = _n(campo("m²", "privativa")) or _n(campo("m²", "útil"))
    linha["area_terreno"] = linha["area_terreno"] or _n(campo("m²", "terreno"))
    linha["area_construida"] = linha["area_construida"] or _n(campo("m²", "constru"))
    linha["quartos"] = _inteiro(campo("quarto"))
    linha["banheiros"] = _inteiro(campo("banheiro"))
    linha["vagas"] = _inteiro(campo("vaga"))
    try:
        linha["latitude"] = float(bem["localizacaoLatitude"]) if bem.get("localizacaoLatitude") else None
        linha["longitude"] = float(bem["localizacaoLongitude"]) if bem.get("localizacaoLongitude") else None
    except (TypeError, ValueError):
        linha["latitude"] = linha["longitude"] = None
    linha["inscricao_iptu"] = bem.get("inscricaoMunicipal") or linha.get("inscricao_iptu")
    linha["cartorio"] = bem.get("cartorio") or linha.get("cartorio")
    linha["valor_debitos"] = _n(bem.get("valorDebitos")) or linha.get("valor_debitos")
    linha["comitente"] = linha.get("comitente") or (bem.get("comitente") or {}).get("nome")
    linha["comissao_pct"] = _n(lei.get("valorComissao")) or linha.get("comissao_pct")
    condicoes = " | ".join(x for x in (lei.get("infoPagamento"), (lote.get("textoTaxas") or None)) if x)
    if condicoes and not linha.get("condicoes_pagamento"):
        linha["condicoes_pagamento"] = condicoes
    if lei.get("infoVisitacao") or bem.get("infoVisitacao"):
        linha["observacao"] = " | ".join(x for x in (linha.get("observacao"), lei.get("infoVisitacao"),
                                                     bem.get("infoVisitacao")) if x)
    return linha


def item_aberto(item: dict) -> bool:
    st = item.get("status") or {}
    return not rotulo_saiu(st.get("label"), st.get("tipo"))


def e_imovel_item(item: dict) -> bool:
    return (item.get("categoria") or "").strip().lower().startswith("imóve")


# --- coleta --------------------------------------------------------------------------------

class ELeiloesColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print("[eleiloes] --incluir-encerrados não implementado: coleta só os abertos", flush=True)
        self.escopo = "abertos"

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        itens = {}
        for pg in range(1, MAX_PAGINAS + 1):
            r = (sessao.api(f"busca?limit={POR_PAGINA}&page={pg}").get("results") or {})
            for it in r.get("result") or []:
                itens.setdefault(it["id"], it)
            if pg * POR_PAGINA >= int(r.get("total") or 0):
                break
            time.sleep(PAUSA)
        alvo = [it for it in itens.values()
                if e_imovel_item(it) and item_aberto(it) and not lote_de_teste(it.get("titulo"))]
        linhas = []
        for it in alvo:
            time.sleep(PAUSA)
            d = sessao.api(f"lotes/{it['id']}")
            if not d or not suporteleiloes.eh_imovel(d) or not suporteleiloes.lote_aberto(d):
                continue
            linhas.append(dict(linha_do_lote(d, site), escopo_coleta=self.escopo))
        print(f"    {len(itens)} lotes na busca ({len(alvo)} imóveis abertos); {len(linhas)} gravados", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
