"""
Sites de leiloeiros feitos na Plataforma Leiloar (rodapé "Plataforma Leiloar", link plataformaleiloar.com.br).

Como funciona
-------------
Não há API: tudo sai das páginas HTML. Há dois modelos de site: o novo (na raiz) e o antigo (em /externo/).
    {base}/bens/pesquisaAvancada         busca (POST) por categoria e situação do lote; as páginas
                                         seguintes são {base}/bens/pesquisaAvancada/page:N (a busca
                                         fica guardada na sessão)
    {base}/lote/<id>                     página do lote: categoria, título, descrição completa, situação,
                                         avaliação, lance inicial, incremento, lances, visitas, datas das
                                         praças (1ª/2ª hasta), local, processo/partes, fotos, visitação
    {base}/bens/arquivos/<id>/1          arquivos do lote (matrícula, laudo...)
    {base}/cabecalho/arquivos/<leilão>   arquivos do leilão (edital...); no modelo antigo {base}/arquivos/<leilão>
As categorias e as situações têm números diferentes em cada site: são lidas do formulário de busca.
Entram as categorias de imóvel (urbanos, rurais, comerciais e as subcategorias) e as situações
"aberto", "aguardando", "em andamento" e "venda direta".

1. --descobrir: reconhece a plataforma pela página inicial ("Plataforma Leiloar").
   Resultado: dados/leiloar_sites.csv.
2. Coleta: por site, a busca de imóveis abertos e a página de cada lote. Pausa de 0,5 s entre pedidos.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import time
from datetime import date, datetime
from urllib.parse import urljoin, urlsplit

import pandas as pd
import requests

from .comum import (RAIZ, Gravador, cidade_do_titulo, completar_pelo_texto, descobrir_por_marca, limpar_html,
                    linha_vazia, lote_de_teste, num_br, rotulo_saiu, sem_pregao, texto_da_pagina,
                    texto_de_imovel)

PLATAFORMA = "leiloar"
SITES_PLATAFORMA = RAIZ / "dados" / "leiloar_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 0.5
MAX_PAGINAS = 100
MARCA = re.compile(r"Plataforma Leiloar|plataformaleiloar\.com|action=\"(?:/externo)?/bens/pesquisaAvancada\"", re.I)

CAT_IMOVEL = re.compile(r"[íi]m[óo]ve|\bcasas?\b|apart|terren|\blotes?\b|ch[áa]car|s[íi]tio|fazend|galp[ãa]o|"
                        r"pr[ée]dio|\bsalas?\b|loja|garagem|rura|comercia|residen|sobrado|gleba|[áa]rea", re.I)
CAT_OUTRA = re.compile(r"ve[íi]cul|moto|caminh|[ôo]nibus|trator|m[áa]quin|equip|sucata|eletr|inform[áa]tic|"
                       r"m[óo]veis\b|gado|animal|aeronave|barco|a[çc]os|ferro|metais|res[íi]duo|materia", re.I)
STATUS_ABERTO = re.compile(r"abert|aguard|andamento|venda direta|loteamento|envie sua proposta|abre em breve", re.I)


# --- pedidos ---------------------------------------------------------------------------------

class Sessao:
    def __init__(self, origin: str):
        self.origin = origin.rstrip("/")
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA

    def pedir(self, metodo: str, caminho: str, tentativas: int = 4, **kw) -> requests.Response | None:
        url = caminho if caminho.startswith("http") else f"{self.origin}/{caminho.lstrip('/')}"
        erro = ""
        for t in range(tentativas):
            try:
                r = self.s.request(metodo, url, timeout=90, **kw)
                if r.status_code == 200:
                    return r
                if r.status_code == 404:
                    return None
                erro = f"HTTP {r.status_code}"
            except requests.RequestException as e:
                erro = type(e).__name__
            if t < tentativas - 1:
                espera = (5, 20, 60)[t]
                print(f"    {url}: {erro}; nova tentativa em {espera} s", flush=True)
                time.sleep(espera)
        raise RuntimeError(f"{url}: {erro}")

    def get(self, caminho: str, **kw) -> str:
        r = self.pedir("GET", caminho, **kw)
        return r.text if r is not None else ""


# --- 1. descobrir os sites -------------------------------------------------------------------

def descobrir(dominios: list[str] | None = None) -> pd.DataFrame:
    return descobrir_por_marca(MARCA, SITES_PLATAFORMA, PLATAFORMA, dominios)


# --- utilidades de leitura --------------------------------------------------------------------

def _texto(h: str | None) -> str | None:
    if not h:
        return None
    t = re.sub(r"\s+", " ", limpar_html(h) or "").strip()
    return t or None


def _texto_linhas(h: str | None) -> str | None:
    """Texto com quebras de linha nos <div>/<br>/<p> (a descrição completa vem em blocos)."""
    if not h:
        return None
    t = re.sub(r"<br\s*/?>|</div>|</p>|</li>", "\n", h, flags=re.I)
    t = html_lib.unescape(re.sub(r"<[^>]+>", " ", t))
    t = "\n".join(re.sub(r"[ \t\xa0]+", " ", x).strip() for x in t.splitlines())
    return re.sub(r"\n{2,}", "\n", t).strip() or None


def _reais(t: str | None) -> float | None:
    m = re.search(r"R\$\s*([\d.,]+)", t or "")
    v = num_br(m.group(1)) if m else None
    return v if v else None


def _data_br(t: str | None) -> str | None:
    """'30/11/2026 às 14:00:00' / '23/05/2023 a partir 14:40:00' -> '2026-11-30T14:00:00'."""
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})(?:\D{1,12}?(\d{1,2})[:h](\d{2}))?", t or "")
    if not m:
        return None
    d, mes, a, h, mi = m.groups()
    return f"{a}-{mes}-{d}T{int(h or 0):02d}:{mi or '00'}:00"


def base_do_site(url_final: str) -> str:
    """Modelo antigo: tudo debaixo de /externo."""
    return "/externo" if urlsplit(url_final).path.startswith("/externo") else ""


# --- 2. busca ----------------------------------------------------------------------------------

def _rotulo_depois(h: str, fim: int, limite: int) -> str:
    trecho = h[fim:limite]
    trecho = re.split(r"</label>|<input", trecho, maxsplit=1)[0]
    return _texto(trecho) or ""


def opcoes(h: str, campo: str) -> list[tuple[str, str, str]]:
    """Caixas do formulário de busca: [(valor, grupo, rótulo)]. campo = 'categoria_id' ou 'status_id'.
    Modelo novo: grupo em <span data-pa-nome>, e a caixa 'Toda a categoria' vale pelo grupo inteiro.
    Modelo antigo: a caixa do grupo (id = número do grupo) vem antes das subcategorias (data-pai)."""
    ins = [m for m in re.finditer(r"<input\b[^>]*>", h)
           if f'name="data[Bem][{campo}][]"' in m.group(0) and 'type="hidden"' not in m.group(0)]
    nomes_grupo, out = {}, []
    for k, m in enumerate(ins):
        tag = m.group(0)
        fim = ins[k + 1].start() if k + 1 < len(ins) else m.end() + 400
        rot = _rotulo_depois(h, m.end(), fim)
        v = re.search(r'value="([^"]*)"', tag)
        ident = re.search(r'\bid="([^"]*)"', tag)
        pai = re.search(r'data-pai="([^"]*)"', tag)
        if campo == "categoria_id" and not pai and "data-pa-categoria" not in tag and ident \
                and ident.group(1).isdigit():
            nomes_grupo[ident.group(1)] = rot              # caixa de grupo do modelo antigo
            continue
        if not v or not v.group(1):
            continue
        if pai:
            grupo = nomes_grupo.get(pai.group(1), "")
        else:
            nomes = re.findall(r"data-pa-nome>\s*([^<]+?)\s*<", h[:m.start()])
            grupo = html_lib.unescape(nomes[-1]) if nomes else ""
        out.append((v.group(1), grupo, rot))
    return out


def categorias_imovel(h: str) -> list[str]:
    vals = []
    for v, grupo, rot in opcoes(h, "categoria_id"):
        nome = grupo if rot.lower().startswith("toda") else rot
        if CAT_IMOVEL.search(nome) and not (CAT_OUTRA.search(nome) and not re.search(r"[íi]m[óo]ve", nome, re.I)):
            vals.append(v)
    return list(dict.fromkeys(vals))


def situacoes_abertas(h: str) -> list[str]:
    return list(dict.fromkeys(v for v, _, rot in opcoes(h, "status_id") if STATUS_ABERTO.search(rot)))


def lotes_da_busca(h: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r'href="(?:https?://[^/"]+)?(?:/externo)?/lote/(\d+)(?:/[^"]*)?"', h or "")))


def leiloes_da_pagina(h: str) -> list[str]:
    """Links dos leilões na página inicial: '/externo/leilao/815/leilao-judicial-...'."""
    return list(dict.fromkeys(re.findall(r'href="((?:https?://[^/"]+)?(?:/externo)?/leilao/\d+(?:/[^"]*)?)"', h or "")))


# --- 3. página do lote -> uma linha --------------------------------------------------------------

def arquivos(h: str, origin: str) -> list[tuple[str, str]]:
    """Tabela 'Nome | Descrição | Arquivo' (lote ou leilão) ou lista de links -> [(nome, url)]."""
    out = []
    for linha in re.findall(r"<tr>(.*?)</tr>", h or "", re.S):
        tds = re.findall(r"<td[^>]*>(.*?)</td>", linha, re.S)
        m = re.search(r'href="([^"]+)"', linha)
        if tds and m:
            nome = " ".join(x for x in (_texto(tds[0]), _texto(tds[1]) if len(tds) > 2 else None) if x)
            out.append((nome or "arquivo", urljoin(origin + "/", html_lib.unescape(m.group(1)))))
    if not out:
        for url, nome in re.findall(r'<a[^>]+href="([^"#]+)"[^>]*>(.*?)</a>', h or "", re.S):
            if re.search(r"\.(pdf|jpe?g|png|docx?)\b|arquivo", url, re.I):
                out.append((_texto(nome) or "arquivo", urljoin(origin + "/", html_lib.unescape(url))))
    return out


def documentos(lista: list[tuple[str, str]]) -> dict:
    out = {"url_edital": [], "url_matricula": [], "outros_documentos": []}
    for nome, url in lista:
        n = nome.lower()
        chave = "url_matricula" if "matr" in n else "url_edital" if "edital" in n else "outros_documentos"
        if url not in out[chave]:
            out[chave].append(url)
    return {k: " | ".join(v) or None for k, v in out.items()}


def ids_de_arquivos(h: str) -> tuple[str | None, str | None]:
    """(caminho dos arquivos do lote, caminho dos arquivos do leilão)."""
    m = re.search(r'data-href="([^"]*/bens/arquivos/\d+/\d+)"', h)
    lote = m.group(1) if m else None
    m = re.search(r'href="([^"]*/cabecalho/arquivos/\d+)"', h) or re.search(r'href="((?:/externo)?/arquivos/\d+)"', h)
    return lote, (m.group(1) if m else None)


def linha_do_lote(html: str, site: dict, lote_id: str, url: str, docs: list[tuple[str, str]] | None = None) -> dict:
    origin = site["origin"].rstrip("/")
    h = re.sub(r"<script\b.*?</script>|<style\b.*?</style>|<!--.*?-->", "", html, flags=re.S | re.I)

    m = re.search(r'<i class="fa fa-tag"></i>\s*([^<]+)</a>', h) or re.search(r'<h5 class="mb-4">\s*([^<]+)</h5>', h)
    categoria = _texto(m.group(1)) if m else None
    m = re.search(r'<h5 class="mt-2">(.*?)</h5>', h, re.S) \
        or re.search(r"<h6>\s*Descri[çc][ãa]o do bem:\s*</h6>\s*<p[^>]*>(.*?)</p>", h, re.S)
    titulo = _texto(m.group(1)) if m else None
    m = re.search(r"<h6[^>]*>\s*DESCRI[ÇC][ÃA]O COMPLETA\s*</h6>(.*?)(?:<hr\b|<h6[^>]*>\s*MANIFESTOS|<ul class=\"nav)", h, re.S)
    descricao = _texto_linhas(m.group(1)) if m else None
    if descricao and titulo and descricao.startswith(titulo):
        pass
    m = re.search(r'class="(?:btn btn-\w+ btn-block p-2 mb-4|badge badge-\w+ p-2 float-lg-right)"[^>]*>\s*([^<]+?)\s*<', h)
    status = m.group(1).strip() if m else None
    m = re.search(r'class="badge badge-\w+ mt-2"[^>]*>\s*([^<]+?)\s*<', h)
    status_leilao = m.group(1).strip() if m else None
    m = re.search(r'<h6 class="text-center mb-3">\s*<strong>(.*?)</strong>', h, re.S)
    nome_leilao = _texto(m.group(1)) if m else None
    m = re.search(r"<b>\s*LOCAL:\s*</b>\s*([^<]+)", h)
    local = _texto(m.group(1)) if m else None
    m = re.search(r'title="Ver mais lotes nessa cidade"[^>]*>(?:\s*<i[^>]*></i>)?\s*([^<]+)<', h)
    cidade_uf = _texto(m.group(1)) if m else None

    # datas: '<b>1ª Hasta</b><p> 30/11/2026 às 14:00:00</p>' / '<b>Avaliação</b><p> 23/05/2023 a partir 14:40:00</p>'
    datas = [(_texto(r), _data_br(d)) for r, d in
             re.findall(r"<b[^>]*>\s*([^<]{2,40}?)\s*</b>\s*<p>\s*(\d{2}/\d{2}/\d{4}[^<]*)</p>", h)]
    datas = [(r, d) for r, d in datas if d]
    # valores: modelo novo com rótulo; antigo '<b>: </b>R$ 155.000,00' (um por praça)
    rot_val = {(_texto(r) or "").rstrip(":").lower(): v for r, v in
               re.findall(r"<(?:strong|b)>\s*([^<:]{0,40}):?\s*</(?:strong|b)>\s*(R\$\s*[\d.,]+|\d+)", h)}
    sem_rotulo = [_reais(v) for v in re.findall(r"<b>\s*:\s*</b>\s*(R\$\s*[\d.,]+)", h)]
    avaliacao = _reais(rot_val.get("avaliação") or rot_val.get("valor de avaliação"))
    lance = _reais(rot_val.get("lance inicial") or rot_val.get("lance mínimo") or rot_val.get("valor mínimo")
                   or rot_val.get("valor de venda") or next((v for k, v in rot_val.items()
                                                             if re.search(r"lance|venda|m[íi]nimo|pre[çc]o", k)), None))
    lances_praca = [None, None, None]
    if sem_rotulo:
        for i, v in enumerate(sem_rotulo[:3]):
            lances_praca[i] = v
        if datas and re.search(r"avalia", datas[0][0] or "", re.I) and not avaliacao:
            avaliacao = sem_rotulo[0]
    for k, v in rot_val.items():            # felipefrazao: '<strong>1ª Praça:</strong> R$ 1.895.375,03'
        m = re.fullmatch(r"(\d)\s*[ªº°]?\s*(?:pra[çc]a|leil[ãa]o|hasta)", k)
        if m and 1 <= int(m.group(1)) <= 3 and lances_praca[int(m.group(1)) - 1] is None:
            lances_praca[int(m.group(1)) - 1] = _reais(v)
    incremento = _reais(rot_val.get("incremento"))
    m = re.search(r"Visitas:\s*(?:</strong>)?\s*([\d.]+)", h)
    visitas = int(m.group(1).replace(".", "")) if m else None
    m = re.search(r"<strong>\s*Lances:\s*</strong>\s*(\d+)", h) or re.search(r"TOTAL DE\s*(\d+)\s*LANCE", h)
    qtd_lances = int(m.group(1)) if m else None
    partes = {(_texto(r) or "").lower(): _texto(v) for r, v in
              re.findall(r"<strong>\s*([^<:]{3,30}):\s*</strong>\s*<span>(.*?)</span>", h, re.S)}

    def parte(*chaves):
        return next((v for k, v in partes.items() if any(k.startswith(c) for c in chaves) and v), None)

    # visitação / retirada / observações (abas no modelo novo, balões no antigo)
    extras = {}
    for nome, ident in (("visitacao", "tab-visitacao"), ("retirada", "tab-retirada"), ("observacoes", "tab-obs")):
        m = re.search(rf'id="{ident}"[^>]*>(.*?)</div>', h, re.S)
        if m and _texto(m.group(1)):
            extras[nome] = _texto_linhas(m.group(1))
    for conteudo, nome in re.findall(r'data-content="([^"]+)"[^>]*>\s*(Visita[çc][ãa]o|Retirada|OBS)\s*<', h):
        extras.setdefault(nome.lower(), _texto(html_lib.unescape(conteudo)))
    fotos = []
    for u in re.findall(r'(?:href|src)="([^"]*/arquivos/bem_foto/[^"]+)"', h):
        u = urljoin(url, html_lib.unescape(u))
        if u not in fotos:
            fotos.append(u)
    m = re.search(r"/(?:cabecalho/arquivos|autorizacao|escolha-auditorio)/(\d+)", h) \
        or re.search(r'href="(?:/externo)?/arquivos/(\d+)"', h) or re.search(r'action="(?:/externo)?/leilao/(\d+)"', h)
    leilao_id = m.group(1) if m else None
    m = re.search(r"maps\?q=(-?\d+\.\d+),\s*(-?\d+\.\d+)|@(-?\d+\.\d+),(-?\d+\.\d+)", h)
    lat, lon = ((float(m.group(1) or m.group(3)), float(m.group(2) or m.group(4))) if m else (None, None))

    praca = {}
    for i, (rot, d) in enumerate(datas[:3], 1):
        m = re.match(r"(\d)\s*[ªº°]", rot or "")
        praca[int(m.group(1)) if m else i] = d
    hoje = datetime.now().isoformat(timespec="minutes")
    com_data = sorted(praca)
    praca_atual = next((k for k in com_data if praca[k] >= hoje), None)
    if lance is None:
        lance = lances_praca[(praca_atual or 1) - 1] if any(lances_praca) else None
    cidade, uf = None, None
    for t in (cidade_uf, local):
        mm = re.match(r"\s*(.+?)\s*[,\-/]\s*([A-Z]{2})\s*$", t or "")
        if mm:
            cidade, uf = mm.group(1).strip(), mm.group(2)
            break
    nl = f"{nome_leilao or ''} {status_leilao or ''} {status or ''}".lower()
    processo = parte("processo") or (re.search(r"\b(\d{7}-?\d{2}\.?\d{4}\.?\d\.?\d{2}\.?\d{4}|\d{20})\b",
                                               nome_leilao or "") or [None, None])[1]
    judicial_ = True if (processo or re.search(r"\btj[a-z]{2,3}\b|vara|trt|trf|pgfn|justi[çc]a", nl)) else None
    venda_direta = "venda direta" in nl or "venda direta" in (titulo or "").lower()

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": lote_id, "url_lote": url, "leilao_id": leilao_id, "leilao_titulo": nome_leilao,
        "url_leilao": f"{origin}{base_do_site(url)}/leilao/{leilao_id}" if leilao_id else None,
        "modalidade": "Venda Direta" if venda_direta else ("Judicial" if judicial_ else None),
        "judicial": judicial_, "venda_direta": venda_direta,
        "status_lote": status, "status_leilao": status_leilao, "praca_atual": praca_atual,
        "data_1_praca": praca.get(1), "data_2_praca": praca.get(2), "data_3_praca": praca.get(3),
        "data_encerramento": praca[com_data[-1]] if com_data else None,
        "valor_avaliacao": avaliacao,
        "lance_inicial_1": lances_praca[0] or (lance if len(com_data) <= 1 else None),
        "lance_inicial_2": lances_praca[1], "lance_inicial_3": lances_praca[2],
        "lance_inicial_atual": lance, "incremento": incremento or None,
        "qtd_lances": qtd_lances, "visitas": visitas,
        "categoria": categoria, "tipo_imovel": categoria,
        "titulo": titulo, "descricao": descricao,
        "observacao": " | ".join(f"{k}: {v}" for k, v in extras.items() if v)[:5000] or None,
        "uf": uf, "cidade": cidade, "latitude": lat, "longitude": lon,
        "processo": processo, "exequente": parte("exequente", "autor"), "executado": parte("executad", "réu"),
        "vara": parte("vara", "juízo", "juizo"), "comitente": parte("comitente"),
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "json_original": json.dumps({"datas": datas, "valores": {k: v for k, v in rot_val.items()},
                                     "valores_sem_rotulo": sem_rotulo, "partes": partes, "extras": extras,
                                     "local": local, "cidade_uf": cidade_uf, "documentos": docs or []},
                                    ensure_ascii=False),
        "texto_pagina": texto_da_pagina(html),
        "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    linha.update(documentos(docs or []))
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    completar_pelo_texto(linha, titulo, descricao, " ".join(v for v in extras.values() if v))
    return linha


def eh_imovel(linha: dict) -> bool:
    """Categoria do lote de imóvel ou, se genérica, título/descrição de imóvel."""
    cat = linha.get("categoria") or ""
    if CAT_IMOVEL.search(cat) and not (CAT_OUTRA.search(cat) and not re.search(r"[íi]m[óo]ve", cat, re.I)):
        return True
    if CAT_OUTRA.search(cat):
        return False
    return texto_de_imovel(linha.get("titulo"), linha.get("descricao"))


def lote_aberto(linha: dict, hoje: str | None = None) -> bool:
    if rotulo_saiu(linha.get("status_lote")) or re.search(r"fechad|arrematad", linha.get("status_lote") or "", re.I):
        return False
    if sem_pregao(linha):
        return True
    datas = [linha.get(c) for c in ("data_1_praca", "data_2_praca", "data_3_praca") if linha.get(c)]
    return not datas or max(datas) >= (hoje or date.today().isoformat())


# --- 4. coleta -----------------------------------------------------------------------------------

class LeiloarColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        self.incluir_encerrados = incluir_encerrados
        self.escopo = "todos" if incluir_encerrados else "abertos"

    def _pelos_leiloes(self, sessao: Sessao, home: str) -> list[str]:
        """Sites sem busca: os lotes de cada leilão listado na página inicial."""
        ids = []
        for link in leiloes_da_pagina(home):
            if re.search(r"teste|simulador", link, re.I):
                continue
            time.sleep(PAUSA)
            h = sessao.get(link)
            for pg in range(1, MAX_PAGINAS + 1):
                novos = [i for i in lotes_da_busca(h) if i not in ids]
                ids += novos
                if not novos or f"page:{pg + 1}" not in h:
                    break
                time.sleep(PAUSA)
                h = sessao.get(re.sub(r"/page:\d+$", "", link.rstrip("/")) + f"/page:{pg + 1}")
        return ids

    def _busca(self, sessao: Sessao, base: str, form: str) -> list[str]:
        """Lotes da busca. Sem subcategoria de imóvel para marcar (o site só tem grupos, sem número),
        busca todas as categorias e a separação fica pela página do lote."""
        cats = categorias_imovel(form)
        if not cats:
            print("    sem subcategoria de imóvel no formulário: busca todos os lotes abertos", flush=True)
        dados = [("_method", "POST")] + [("data[Bem][categoria_id][]", c) for c in cats]
        if not self.incluir_encerrados:
            dados += [("data[Bem][status_id][]", s) for s in situacoes_abertas(form)]
        r = sessao.pedir("POST", f"{base}/bens/pesquisaAvancada", data=dados)
        h = r.text if r is not None else ""
        ids = lotes_da_busca(h)
        for pg in range(2, MAX_PAGINAS + 1):
            if f"page:{pg}" not in h:
                break
            time.sleep(PAUSA)
            h = sessao.get(f"{base}/bens/pesquisaAvancada/page:{pg}")
            novos = [i for i in lotes_da_busca(h) if i not in ids]
            if not novos:
                break
            ids += novos
        return ids

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        r = sessao.pedir("GET", "/")
        base = base_do_site(r.url) if r is not None else ""
        form = r.text if r is not None and "categoria_id" in r.text else sessao.get(f"{base}/bens/pesquisaAvancada")
        ids = self._busca(sessao, base, form)
        if not ids and r is not None and leiloes_da_pagina(r.text):
            ids = self._pelos_leiloes(sessao, r.text)
            print(f"    busca vazia: {len(ids)} lotes pelos leilões da página inicial", flush=True)
        linhas, docs_leilao = [], {}
        for lote_id in ids:
            url = f"{sessao.origin}{base}/lote/{lote_id}"
            time.sleep(PAUSA)
            h = sessao.get(url)
            if not h:
                continue
            arq_lote, arq_leilao = ids_de_arquivos(h)
            docs = []
            if arq_lote:
                time.sleep(PAUSA)
                docs += arquivos(sessao.get(arq_lote, headers={"X-Requested-With": "XMLHttpRequest"}), sessao.origin)
            if arq_leilao:
                if arq_leilao not in docs_leilao:
                    time.sleep(PAUSA)
                    docs_leilao[arq_leilao] = arquivos(sessao.get(arq_leilao, headers={"X-Requested-With":
                                                                                      "XMLHttpRequest"}), sessao.origin)
                docs += docs_leilao[arq_leilao]
            linha = linha_do_lote(h, site, lote_id, url, docs)
            if lote_de_teste(linha["titulo"]) or not eh_imovel(linha):
                continue
            if not self.incluir_encerrados and not lote_aberto(linha):
                continue
            linhas.append(dict(linha, escopo_coleta=self.escopo))
        print(f"    {len(ids)} lotes na busca de imóveis; {len(linhas)} imóveis", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
