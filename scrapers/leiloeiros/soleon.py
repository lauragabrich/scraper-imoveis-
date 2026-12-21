"""
Sites de leiloeiros feitos pela SOLEON (rodapé "Tecnologia SOLEON"; arquivos no CDN d1mdxpzu4pgcoh).

Como funciona
-------------
Não há API: tudo sai das páginas HTML de cada site.
    /lotes/imovel?page=N                  imóveis dos leilões atuais (30 por página); cada cartão
                                          tem o id do lote e a situação (label_lote)
    /lotes/imovel?categoria_id=C&page=N   o mesmo, só de um subtipo (Apartamento, Casa, Terreno...):
                                          é assim que sai o tipo do imóvel
    /item/<id>/detalhes                   página do lote: praças, valores, documentos, fotos,
                                          descrição, processo, partes, endereço com bairro e CEP
    /leiloes/encerrados?page=N            leilões encerrados (só com --incluir-encerrados)
    /leilao/<id>/lotes?page=N             lotes de um leilão (todos os tipos; imóvel = a página do lote
                                          tem o quadro "Localização do Imóvel")

A lista de imóveis só traz leilões atuais; lá aparecem também alguns lotes "Cancelado", "Sustado",
"Vendido", "Sem Licitante", que a coleta padrão (só abertos) deixa de fora.

1. --descobrir: abre a página inicial de cada domínio de dados/leiloeiros_sites.csv e reconhece a
   plataforma pelo rodapé SOLEON. Resultado: dados/soleon_sites.csv (o endereço é o final, depois
   de redirecionamentos; dois domínios que caem no mesmo site contam uma vez).
2. Coleta: por site, a lista de imóveis (e os subtipos), depois a página de cada imóvel aberto.
   Pausa de 0,5 s entre pedidos. Um Parquet por site (comum.Gravador).

Cloudflare (dez/2026): a maioria dos sites passou a responder 403 "Just a moment..." a requests e a
curl_cffi. Cada site é tentado primeiro com requests; se vier o desafio, o resto do site é lido por um
Chrome de verdade (navegador.py): ele resolve o desafio na 1ª página (~7 s) e as seguintes são fetch()
de dentro da página (~1 s). Um só navegador para a coleta inteira, aberto só se algum site pedir.
Precisa do Google Chrome (ou Edge) instalado e de tela: a janela aparece durante a coleta.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date, datetime
from urllib.parse import urlencode, urlsplit

import pandas as pd
import requests

from .comum import (RAIZ, Gravador, cidade_do_titulo, completar_pelo_texto, texto_da_pagina, ler_sites, limpar_html, linha_vazia,
                    lote_de_teste, num_br, rotulo_saiu, sem_pregao)
from .navegador import Navegador, eh_desafio

PLATAFORMA = "soleon"
SITES_PLATAFORMA = RAIZ / "dados" / "soleon_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 0.5
MAX_PAGINAS = 500
MARCA = re.compile(r"Tecnologia\s*(?:<[^>]+>\s*)*SOLEON|soleon\.com\.br|content=\"SOLEON", re.I)

# Situações do cartão/página (classe do label_lote) que querem dizer "lote já saiu".
SAIU_CLASSES = {"cancelado", "sustado", "vendido", "sem_licitante", "fechado_lance", "arrematado", "encerrado",
                "retirado", "suspenso", "prejudicado"}


# --- pedidos ---------------------------------------------------------------------------------

class Sessao:
    """GET de um site: requests; se o site responder com o desafio do Cloudflare, passa a usar o
    navegador (navegador() devolve o Navegador compartilhado, aberto na primeira vez)."""

    def __init__(self, origin: str, navegador=None):
        self.origin = origin.rstrip("/")
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA
        self._navegador = navegador
        self.nav: Navegador | None = None

    def _pedir(self, url: str, params: dict | None) -> tuple[int, str]:
        if self.nav:
            if params:
                url += ("&" if "?" in url else "?") + urlencode(params)
            return self.nav.get(url)
        r = self.s.get(url, params=params, timeout=60)
        if eh_desafio(r.status_code, r.text) and self._navegador:
            print(f"    {self.origin}: desafio do Cloudflare; o site passa a ser lido pelo navegador", flush=True)
            self.nav = self._navegador()
            return self._pedir(url, params)
        return r.status_code, r.text

    def get(self, caminho: str, params: dict | None = None, tentativas: int = 4) -> str:
        """GET com novas tentativas (espera 5, 20, 60 s). 404 devolve ''."""
        url = caminho if caminho.startswith("http") else f"{self.origin}/{caminho.lstrip('/')}"
        erro = ""
        for t in range(tentativas):
            try:
                codigo, texto = self._pedir(url, params)
                if codigo == 200:
                    return texto
                if codigo == 404:
                    return ""
                erro = f"HTTP {codigo}"
            except Exception as e:              # requests, navegador (CDP, desafio que não passou)
                erro = f"{type(e).__name__}: {e}"[:200]
            if t < tentativas - 1:
                espera = (5, 20, 60)[t]
                print(f"    {url}: {erro}; nova tentativa em {espera} s", flush=True)
                time.sleep(espera)
        raise RuntimeError(f"{url}: {erro}")


# --- 1. descobrir os sites -------------------------------------------------------------------

def descobrir(dominios: list[str] | None = None) -> pd.DataFrame:
    sites = ler_sites()
    if dominios:
        sites = sites[sites["dominio"].isin(dominios)]
    achados, origens = [], set()
    nav = Navegador()                           # só abre se algum domínio vier com o desafio do Cloudflare
    try:
        _descobrir(sites, achados, origens, nav)
    finally:
        nav.fechar()
    df = pd.DataFrame(achados)
    df.to_csv(SITES_PLATAFORMA, index=False, encoding="utf-8")
    print(f"[{PLATAFORMA}] {len(df)} sites da plataforma -> {SITES_PLATAFORMA}", flush=True)
    return df


class _Resposta:
    def __init__(self, url: str, text: str):
        self.url, self.text = url, text


def _descobrir(sites: pd.DataFrame, achados: list, origens: set, nav: Navegador):
    for i, s in enumerate(sites.itertuples(), 1):
        d = s.dominio.strip().lower()
        if not d or "/" in d:
            continue
        base = d[4:] if d.startswith("www.") else d
        for url in (f"https://www.{base}/", f"https://{base}/"):
            try:
                r = requests.get(url, headers={"User-Agent": UA}, timeout=30)
                if eh_desafio(r.status_code, r.text):
                    _, html, final = nav.abrir(url)
                    r = _Resposta(final, html)
            except Exception:
                continue
            if MARCA.search(r.text) and "/lotes/" in r.text:
                partes = urlsplit(r.url)
                origin = f"{partes.scheme}://{partes.netloc}"
                if origin not in origens:
                    origens.add(origin)
                    achados.append({"dominio": d, "origin": origin, "leiloeiros": s.leiloeiros, "estados": s.estados,
                                    "plataforma_pista": s.plataforma_pista})
                    print(f"  [{i}/{len(sites)}] {d}: {origin}", flush=True)
                else:
                    print(f"  [{i}/{len(sites)}] {d}: mesmo site que {origin} (fica de fora)", flush=True)
                break
            if r.text:
                break                       # respondeu e não é da plataforma: não testa a outra forma
        if i % 100 == 0:
            print(f"  ... {i}/{len(sites)} domínios testados, {len(achados)} da plataforma", flush=True)


# --- 2. listas ---------------------------------------------------------------------------------

def cartoes(html: str) -> list[dict]:
    """Cartões de uma página de lista: id do lote e situação."""
    out = []
    for bloco in re.split(r'<div class="lote\b', html)[1:]:
        m = re.search(r"/item/(\d+)/detalhes", bloco)
        if not m:
            continue
        st = re.search(r'label_lote\s+([\w-]*)"\s*>\s*([^<]*)', bloco)
        out.append({"id": m.group(1), "status_classe": st.group(1) if st else None,
                    "status": st.group(2).strip() if st else None})
    return out


def subtipos(html: str) -> list[tuple[str, str]]:
    """Opções do campo Categoria da busca de imóveis: [(id, nome)], os grupos ("IMÓVEIS") antes dos
    subtipos ("-- Apartamento"), para o subtipo ficar por último quando o lote está nos dois."""
    m = re.search(r'<select[^>]*name="categoria_id"[^>]*>(.*?)</select>', html, re.S)
    if not m:
        return []
    ops = [(v, limpar_html(n).strip()) for v, n in re.findall(r'<option[^>]*value="(\d+)"[^>]*>([^<]*)', m.group(1))]
    grupos = [(v, n) for v, n in ops if not n.startswith("-")]
    filhos = [(v, n.lstrip("- ").strip()) for v, n in ops if n.startswith("-")]
    return grupos + filhos


def _listar(sessao: Sessao, caminho: str, params: dict | None = None) -> tuple[list[dict], str]:
    """Percorre ?page=1,2,... até não vir lote novo. Devolve os cartões e o HTML da 1ª página."""
    vistos, todos, primeira = set(), [], ""
    for p in range(1, MAX_PAGINAS + 1):
        html = sessao.get(caminho, dict(params or {}, page=p))
        if p == 1:
            primeira = html
        novos = [c for c in cartoes(html) if c["id"] not in vistos]
        if not novos:
            break
        vistos.update(c["id"] for c in novos)
        todos += novos
        time.sleep(PAUSA)
    return todos, primeira


# --- 3. página do lote -> uma linha ----------------------------------------------------------------

def _texto(h: str | None) -> str | None:
    t = limpar_html(h) if h else None
    t = re.sub(r"\s+", " ", t).strip() if t else None
    return t or None


def _data_br(t: str | None) -> str | None:
    """'10/12/2026 10:00' ou '22/07/2027 às 11:30' -> '2026-12-10T10:00:00'; 'Em Breve' -> None."""
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})(?:\D+(\d{1,2}):(\d{2}))?", t or "")
    if not m:
        return None
    d, mes, a, h, mi = m.groups()
    return f"{a}-{mes}-{d}T{int(h or 0):02d}:{mi or '00'}:00"


def _reais(t: str | None) -> float | None:
    m = re.search(r"R\$\s*([\d.,]+)", t or "")
    v = num_br(m.group(1)) if m else None
    return v if v else None


# Rótulos do quadro "Detalhes do Lote" (só estes: a descrição pode ter outros negritos dentro)
_ROTULOS = ("Comitente", "Cidade", "Endereço", "Matrícula", "Descrição", "Processo", "Vara", "Comarca",
            "Exequente", "Executado", "Número do Bem", "Advogado", "Depositário")
_RE_ROTULO = re.compile(r"<b>\s*(" + "|".join(_ROTULOS) + r")\s*:\s*</b>", re.I)


def detalhes(html: str) -> dict:
    """Pares rótulo -> valor do quadro de detalhes (antes de 'Localização do Imóvel')."""
    i = html.find("Detalhes do Lote</h5>")
    if i < 0:
        i = html.find('id="lote_')
    fim = min([x for x in (html.find("Localização do Imóvel", i), html.find("Observações do Lote", i),
                           html.find("<footer", i)) if x > 0] or [len(html)])
    trecho = html[i:fim]
    partes = _RE_ROTULO.split(trecho)
    out = {}
    for k in range(1, len(partes) - 1, 2):
        rotulo = partes[k].strip().capitalize()
        out.setdefault(rotulo, _texto(partes[k + 1]))
    return out


def localizacao(html: str) -> dict:
    """Quadro 'Localização do Imóvel': endereço com bairro, cidade / UF e CEP."""
    i = html.find("Localização do Imóvel")
    if i < 0:
        return {}
    trecho = html[i:html.find("</p>", i) + 4]
    out = {}
    m = re.search(r"<b>\s*Endere[çc]o:\s*</b>(.*?)<br", trecho, re.S | re.I)
    if m:
        out["endereco_bairro"] = _texto(m.group(1))
    m = re.search(r"<b>\s*Cidade:\s*</b>\s*([^<]*?)\s*/\s*([A-Z]{2})\b", trecho)
    if m:
        out["cidade"], out["uf"] = m.group(1).strip(), m.group(2)
    m = re.search(r"CEP:\s*</b>\s*([\d.\-]+)", trecho)
    if m:
        out["cep"] = m.group(1)
    return out


def documentos(html: str) -> dict:
    out = {"url_edital": [], "url_matricula": [], "outros_documentos": []}
    i = html.find("arquivos-lote")
    trecho = html[i:html.find("</div>", i)] if i >= 0 else ""
    for url, nome in re.findall(r'<a[^>]*href="([^"]+)"[^>]*download[^>]*>(.*?)</a>', trecho, re.S):
        n = (_texto(nome) or "").lower()
        chave = "url_matricula" if "matr" in n else "url_edital" if "edital" in n else "outros_documentos"
        if url not in out[chave]:
            out[chave].append(url)
    return {k: " | ".join(v) or None for k, v in out.items()}


def quadro_leilao(html: str) -> dict:
    """Quadro do leilão: pares <strong>Rótulo:</strong> valor, na ordem (o 'Lance Inicial' é da data
    logo acima)."""
    i = html.find("LEILOEIRO OFICIAL")
    fim = html.find("ultimos-lances", i)
    fim2 = html.find("Configurações do Leilão", i)
    trecho = html[i:min(x for x in (fim, fim2, len(html)) if x > 0)]
    out = {"datas": {}, "lances": {}}
    ultima = None
    for rot, val in re.findall(r"<strong>\s*([^<:]+):\s*</strong>(.*?)</h6>", trecho, re.S):
        rot, val = rot.strip().lower(), _texto(val) or ""
        m = re.match(r"data (\d)\s*[º°ª]?\s*leil", rot)
        if m:
            ultima = int(m.group(1))
            out["datas"][ultima] = _data_br(val)
        elif rot in ("data do leilão", "encerramento"):
            ultima = 1
            out["datas"][1] = _data_br(val)
        elif rot.startswith("lance inicial"):
            out["lances"][ultima or 1] = _reais(val)
        elif rot.startswith("valor de avalia"):
            out["avaliacao"] = _reais(val)
        elif rot.startswith("envie seu lance"):
            out["limite_propostas"] = _data_br(val)
        elif rot.startswith("data de abertura"):
            out["abertura"] = _data_br(val)
        elif rot.startswith("local do leil"):
            out["local"] = val
    # <a href=".../leilao/970/lotes"><h5>comitente</h5> (ou logo)</a> <div>nome do leilão</div> <h6>modalidade</h6>
    # (alguns sites apontam o link para o próprio lote: aí fica sem leilao_id)
    m = re.search(r'<a href="([^"]*)"[^>]*>(.*?)</a>\s*<div>(.*?)</div>', trecho, re.S)
    if m:
        lid = re.search(r"/leilao/(\d+)/", m.group(1))
        out["leilao_id"] = lid.group(1) if lid else None
        out["comitente_leilao"], out["leilao_titulo"] = _texto(m.group(2)), _texto(m.group(3))
    # linhas soltas <h6>: "LEILÃO JUDICIAL" (modalidade) e "Online (Ao Vivo)" (formato)
    soltas = [_texto(x) for x in re.findall(r'<h6 class="text-center">(.*?)</h6>', trecho, re.S)]
    out["modalidade"] = next((x for x in soltas if x and re.search(r"leil|venda|pra[çc]a|hasta|licita", x, re.I)),
                             None)
    return out


def situacao(html: str) -> tuple[str | None, str | None]:
    """(classe, texto) do selo de situação da página do lote: ('aberto_lance', 'Aberto para Lances')."""
    st = re.search(r'id="status_lote".*?label_lote\s+([\w-]*)"\s*>\s*([^<]*)', html, re.S)
    return (st.group(1), st.group(2).strip()) if st else (None, None)


def lote_e_imovel(html: str) -> bool:
    return "Localização do Imóvel" in html


def linha_do_lote(html: str, site: dict, lote_id: str, tipo: str | None = None, url: str | None = None) -> dict:
    origin = site["origin"].rstrip("/")
    h1 = [_texto(x) for x in re.findall(r"<h1[^>]*>(.*?)</h1>", html, re.S)]
    numero = next((re.sub(r"(?i)^lote\s*", "", x) for x in h1 if x and re.match(r"(?i)lote\b", x)), None)
    titulo = next((x for x in h1 if x and not re.match(r"(?i)lote\s*[\d-]+$", x)), None)
    status_classe, status = situacao(html)
    pr = quadro_leilao(html)
    det = detalhes(html)
    loc = localizacao(html)
    fotos = list(dict.fromkeys(re.findall(r'<a href="([^"]+)" rel="prettyPhoto\[carouselItem\]"', html)))
    m = re.search(r"Comiss[ãa]o\s*(?:\(\s*)?:?\s*([\d.,]+)\s*%", html)
    comissao = num_br(m.group(1)) if m else None
    m = re.search(r"Incremento M[íi]nimo:\s*(R\$\s*[\d.,]+)", html)
    incremento = _reais(m.group(1)) if m else None
    m = re.search(r"visualiza[çc][õo]es:\s*(\d+)", html)
    visitas = int(m.group(1)) if m else None
    m = re.search(r'id="valor_lance"[^>]*>([^<]*)', html)
    maior = _reais(m.group(1)) if m else None
    m = re.search(r'id="lance_inicial"[^>]*>([^<]*)', html)
    lance_atual = _reais(m.group(1)) if m else None

    modalidade = pr.get("modalidade")
    mod = (modalidade or "").lower()
    venda_direta = status_classe == "venda_direta" or "venda direta" in " ".join(
        x.lower() for x in (pr.get("leilao_titulo"), pr.get("comitente_leilao")) if x)
    # Bairro: o quadro de localização repete o endereço e acrescenta " - Bairro"
    endereco = det.get("Endereço")
    bairro = None
    eb = loc.get("endereco_bairro")
    if eb and endereco and eb.startswith(endereco) and len(eb) > len(endereco):
        bairro = eb[len(endereco):].strip(" -–") or None
    elif eb and not endereco:
        endereco = eb
    cidade, uf = loc.get("cidade"), loc.get("uf")
    if not cidade and det.get("Cidade"):
        m = re.match(r"(.*?)\s*/\s*([A-Z]{2})\b", det["Cidade"])
        cidade, uf = (m.group(1), m.group(2)) if m else (det["Cidade"], None)
    descricao = det.get("Descrição")
    i = html.find("Observações do Lote")
    observacao = None
    if i >= 0:
        fim = html.find("<footer", i)
        observacao = _texto(html[i + len("Observações do Lote"):fim if fim > 0 else None])
        observacao = observacao[:5000] if observacao else None
    datas, lances = pr["datas"], pr["lances"]
    pracas_com_data = [k for k, v in datas.items() if v]
    hoje = datetime.now().isoformat(timespec="minutes")
    praca_atual = next((k for k in sorted(pracas_com_data) if datas[k] >= hoje), None)

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": lote_id, "numero_lote": numero, "url_lote": url or f"{origin}/item/{lote_id}/detalhes",
        "url_leilao": f"{origin}/leilao/{pr['leilao_id']}/lotes" if pr.get("leilao_id") else None,
        "leilao_id": pr.get("leilao_id"), "leilao_titulo": pr.get("leilao_titulo"),
        "modalidade": modalidade,
        "judicial": ("judicial" in mod and "extra" not in mod) if mod else None,
        "venda_direta": venda_direta,
        "status_lote": status,
        "praca_atual": praca_atual,
        "data_1_praca": datas.get(1), "data_2_praca": datas.get(2), "data_3_praca": datas.get(3),
        "data_encerramento": datas.get(max(pracas_com_data)) if pracas_com_data else None,
        "data_limite_propostas": pr.get("limite_propostas"), "data_abertura_lances": pr.get("abertura"),
        "valor_avaliacao": pr.get("avaliacao"),
        "lance_inicial_1": lances.get(1), "lance_inicial_2": lances.get(2), "lance_inicial_3": lances.get(3),
        "lance_inicial_atual": lances.get(praca_atual) if praca_atual else lance_atual,
        "incremento": incremento, "maior_lance": maior, "visitas": visitas, "comissao_pct": comissao,
        "categoria": "Imóveis", "tipo_imovel": tipo, "titulo": titulo, "descricao": descricao,
        "observacao": observacao,
        "uf": uf, "cidade": cidade, "bairro": bairro, "cep": loc.get("cep"), "endereco": endereco,
        "processo": det.get("Processo"), "exequente": det.get("Exequente"), "executado": det.get("Executado"),
        "vara": det.get("Vara"), "comarca": det.get("Comarca"),
        "comitente": det.get("Comitente") or pr.get("comitente_leilao"),
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "json_original": json.dumps({"status_classe": status_classe, "detalhes": det, "localizacao": loc,
                                     **{k: v for k, v in pr.items() if k not in ("datas", "lances")},
                                     "datas": datas, "lances": lances, "matricula": det.get("Matrícula")},
                                    ensure_ascii=False),
        "texto_pagina": texto_da_pagina(html),
        "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    bem = re.sub(r"\D", "", det.get("Número do bem") or "")
    if bem:
        linha["numero_imovel_caixa" if len(bem) == 13 else "codigo_imovel_vendedor"] = bem
    linha.update(documentos(html))
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    completar_pelo_texto(linha, titulo, descricao, observacao)
    if not linha["matricula_texto"] and det.get("Matrícula"):
        m = re.search(r"(\d[\d.\-/]*\d|\d)", det["Matrícula"])
        linha["matricula_texto"] = m.group(1).replace(".", "") if m else None
    return linha


def lote_aberto(status_classe: str | None, status: str | None) -> bool:
    return (status_classe or "") not in SAIU_CLASSES and not rotulo_saiu(status)


def data_passou(linha: dict, hoje: str | None = None) -> bool:
    """Leilão com data já passada e situação ainda "aberta" no site (ex.: "Divulgação" com praças de 2024).
    Venda direta e proposta continuam valendo mesmo com a data no passado (como nos sites individuais)."""
    d = linha.get("data_encerramento")
    return bool(d) and not sem_pregao(linha) and d[:10] < (hoje or date.today().isoformat())


# --- 4. coleta -----------------------------------------------------------------------------------

class SoleonColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        self.incluir_encerrados = incluir_encerrados
        self.escopo = "todos" if incluir_encerrados else "abertos"
        self.nav = Navegador()                  # só abre o Chrome quando um site pedir (Cloudflare)

    def _navegador(self) -> Navegador:
        return self.nav.iniciar()

    def _tipos(self, sessao: Sessao, primeira: str) -> dict:
        """id do lote -> subtipo (Apartamento, Casa...), listando a busca por subtipo."""
        tipo = {}
        for cat, nome in subtipos(primeira):
            ids, _ = _listar(sessao, "lotes/imovel", {"categoria_id": cat})
            for c in ids:
                tipo[c["id"]] = nome
        return tipo

    def _lotes_encerrados(self, sessao: Sessao, ja: set) -> list[dict]:
        """Lotes dos leilões encerrados (todos os tipos; o imóvel é reconhecido na página do lote)."""
        leiloes, vistos = [], set()
        for p in range(1, MAX_PAGINAS + 1):
            html = sessao.get("leiloes/encerrados", {"page": p})
            novos = [x for x in dict.fromkeys(re.findall(r"/leilao/(\d+)/lotes", html)) if x not in vistos]
            if not novos:
                break
            vistos.update(novos)
            leiloes += novos
            time.sleep(PAUSA)
        print(f"    {len(leiloes)} leilões encerrados", flush=True)
        lotes = []
        for n, lei in enumerate(leiloes, 1):
            for c in _listar(sessao, f"leilao/{lei}/lotes")[0]:
                if c["id"] not in ja:
                    ja.add(c["id"])
                    lotes.append(c)
            if n % 50 == 0:
                print(f"    leilões encerrados {n}/{len(leiloes)}: {len(lotes)} lotes", flush=True)
        return lotes

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"], navegador=self._navegador)
        lista, primeira = _listar(sessao, "lotes/imovel")
        tipos = self._tipos(sessao, primeira) if lista else {}
        imoveis = lista if self.incluir_encerrados else [c for c in lista
                                                           if lote_aberto(c["status_classe"], c["status"])]
        extras = self._lotes_encerrados(sessao, {c["id"] for c in lista}) if self.incluir_encerrados else []
        print(f"    {len(lista)} imóveis na lista, {len(imoveis)} a ler"
              + (f"; + {len(extras)} lotes de leilões encerrados (todos os tipos)" if extras else ""), flush=True)
        linhas, ids_extras = [], {c["id"] for c in extras}
        for n, c in enumerate(imoveis + extras, 1):
            html = sessao.get(f"item/{c['id']}/detalhes")
            time.sleep(PAUSA)
            if not html or (c["id"] in ids_extras and not lote_e_imovel(html)):
                continue
            linha = linha_do_lote(html, site, c["id"], tipos.get(c["id"]))
            if lote_de_teste(linha["titulo"]) or lote_de_teste(linha["leilao_titulo"]) \
                    or lote_de_teste(linha["comitente"]):
                continue
            if not self.incluir_encerrados and not lote_aberto(*situacao(html)):
                continue                    # mudou de situação entre a lista e a página
            if not self.incluir_encerrados and data_passou(linha):
                continue                    # situação "aberta", mas a data do leilão já passou
            linhas.append(dict(linha, escopo_coleta=self.escopo))
            if n % 100 == 0:
                print(f"    {n}/{len(imoveis) + len(extras)} lotes lidos, {len(linhas)} imóveis", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        """Devolve 0 se todos os sites foram, 2 se algum falhou (rodar de novo tenta outra vez)."""
        try:
            return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
        finally:
            self.nav.fechar()
