"""
Sites de leiloeiros feitos na plataforma Asta (Angular; arquivos em .../b/astavero/...).

Como funciona
-------------
A página é montada no navegador; os dados vêm de uma API JSON no próprio site:
    POST /app/home   {}                                  dados do site (licenciado, leiloeiro, "dom")
    POST /app/lotes  {"botao": "ABERTOS", "categoria": "Imóveis"[, "sub": S]}
                                                         TODOS os lotes do botão numa resposta (sem páginas):
                                                         nome, local, valor, avaliação, status, praça, data,
                                                         vara/comitente, origem (Extra/Estadual/Federal/Trabalho)
                     botões: ABERTOS, VENDA DIRETA, FECHADOS (encerrados)
    POST /app/pregao/lote {"id": lote}                   lote completo: valores (avaliação, 1ª..4ª praça,
                                                         comissão, incremento), processo, vara, exequente,
                                                         executado, endereço, descrição, anexos (fotos e PDFs)
    POST /app/pregao/init {"id": leilao}                 leilão: datas das praças (d1..d5), edital
Link do lote: /pregao/<leilao>/<lote>.

O tipo do imóvel não vem no lote: sai do filtro "sub" (subcategorias da resposta). O filtro acha por
trecho do nome ("Apartamento" também traz "Apartamento e Vaga"), então os nomes mais longos vão primeiro.
As datas da API são UTC: gravadas em hora de Brasília, como nas outras plataformas.

1. --descobrir: página Angular (<app-root>) cujo /app/home responde com o "licenciado".
   Resultado: dados/asta_sites.csv.
2. Coleta: por site, os imóveis de ABERTOS + VENDA DIRETA (+ FECHADOS com --incluir-encerrados).
   Pausa de 0,5 s entre pedidos.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import time
from datetime import datetime, timedelta

import requests

from .comum import (RAIZ, Gravador, cidade_do_titulo, descobrir_por_marca, completar_pelo_texto, limpar_html,
                    linha_vazia, lote_de_teste, rotulo_saiu, sem_pregao)

PLATAFORMA = "asta"
SITES_PLATAFORMA = RAIZ / "dados" / "asta_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 0.5
MARCA = re.compile(r"<app-root></app-root>", re.I)
CATEGORIA = "Imóveis"
JUDICIAL = {"Estadual": True, "Federal": True, "Trabalho": True, "Extra": False}


# --- pedidos ---------------------------------------------------------------------------------

class Sessao:
    def __init__(self, origin: str):
        self.origin = origin.rstrip("/")
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA

    def post(self, caminho: str, corpo: dict, tentativas: int = 4) -> dict:
        """POST JSON com novas tentativas (espera 5, 20, 60 s)."""
        url = f"{self.origin}/{caminho.lstrip('/')}"
        erro = ""
        for t in range(tentativas):
            try:
                r = self.s.post(url, json=corpo, timeout=120)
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

def _e_asta(origin: str) -> bool:
    try:
        j = requests.post(origin + "/app/home", json={}, headers={"User-Agent": UA}, timeout=30).json()
        return bool(j.get("home", {}).get("licenciado") is not None and j.get("dom"))
    except (requests.RequestException, ValueError, AttributeError):
        return False


def descobrir(dominios: list[str] | None = None):
    return descobrir_por_marca(MARCA, SITES_PLATAFORMA, PLATAFORMA, dominios, confirmar=_e_asta)


# --- 2. um lote -> uma linha -----------------------------------------------------------------

def _data(v: str | None) -> str | None:
    """'2026-12-11T17:30:00.000Z' (UTC) -> '2026-12-11T14:30:00' (Brasília, UTC-3)."""
    m = re.match(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})", v or "")
    if not m:
        return None
    return (datetime.fromisoformat(m.group(1)) - timedelta(hours=3)).isoformat()


def _pos(v) -> float | None:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return round(v, 2) if v > 0 else None


def _txt(v: str | None) -> str | None:
    v = html_lib.unescape(v or "").strip()
    return v or None


def anexos(lista: list[dict] | None) -> dict:
    """Fotos (imagens públicas) e PDFs separados por nome."""
    out = {"fotos": [], "url_edital": [], "url_matricula": [], "outros_documentos": []}
    for a in lista or []:
        url = a.get("url")
        if not url or a.get("private"):
            continue
        nome = (a.get("arquivo") or "").lower()
        if (a.get("type") or "").startswith("image/") or re.search(r"\.(jpe?g|png|webp|gif)$", nome):
            out["fotos"].append(url)
        elif "matr" in nome:
            out["url_matricula"].append(url)
        elif "edital" in nome:
            out["url_edital"].append(url)
        else:
            out["outros_documentos"].append(url)
    return out


def linha_do_lote(item: dict, det: dict | None, lei: dict | None, site: dict, tipo: str | None = None,
                  venda_direta: bool = False, hoje: str | None = None) -> dict:
    """item = lote da lista (/app/lotes); det = /app/pregao/lote["lote"]; lei = /app/pregao/init["leilao"]."""
    origin = site["origin"].rstrip("/")
    det, lei = det or {}, lei or {}
    v, p, d = det.get("v") or {}, det.get("p") or {}, det.get("d") or {}
    titulo = _txt(det.get("nome") or item.get("nome"))
    descricao = limpar_html(det.get("detalhada"))
    dl = lei.get("datas") or {}
    datas = [_data(dl.get(f"d{i}")) for i in range(1, 4)]
    lances = [_pos(v.get(k)) for k in ("primeira", "segunda", "terceira")]
    hoje = hoje or datetime.now().isoformat(timespec="seconds")
    praca_atual = next((i for i, x in enumerate(datas, 1) if x and x >= hoje), None)
    lance_atual = (lances[praca_atual - 1] if praca_atual and lances[praca_atual - 1] else None) or _pos(item.get("valor"))
    origem = item.get("origem") or lei.get("origem")
    vd = venda_direta or bool(_pos(v.get("vendadir")) or _pos(p.get("vdireta")))
    docs = anexos(det.get("anexos"))
    docs_leilao = anexos(lei.get("anexos"))
    fotos = docs["fotos"] or ([item["image"]] if item.get("image") else [])
    cidade, uf = d.get("cidade") or None, d.get("uf") or None
    if not cidade and item.get("local") and " - " in item["local"]:
        cidade, uf = (x.strip() for x in item["local"].rsplit(" - ", 1))
    lat, lon = (d.get("lat"), d.get("lng")) if d.get("lat") and d.get("lng") else (None, None)
    lances_feitos = [_pos(x.get("valor") or x.get("v")) for x in det.get("l") or [] if isinstance(x, dict)]

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": item["id"], "numero_lote": item.get("lote") or det.get("lote"),
        "url_lote": item.get("url") or f"{origin}/pregao/{item['leilao']}/{item['id']}",
        "url_leilao": f"{origin}/pregao/{item['leilao']}",
        "leilao_id": item.get("leilao"),
        "modalidade": "Venda Direta" if vd else ("Judicial" if JUDICIAL.get(origem) else
                                               "Extrajudicial" if origem == "Extra" else origem),
        "judicial": JUDICIAL.get(origem), "venda_direta": vd,
        "status_lote": item.get("status") or det.get("status"), "status_leilao": lei.get("status"),
        "praca_atual": praca_atual,
        "data_1_praca": datas[0], "data_2_praca": datas[1], "data_3_praca": datas[2],
        "data_encerramento": _data(item.get("data")) or next((x for x in reversed(datas) if x), None),
        "valor_avaliacao": _pos(v.get("avaliacao")) or _pos(item.get("avaliacao")),
        "lance_inicial_1": lances[0], "lance_inicial_2": lances[1], "lance_inicial_3": lances[2],
        "lance_inicial_atual": lance_atual,
        "incremento": _pos(v.get("incremento")), "comissao_pct": _pos(v.get("comissao")),
        "aceita_parcelamento": True if v.get("aprazo") else None,
        "data_publicacao": _data((det.get("datas") or {}).get("entrada")),   # "a prazo" marcado no lote
        "qtd_lances": len(det.get("l") or []), "maior_lance": max((x for x in lances_feitos if x), default=None),
        "visitas": det.get("visitas"),
        "categoria": CATEGORIA, "tipo_imovel": tipo, "titulo": titulo, "descricao": descricao,
        "observacao": _txt((det.get("q") or {}).get("msg")),
        "uf": uf, "cidade": cidade, "bairro": d.get("bairro") or None, "cep": d.get("cep") or None,
        "endereco": _txt(d.get("endereco")),
        "latitude": lat, "longitude": lon,
        "permite_visita": {"sim": True, "não": False, "nao": False}.get(str(d.get("visita") or "").strip().lower()),
        "processo": p.get("processo") or None,
        "exequente": _txt(p.get("credor")), "executado": _txt(p.get("devedor")),
        "vara": _txt(p.get("vara") or item.get("vara")) if JUDICIAL.get(origem) else None,
        "comitente": _txt(p.get("vara") or item.get("vara")) if origem == "Extra" else None,
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "url_edital": " | ".join(docs["url_edital"] + docs_leilao["url_edital"]) or None,
        "url_matricula": " | ".join(docs["url_matricula"] + docs_leilao["url_matricula"]) or None,
        "outros_documentos": " | ".join(docs["outros_documentos"] + docs_leilao["outros_documentos"]) or None,
        "json_original": json.dumps({"item": item, "lote": {k: x for k, x in det.items() if k != "detalhada"},
                                     "leilao": lei}, ensure_ascii=False, default=str),
        "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    completar_pelo_texto(linha, titulo, descricao)
    return linha


def lote_aberto(linha: dict, hoje: str | None = None) -> bool:
    """Não saiu (retirado, vendido...) e ainda tem data por vir (venda direta vale sempre)."""
    if rotulo_saiu(linha.get("status_lote")):
        return False
    if sem_pregao(linha):
        return True
    datas = [linha.get(c) for c in ("data_1_praca", "data_2_praca", "data_3_praca", "data_encerramento") if linha.get(c)]
    return not datas or max(datas) >= (hoje or datetime.now().isoformat(timespec="seconds"))


# --- 3. coleta --------------------------------------------------------------------------------

class AstaColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        self.incluir_encerrados = incluir_encerrados
        self.escopo = "todos" if incluir_encerrados else "abertos"

    @staticmethod
    def _tipos(sessao: Sessao, botao: str, subs: list[str]) -> dict[str, str]:
        """id do lote -> subcategoria. Nomes mais longos primeiro (o filtro acha por trecho)."""
        tipo = {}
        for s in sorted({x.strip() for x in subs if x and x.strip()}, key=len, reverse=True):
            j = sessao.post("app/lotes", {"botao": botao, "categoria": CATEGORIA, "sub": s})
            for lote in j.get("lotes") or []:
                tipo.setdefault(lote["id"], s)
            time.sleep(PAUSA)
        return tipo

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        botoes = ["ABERTOS", "VENDA DIRETA"] + (["FECHADOS"] if self.incluir_encerrados else [])
        itens, tipos, vd = {}, {}, set()
        for b in botoes:
            j = sessao.post("app/lotes", {"botao": b, "categoria": CATEGORIA})
            time.sleep(PAUSA)
            lotes = j.get("lotes") or []
            if not lotes:
                continue
            for lote in lotes:
                itens.setdefault(lote["id"], lote)
                if b == "VENDA DIRETA":
                    vd.add(lote["id"])
            cat = next((c for c in j.get("categorias") or [] if c.get("cat") == CATEGORIA), {})
            for k, s in self._tipos(sessao, b, [x.get("sub") for x in cat.get("sub") or []]).items():
                tipos.setdefault(k, s)
        leiloes, linhas = {}, []
        for n, item in enumerate(itens.values(), 1):
            if rotulo_saiu(item.get("status")) and not self.incluir_encerrados:
                continue                                     # retirado/vendido: nem abre
            if item["leilao"] not in leiloes:
                try:
                    leiloes[item["leilao"]] = sessao.post("app/pregao/init", {"id": item["leilao"]}).get("leilao") or {}
                except RuntimeError as e:
                    print(f"    leilão {item['leilao']}: {e}", flush=True)
                    leiloes[item["leilao"]] = {}
                time.sleep(PAUSA)
            det = sessao.post("app/pregao/lote", {"id": item["id"], "cadastro": ""}).get("lote") or {}
            time.sleep(PAUSA)
            linha = linha_do_lote(item, det, leiloes[item["leilao"]], site, tipos.get(item["id"]), item["id"] in vd)
            if lote_de_teste(linha["titulo"]):
                continue
            if not self.incluir_encerrados and not lote_aberto(linha):
                continue
            linhas.append(dict(linha, escopo_coleta=self.escopo))
            if n % 200 == 0:
                print(f"    {n}/{len(itens)} lotes lidos, {len(linhas)} imóveis", flush=True)
        print(f"    {len(itens)} lotes de imóvel na lista ({len(vd)} em venda direta), {len(leiloes)} leilões, "
              f"{len(linhas)} gravados", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        """Devolve 0 se todos os sites foram, 2 se algum falhou (rodar de novo tenta outra vez)."""
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
