"""
Sites de leiloeiros feitos pela "Sua Plataforma de Leilão" (suaplataformadeleilao.com.br).

Como funciona
-------------
Cada site tem a própria API em JSON (POST, com o token __RequestVerificationToken da página
inicial no cabeçalho __RVT; mesma sessão/cookies):
    ApiEngine/GetBusca/{página}/0/0         busca de lotes; QtdPorPagina=200 funciona
    ApiEngine/GetInfoLote/{id do lote}      descrição do lote (a busca não traz)
    lote/<slug>/<id>/  (página HTML)        links dos documentos (edital, matrícula)
    ApiEngine/GetLeiloesDestaqueV2/{p}/{i}/{i*8}  leilões realizados (só --incluir-encerrados)
    ApiEngine/GetLotesLeilao/{leilão}/{p}/{i}/{i*8}  lotes de um leilão (idem)

Situação do LEILÃO (ID_Leiloes_Status): 1 Aberto, 3 Futuro, 9 (os sites chamam 1,3,9 de "Próximos
Leilões"); 4 Cancelado, 5 Prejudicado, 6 Encerrado, 7 Arrematado ("Realizados" = 4,5,6,7).
A busca só devolve leilões não realizados; os realizados vêm pela lista de leilões.

Imóvel: as categorias são de cada site (ex. "Residenciais / Apartamentos", "IMÓVEIS / svg-
residenciais", às vezes "Diversos / Outros" para um apartamento). Regra em eh_imovel(): o subtipo
ou o grupo falam de imóvel; se forem genéricos, o título decide ("APARTAMENTO EM BRUSQUE/SC").

1. --descobrir: abre a página inicial de cada domínio de dados/leiloeiros_sites.csv e reconhece a
   plataforma pelo script Core/V1/js/Ajax/Ajax_Leiloes.js. Resultado: dados/suaplataforma_sites.csv.
2. Coleta: por site, a busca (200 por vez), depois, para cada imóvel, a descrição e a página
   do lote. Pausa de 0,5 s entre pedidos. Um Parquet por site (comum.Gravador).
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime

import pandas as pd
import requests

from .comum import RAIZ, Gravador, extrair_do_texto, ler_sites, limpar_html, linha_vazia, rotulo_saiu, cidade_do_titulo, lote_de_teste

PLATAFORMA = "suaplataforma"
SITES_PLATAFORMA = RAIZ / "dados" / "suaplataforma_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 0.5
POR_PAGINA = 200
LEILAO_ABERTO = [1, 3, 9]
LEILAO_REALIZADO = [4, 5, 6, 7]
MARCA = "/Core/V1/js/Ajax/Ajax_Leiloes.js"

# Corpo da busca: a API (ASP.NET) recusa campo com tipo errado, então vai tudo preenchido.
CORPO_BUSCA = {
    "RangeValores": 0, "Scopo": 1, "IgnoreScopo": 0, "OrientacaoBusca": 0, "Mapa": "", "Busca": "",
    "ID_Categoria": 0, "ID_Estado": 0, "ID_Cidade": 0, "Bairro": "", "ID_Regiao": 0,
    "ValorMinSelecionado": 0, "ValorMaxSelecionado": 0, "CFGs": "", "Pagina": 1, "sInL": "", "Ordem": 0,
    "OrdSt": 0, "QtdPorPagina": POR_PAGINA, "SubStatus": [], "ID_Leiloes_Status": LEILAO_ABERTO,
    "PaginaIndex": 0, "BuscaProcesso": "", "NomesPartes": "", "CodLeilao": "", "TiposLeiloes": [],
    "PracaAtual": 0, "DataAbertura": "", "DataEncerramento": "", "Filtro": {},
}

_IMOVEL = re.compile(r"im[oó]v|residenc|apart|apto|casa|sobrado|terren|urbano|rura|fazenda|s[ií]tio|"
                     r"ch[aá]cara|gleba|comerci|sala|loja|galp|pr[eé]dio|garagem|edif|kitnet|cobertura|flat", re.I)
_NAO = re.compile(r"ve[ií]cul|carro|moto|caminh|[oô]nibus|aeronave|embarca|equipament|m[aá]quina|eletr|"
                  r"mobili|vestu|arte|joia|sucata|semovente|animal|gado|cota|materia", re.I)
_TITULO = re.compile(r"\b(apartamento|apto|casa|sobrado|terreno|im[oó]ve(l|is)|sala comercial|loja|galp[aã]o|"
                     r"fazenda|s[ií]tio|ch[aá]cara|pr[eé]dio|gleba|lote urbano|lote de terreno|[aá]rea de terras?|"
                     r"kitnet|cobertura|edif[ií]cio|vaga de garagem|box de garagem)\b", re.I)
_TITULO_NAO = re.compile(r"^\s*(ve[ií]culo|carro|moto|caminh|[oô]nibus|trator|sucata|lote de (bens|materiais|sucata))",
                         re.I)


def eh_imovel(lote: dict) -> bool:
    sub, grupo, titulo = lote.get("IconeCategoria") or "", lote.get("Categoria") or "", lote.get("Lote") or ""
    if _IMOVEL.search(sub) and not _NAO.search(sub):
        return True
    if _NAO.search(sub):
        return False
    if _IMOVEL.search(grupo) and not _NAO.search(grupo):
        return True
    return bool(_TITULO.search(titulo)) and not _TITULO_NAO.search(titulo)


# --- sessão com o site ---------------------------------------------------------------------

class Sessao:
    def __init__(self, origin: str):
        self.origin = origin.rstrip("/")
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA
        self.token = None
        self._entrar()

    def _entrar(self):
        html = self.s.get(self.origin + "/", timeout=40).text
        m = re.search(r'name="__RequestVerificationToken" type="hidden" value="([^"]+)"', html)
        if not m:
            raise RuntimeError("página inicial sem token (o site mudou de plataforma?)")
        self.token = m.group(1)

    def post(self, caminho: str, corpo: dict | None = None, tentativas: int = 4) -> dict:
        """POST na API, com novas tentativas (espera 5, 20, 60 s; renova o token)."""
        erro = ""
        for t in range(tentativas):
            try:
                r = self.s.post(f"{self.origin}/{caminho}", data=json.dumps(corpo or {}), timeout=90,
                                headers={"Content-Type": "application/json; charset=utf-8", "__RVT": self.token,
                                         "X-Requested-With": "XMLHttpRequest"})
                if r.status_code == 200 and r.text.strip():
                    return r.json()
                erro = f"HTTP {r.status_code}" + (" vazio" if r.status_code == 200 else "")
            except (requests.RequestException, json.JSONDecodeError) as e:
                erro = type(e).__name__
            if t < tentativas - 1:
                espera = (5, 20, 60)[t]
                print(f"    {caminho}: {erro}; nova tentativa em {espera} s", flush=True)
                time.sleep(espera)
                try:
                    self._entrar()
                except Exception:
                    pass
        raise RuntimeError(f"{caminho}: {erro}")

    def get_html(self, caminho: str) -> str:
        try:
            r = self.s.get(f"{self.origin}/{caminho.lstrip('/')}", timeout=60)
            return r.text if r.status_code == 200 else ""
        except requests.RequestException:
            return ""


# --- 1. descobrir os sites -----------------------------------------------------------------

def descobrir(dominios: list[str] | None = None) -> pd.DataFrame:
    sites = ler_sites()
    if dominios:
        sites = sites[sites["dominio"].isin(dominios)]
    achados = []
    for i, s in enumerate(sites.itertuples(), 1):
        d = s.dominio.strip().lower()
        if not d or "/" in d:
            continue
        base = d[4:] if d.startswith("www.") else d
        for url in (f"https://www.{base}/", f"https://{base}/"):
            try:
                html = requests.get(url, headers={"User-Agent": UA}, timeout=30).text
            except requests.RequestException:
                continue
            if MARCA in html and "__RequestVerificationToken" in html:
                m = re.search(r"var DominioAjax = '([^']+)'", html)
                origin = (m.group(1) if m else url).rstrip("/")
                achados.append({"dominio": d, "origin": origin, "leiloeiros": s.leiloeiros, "estados": s.estados,
                                "plataforma_pista": s.plataforma_pista})
                print(f"  [{i}/{len(sites)}] {d}: {origin}", flush=True)
                break
            if html:
                break                       # respondeu e não é da plataforma: não testa a outra forma
        if i % 100 == 0:
            print(f"  ... {i}/{len(sites)} domínios testados, {len(achados)} da plataforma", flush=True)
    df = pd.DataFrame(achados)
    df.to_csv(SITES_PLATAFORMA, index=False, encoding="utf-8")
    print(f"[{PLATAFORMA}] {len(df)} sites da plataforma -> {SITES_PLATAFORMA}", flush=True)
    return df


# --- 2. um lote -> uma linha ---------------------------------------------------------------

def _data(v):
    """'1900-01-01T00:00:00' e '0001-...' = sem data."""
    if not v or str(v).startswith(("1900", "0001")):
        return None
    return str(v)


def _pos(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def documentos(html: str, origin: str) -> dict:
    """Links dos PDFs da página do lote, com o nome que aparece antes de cada um."""
    out = {"url_edital": [], "url_matricula": [], "outros_documentos": []}
    vistos = set()
    for m in re.finditer(r'href="([^"]*downloadlote/[^"]+)"', html, re.I):
        url = m.group(1) if m.group(1).startswith("http") else origin + "/" + m.group(1).lstrip("/")
        if url in vistos:
            continue
        vistos.add(url)
        antes = re.sub(r"<svg.*?</svg>|<[^>]+>", " ", html[max(0, m.start() - 1500):m.start()], flags=re.S)
        # "... Matrícula [ícone] Visualizar [links]": o nome é o que vem antes do último "Visualizar"
        partes = limpar_html(re.sub(r"\s+", " ", antes)).split("Visualizar")
        nome = (partes[-2] if len(partes) > 1 else partes[-1]).strip()[-80:].lower()
        if "matr" in nome:
            out["url_matricula"].append(url)
        elif "edital" in nome:
            out["url_edital"].append(url)
        else:
            out["outros_documentos"].append(url)
    return {k: " | ".join(v) or None for k, v in out.items()}


def linha_do_lote(lote: dict, site: dict, descricao: str | None = None, docs: dict | None = None) -> dict:
    rt = (lote.get("GetLoteRealTime") or [{}])[0] or {}
    origin = site["origin"].rstrip("/")
    mod = lote.get("LabelModalidade") or ""
    praca = rt.get("PracaAtual") or lote.get("PracaAtual")
    minimos = [_pos(rt.get(f"ValorMinimoLance{p}Praca")) for p in ("Primeira", "Segunda", "Terceira")]
    datas = [_data(rt.get(f"DataHoraEncerramento{p}Praca")) for p in ("Primeira", "Segunda", "Terceira")]
    for k in (1, 2):                       # praça sem data não existe: o mínimo dela não vale
        if not datas[k]:
            minimos[k] = None
    lat = lon = None
    if lote.get("Coordenadas") and "," in lote["Coordenadas"]:
        try:
            lat, lon = (float(x) for x in lote["Coordenadas"].split(",")[:2])
        except ValueError:
            pass
    fotos = [f"{origin}/imagens/1300x1300/{f['Foto']}" for f in (lote.get("Fotos") or []) if f.get("Foto")]
    processo = lote.get("NumeroProcesso") or next(
        (c.get("Value") for c in (lote.get("CFGForms") or []) if "process" in (c.get("Label") or "").lower()
         and c.get("Value")), None)
    vencedor = (rt.get("Vencedor") or {}).get("Valor")
    titulo = lote.get("Lote")
    descricao = limpar_html(descricao)

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": lote.get("ID_Leiloes_Lote"), "numero_lote": lote.get("LoteNumero"),
        "url_lote": f"{origin}/{lote['URLlote'].lstrip('/')}" if lote.get("URLlote") else None,
        "url_leilao": f"{origin}/{lote['URLleilao'].lstrip('/')}" if lote.get("URLleilao") else None,
        "leilao_id": lote.get("ID_Leilao"), "leilao_codigo": lote.get("CodLeilao"),
        "leilao_titulo": lote.get("Leilao"), "modalidade": mod or None,
        "judicial": ("judicial" in mod.lower() and "extra" not in mod.lower()) if mod else None,
        "venda_direta": ("venda direta" in mod.lower() or rt.get("Lote_SubStatus_Label") == "Venda Direta"),
        "status_lote": rt.get("Lote_SubStatus_Label") or rt.get("StatusLote"),
        "status_lote_codigo": rt.get("ID_Leiloes_Lotes_SubStatus"), "status_leilao": rt.get("StatusLeilao"),
        "praca_atual": praca,
        "data_1_praca": datas[0], "data_2_praca": datas[1], "data_3_praca": datas[2],
        "data_encerramento": _data(rt.get("DataTermino")),
        "valor_avaliacao": _pos(rt.get("ValorAvaliacao")) or _pos(lote.get("GetValorAvaliacao"))
        or _pos(lote.get("ValorAvaliacao")),
        "lance_inicial_1": minimos[0], "lance_inicial_2": minimos[1], "lance_inicial_3": minimos[2],
        "lance_inicial_atual": minimos[(praca or 1) - 1] if praca in (1, 2, 3) else None,
        "incremento": _pos(rt.get("ValorIncremento")), "maior_lance": _pos(vencedor),
        "qtd_lances": lote.get("Lances"), "visitas": lote.get("Visitas"),
        "aceita_parcelamento": bool(rt.get("IsLanceParcelado")) if rt else None,
        "comissao_pct": _pos(lote.get("Comissao") or rt.get("Comissao")),
        "categoria": lote.get("Categoria"), "tipo_imovel": lote.get("IconeCategoria"),
        "titulo": titulo, "descricao": descricao,
        "uf": lote.get("UF"), "cidade": lote.get("Cidade"), "bairro": lote.get("Lote_Bairro"),
        "cep": lote.get("Lote_CEP"), "endereco": lote.get("Lote_Endereco"), "numero": lote.get("Lote_Numero"),
        "complemento": lote.get("Lote_Complemento"), "latitude": lat, "longitude": lon,
        "processo": processo, "exequente": lote.get("Autor"), "executado": lote.get("Reu"),
        "vara": lote.get("Vara") or lote.get("JuizoDa"), "comarca": lote.get("Foro"),
        "comitente": lote.get("Comitente"),
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "json_original": json.dumps(lote, ensure_ascii=False),
        "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    linha.update(docs or {})
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    linha.update(extrair_do_texto(" ".join(x for x in (titulo, descricao) if x)))
    return linha


def lote_aberto(lote: dict) -> bool:
    rt = (lote.get("GetLoteRealTime") or [{}])[0] or {}
    if lote.get("IsEncerrado") or lote.get("ID_Leiloes_Status") in LEILAO_REALIZADO:
        return False
    return not rotulo_saiu(rt.get("Lote_SubStatus_Label"), rt.get("StatusLote"))


# --- 3. coleta -----------------------------------------------------------------------------

def _paginar(sessao: Sessao, caminho: str, corpo: dict, chave_lista: str, chave_id: str, max_paginas=2000):
    """Percorre um endpoint em páginas de blocos de 8 (página p, bloco i) até não vir nada novo."""
    vistos, itens = set(), []
    for p in range(1, max_paginas + 1):
        primeiro = sessao.post(f"{caminho}/{p}/0/0", corpo)
        blocos = [primeiro] + [sessao.post(f"{caminho}/{p}/{i}/{i * 8}", corpo)
                               for i in range(1, (primeiro.get("PageIndexMax") or 0) + 1)]
        novos = 0
        for j in blocos:
            for x in j.get(chave_lista) or []:
                if x.get(chave_id) not in vistos:
                    vistos.add(x.get(chave_id))
                    itens.append(x)
                    novos += 1
        if not novos:
            break
        time.sleep(PAUSA)
    return itens


class SuaPlataformaColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        self.incluir_encerrados = incluir_encerrados
        self.escopo = "todos" if incluir_encerrados else "abertos"

    def _lotes_abertos(self, sessao: Sessao) -> list[dict]:
        lotes, vistos, pagina = [], set(), 1
        while True:
            j = sessao.post(f"ApiEngine/GetBusca/{pagina}/0/0", dict(CORPO_BUSCA, Pagina=pagina))
            novos = [l for l in j.get("Lotes") or [] if l.get("ID_Leiloes_Lote") not in vistos]
            if not novos:
                return lotes
            vistos.update(l["ID_Leiloes_Lote"] for l in novos)
            lotes += novos
            pagina += 1
            time.sleep(PAUSA)

    def _lotes_realizados(self, sessao: Sessao) -> list[dict]:
        leiloes = _paginar(sessao, "ApiEngine/GetLeiloesDestaqueV2",
                           {"ID_Leiloes_Status": LEILAO_REALIZADO, "QTDPorPage": 0, "Personalizado": 0},
                           "Leiloes", "ID_Leilao")
        print(f"    {len(leiloes)} leilões realizados", flush=True)
        lotes = []
        for n, lei in enumerate(leiloes, 1):
            lotes += _paginar(sessao, f"ApiEngine/GetLotesLeilao/{lei['ID_Leilao']}",
                              {"ID_Estado": 0, "ID_Cidade": 0, "Busca": ""}, "Lotes", "ID_Leiloes_Lote")
            if n % 50 == 0:
                print(f"    leilões realizados {n}/{len(leiloes)}: {len(lotes)} lotes", flush=True)
        return lotes

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        lotes = self._lotes_abertos(sessao)
        if self.incluir_encerrados:
            ids = {l["ID_Leiloes_Lote"] for l in lotes}
            lotes += [l for l in self._lotes_realizados(sessao) if l.get("ID_Leiloes_Lote") not in ids]
        imoveis = [l for l in lotes if eh_imovel(l) and not lote_de_teste(l.get("Lote"))
                   and (self.incluir_encerrados or lote_aberto(l))]
        print(f"    {len(lotes)} lotes, {len(imoveis)} imóveis; lendo descrição e documentos", flush=True)
        linhas = []
        for n, lote in enumerate(imoveis, 1):
            descricao = None
            try:
                info = sessao.post(f"ApiEngine/GetInfoLote/{lote['ID_Leiloes_Lote']}",
                                   {"ID_Leiloes_Lote": lote["ID_Leiloes_Lote"]}, tentativas=2)
                lista = info.get("Lista") or []
                descricao = (lista[0] if lista else {}).get("Descricao")
            except Exception as e:
                print(f"    lote {lote['ID_Leiloes_Lote']}: sem descrição ({e})", flush=True)
            time.sleep(PAUSA)
            docs = documentos(sessao.get_html(lote.get("URLlote") or ""), site["origin"]) if lote.get("URLlote") else {}
            time.sleep(PAUSA)
            linhas.append(dict(linha_do_lote(lote, site, descricao, docs), escopo_coleta=self.escopo))
            if n % 100 == 0:
                print(f"    {n}/{len(imoveis)} imóveis lidos", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        """Devolve 0 se todos os sites foram, 2 se algum falhou (rodar de novo tenta outra vez)."""
        if not SITES_PLATAFORMA.exists():
            raise SystemExit(f"Falta {SITES_PLATAFORMA}: rode antes com --descobrir.")
        sites = pd.read_csv(SITES_PLATAFORMA, dtype=str).fillna("")
        if dominios:
            sites = sites[sites["dominio"].isin(dominios)]
        prog = self.gravador.progresso(nova=refazer)
        if prog.get("escopo", self.escopo) != self.escopo:
            print(f"[{PLATAFORMA}] a coleta em andamento era '{prog['escopo']}'; começando outra '{self.escopo}'",
                  flush=True)
            prog = self.gravador.progresso(nova=True)
        prog["escopo"] = self.escopo
        coleta = prog["coleta"]
        pendentes = [s for s in sites.to_dict("records") if s["dominio"] not in prog["feitos"]]
        if limite:
            pendentes = pendentes[:limite]
        print(f"[{PLATAFORMA}] coleta {coleta} ({self.escopo}): {len(sites)} sites, já feitos "
              f"{len(prog['feitos'])}, agora {len(pendentes)}", flush=True)
        for i, site in enumerate(pendentes, 1):
            t0 = time.time()
            print(f"[{PLATAFORMA}] {i}/{len(pendentes)} {site['dominio']}", flush=True)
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
        if not faltam and not dominios:
            prog["terminada"] = True
            self.gravador.salvar_progresso(prog)
        total = sum(prog["feitos"].values())
        print(f"[{PLATAFORMA}] coleta {coleta}: {len(prog['feitos'])} de {len(sites)} sites, {total} imóveis"
              + (f"; faltam {len(faltam)}" if faltam else ("; sites pedidos concluídos" if dominios else "; terminada")),
              flush=True)
        return 0 if not faltam else 2
