"""
Mercado Bomvalor (mercado.bomvalor.com.br) e os sites de leiloeiros que são vitrines dele.

Como funciona
-------------
Vários sites da lista ("Desenvolvido por Bomvalor": americaleiloes, corleiloes, leiloei...) mostram o
MESMO catálogo do Mercado Bomvalor, que junta leiloeiros e vendedores (bancos, seguradoras, empresas,
tribunais). Por isso o catálogo é lido UMA vez, como um só site (mercado.bomvalor.com.br); a coluna
"espelhos" de dados/bomvalor_sites.csv guarda os domínios da lista que mostram o mesmo catálogo.

    /busca/segmento/imoveis?perPage=30&page=N     cartões dos lotes de imóvel (HTML; link e data-id)
    /imoveis/<tipo>/<slug>-<id>                   página do lote: o JSON completo está em
                                                  "sharedData = { ... lote: {...} }" (valores, praças,
                                                  leilão, endereço com coordenadas, campos do imóvel,
                                                  fotos, anexos)
Cada praça é um lote com id próprio (1ª praça = 141205, 2ª = 141206): fica uma linha por bem, com o id da
1ª praça. A avaliação não vem em campo (às vezes está na descrição).

1. --descobrir: acha os sites com a marca Bomvalor e grava UMA linha (o catálogo) com os espelhos.
2. Coleta: lista + página de cada lote. Pausa de 0,5 s entre pedidos (as páginas têm ~700 KB).
"""
from __future__ import annotations

import html as html_lib
import json
import re
import time
from datetime import datetime

import pandas as pd
import requests

from .comum import (RAIZ, Gravador, cidade_do_titulo, descobrir_por_marca, completar_pelo_texto, limpar_html,
                    linha_vazia, lote_de_teste, rotulo_saiu, sem_pregao)

PLATAFORMA = "bomvalor"
SITES_PLATAFORMA = RAIZ / "dados" / "bomvalor_sites.csv"
ORIGIN = "https://mercado.bomvalor.com.br"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 0.5
MAX_PAGINAS = 200
MARCA = re.compile(r"Desenvolvido por Bomvalor|cartoriocomprova\.bomvalor\.com\.br", re.I)
_CNJ = re.compile(r"\b\d{7}-\d{2}\.\d{4}\.\d\.\d{2}\.\d{4}\b")
_MESES = {m: i for i, m in enumerate(["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov",
                                      "dez"], 1)}


# --- pedidos ---------------------------------------------------------------------------------

class Sessao:
    def __init__(self, origin: str = ORIGIN):
        self.origin = origin.rstrip("/")
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA, "X-Requested-With": "XMLHttpRequest"})

    def get(self, caminho: str, params: dict | None = None, tentativas: int = 4) -> str:
        """GET com novas tentativas (espera 5, 20, 60 s). 404 devolve ''."""
        url = caminho if caminho.startswith("http") else f"{self.origin}/{caminho.lstrip('/')}"
        erro = ""
        for t in range(tentativas):
            try:
                r = self.s.get(url, params=params, timeout=120)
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


# --- 1. descobrir os sites -------------------------------------------------------------------

def descobrir(dominios: list[str] | None = None) -> pd.DataFrame:
    """Uma linha só (o catálogo), com os sites da lista que o mostram em 'espelhos'."""
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as d:
        achados = descobrir_por_marca(MARCA, Path(d) / "x.csv", PLATAFORMA, dominios)
    if achados.empty:
        df = pd.DataFrame()
    else:
        juntar = lambda col: " | ".join(dict.fromkeys(x for v in achados[col] for x in str(v).split(" | ") if x))
        df = pd.DataFrame([{"dominio": "mercado.bomvalor.com.br", "origin": ORIGIN,
                            "leiloeiros": juntar("leiloeiros"), "estados": juntar("estados"),
                            "plataforma_pista": "bomvalor", "espelhos": " | ".join(achados["dominio"])}])
    df.to_csv(SITES_PLATAFORMA, index=False, encoding="utf-8")
    print(f"[{PLATAFORMA}] catálogo único; {len(achados)} sites da lista o mostram -> {SITES_PLATAFORMA}", flush=True)
    return df


# --- 2. um lote -> uma linha -----------------------------------------------------------------

