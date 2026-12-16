"""
Sites de leiloeiros feitos com o mesmo sistema React + Supabase (allianceleiloes, argonetworkleiloes, bigleilao,
brameleiloes, dbmleiloes, omcleiloes, picellileiloes, polileiloes, shiokawaleiloes). Chamado aqui de "ares".

Como funciona
-------------
Cada site tem o seu banco Supabase em https://api.<site>/rest/v1/ (às vezes com outro final, ex. polileiloes.net).
A tela lê esse banco direto do navegador com a chave pública ("sb_publishable_..."), que vem no programa do site
(assets/index-*.js). O leitor faz o mesmo: abre a página inicial, acha o programa, tira dele o endereço do banco e a
chave, e lê a visão pública dos lotes com os mesmos filtros da tela:
    public_lots   status aberto/futuro; lote e leilão não escondidos (hidden); leilão aberto/futuro
                  + leilão (tipo Judicial/Extrajudicial/Venda Direta..., praças), praças do lote (valor de cada uma),
                  fotos, documentos (edital, matrícula), categoria/subcategoria, cidade/UF
O nome de quem deu o maior lance já vem mascarado ("***") pelo próprio site. Leilões de simulação ficam escondidos
(hidden) e, se não estiverem, saem pela regra comum de lote de teste.
Link do lote, como no site: /lote/<slug>; do leilão: /leilao/<slug>.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timedelta

import pandas as pd
import requests

from .comum import (RAIZ, Gravador, cidade_do_titulo, completar_pelo_texto, descobrir_por_marca, limpar_html,
                    linha_vazia, lote_de_teste, texto_de_imovel)
from .html_util import data_br

PLATAFORMA = "ares"
SITES_PLATAFORMA = RAIZ / "dados" / "ares_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 0.5
POR_PAGINA = 200
MARCA = re.compile(r"/assets/index-[\w-]+\.js", re.I)
ABERTOS = "(aberto,futuro)"
SELECAO = ("*,auctions!auction_id!inner(id,code,slug,title,subtitle,status,hidden,auction_type,closing_format,description,"
           "sellers(name),auction_phases(name,start_date,end_date,phase_order)),"
           "lot_phases(phase_name,start_date,end_date,initial_value,announced_value,phase_order),"
           "lot_images(image_url,display_order),lot_documents(title,file_url,document_type),"
           "categories(name),subcategories(name),cities(name),states(code)")


class Sessao:
    """Acha o banco e a chave pública no programa do site e lê as tabelas como a tela lê."""

    def __init__(self, origin: str):
        self.origin = origin.rstrip("/")
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA
        inicial = self._texto(self.origin + "/")
        programa = re.search(r'src="(/assets/index-[\w-]+\.js)"', inicial)
        if not programa:
            raise RuntimeError("programa do site não encontrado: o site pode ter mudado")
        js = self._texto(self.origin + programa.group(1))
        api, chave = re.search(r'https://[\w.-]+?(?=/rest/v1/)', js), re.search(r'sb_publishable_[\w-]+', js)
        if not api or not chave:
            raise RuntimeError("endereço do banco ou chave pública não encontrados no programa do site")
        self.api = api.group(0)
        self.s.headers["apikey"] = chave.group(0)

    def _texto(self, url: str) -> str:
        r = self.s.get(url, timeout=60)
        r.raise_for_status()
        return r.text

    def tabela(self, nome: str, params: dict, tentativas: int = 4) -> list[dict]:
        url, erro = f"{self.api}/rest/v1/{nome}", ""
        for t in range(tentativas):
            try:
                r = self.s.get(url, params=params, timeout=90)
                if r.status_code == 200:
                    return r.json()
                erro = f"HTTP {r.status_code}: {r.text[:150]}"
            except (requests.RequestException, ValueError) as e:
                erro = type(e).__name__
            if t < tentativas - 1:
                espera = (5, 20, 60)[t]
                print(f"    {url}: {erro}; nova tentativa em {espera} s", flush=True)
                time.sleep(espera)
        raise RuntimeError(f"{url}: {erro}")


def descobrir(dominios: list[str] | None = None) -> pd.DataFrame:
    return descobrir_por_marca(MARCA, SITES_PLATAFORMA, PLATAFORMA, dominios,
                               confirmar=lambda origin: bool(Sessao(origin).api))


def _num(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x > 0 else None


def _data(v: str | None) -> str | None:
    """'2027-01-08T17:46:00+00:00' (UTC) -> '2027-01-08T14:46:00' (horário de Brasília)."""
    if not v:
        return None
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo:
        d = (d - timedelta(hours=3)).replace(tzinfo=None)
    return d.isoformat(timespec="seconds")


def e_imovel(lote: dict) -> bool:
    """Pela categoria do site; sem categoria (ou "Outros"), pelo texto."""
    cat = (lote.get("categories") or {}).get("name") or ""
    if re.search(r"im[óo]ve", cat, re.I):
        return True
    sem_categoria = not cat.strip() or re.match(r"(?i)outr|divers", cat)
    return bool(sem_categoria) and texto_de_imovel(lote.get("title"), limpar_html(lote.get("description")))


def linha_do_lote(lote: dict, site: dict, hoje: str | None = None) -> dict:
    origin = site["origin"].rstrip("/")
    lei = lote.get("auctions") or {}
    fases = sorted(lote.get("lot_phases") or [], key=lambda f: f.get("phase_order") or 0)
    if not fases:                                     # sem praças próprias: as do leilão
        fases = sorted(lei.get("auction_phases") or [], key=lambda f: f.get("phase_order") or 0)
    ini = {f.get("phase_order") or i: _data(f.get("start_date")) for i, f in enumerate(fases, 1)}
    fim = {f.get("phase_order") or i: _data(f.get("end_date")) for i, f in enumerate(fases, 1)}
    val = {f.get("phase_order") or i: _num(f.get("initial_value")) or _num(f.get("announced_value")) for i, f in enumerate(fases, 1)}
    atual = lote.get("active_phase_order")
    tipo = lei.get("auction_type") or None
    docs = [(d.get("document_type") or d.get("title") or "", d.get("file_url")) for d in lote.get("lot_documents") or [] if d.get("file_url")]
    edital = [u for t, u in docs if re.search(r"edital", t, re.I)]
    matricula = [u for t, u in docs if re.search(r"matr", t, re.I)]
    outros = [u for _, u in docs if u not in edital[:1] + matricula[:1]]
    fotos = [f["image_url"] for f in sorted(lote.get("lot_images") or [], key=lambda f: f.get("display_order") or 0) if f.get("image_url")]
    if not fotos and lote.get("featured_image_url"):
        fotos = [lote["featured_image_url"]]
    descricao = limpar_html(lote.get("description")) or None
    nota = limpar_html(lote.get("note_description")) or None
    titulo = lote.get("title")
    maior = _num(lote.get("highest_bid_value"))
    slug = lote.get("slug") or lote.get("id")

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": str(lote.get("id")), "numero_lote": str(lote.get("lot_number") or "") or None,
        "url_lote": f"{origin}/lote/{slug}",
        "leilao_id": lei.get("id"), "leilao_codigo": lei.get("code"),
        "url_leilao": f"{origin}/leilao/{lei.get('slug') or lei.get('id')}" if lei else None,
        "leilao_titulo": " - ".join(x for x in (lei.get("title"), lei.get("subtitle")) if x) or None,
        "modalidade": tipo, "judicial": tipo == "Judicial" if tipo in ("Judicial", "Extrajudicial") else None,
        "venda_direta": True if tipo and re.search(r"venda direta", tipo, re.I) else None,
        "status_lote": lote.get("status"), "status_leilao": lei.get("status"),
        "praca_atual": atual if atual in fim else None,
        "data_1_praca": fim.get(1), "data_2_praca": fim.get(2), "data_3_praca": fim.get(3),
        "data_abertura_lances": ini.get(min(ini)) if ini else None,
        "data_encerramento": max((d for d in fim.values() if d), default=None),
        "data_publicacao": data_br(lote.get("edital_publication_date")),
        "valor_avaliacao": _num(lote.get("evaluation_value")),
        "lance_inicial_1": val.get(1), "lance_inicial_2": val.get(2), "lance_inicial_3": val.get(3),
        "lance_inicial_atual": val.get(atual) if atual else next((v for v in val.values() if v), None),
        "maior_lance": maior, "qtd_lances": lote.get("bid_count"), "incremento": _num(lote.get("bid_increment")),
        "comissao_pct": _num(lote.get("commission_percentage")), "visitas": lote.get("click_count"),
        "aceita_parcelamento": bool(lote.get("allows_installment")),
        "parcelas_max": lote.get("max_installments") if lote.get("allows_installment") else None,
        "entrada_min_pct": _num(lote.get("min_installment_percentage")) if lote.get("allows_installment") else None,
        "aceita_proposta": True if lote.get("accepts_proposals") else None,
        "categoria": " / ".join(x for x in ((lote.get("categories") or {}).get("name"), (lote.get("subcategories") or {}).get("name")) if x) or None,
        "tipo_imovel": (lote.get("subcategories") or {}).get("name"),
        "titulo": titulo, "descricao": "\n".join(x for x in (descricao, nota) if x) or None,
        "cidade": (lote.get("cities") or {}).get("name"), "uf": (lote.get("states") or {}).get("code"),
        "endereco": (lote.get("address") or "").strip() or None,
        "latitude": lote.get("latitude"), "longitude": lote.get("longitude"),
        "processo": (lote.get("judicial_process_number") or "").strip() or None,
        "vara": (lote.get("judicial_court") or "").strip() or None,
        "exequente": (lote.get("judicial_plaintiff") or "").strip() or None,
        "executado": (lote.get("judicial_defendant") or "").strip() or None,
        "comitente": ((lei.get("sellers") or {}).get("name") or "").strip() or None,
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "url_edital": edital[0] if edital else None, "url_matricula": matricula[0] if matricula else None,
        "outros_documentos": " | ".join(outros) or None,
        "json_original": json.dumps(lote, ensure_ascii=False, default=str),
        "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    completar_pelo_texto(linha, titulo, linha["descricao"])
    return linha


def lote_aberto(linha: dict, hoje: str | None = None) -> bool:
    d = linha.get("data_encerramento")
    return not d or d >= (hoje or date.today().isoformat())


class AresColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print("[ares] --incluir-encerrados não implementado: coleta só os abertos", flush=True)
        self.escopo = "abertos"

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        lotes, n = [], 0
        while True:
            time.sleep(PAUSA)
            pagina = sessao.tabela("public_lots", {
                "select": SELECAO, "status": f"in.{ABERTOS}", "auctions.status": f"in.{ABERTOS}",
                "auctions.hidden": "not.is.true", "or": "(hidden.is.null,hidden.eq.false)",
                "order": "created_at.desc", "limit": POR_PAGINA, "offset": n})
            lotes += pagina
            if len(pagina) < POR_PAGINA:
                break
            n += POR_PAGINA
        linhas = []
        for lote in lotes:
            lei = lote.get("auctions") or {}
            if not e_imovel(lote) or any(lote_de_teste(x) for x in (lote.get("title"), lei.get("title"))):
                continue
            linha = linha_do_lote(lote, site)
            if lote_aberto(linha):
                linhas.append(dict(linha, escopo_coleta=self.escopo))
        print(f"    {len(lotes)} lotes abertos no site; {len(linhas)} imóveis", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
