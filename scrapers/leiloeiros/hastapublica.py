"""
Sites de leiloeiros feitos pela HastaPública (hastapublica, valland, lancenow, silviabarros...).

Como funciona
-------------
Cada site tem a mesma API JSON (a que o próprio site usa para montar as páginas):
    GET /api/busca?chip=imoveis&page=N     imóveis em oferta (12 por página; meta.totalPages): id, leilão,
                                           título, cidade/UF, situação, data, valor inicial e de avaliação
    GET /api/busca?chip=venda-direta&page=N  itens de venda direta (o imóvel é decidido pelo detalhe)
    GET /api/lotes/<id>                    detalhe: descrição longa, ônus, processo, autor, réu, dívida do
                                           processo, categoria/subcategoria, comarca, avaliação, datas e
                                           valores mínimos e incrementos de cada praça, comissão, regras de
                                           parcelamento, visitas, lances, habilitados, latitude/longitude, edital
    GET /api/lotes/<id>/fotos  e  /arquivos   fotos e anexos (matrícula, laudo...)
    GET /api/leiloes/<id>                  leilão: tipo (judicial/extrajudicial), datas, situação
Arquivos: https://s3-sa-east-1.amazonaws.com/cdnhp/content/<arquivo>; edital: /api/leiloes/edital?arquivo=<arquivo>.
O portal hastapublica.com.br mostra também os lotes dos outros sites da rede: um mesmo lote pode aparecer
em mais de um site (o id é o mesmo; fica para marcar depois).

1. --descobrir: reconhece a plataforma pela página inicial (favicon_hastapublica / /api/brand).
   Resultado: dados/hastapublica_sites.csv.
2. Coleta: por site, as buscas de imóveis e de venda direta e o detalhe de cada lote. Pausa de 0,5 s.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timedelta

import pandas as pd
import requests

from .comum import (RAIZ, Gravador, cidade_do_titulo, completar_pelo_texto, descobrir_por_marca, linha_vazia,
                    lote_de_teste, num_br)

PLATAFORMA = "hastapublica"
SITES_PLATAFORMA = RAIZ / "dados" / "hastapublica_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 0.5
MAX_PAGINAS = 200
MARCA = re.compile(r"favicon_hastapublica|cdnhp/", re.I)
CDN = "https://s3-sa-east-1.amazonaws.com/cdnhp/content/"


class Sessao:
    def __init__(self, origin: str):
        self.origin = origin.rstrip("/")
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA, "Accept": "application/json"})

    def api(self, caminho: str, tentativas: int = 4):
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


def descobrir(dominios: list[str] | None = None) -> pd.DataFrame:
    return descobrir_por_marca(MARCA, SITES_PLATAFORMA, PLATAFORMA, dominios)


def _num(v) -> float | None:
    if v in (None, ""):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        x = num_br(str(v))
    return x if x else None


def _data(v: str | None) -> str | None:
    """'2026-12-16T17:00:00.000Z' (UTC) -> '2026-12-16T14:00:00' (horário de Brasília)."""
    if not v:
        return None
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo:
        d = (d - timedelta(hours=3)).replace(tzinfo=None)
    return d.isoformat(timespec="seconds")


def linha_do_lote(d: dict, item: dict, leilao: dict, fotos: list, arquivos: list, site: dict) -> dict:
    origin = site["origin"].rstrip("/")
    lote_id = d.get("id") or item.get("id")
    lei = d.get("id_leilao") or item.get("id_leilao")
    datas = {n: _data(d.get(f"dt_encerramento_praca{n}") or d.get("dt_fim" if n == 1 else f"dt_fim{n}")) for n in (1, 2, 3)}
    datas = {n: v for n, v in datas.items() if v}
    valores = {n: _num(d.get(f"valor_praca{n}") or d.get("valor_minimo" if n == 1 else f"valor_minimo{n}")) for n in (1, 2, 3)}
    praca = d.get("id_praca")
    try:
        praca = int(praca) if praca else None
    except (TypeError, ValueError):
        praca = None
    tipo_leilao = leilao.get("id_tipo_leilao") or d.get("id_tipo_leilao")
    venda_direta = str(d.get("id_tipo_local") or item.get("id_tipo_local")) == "5" or \
        re.search(r"venda direta", str(leilao.get("titulo") or ""), re.I) is not None
    mapa = d.get("mapa") or {}
    parcela = d.get("parcela_permite")
    entrada = _num(d.get("entrada_percentual"))
    link = item.get("link") or f"{origin}/lote/{lote_id}"
    editais = [f"{origin}/api/leiloes/edital?arquivo={d['edital1']}"] if d.get("edital1") else []
    editais += [f"{origin}/api/leiloes/edital?arquivo={leilao[k]}" for k in ("edital2", "edital3") if leilao.get(k)]
    anexos = [(a.get("descricao") or "anexo", CDN + a["arquivo"]) for a in arquivos if a.get("arquivo")]
    matriculas = [u for n, u in anexos if "matr" in n.lower()]
    outros = [u for n, u in anexos if u not in matriculas]
    urls_fotos = [CDN + f["arquivo"] for f in fotos if f.get("arquivo")] or ([CDN + item["foto"]] if item.get("foto") else [])
    descricao = d.get("descricao_longa") or None
    titulo = d.get("titulo") or item.get("titulo")

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": str(lote_id), "numero_lote": str(d.get("lote") or item.get("lote") or "") or None,
        "url_lote": link, "leilao_id": str(lei) if lei else None, "url_leilao": f"{origin}/leilao/{lei}" if lei else None,
        "leilao_titulo": d.get("leilao_titulo") or item.get("leilao_titulo"),
        "judicial": True if str(tipo_leilao) == "1" else (False if tipo_leilao else None),
        "venda_direta": venda_direta or None, "modalidade": "Venda Direta" if venda_direta else None,
        "status_leilao": d.get("leilao_status_leilao") or item.get("status_leilao"),
        "status_lote": d.get("status_lote") or item.get("status_lote"), "praca_atual": praca,
        "data_abertura_lances": _data(d.get("dt_inicio")),
        "data_1_praca": datas.get(1), "data_2_praca": datas.get(2), "data_3_praca": datas.get(3),
        "data_encerramento": _data(d.get("dt_finalizacao") or item.get("dt_finalizacao")) or (datas[max(datas)] if datas else None),
        "valor_avaliacao": _num(d.get("valor_avaliacao") or item.get("valor_avaliacao")),
        "lance_inicial_1": valores.get(1), "lance_inicial_2": valores.get(2), "lance_inicial_3": valores.get(3),
        "lance_inicial_atual": _num(d.get("valor_venda") or d.get("valor_mesa_exibicao") or item.get("valor_inicial")),
        "maior_lance": _num(d.get("melhor_lance_mesa")),
        "incremento": _num(d.get(f"incremento_praca{praca}") if praca else None) or _num(d.get("incremento_praca1")),
        "comissao_pct": _num(d.get("comissao")),
        "aceita_parcelamento": True if str(parcela) == "1" else None,
        "entrada_min_pct": entrada,
        "qtd_lances": _num(d.get("total_lances")), "visitas": _num(d.get("visitas")),
        "habilitados": _num(d.get("total_habilitados")),
        "aceita_proposta": True if _num(d.get("total_propostas")) or str(d.get("propostas_visiveis")) == "1" else None,
        "categoria": " / ".join(x for x in (d.get("categoria"), d.get("sub_categoria")) if x) or None,
        "tipo_imovel": d.get("sub_categoria"),
        "titulo": titulo, "descricao": descricao,
        "cidade": d.get("cidade") or item.get("cidade"), "uf": d.get("estado_sigla") or item.get("sigla"),
        "comarca": d.get("comarca"), "processo": d.get("processo"),
        "exequente": d.get("autor"), "executado": d.get("nome_reu"),
        "comitente": (d.get("comitente_exibicao") or item.get("comitente") or "").strip() or None,
        "valor_debitos": _num(d.get("divida_processo")),
        "onus_texto": d.get("onus") or None,
        "endereco": (d.get("local_deposito") or "").strip(" -") or None,
        "latitude": _num(mapa.get("lat")), "longitude": _num(mapa.get("lon")),
        "fotos": " | ".join(urls_fotos) or None, "qtd_fotos": len(urls_fotos),
        "url_edital": " | ".join(editais) or None,
        "url_matricula": " | ".join(matriculas) or None, "outros_documentos": " | ".join(outros) or None,
        "json_original": json.dumps({"lote": d, "busca": item, "leilao": leilao, "fotos": fotos, "arquivos": arquivos},
                                    ensure_ascii=False, default=str),
        "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    completar_pelo_texto(linha, titulo, descricao, d.get("onus"))
    if d.get("onus") and linha.get("onus") is None:
        linha["onus"] = True
    return linha


def item_aberto(item: dict, hoje: str | None = None) -> bool:
    """Busca: fica de fora o que já encerrou (status_efetivo 'encerrado', leilão encerrado ou data passada)."""
    if re.search(r"encerr|vendid|arrematad|cancel|suspens|retirad", f"{item.get('status_efetivo')} {item.get('status_leilao')} "
                 f"{item.get('status_lote')}", re.I):
        return False
    d = _data(item.get("dt_finalizacao"))
    return not d or d >= (hoje or date.today().isoformat())


def e_imovel(d: dict) -> bool:
    return bool(re.search(r"im[óo]ve", f"{d.get('categoria')} {d.get('id_raiz') == 2 and 'imóveis' or ''}", re.I))


class HastaPublicaColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print("[hastapublica] --incluir-encerrados não implementado: coleta só os abertos", flush=True)
        self.escopo = "abertos"

    def _busca(self, sessao: Sessao, chip: str) -> list[dict]:
        itens = []
        for pg in range(1, MAX_PAGINAS + 1):
            j = sessao.api(f"busca?chip={chip}&page={pg}")
            itens += j.get("data") or []
            if pg >= int((j.get("meta") or {}).get("totalPages") or 1):
                break
            time.sleep(PAUSA)
        return itens

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        itens = {}
        for chip in ("imoveis", "venda-direta"):
            for it in self._busca(sessao, chip):
                itens.setdefault(it["id"], dict(it, _chip=chip))
        abertos = [it for it in itens.values() if item_aberto(it) and not lote_de_teste(it.get("titulo"))]
        linhas, leiloes = [], {}
        for it in abertos:
            time.sleep(PAUSA)
            d = sessao.api(f"lotes/{it['id']}").get("data") or {}
            if not d or not e_imovel(d):
                continue
            lei = d.get("id_leilao") or it.get("id_leilao")
            if lei and lei not in leiloes:
                time.sleep(PAUSA)
                leiloes[lei] = sessao.api(f"leiloes/{lei}").get("data") or {}
            time.sleep(PAUSA)
            fotos = sessao.api(f"lotes/{it['id']}/fotos").get("data") or []
            time.sleep(PAUSA)
            arquivos = sessao.api(f"lotes/{it['id']}/arquivos").get("data") or []
            linhas.append(dict(linha_do_lote(d, it, leiloes.get(lei) or {}, fotos, arquivos, site), escopo_coleta=self.escopo))
        print(f"    {len(itens)} itens nas buscas ({len(abertos)} abertos); {len(linhas)} imóveis", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