def dados_do_lote(html: str) -> dict:
    """O objeto 'lote' de sharedData na página do lote ({} se não achar)."""
    i = html.find("sharedData = {")
    j = html.find("lote:", i) if i >= 0 else -1
    if j < 0:
        return {}
    try:
        v, _ = json.JSONDecoder().raw_decode(html, html.index("{", j))
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def _data_praca(p: dict) -> str | None:
    """dt '2027-02-03' + 'qua., 03 de fev. de 2027, 11:00' -> '2027-02-03T11:00:00'."""
    d = p.get("dt")
    if not d:
        return None
    m = re.search(r"(\d{1,2}):(\d{2})\s*$", p.get("dt_encerramento_display") or "")
    return f"{d[:10]}T{int(m.group(1)):02d}:{m.group(2)}:00" if m else f"{d[:10]}T00:00:00"


def _pos(v) -> float | None:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def _coord(v) -> float | None:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if v else None


def _txt(v) -> str | None:
    v = html_lib.unescape(str(v or "")).strip()
    return v or None


def _campos_imovel(lote: dict) -> dict:
    im = ((lote.get("vistoria") or {}).get("imovel") or {})
    out = {c.get("nm"): c.get("nm_value") for c in im.get("campos_adicionais") or [] if c.get("nm_value") not in (None, "")}
    out["bn_ocupado"] = im.get("bn_ocupado")
    out["nu_areatotal"] = im.get("nu_areatotal")
    return out


def linha_do_lote(lote: dict, site: dict, url: str, hoje: str | None = None) -> dict:
    lei = lote.get("leilao") or {}
    loc = ((lote.get("vistoria") or {}).get("localizacao") or {})
    coord = loc.get("pt_coordenadas") or {}
    titulo = _txt(lote.get("nm_titulo"))
    descricao = limpar_html(lote.get("nm_descricao"))
    pracas = sorted(lote.get("pracas") or [], key=lambda p: p.get("nu_praca") or 0)
    datas = [_data_praca(p) for p in pracas]
    lances = [_pos(p.get("vl_lanceinicial")) for p in pracas]
    hoje = hoje or datetime.now().isoformat(timespec="seconds")
    praca_atual = next((i for i, d in enumerate(datas, 1) if d and d >= hoje), None)
    vd = any(p.get("bn_vendadireta") for p in pracas) or bool(lei.get("bn_vendadireta"))
    rede = (lei.get("nm_segmento_rede") or "").lower()
    judicial = "judicial" in rede or bool(re.search(r"tribunal|justi[çc]a|judicial", lei.get("nm_statusleilao") or "", re.I))
    campos = _campos_imovel(lote)
    docs = {"url_edital": [], "url_matricula": [], "outros_documentos": []}
    for a in lote.get("anexos") or []:
        u, nome = a.get("nm_url"), (a.get("nm") or "").lower()
        if u:
            docs["url_matricula" if "matr" in nome else "url_edital" if "edital" in nome else "outros_documentos"].append(u)
    fotos = [f for f in lote.get("fotos") or [] if isinstance(f, str)]
    proc = _CNJ.search(descricao or "")
    endereco = _txt(loc.get("nm_endereco"))
    m_cep = re.search(r"\b(\d{5}-?\d{3})\b", endereco or "")

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": str(pracas[0]["lote_id"]) if pracas and pracas[0].get("lote_id") else str(lote.get("id")),
        "numero_lote": _txt(lote.get("nu_lote")), "url_lote": url,
        "url_leilao": f"{ORIGIN}/leilao/{lei['nm_slug']}" if lei.get("nm_slug") else None,
        "leilao_id": str(lote.get("leilao_id") or lei.get("id") or "") or None,
        "leilao_codigo": _txt(lei.get("nu_leilao")), "leilao_titulo": _txt(lei.get("nm_titulo")),
        "modalidade": _txt(lei.get("nm_statusleilao")), "judicial": judicial, "venda_direta": vd,
        "status_lote": _txt(lote.get("nm_statuslote")), "status_lote_codigo": lote.get("statuslote_id"),
        "status_leilao": _txt(lei.get("nm_statusmontagem")),
        "praca_atual": praca_atual,
        "data_1_praca": datas[0] if datas else None, "data_2_praca": datas[1] if len(datas) > 1 else None,
        "data_3_praca": datas[2] if len(datas) > 2 else None,
        "data_encerramento": next((d for d in reversed(datas) if d), None),
        "lance_inicial_1": lances[0] if lances else None, "lance_inicial_2": lances[1] if len(lances) > 1 else None,
        "lance_inicial_3": lances[2] if len(lances) > 2 else None,
        "lance_inicial_atual": (lances[praca_atual - 1] if praca_atual else None) or _pos(lote.get("vl_lanceinicial")),
        "incremento": _pos(lote.get("vl_incremento")), "maior_lance": _pos(lote.get("maior_lance")),
        "qtd_lances": int(lote.get("nu_total_lance") or 0), "visitas": lote.get("nu_visitas"),
        "aceita_parcelamento": bool(lote.get("bn_aceitelanceparceladolote")),
        "parcelas_max": int(float(lote.get("nu_limiteparcelaslote") or 0)) or None,
        "comissao_pct": _pos(lote.get("nu_comissaoarrematantelote")),
        "aceita_proposta": bool(lei.get("bn_envioproposta")) or any(p.get("bn_envioproposta") for p in pracas),
        "proposta_min_pct": _pos(lei.get("nu_percentualproposta")),
        "condicoes_pagamento": (f"Forma de pagamento: {_txt(lei['nm_formapagamento'])}"
                                if _txt(lei.get("nm_formapagamento")) else None),
        "categoria": "Imóveis", "tipo_imovel": _txt((lote.get("categoria") or {}).get("nm_categoria")),
        "titulo": titulo, "descricao": descricao,
        "uf": loc.get("nm_estado") or None, "cidade": loc.get("nm_cidade") or None, "bairro": loc.get("nm_bairro") or None,
        "cep": m_cep.group(1) if m_cep else None, "endereco": endereco,
        "latitude": _coord(coord.get("lat")), "longitude": _coord(coord.get("lon")),
        "ocupado": campos.get("bn_ocupado"),
        "processo": proc.group(0) if proc else None,
        "comitente": _txt((lote.get("rede") or {}).get("nm_redealias")) if not judicial else None,
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "json_original": json.dumps({k: v for k, v in lote.items() if k not in ("nm_descricao", "thumbs")},
                                    ensure_ascii=False, default=str),
        "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    linha.update({k: " | ".join(v) or None for k, v in docs.items()})
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    completar_pelo_texto(linha, titulo, descricao)
    # campos do cadastro do imóvel (colunas sem _texto)
    linha["area_total"] = _pos(campos.get("nu_area_total")) or _pos(campos.get("nu_areatotal"))
    linha["area_privativa"] = _pos(campos.get("nu_area_privativa"))
    for col, campo in (("quartos", "nu_quartos"), ("vagas", "nu_vaga_garagem"), ("banheiros", "nu_banheiros")):
        if _pos(campos.get(campo)):
            linha[col] = int(float(campos[campo]))
    return linha


