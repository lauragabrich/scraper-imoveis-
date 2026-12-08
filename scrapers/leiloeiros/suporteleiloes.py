"""
Sites de leiloeiros feitos pela Suporte Leilões (static.suporteleiloes.com.br).

Como funciona
-------------
Todos os sites da plataforma, os novos (Next.js) e os antigos (/buscador), leem os lotes de uma
API central em JSON:
    GET https://api-v2.suporteleiloes.com.br/api/website/v2/lotes?limit=100&page=N
O site (o "tenant") é escolhido pelo cabeçalho Origin = endereço do site. Sem filtro a API devolve
TODOS os lotes do site, abertos e encerrados (histórico desde ~2010), do mais novo para o mais
antigo, 100 por página (o máximo). Guardamos só os imóveis: bem.isImovel ou bem.tipoPai == "Imóveis".
(O filtro categoria=Imóveis da API perde imóveis sem categoria: 1.904 de 9.138 na Saraiva.)

SÓ ABERTOS (padrão): a API filtra pela situação do LEILÃO (leilaoStatus): 1 Em breve, 3 Aberto
para lances, 4 Em leilão; 96 Cancelado, 98 Suspenso e 99 Encerrado ficam fora. Dentro de leilão
aberto, descartamos o LOTE que já saiu (vendido, retirado, cancelado, sem licitantes...).
Ex. 08/12/2026: Saraiva 14.860 lotes -> 117; K Leilões 55.878 -> 891. --incluir-encerrados
coleta tudo (histórico; ~2,5 h nos 71 sites); a coluna escopo_coleta diz qual foi.

1. Descobrir quais sites são da plataforma (--descobrir): testa cada domínio de
   dados/leiloeiros_sites.csv na API (com e sem www). Resultado em dados/suporteleiloes_sites.csv,
   com o formato do link do lote de cada site (tirado da página inicial).
2. Coletar: site por site, todas as páginas; um Parquet por site (ver comum.Gravador).
   Pausa de 1 s entre páginas. Se parar, rodar de novo continua do próximo site.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime

import pandas as pd
import requests

from .comum import RAIZ, Gravador, extrair_do_texto, ler_sites, limpar_html, linha_vazia, rotulo_saiu, cidade_do_titulo, lote_de_teste

API = "https://api-v2.suporteleiloes.com.br/api/website/v2/lotes"
SITES_PLATAFORMA = RAIZ / "dados" / "suporteleiloes_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 1.0
POR_PAGINA = 100
# Situações do leilão que ainda não acabaram (96 Cancelado, 98 Suspenso, 99 Encerrado ficam fora).
LEILAO_NAO_ENCERRADO = ",".join(str(i) for i in range(1, 96))
# Lote que já saiu, mesmo com o leilão aberto (código da API e/ou nome da situação).
LOTE_SAIU_CODIGOS = {8, 10, 11, 100}          # sem licitantes, retirado, cancelado, vendido


def _cabecalho(origin: str) -> dict:
    return {"User-Agent": UA, "Origin": origin, "Referer": origin + "/", "Accept": "application/json"}


def lote_aberto(lote: dict) -> bool:
    """O lote ainda recebe lance/proposta? (usado quando a coleta é só de abertos)."""
    if lote.get("status") in LOTE_SAIU_CODIGOS:
        return False
    return not rotulo_saiu(lote.get("statusLabel"))


def _get(origin: str, pagina: int, so_abertos: bool = True, tentativas: int = 4) -> dict:
    """Uma página da API, com novas tentativas (espera 5, 20, 60 s; 429 = espera 2 min)."""
    espera = [5, 20, 60, 120]
    params = {"limit": POR_PAGINA, "page": pagina}
    if so_abertos:
        params["leilaoStatus"] = LEILAO_NAO_ENCERRADO
    for t in range(tentativas):
        try:
            r = requests.get(API, params=params, headers=_cabecalho(origin), timeout=90)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 400 and "tenant_nao_resolvido" in r.text:
                raise ValueError("tenant não resolvido")
            erro = f"HTTP {r.status_code}"
            if r.status_code == 429:
                espera[t] = 120
        except (requests.RequestException, json.JSONDecodeError) as e:
            erro = type(e).__name__
        if t < tentativas - 1:
            print(f"    página {pagina}: {erro}; nova tentativa em {espera[t]} s", flush=True)
            time.sleep(espera[t])
    raise RuntimeError(f"página {pagina}: {erro}")


# --- 1. descobrir os sites -----------------------------------------------------------------

def _modelo_url(origin: str) -> str:
    """Formato do link, olhando os links da página inicial do site. Cada site tem o seu.
    Os que começam com 'leilao:' levam à página do LEILÃO (vão para url_leilao, não url_lote)."""
    try:
        html = requests.get(origin + "/", headers={"User-Agent": UA}, timeout=30).text
    except requests.RequestException:
        return ""
    if re.search(r'href="[^"]*/lote/\d+-', html):
        return "{site}/lote/{id}-{slug}"
    if re.search(r'href="[^"]*/lotes/\d+"', html):
        return "{site}/lotes/{id}"
    if re.search(r'href="[^"]*/leilao/\d+/lote/\d+"', html):
        return "{site}/leilao/{leilao_id}/lote/{numero}"
    if re.search(r'href="[^"]*/eventos/leilao/', html):
        return "{site}/eventos/leilao/{leilao_slug}/lote/{id}/{slug}"
    if re.search(r'href="[^"]*/leiloes/\d+"', html):
        return "leilao:{site}/leiloes/{leilao_id}"
    return ""


def descobrir(dominios: list[str] | None = None) -> pd.DataFrame:
    """Testa cada domínio na API. Grava e devolve dados/suporteleiloes_sites.csv."""
    sites = ler_sites()
    if dominios:
        sites = sites[sites["dominio"].isin(dominios)]
    achados = []
    for i, s in enumerate(sites.itertuples(), 1):
        d = s.dominio.strip().lower()
        if not d or "/" in d:
            continue
        base = d[4:] if d.startswith("www.") else d
        for origin in (f"https://www.{base}", f"https://{base}"):
            try:
                r = requests.get(API, params={"limit": 1}, headers=_cabecalho(origin), timeout=30)
            except requests.RequestException:
                continue
            if r.status_code == 200 and "total" in r.text:
                total = r.json().get("total")
                achados.append({"dominio": d, "origin": origin, "total_lotes": total,
                                "modelo_url": _modelo_url(origin), "leiloeiros": s.leiloeiros,
                                "estados": s.estados, "plataforma_pista": s.plataforma_pista})
                print(f"  [{i}/{len(sites)}] {d}: {total} lotes", flush=True)
                break
            time.sleep(0.2)
        if i % 100 == 0:
            print(f"  ... {i}/{len(sites)} domínios testados, {len(achados)} da plataforma", flush=True)
    df = pd.DataFrame(achados)
    df.to_csv(SITES_PLATAFORMA, index=False, encoding="utf-8")
    print(f"[suporteleiloes] {len(df)} sites da plataforma -> {SITES_PLATAFORMA}", flush=True)
    return df


# --- 2. um lote da API -> uma linha --------------------------------------------------------

def _f(v):
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def _valor_pos(v):
    """Valores 0 na API querem dizer 'não informado'."""
    v = _f(v)
    return v if v else None


def eh_imovel(lote: dict) -> bool:
    """isImovel ou categoria Imóveis. Sem categoria e com título de veículo = não (a marcação
    isImovel às vezes vem errada: 'Veículo Ford Fiesta' com isImovel=True na Saraiva)."""
    bem = lote.get("bem") or {}
    pai = (bem.get("tipoPai") or "").strip().lower()
    if pai == "imóveis":
        return True
    if pai or not bem.get("isImovel"):
        return False
    titulo = (bem.get("siteTitulo") or lote.get("descricao") or "").lower()
    return not re.match(r"\s*(?:ve[íi]culo|carro|moto|caminh[ãa]o|ônibus|onibus|trator)\b", titulo)


def linha_do_lote(lote: dict, site: dict) -> dict:
    bem = lote.get("bem") or {}
    lei = lote.get("leilao") or {}
    loc = bem.get("localizacao") or {}
    imo = bem.get("imovel") or {}
    proc = bem.get("processo") or {}
    docs = bem.get("documentos") or []

    def doc(*nomes):
        achados = [d.get("url") for d in docs
                   if d.get("url") and any(n in ((d.get("tipo") or {}).get("nome") or "").lower() for n in nomes)]
        return " | ".join(achados) or None

    url_matricula = doc("rgi", "matr")
    url_edital = doc("edital")
    outros = " | ".join(d["url"] for d in docs if d.get("url") and d["url"] not in
                        ((url_matricula or "") + (url_edital or ""))) or None
    fotos = list(dict.fromkeys(f.get("full") or f.get("url") for f in (bem.get("fotos") or [])
                               if f.get("full") or f.get("url")))
    modelo = site.get("modelo_url") or ""
    url = modelo.removeprefix("leilao:").format(
        site=site["origin"], id=lote.get("id"), slug=lote.get("slug") or "", numero=lote.get("numero"),
        leilao_slug=lei.get("slug") or "", leilao_id=lei.get("id")) if modelo else None
    url_leilao = url if modelo.startswith("leilao:") else None
    if url_leilao:
        url = None
    titulo = bem.get("siteTitulo") or lote.get("descricao")
    descricao = limpar_html(bem.get("siteDescricao"))
    if lei.get("vendaDireta"):
        modalidade = "Venda Direta"
    else:
        modalidade = (lei.get("classificacao") or {}).get("nome") or ("Judicial" if lei.get("judicial") else None)

    linha = linha_vazia()
    linha.update({
        "plataforma": "suporteleiloes", "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": lote.get("id"), "numero_lote": lote.get("numeroString") or lote.get("numero"), "url_lote": url,
        "url_leilao": url_leilao,
        "leilao_id": lei.get("id"), "leilao_codigo": lei.get("codigo"), "leilao_titulo": lei.get("titulo"),
        "modalidade": modalidade, "judicial": lei.get("judicial"), "venda_direta": lei.get("vendaDireta"),
        "status_lote": lote.get("statusLabel"), "status_lote_codigo": lote.get("status"),
        "status_leilao": lei.get("statusLabel"), "praca_atual": lei.get("pracaVigente") or lei.get("praca"),
        "data_1_praca": lei.get("data1"), "data_2_praca": lei.get("data2"), "data_3_praca": lei.get("data3"),
        "data_encerramento": lote.get("dataFechamento"),
        "data_limite_propostas": lote.get("dataLimiteLances") or lei.get("dataLimitePropostas"),
        "valor_avaliacao": _valor_pos(lote.get("valorAvaliacao")),
        "lance_inicial_1": _valor_pos(lote.get("valorInicial")),
        "lance_inicial_2": _valor_pos(lote.get("valorInicial2")),
        "lance_inicial_3": _valor_pos(lote.get("valorInicial3")),
        "lance_inicial_atual": _valor_pos(lote.get("lanceInicialVigente") or lote.get("valorInicialAtual")),
        "incremento": _valor_pos(lote.get("valorIncremento")),
        "maior_lance": _valor_pos(lote.get("valorLanceAtual")), "qtd_lances": lote.get("totalLances"),
        "visitas": lote.get("statsVisitas"),
        "aceita_parcelamento": lote.get("permitirParcelamento"),
        "parcelas_max": lote.get("parcelamentoQtdParcelas"), "entrada_min_pct": _f(lote.get("parcelamentoMinimoEntrada")),
        "comissao_pct": None,
        "categoria": bem.get("tipoPai"), "tipo_imovel": (bem.get("tipo") or {}).get("nome"),
        "titulo": titulo, "descricao": descricao,
        "observacao": " | ".join(x for x in (lote.get("observacao"), bem.get("siteObservacao")) if x) or None,
        "uf": loc.get("uf"), "cidade": loc.get("cidade"), "bairro": loc.get("bairro"), "cep": loc.get("cep"),
        "endereco": loc.get("endereco"), "numero": loc.get("numero"), "complemento": loc.get("complemento"),
        "area_terreno": _valor_pos(imo.get("areaTerreno") or bem.get("areaTerreno")),
        "area_construida": _valor_pos(imo.get("areaEdificada") or bem.get("areaEdificada")),
        "ocupado": imo.get("ocupado"),
        "condominio_valor": _valor_pos((imo.get("condominio") or {}).get("valor")),
        "iptu_valor": _valor_pos((imo.get("iptu") or {}).get("valor")),
        "processo": proc.get("numeroFormatado") or proc.get("numero"), "exequente": proc.get("exequente"),
        "executado": proc.get("executado"), "vara": proc.get("vara"), "comarca": proc.get("comarca"),
        "comitente": (bem.get("comitente") or {}).get("nome"),
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "url_edital": url_edital, "url_matricula": url_matricula, "outros_documentos": outros,
        "json_original": json.dumps(lote, ensure_ascii=False),
        "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    linha.update(extrair_do_texto(" ".join(x for x in (titulo, descricao) if x)))
    return linha


# --- 3. coleta -----------------------------------------------------------------------------

class SuporteLeiloesColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador("suporteleiloes", storage=storage, pasta_local=pasta_local)
        self.incluir_encerrados = incluir_encerrados
        self.escopo = "todos" if incluir_encerrados else "abertos"

    def coletar_site(self, site: dict) -> list[dict]:
        so_abertos = not self.incluir_encerrados
        linhas, pagina, paginas, vistos = [], 1, 1, set()
        while pagina <= paginas:
            j = _get(site["origin"], pagina, so_abertos=so_abertos)
            paginas = int(j.get("pages") or 0)
            for lote in j.get("result") or []:
                if not eh_imovel(lote) or lote.get("id") in vistos:
                    continue
                if lote_de_teste((lote.get("bem") or {}).get("siteTitulo") or lote.get("descricao")):
                    continue
                if so_abertos and not lote_aberto(lote):
                    continue
                vistos.add(lote.get("id"))
                linhas.append(dict(linha_do_lote(lote, site), escopo_coleta=self.escopo))
            if pagina % 25 == 0:
                print(f"    página {pagina}/{paginas}: {len(linhas)} imóveis até aqui", flush=True)
            pagina += 1
            if pagina <= paginas:
                time.sleep(PAUSA)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        """Devolve 0 se todos os sites foram, 2 se algum falhou (rodar de novo tenta outra vez)."""
        if not SITES_PLATAFORMA.exists():
            raise SystemExit(f"Falta {SITES_PLATAFORMA}: rode antes com --descobrir.")
        sites = pd.read_csv(SITES_PLATAFORMA, dtype=str).fillna("")
        if dominios:
            sites = sites[sites["dominio"].isin(dominios)]
        prog = self.gravador.progresso(nova=refazer)
        if prog.get("escopo", self.escopo) != self.escopo:     # trocou abertos <-> todos: coleta nova
            print(f"[suporteleiloes] a coleta em andamento era '{prog['escopo']}'; começando outra "
                  f"'{self.escopo}'", flush=True)
            prog = self.gravador.progresso(nova=True)
        prog["escopo"] = self.escopo
        coleta = prog["coleta"]
        pendentes = [s for s in sites.to_dict("records") if s["dominio"] not in prog["feitos"]]
        if limite:
            pendentes = pendentes[:limite]
        print(f"[suporteleiloes] coleta {coleta}: {len(sites)} sites, já feitos {len(prog['feitos'])}, "
              f"agora {len(pendentes)}", flush=True)
        for i, site in enumerate(pendentes, 1):
            t0 = time.time()
            print(f"[suporteleiloes] {i}/{len(pendentes)} {site['dominio']} (escopo: {self.escopo}; ~{site.get('total_lotes')} lotes "
                  f"de todos os tipos e situações no site)", flush=True)
            try:
                linhas = self.coletar_site(site)
            except Exception as e:
                prog["falhas"][site["dominio"]] = f"{type(e).__name__}: {e}"[:300]
                self.gravador.salvar_progresso(prog)
                print(f"  FALHOU: {prog['falhas'][site['dominio']]}", flush=True)
                continue
            chave = self.gravador.gravar_site(coleta, site["dominio"], linhas) if linhas else "(nenhum imóvel)"
            prog["feitos"][site["dominio"]] = len(linhas)
            prog["falhas"].pop(site["dominio"], None)
            self.gravador.salvar_progresso(prog)
            print(f"  {len(linhas)} imóveis em {time.time() - t0:.0f} s -> {chave}", flush=True)
        faltam = [d for d in sites["dominio"] if d not in prog["feitos"]]
        if not faltam and not dominios:        # só a coleta completa fecha; a próxima começa outra
            prog["terminada"] = True
            self.gravador.salvar_progresso(prog)
        total = sum(prog["feitos"].values())
        print(f"[suporteleiloes] coleta {coleta}: {len(prog['feitos'])} de {len(sites)} sites, {total} imóveis"
              + (f"; faltam {len(faltam)}" if faltam else ("; sites pedidos concluídos" if dominios else "; terminada")),
              flush=True)
        return 0 if not faltam else 2