def lote_aberto(linha: dict, hoje: str | None = None) -> bool:
    if rotulo_saiu(linha.get("status_lote"), linha.get("status_leilao")):
        return False
    if sem_pregao(linha):
        return True
    fim = linha.get("data_encerramento")
    return not fim or fim[:10] >= (hoje or datetime.now().isoformat())[:10]


# --- 3. coleta --------------------------------------------------------------------------------

class BomvalorColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print(f"[{PLATAFORMA}] o catálogo só lista lotes em andamento: coletando só os abertos", flush=True)
        self.escopo = "abertos"

    @staticmethod
    def listar(sessao: Sessao) -> dict[str, str]:
        """data-id -> link, de todas as páginas da busca de imóveis."""
        links, p = {}, 1
        while p <= MAX_PAGINAS:
            h = sessao.get("busca/segmento/imoveis", {"perPage": 30, "page": p})
            novos = {i: u for u, i in re.findall(r'<a href="(?:https?://[^/"]+)?(/imoveis/[^"]+)"[^>]*data-id="(\d+)"', h)
                     if i not in links}
            if not novos:
                break
            links.update(novos)
            p += 1
            time.sleep(PAUSA)
        return links

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site.get("origin") or ORIGIN)
        links = self.listar(sessao)
        print(f"    {len(links)} lotes de imóvel na busca", flush=True)
        linhas, vistos = [], set()
        for n, (lid, caminho) in enumerate(links.items(), 1):
            if lid in vistos:
                continue                                # outra praça de um bem já lido
            h = sessao.get(caminho)
            time.sleep(PAUSA)
            lote = dados_do_lote(h)
            if not lote:
                continue
            vistos.update(str(p.get("lote_id")) for p in lote.get("pracas") or [])
            vistos.add(lid)
            linha = linha_do_lote(lote, site, ORIGIN + caminho)
            if linha["lote_id"] in {x["lote_id"] for x in linhas} or lote_de_teste(linha["titulo"]):
                continue
            if not lote_aberto(linha):
                continue
            linhas.append(dict(linha, escopo_coleta=self.escopo))
            if n % 50 == 0:
                print(f"    {n}/{len(links)} lotes, {len(linhas)} imóveis", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        """Devolve 0 se o catálogo foi lido, 2 se falhou (rodar de novo tenta outra vez)."""
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
