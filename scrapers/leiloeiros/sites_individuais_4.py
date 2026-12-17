"""Sites individuais, 4ª parte (ver individuais.py e sites_individuais.py)."""
from __future__ import annotations

import html as html_lib
import json
import re
import time
from datetime import datetime

from .comum import num_br, sem_acento
from .html_util import (PAUSA, Sessao, acha, colunas_documentos, colunas_fotos, com_intermediario, data_br, linhas, links_de_arquivo, reais, sem_codigo, txt)
from .sites_individuais import PROCESSO, pracas
from .sites_individuais_2 import inteiro
from .sites_individuais_3 import data_utc, documentos, reais_antes
from .softgt import _UF_NOME as UF_NOME


def cidade_uf(t: str | None) -> tuple[str | None, str | None]:
    """"... Bairro X. Campo Grande-MS" -> ("Campo Grande", "MS")."""
    m = re.search(r"([A-ZÀ-Ú][\wÀ-ú']+(?: (?:d[aeo]s? )?[A-ZÀ-Ú][\wÀ-ú']+){0,4})\s?[-/–]\s?([A-Z]{2})\b", t or "")
    return (m.group(1), m.group(2)) if m and m.group(2) in UF_NOME.values() else (None, None)


# --- lancecertoleiloes.com.br ------------------------------------------------------------
# /filtro/imoveis traz todos os imóveis abertos em uma página só (a maioria é da CAIXA). TESTEVIP é o leilão de teste.

def lancecerto_listar(s: Sessao) -> dict:
    links = dict.fromkeys(re.findall(r'href="(?:\.\.)?(/leilao/[^/"]+/lote/\d+)"', s.get("/filtro/imoveis")))
    return {s.url(u): {} for u in links if "TESTE" not in u.upper()}


def lancecerto_ler(h: str, url: str, item: dict, orig: str) -> dict:
    t = txt(h)
    corpo = t.split("Categoria :", 1)[-1].split("Local do leilão :")[0]
    rotulos = r"Situação|Avaliação|Data leilão|Endereço|Cidade|Estado|Descrição|Processo|Fiel depositário|Exequente|Executado|Local de Guarda|As fotos são"

    def campo(nome: str) -> str | None:
        return acha(rf" {nome} : (?:R\$ : )?(.*?) ?(?=(?:{rotulos}) :|As fotos são|$)", " " + corpo)
    tipo, situacao = acha(rf"^ ?(.+?) (?={rotulos})", corpo), campo("Situação")
    cidade = re.sub(r"\s*\((?:Interior|Capital)\)", "", campo("Cidade") or "") or None
    uf = UF_NOME.get(sem_acento(campo("Estado") or "").upper())
    quando = data_br(campo("Data leilão"))
    comitente = acha(r" Aces \| \d+ (.+?) Lote \w+ ", t)
    descricao, caixa = campo("Descrição"), "CAIXA" in (comitente or "").upper()
    atual, n = num_br((acha(r"Valor atual R\$ ([\d.]+ ?,\d{2})", t) or "").replace(" ", "")), inteiro(acha(r"Lances \( (\d+) \)", t))
    return {
        "lote_id": url.rsplit("/", 1)[-1], "leilao_codigo": acha(r"/leilao/([^/]+)/", url), "numero_lote": acha(r" Lote (\w+) ", t),
        "observacao": (n_vip := acha(r" ID: (\d+)", t)) and f"ID no sistema da VIP: {n_vip}", "tipo_imovel": tipo, "titulo": " - ".join(x for x in (tipo, cidade and f"{cidade}/{uf}" if uf else cidade) if x),
        "comitente": comitente and re.sub("CAIXA ECONOMICA FEDE$", "CAIXA ECONOMICA FEDERAL", comitente), "status_lote": acha(r"Status: (\w+)", t),
        "modalidade": "Judicial" if campo("Processo") else "Extrajudicial" if caixa else None, "judicial": True if campo("Processo") else False if caixa else None,
        "ocupado": {"ocupado": True, "desocupado": False}.get((situacao or "").lower()), "cidade": cidade, "uf": uf, "endereco": campo("Endereço"),
        "descricao": descricao, "processo": campo("Processo"), "exequente": campo("Exequente"), "executado": campo("Executado"),
        "valor_avaliacao": num_br(acha(r"([\d.]+,\d{2})", campo("Avaliação"))), "incremento": reais("Incremento:", t),
        "maior_lance": atual if n else None, "qtd_lances": n, **pracas({1: quando}, {1: reais("Lance inicial:", t)}),
        **colunas_documentos([(b, u) for b, u in documentos(h, orig, r"(?i)^(?:edital|matr|laudo|anexo)")]),
        **colunas_fotos(re.findall(r'"(https://[^"]+/controle/galeria/[^"]+\.(?:jpe?g|png|webp))"', h), orig),
        "_matricula": acha(r"(?i)matr[íi]cula:? (\d[\d.]*)", descricao), "_pagina": f"<p>Categoria : {html_lib.escape(corpo)}</p>"}


# --- cristianoescolaleiloes.com.br -------------------------------------------------------
# Cada página traz os dados prontos, em JSON.

def dados_inertia(h: str) -> dict:
    m = re.search(r"(?s)<script[^>]*\bdata-page\b[^>]*>(.*?)</script>", h)
    if not m:
        raise RuntimeError("dados da página não encontrados: o site pode ter mudado")
    return json.loads(html_lib.unescape(m.group(1)))["props"]


def cristiano_listar(s: Sessao) -> dict:
    out = {}
    for pagina in range(1, 100):
        p = dados_inertia(s.get("/leiloes", {"page": pagina}))["items"]
        for x in p["data"]:
            if x.get("kind") == "lot":
                datas = [f"{d['date']} {d.get('time') or ''}" if (d := x.get(k)) else None for k in ("firstAuction", "secondAuction", "thirdAuction")]
                out[x["link"]] = {"titulo": x["title"], "situacao": x.get("status"), "datas": datas}
        time.sleep(PAUSA)
        if pagina >= p["last_page"]:
            break
    return out


def cristiano_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    j = {k: v for k, v in dados_inertia(h)["lot"].items() if k not in ("bids", "proposals")}
    if j.get("category") != "imoveis":
        return None
    ficha = {c["label"]: c["value"] for c in j.get("characteristics") or [] if c.get("value") not in (None, "", "Não Informado")}
    endereco, tipo_leilao = ficha.pop("Localização do imóvel", None), j.get("auctionType") or ""
    datas = {n: data_br(d) for n, d in enumerate(item.get("datas") or [], 1) if d}
    atual = next((n for n, r in enumerate(("primeiro", "segundo", "terceiro"), 1) if r in (j.get("roundLabel") or "").lower()), 1)
    valor, descricao = num_br(acha(r"([\d.]+,\d{2})", j.get("initialPrice"))), linhas(j.get("description"))
    cidade, uf = cidade_uf(endereco)
    ocupado = ficha.get("Situação do imóvel", "").lower()
    direta = "direta" in tipo_leilao.lower()
    colunas = pracas(datas or {1: (j.get("endsAt") or "")[:19]}, {atual: valor})
    return {
        "lote_id": str(j["id"]), "leilao_id": str(j["auctionId"]), "titulo": j["title"], "url_leilao": url.split("/lotes/")[0],
        "modalidade": tipo_leilao.replace("Leilão ", "") or None, "judicial": True if tipo_leilao == "Leilão Judicial" else False if "Extra" in tipo_leilao else None,
        "venda_direta": direta, "status_lote": "Encerrado" if j.get("isClosed") else j.get("status"), "tipo_imovel": ficha.get("Tipo de imóvel"),
        "endereco": endereco, "cidade": cidade, "uf": uf, "descricao": descricao, "processo": acha(PROCESSO, txt(descricao)),
        "ocupado": False if "desocupad" in ocupado else True if "ocupad" in ocupado else None,
        "observacao": " | ".join(f"{k}: {v}" for k, v in ficha.items()) or None, "incremento": num_br(acha(r"([\d.]+,\d{2})", j.get("increment"))),
        "maior_lance": num_br(acha(r"([\d.]+,\d{2})", j.get("currentBid"))) if (j.get("currentBidCents") or 0) != (j.get("minNextBidCents") or 0) else None,
        **colunas, "lance_inicial_atual": valor,
        **colunas_documentos(([("Edital", j["editalUrl"])] if j.get("editalUrl") else [])
                             + [(d.get("label") or "", d["url"]) for k in ("documents", "auctionDocuments") for d in j.get(k) or [] if d.get("url")]),
        **colunas_fotos([m["url"] for m in j.get("media") or [] if m.get("type") == "image"], orig), "_json": j,
        "_pagina": f"<p>{html_lib.escape(j['title'])}</p>{j.get('description') or ''}"}


# --- leiloesbrasilcassiano.com.br --------------------------------------------------------
# A agenda vem do leilão mais distante para o mais antigo (centenas de páginas): para quando a página só tem data passada.

def cassiano_listar(s: Sessao) -> dict:
    hoje, leiloes, out = datetime.now().isoformat()[:10], {}, {}
    for pagina in range(1, 100):
        h = sem_codigo(s.get("/leilao/agenda/", {"page": pagina}))
        achados = re.findall(r'(?s)<a href="(/leiloes/leilao/[^"]+)"[^>]*title="([^"]*)"(.*?)</a>', h)
        if not achados and pagina == 1:
            raise RuntimeError("agenda sem leilões: o site pode ter mudado")
        datas = []
        for u, titulo, b in achados:
            d, hora = data_br(acha(r"(\d{2}/\d{2}/\d{4})", txt(b))), acha(r"(\d{1,2}:\d{2})", txt(b))
            datas.append(d)
            if d and d[:10] >= hoje:
                leiloes[u] = {"leilao": s.url(u), "leilao_titulo": html_lib.unescape(titulo), "data": f"{d[:10]}T{hora.zfill(5)}:00" if hora else d}
        time.sleep(PAUSA)
        if not any(d and d[:10] >= hoje for d in datas) or f"?page={pagina + 1}\"" not in h:
            break
    for u, item in leiloes.items():
        h = s.get(u)                                     # o link do lote fica no onclick da linha
        comum = {**item, "edital": acha(r"(/leiloes/edital/\d+)", h), "comitente": txt(acha(r'(?s)class="comitente">.*?</div>\s*<div[^>]*>(.*?)</div>', h)) or None}
        for b in re.findall(r"(?s)<tr onclick=.*?</tr>", h):
            if lote := acha(r"window\.open\('(/leiloes/lote/[^']+)'", b):
                celulas = re.findall(r"(?s)<td[^>]*>(.*?)</td>", b)
                out[s.url(lote)] = {"titulo": txt(celulas[1]) if len(celulas) > 1 else None, "lote_id": acha(r"la-grid-status-(\d+)", b),
                                      "situacao": acha(r'<td id="la-grid-status[^"]*" title="([^"]*)"', b), **comum}
        time.sleep(PAUSA)
    return out


def cassiano_ler(h: str, url: str, item: dict, orig: str) -> dict:
    t, processo = txt(h), item.get("titulo") or ""
    descricao = acha(r" Descrição (.+?) (?:Arquivos para download|Lanços Lanço Inicial)", t)
    cabeca = item.get("leilao_titulo") or ""
    partes = re.split(r"\s*/\s*(?=EXEQUENTE|EXECUTAD|AUTOR|R[ÉE]U|REQUER)", processo)
    nome = {k: next((p.split(":", 1)[1].strip() for p in partes if re.match(rx, p) and ":" in p), None)
            for k, rx in (("exequente", "EXEQUENTE|AUTOR|REQUERENTE"), ("executado", "EXECUTAD|R[ÉE]U|REQUERID"))}
    judicial = bool(re.search(r"(?i)\bvara\b|justi[çc]a|comarca", cabeca) or acha(PROCESSO, processo))
    quando = item.get("data")
    vara = acha(r"(?i)LEIL[ÃA]O D[AO] (.+?)\s*[-–(]*\s*(?:MINAS GERAIS|MG\b|SOMENTE|$)", cabeca) if judicial else None
    docs = [(b, u) for b, u in documentos(h, orig, r"(?i)edital|matr|laudo|avalia|anexo") if "/lote/" not in u]
    return {
        "lote_id": item.get("lote_id") or url.rstrip("/").rsplit("/", 1)[-1][-80:], "leilao_id": acha(r"/edital/(\d+)", item.get("edital")),
        "numero_lote": acha(r"Lote - (\w+)", t), "leilao_titulo": cabeca or None, "url_leilao": item.get("leilao"),
        "titulo": (descricao or processo)[:150] if processo.upper().startswith("PROCESSO") else processo or None, "descricao": descricao,
        "observacao": processo or None, "modalidade": "Judicial" if judicial else None, "judicial": True if judicial else None,
        "processo": acha(PROCESSO, processo), **nome, "vara": vara, "comarca": acha(r"(?i)comarca de ([A-ZÀ-Úa-zà-ú' ]+?)\s*(?:[-–(]|MINAS|$)", cabeca), "comitente": item.get("comitente"), "incremento": reais("Incremento:", t),
        "maior_lance": reais("Lanço Atual", t), "qtd_lances": inteiro(acha(r" Lanços: (\d+)", t)), **pracas({1: quando}, {1: reais("Lanço Inicial:", t)}),
        "status_lote": item.get("situacao"), **colunas_documentos(docs or ([("Edital", orig + item["edital"])] if item.get("edital") else [])),
        **colunas_fotos([u for u in re.findall(r'(?:src|href)="(/media/[^"]+\.(?:jpe?g|png|webp))"', h, re.I) if not re.search(r"inconestatus|comitente|principal", u)], orig)}


# --- manaleiloes.com.br ------------------------------------------------------------------
# Um pedido só devolve todos os lotes, já com tudo. O evento "DIRECT" é venda direta e não tem data.
# state/city são do leiloeiro (Rondonópolis); o lugar do imóvel está em location.

def mana_listar(s: Sessao) -> dict:
    lotes = json.loads(s.get("https://api.manaleiloes.com.br/api/v1/lots/list", ajax="json") or "[]")
    if not lotes:
        raise RuntimeError("nenhum lote: o site pode ter mudado")
    out = {}
    for x in lotes:
        if (x.get("category") or {}).get("type") == "PROPERTIES" and x.get("status") != "AUCTIONED" and (x.get("event") or {}).get("status") == "PUBLISHED":
            j = {k: v for k, v in x.items() if k != "user" and v not in (None, "", "0")}
            j["event"] = {k: v for k, v in j["event"].items() if k != "user"}
            out[s.url(f"/eventos/{x['eventId']}/{x['id']}")] = {"titulo": x["name"], "_pedir": "/", "lote": j}
    return out or {s.url("/eventos"): {"_pedir": "/"}}   # há lotes, mas nenhum imóvel agora


def mana_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    if not (j := item.get("lote")):
        return None
    e, local, direta = j["event"], j.get("location"), j["event"].get("type") == "DIRECT"
    cidade, uf = next(((c, u) for c, u in map(cidade_uf, (j.get("region"), local, j.get("description"))) if c), (None, None))
    valor, situacao = num_br(j.get("initialPrice")), (j.get("statusItem") or "").lower()
    # arquivos do formato antigo (sem pasta no nome) não existem mais no site
    arq = {k: [f"{orig}/midia/{x.strip()}" for x in (j.get(k) or "").split(",") if "/" in x] for k in ("trRegistry", "attachments", "photos")}
    fim = (j.get("endsAt") or e.get("endDate") or "")[:19] or None
    return {
        "lote_id": j["id"], "leilao_id": j.get("eventId"), "leilao_codigo": e.get("number"), "leilao_titulo": e.get("name"), "comitente": e.get("name"),
        "numero_lote": acha(r"(\w+)$", j.get("publicName")), "titulo": j["name"], "descricao": j.get("description"), "observacao": j.get("noticeResume"),
        "modalidade": "Venda Direta" if direta else None, "venda_direta": direta, "tipo_imovel": j["category"].get("name"),
        "endereco": local if re.search(r"\d", local or "") else None, "cidade": cidade, "uf": uf,
        "ocupado": False if "desocupad" in situacao else True if "ocupad" in situacao else None, "valor_mercado": num_br(j.get("marketPrice")),
        "incremento": num_br(j.get("incrementValue")), "visitas": (j.get("statistics") or {}).get("views"), **pracas({1: fim}, {1: valor}), "lance_inicial_atual": valor,
        **colunas_documentos([(n, u.replace(" ", "%20")) for n, k in (("Matrícula", "trRegistry"), ("Edital", "attachments")) for u in arq[k]]),
        **colunas_fotos(arq["photos"], orig), "_json": j,
        "_pagina": f"<p>{html_lib.escape(j['name'])}</p><p>{html_lib.escape(j.get('description') or '')}</p><p>{html_lib.escape(j.get('noticeResume') or '')}</p>"}


# --- marcoleiloes.com.br e simoesleiloes.com.br ------------------------------------------
# Outra versão antiga da Suporte Leilões (fora da API que suporteleiloes.py usa).

def suporte_categoria_listar(s: Sessao) -> dict:
    out = {}
    for pagina in range(1, 50):
        h = s.get("/categoria/Imóveis", {"page": pagina})
        if "suporteleiloes.com" not in h:
            raise RuntimeError("categoria não encontrada: o site pode ter mudado")
        novos = [s.url(u) for u in re.findall(r'href="(/lote/\d+/[^"#]+)"', h) if s.url(u) not in out]
        out.update((u, {}) for u in novos)
        time.sleep(PAUSA)
        if not novos or f"page={pagina + 1}" not in h:
            break
    return out or {s.url("/categoria/Im%C3%B3veis"): {}}   # sem imóvel agora


def suporte_categoria_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    if "/lote/" not in url:
        return None
    t = txt(h)
    corpo, titulo = t.split("Tem certeza que deseja se habilitar")[-1].split(" Inscrever Home ")[0], acha(r"^(.+?) \| ", t)
    aval = reais_antes("Valor da Avaliação", corpo)
    leilao = acha(r" Habilitar (.+?) (?:Primeira praça|Data|Modalidade):", corpo)
    tipo = acha(r"^(Judicial|Extrajudicial|Venda Direta)", leilao)
    pr = {n: data_br(acha(rf"{p} (?:praça|leilão): (\d{{2}}/\d{{2}}/\d{{4}} \d{{2}}:\d{{2}})", corpo)) for n, p in ((1, "(?:Primeira|1ª)"), (2, "(?:Segunda|2ª)"), (3, "(?:Terceira|3ª)"))}
    if not any(pr.values()):
        pr = {1: data_br(acha(r"do leilão (?:que foi realizado|que será realizado|de)? ?(\d{2}/\d{2}/\d{4})", corpo))}
    cidade, uf = cidade_uf(titulo)
    processo = re.sub(r"\D", "", acha(r" Processo ([\d.-]{15,30}) ", corpo) or "")
    return {
        "lote_id": acha(r"/lote/(\d+)", url), "numero_lote": acha(r" Lote: (\w+)", corpo), "titulo": titulo, "leilao_titulo": re.sub(rf"^{tipo} ", "", leilao or "") or None, "modalidade": tipo,
        "judicial": {"Judicial": True, "Extrajudicial": False}.get(tipo), "cidade": cidade, "uf": uf, "vara": acha(r"(\d+ª Vara .+?)(?:/[A-Z]{2}| - |$)", leilao),
        "processo": f"{processo[:7]}-{processo[7:9]}.{processo[9:13]}.{processo[13]}.{processo[14:16]}.{processo[16:]}" if len(processo) == 20 else None,
        "exequente": acha(r" Exequente: (.+?) (?:Executad[oa]|Descrição)\b", corpo), "executado": acha(r" Executad[oa]s?: (.+?) (?:Descrição|Exequente)\b", corpo),
        "descricao": acha(r" Descrição (.+?)(?: R\$ [\d.,]+ Lance Atual| Receba | Cadastre-se e |Compartilh|$)", corpo), "valor_avaliacao": aval,
        "incremento": reais("Incremento:?", corpo), **pracas(pr, {1: reais_antes("Lance Mínimo(?: 1[°ºª]| (?!\\d))", corpo) or aval, 2: reais_antes("Lance Mínimo 2[°ºª]", corpo)}),
        **colunas_documentos([("Edital" if "/leiloes/" in u else "Documento", u) for u in dict.fromkeys(re.findall(r'"(https://static\.suporteleiloes\.com(?:\.br)?/[^"]+\.pdf)"', h))]),
        **colunas_fotos(re.findall(r'"(https://static\.suporteleiloes\.com\.br/[^"]+/bens/[^"]+\.(?:jpe?g|png|webp))"', h), orig)}


# --- leiloesbonfadini.com.br -------------------------------------------------------------
# Uma página por vara, com os processos um embaixo do outro: PROCESSO, AUTOR, RÉU, VALOR, 1ª PRAÇA, 2ª PRAÇA, BEM.

BONFADINI_PROCESSO = re.compile(r"PROCESSO(?=(?:\s|&nbsp;|<[^>]+>)*\d{7}\.)")


def bonfadini_listar(s: Sessao) -> dict:
    inicial, out = s.get("/"), {}
    paginas = [s.url(u) for u in dict.fromkeys(re.findall(r'href="([^"]+)"', inicial)) if re.fullmatch(r"(?:https://leiloesbonfadini\.com\.br)?/[a-z0-9-]+/", u)]
    for u in paginas:
        time.sleep(PAUSA)
        for b in BONFADINI_PROCESSO.split(sem_codigo(s.get(u)).split("<body")[-1])[1:]:
            if n := acha(r"^(\d{7}\.\d{2}\.[\d.]+\d)", txt(b)):
                out[f"{u}#{n}"] = {"_pedir": u, "processo": n}
    if not out:
        raise RuntimeError("nenhum processo nas páginas das varas: o site pode ter mudado")
    return out


def bonfadini_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    b = next((b for b in BONFADINI_PROCESSO.split(h.split("<body")[-1])[1:] if txt(b).startswith(item["processo"])), None)
    if not b:
        return None
    b = re.split(r"<footer|class=\"(?:site-footer|sharedaddy|wp-block-post-navigation)", b)[0]
    t, vara = txt(b), re.sub(r"\s+–\s+", " - ", html_lib.unescape(acha(r"<title>(.+?)(?: [–-] leil| &#8211; leil|</title>)", h) or ""))
    bem = acha(r"BEM(?:\((?:EN|N)S\))?:? (.+?)(?: leilões bonfadini.*)?$", t)
    datas, ano = {}, None
    for n, dia, mes, a in re.findall(r"(\d)ª ?PRAÇA (\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?", t):
        ano = a[-2:] if a else ano                       # a 2ª praça às vezes vem sem o ano
        if ano:
            datas[int(n)] = f"20{ano}-{int(mes):02d}-{int(dia):02d}T14:00:00"
    aval = reais(r"(?i:AVALIAD[OA] EM)", bem) or reais("VALOR", t)
    return {
        "lote_id": item["processo"], "processo": item["processo"].replace(".", "-", 1), "titulo": (bem or "")[:150] or None, "descricao": bem,
        "exequente": acha(r"AUTOR(?:A|ES)? (.+?) (?:RÉU?S?|RÉ|REQUERID[OA]) ", t), "executado": acha(r" (?:RÉUS?|RÉ|REQUERID[OA]) (.+?) VALOR ", t),
        "modalidade": "Judicial", "judicial": True, "vara": vara or None, "comarca": vara.split(" - ")[0] or None, "uf": "RS", "valor_avaliacao": aval,
        **pracas(datas, {1: aval}), **colunas_documentos(links_de_arquivo(b, orig)),
        **colunas_fotos(re.findall(r'(?:href|src)="([^"]+/uploads/[^"]+\.(?:jpe?g|png|webp))"', b), orig), "_pagina": b}


# --- leiloeirobonatto.com ----------------------------------------------------------------
# Blog do WordPress: cada leilão é uma publicação com o edital inteiro. A lista mostra título e datas.

def bonatto_listar(s: Sessao) -> dict:
    h, out = sem_codigo(s.get("/")), {}
    for b in re.split(r"(?=<article\b)", h)[1:]:
        u, t = acha(r'<h\d[^>]*class="entry-title"[^>]*>\s*<a href="([^"]+)"', b), txt(b)
        if u and re.search(r"\dº LEILÃO:", t):
            valores = {n: num_br(v) for n, v in re.findall(r"(\d)º LEILÃO: \d{2}/\d{2}/\d{4} ?[-–] ?R\$ ?([\d.]+,\d{2})", t)}
            out[u] = {"titulo": txt(acha(r'(?s)class="entry-title"[^>]*>(.*?)</h\d>', b)) or None, "valores": valores}
    return out


def bonatto_ler(h: str, url: str, item: dict, orig: str) -> dict:
    corpo = acha(r'(?s)<div class="entry-content">(.*?)(?:<div id="jp-post-flair"|<footer|</article>)', h) or h
    t = txt(corpo)
    datas = {int(n): data_br(re.sub(r"(?i)(\d{1,2})H(\d{2})MIN", r"\1:\2", d)) for n, d in re.findall(r"(\d)º LEILÃO: (\d{2}/\d{2}/\d{4}(?: ?às \d{1,2}H\d{2}MIN)?)", t)}
    descricao = acha(r"a seguir descritos?: (.+?) ?AVALIAÇÃO", t)
    valores = {int(n): v for n, v in (item.get("valores") or {}).items()}
    aval = reais("AVALIAÇÃO", t)
    parcelas = acha(r"(PARCELAMENTO ?: .+?) COMISSÃO", t)
    return {
        "lote_id": url.rstrip("/").rsplit("/", 1)[-1], "titulo": item.get("titulo") or acha(r"^(.+?) – José Paulo", txt(h)), "descricao": descricao,
        "modalidade": "Judicial" if re.search(r"Juiz", t) else None, "judicial": True if re.search(r"Juiz", t) else None,
        "vara": acha(r"Direito da (\d+ª Vara .+?)(?:,| nos autos)", t), "comarca": acha(r"Comarca de ([A-ZÀ-Ú][\wÀ-ú ]+?)(?:,|/| nos)", t), "uf": "RS",
        "processo": acha(PROCESSO, re.sub(r"(?<=[\d.]) (?=[\d.])", "", t)), "exequente": acha(r" que (.{5,120}?) move contra ", t), "executado": acha(r" move contra (.+?), vender", t),
        "valor_avaliacao": aval, "condicoes_pagamento": parcelas, "comissao_pct": num_br(acha(r"pagará ao leiloeiro (\d+(?:,\d+)?) ?%", t)),
        **pracas(datas, valores or {1: aval}), **colunas_documentos(links_de_arquivo(corpo, orig)),
        **colunas_fotos([u for u in re.findall(r'"(https://leiloeirobonatto\.com/wp-content/uploads/[^"?]+\.(?:jpe?g|png|webp))', h) if not re.search(r"cropped|logo", u)], orig),
        "_onus": acha(r"(ÔNUS ?: .+?) (?:CONDIÇÕES DE VENDA|DÉBITOS)", t), "_edital": t, "_pagina": corpo}


# --- paulobotelholeiloeiro.com.br --------------------------------------------------------
# Os cartões de /lotes/imoveis trazem as duas praças com início e fim; a página do lote, a descrição e o edital inteiro.

def botelho_listar(s: Sessao) -> dict:
    out = {}
    for pagina in range(1, 60):
        h = s.get("/lotes/imoveis", {"page": pagina})
        novos = 0
        for b in h.split('class="featured-item')[1:]:
            u = acha(r'href="(/leiloes/[^"?]+/\d+)"', b)
            if not u or s.url(u) in out:
                continue
            b, novos = re.sub(r"(?s)<!--.*?-->", " ", b.split('class="car-info"')[0]), novos + 1
            fortes = [txt(x) for x in re.findall(r"(?s)<strong[^>]*>(.*?)</strong>", b.split('class="light-line"')[-1])]
            datas = re.findall(r"(\d)ª ?: ?(?:<strong>)?(\d\d/\d\d/\d\d \d\d:\d\d)(?:</strong> até <strong>(\d\d/\d\d/\d\d \d\d:\d\d))?", b)
            out[s.url(u)] = {"titulo": txt(acha(r"(?s)<h2[^>]*>(.*?)</h2>", b) or ""), "valor": num_br(acha(r"R\$ ([\d.]+,\d{2})", b)),
                             "datas": {n: [ini, fim] for n, ini, fim in datas}, "vara": next((x for x in fortes if re.search(r"(?i)vara|juizado|caex", x)), None),
                             "processo": next((x for x in fortes if re.search(PROCESSO, x)), None)}
        if f"page={pagina + 1}" not in h or not novos:
            break
        time.sleep(PAUSA)
    if not out:
        raise RuntimeError("nenhum lote em /lotes/imoveis: o site pode ter mudado")
    return out


def botelho_ler(h: str, url: str, item: dict, orig: str) -> dict:
    def quando(t: str | None) -> str | None:             # "15/02/27 11:00"
        return data_br(re.sub(r"/(\d\d) ", r"/20\1 ", t)) if t else None
    t = txt(re.sub(r"(?s)<!--.*?-->", " ", h))
    corpo, _, edital = (acha(r"Descrição do Lote(?: Edital Completo)? (.+?)(?: Detalhes Documentação:| Nº Lote:|$)", t) or "").partition(" Imprimir ")
    descricao = re.split(r" (?=Cientes? (?:os? interessad|sobre))", corpo)[0]
    direta = "venda-direta" in url or "VENDA DIRETA" in edital[:400].upper()
    datas = item.get("datas") or {}
    ini, fim = ({int(n): quando(d[i]) for n, d in datas.items()} for i in (0, 1))
    valor, pdf = item.get("valor"), re.findall(r'href="(/frontend/documents/[^"]+)"', h)
    aval = reais(r"(?i)avaliad[oa]s? em|valor d[ae] avaliação:?", corpo)
    return {
        "lote_id": url.rsplit("/", 1)[-1], "leilao_codigo": acha(r"/leiloes/([^/]+)/", url), "status_lote": acha(r"Situação (\w+(?: Abertura)?)", t),
        "modalidade": "Venda direta" if direta else "Judicial" if item.get("processo") else None, "venda_direta": direta, "judicial": True if item.get("processo") else None,
        "processo": item.get("processo"), "vara": item.get("vara"), "endereco": None if re.search(r"(?i)\d ?m[²2]", item.get("titulo") or "") else item.get("titulo"), "descricao": descricao, "_edital": f"{corpo[len(descricao):]} {edital}",
        "exequente": acha(r"(?:RECLAMANTE|EXEQUENTE|AUTOR): ([^(;,]+?)(?: \(|;|,| move )", edital), "executado": acha(r"(?:RECLAMAD[OA]|EXECUTAD[OA]|RÉU): ([^(;,]+?)(?: \(|;|,)", edital),
        "valor_avaliacao": aval, **pracas(ini, {1: reais("Valor Inicial da Venda Direta:", corpo) or valor}, fim),
        **colunas_documentos([("Edital", orig + u) for u in re.findall(r'href="(/editais/[^"]+/\d+\?v=p)"', h)] + [("Documentos", orig + u.replace(" ", "%20")) for u in pdf]),
        **colunas_fotos(re.findall(r'src="(/frontend/images/770x350/[^"]+)"', h), orig), "_pagina": f"<p>{html_lib.escape(corpo)}</p><p>{html_lib.escape(edital)}</p>"}


# --- sumareleiloes.com.br ----------------------------------------------------------------
# Reúne os leilões de cinco leiloeiros que têm site próprio com o mesmo sistema (ver dados/leiloeiros_repetidos.csv).
# O servidor não envia o certificado intermediário (ver com_intermediario).

MESES = {m: i for i, m in enumerate("jan fev mar abr mai jun jul ago set out nov dez".split(), 1)}


def sumare_data(t: str | None) -> str | None:
    """"Quinta-feira, 21 jan 2027, 14:00h" """
    m = re.search(r"(\d{1,2}) (\w{3})\w* (\d{4}), (\d{2}:\d{2})h", t or "")
    return f"{m.group(3)}-{MESES[m.group(2).lower()]:02d}-{int(m.group(1)):02d}T{m.group(4)}:00" if m and m.group(2).lower() in MESES else None


def sumare_documentos(h: str) -> list[tuple[str, str]]:
    return [(txt(n), u) for u, n in re.findall(r'(?s)href="(https://[^"]+\.pdf(?:\?[^"]*)?)"[^>]*>(.*?)</a>', h) if "SITE-FALSO" not in u]


def sumare_listar(s: Sessao) -> dict:
    s.s.verify = com_intermediario("ssl_com_tls_rsa_r1.pem")
    leiloes, out = dict.fromkeys(re.findall(r"/leiloes/(\d+)", s.get("/"))), {}
    if not leiloes:
        raise RuntimeError("nenhum leilão na página inicial: o site pode ter mudado")
    for leilao in leiloes:
        for pagina in range(1, 40):
            time.sleep(PAUSA)
            h = s.get(f"/leiloes/{leilao}", {"page": pagina} if pagina > 1 else None)
            docs = sumare_documentos(h)
            for b in h.split('class="lot-item"')[1:]:
                u, titulo = acha(r'href="(https://[^"]+/lotes/[0-9a-f-]{36})"', b), txt(acha(r'(?s)class="card-title[^"]*">(.*?)</div>', b) or "")
                if u and not re.search(r"\d\d/\d\d$", titulo):          # "FIAT/UNO MILLE, 12/13": veículo
                    out[u] = {"titulo": titulo, "local": txt(acha(r'(?s)fa-map-marker"></i>(.*?)</span>', b) or ""), "leilao": leilao, "docs": docs}
            if f"page={pagina + 1}" not in h:
                break
    return out


def sumare_ler(h: str, url: str, item: dict, orig: str) -> dict:
    t = txt(h)
    t = t[max(t.find(" Lote "), 0):].split(" Informações de Visitação ×")[0]
    cidade, uf = re.match(r"(.*?) / ([A-Z]{2})\b|", item.get("local") or "").groups()
    corpo, _, regras = (acha(r" Incremento: R\$ ?[\d.,]+ (.+?) PROCESSO \d", t) or acha(r" Incremento: R\$ ?[\d.,]+ (.+?) (?:VARA / COMARCA|PARTES|DOCUMENTOS) ", t) or "").partition(" Onde visitar? ")
    endereco = acha(r"^(.+? / [A-Z]{2})\b", regras)
    fins = {int(n): data_br(d) for n, d in re.findall(r"(\d)º Leil[ãa]o: (\d{2}/\d{2}/\d{4} às \d{2}:\d{2})", regras)}
    valores = {int(n): num_br(v) for n, v in re.findall(r"(\d)º Leil[ãa]o: [^$º]*?Lance m[íi]nimo: ?R\$ ?([\d.]+,\d{2})", regras)}
    fins.setdefault(1, sumare_data(acha(r" Fechamento: (\w[^:]+\d:\d{2}h)", t)))
    inicio, inicial, atual = sumare_data(acha(r" Abertura: (\w[^:]+\d:\d{2}h)", t)), reais("Lance Inicial:", t), reais("Lance Atual:", t)
    processo, partes = re.sub(r"\D", "", acha(r" PROCESSO ([\d.-]{15,30}) ", t) or ""), acha(r" PARTES (.+?) DOCUMENTOS ", t)
    vara = acha(r" VARA / COMARCA (.+?) (?:PARTES|DOCUMENTOS) ", t)
    datas = pracas({**fins, 1: inicio or fins.get(1)}, {1: inicial, **valores}, fins)
    datas["lance_inicial_atual"] = datas["lance_inicial_atual"] or inicial
    return {
        "lote_id": url.rsplit("/", 1)[-1], "leilao_id": item.get("leilao"), "numero_lote": acha(r"^ ?Lote (\w+):", t), "leilao_titulo": acha(r" DETALHES DO LEILÃO (.+?) Abertura:", t),
        "status_lote": txt(acha(r'(?s)/sala-disputa\?[^>]*>(.*?)</a>', h) or acha(r"(Finalizado|Vendido|Arrematado|Encerrado|Suspenso|Cancelado) Lance Inicial:", t) or "") or None,
        "modalidade": "Judicial" if processo else "Extrajudicial", "judicial": bool(processo), "descricao": corpo or None, "_edital": regras, "_matricula": acha(r" MATRÍCULA: ([\d.]+)", t),
        "processo": f"{processo[:7]}-{processo[7:9]}.{processo[9:13]}.{processo[13]}.{processo[14:16]}.{processo[16:]}" if len(processo) == 20 else None, "vara": vara,
        "exequente": acha(r"(?:EXEQUENTE|REQUERENTE|AUTOR)(?:ES|S)?: (.+?)(?: (?:EXEQUENTE|EXECUTAD|REQUERENTE|REQUERID|RECUPERAND|ADMINISTRADOR|TERCEIR|CREDOR|INTERESSAD|ADVOGAD|AUTOR|RÉU)[A-ZÇÃÕ ()]*:|$)", partes), "executado": acha(r"(?:EXECUTAD|REQUERID)[OA]S?: (.+?)(?: (?:EXEQUENTE|EXECUTAD|REQUERENTE|REQUERID|RECUPERAND|ADMINISTRADOR|TERCEIR|CREDOR|INTERESSAD|ADVOGAD|AUTOR|RÉU)[A-ZÇÃÕ ()]*:|$)", partes),
        "endereco": endereco, "cidade": cidade, "uf": uf, "incremento": reais("Incremento:", t), "maior_lance": atual or None, **datas,
        **colunas_documentos(sumare_documentos(h) + [tuple(d) for d in item.get("docs") or []]),
        **colunas_fotos([u.replace("/thumb/", "/") for u in re.findall(r'src="(https://[^"?]+/images/\d+/\d+/thumb/[^"?]+)', h)], orig), "_pagina": f"<p>{html_lib.escape(t)}</p>"}


# --- Leilotech (23 sites com o mesmo sistema) --------------------------------------------
# A consulta interna do sistema só aceita pedidos assinados e não é usada. O que se lê é o resumo público em HTML que
# cada página entrega (seção "v2-seo-snapshot"). Limites desse resumo: as listas mostram só os primeiros leilões
# (até 12 cada), a descrição longa vem cortada ("...") e não há lance inicial nem data da 2ª praça (estão no edital).

def leilotech_resumo(h: str) -> str:
    return acha(r'(?s)<section class="v2-seo-snapshot"[^>]*>(.*?)</section></div>', h) or ""


def leilotech_campos(resumo: str) -> dict:
    return {txt(k): txt(v).replace("_", " ") for k, v in re.findall(r"(?s)<dt>(.*?)</dt><dd>(.*?)</dd>", resumo)}


def leilotech_listar(s: Sessao) -> dict:
    leiloes, out, lidos = {}, {}, 0
    for i, caminho in enumerate(("/", "/agenda", "/judiciais", "/venda-direta")):
        resumo = leilotech_resumo(s.get(caminho))
        if not resumo and not i:
            raise RuntimeError("resumo público não encontrado: o site pode ter mudado")
        for u, cidade in re.findall(r'href="(/leilao/\d+/[^"]*)">[^<]*</a>(?:<span>([^<]*)</span>)?', resumo):
            leiloes[u] = leiloes.get(u) or txt(cidade)
        time.sleep(PAUSA)
    for u, cidade in leiloes.items():
        resumo = leilotech_resumo(s.get(u))
        time.sleep(PAUSA)
        c, lidos = leilotech_campos(resumo), lidos + bool(resumo)
        lotes = re.findall(r'href="(/lote/\d+/[^"]*)">([^<]*)</a>', resumo)
        if len(lotes) < (inteiro(c.get("Lotes")) or 0):
            print(f"    {s.url(u)}: o site diz {c['Lotes']} lotes e mostra {len(lotes)}", flush=True)
        for lote, titulo in lotes:
            out[s.url(lote)] = {
                "titulo": txt(titulo), "situacao": c.get("Status"), "modalidade": c.get("Modalidade"), "data": c.get("Data"),
                "cidade_leilao": cidade or None, "leilao_titulo": txt(acha(r"(?s)<h1>(.*?)</h1>", resumo) or "")}
    if leiloes and not lidos:
        raise RuntimeError("as páginas dos leilões não abriram: o site pode ter mudado")
    return out or {s.url("/"): {}}                        # sem leilão agora


def leilotech_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    resumo = leilotech_resumo(h)
    if "/lote/" not in url or not resumo:
        return None
    c, quando = leilotech_campos(resumo), None
    if re.match(r"(?i)\s*(?:sucata|ve[íi]cul|carro|moto|caminh|m[áa]quin|equipament|materia|m[óo]ve(?:l|is)\b|diversos|semoventes?|animais)", c.get("Categoria") or ""):
        return None                                       # lote de outro bem no meio dos leilões de imóveis
    if m := re.match(r"(\d{2})/(\d{2})/(\d{4}) (\d{2}:\d{2})", item.get("data") or ""):      # o site escreve em horário universal
        quando = data_utc(f"{m.group(3)}-{m.group(2)}-{m.group(1)}T{m.group(4)}")
    datas = pracas({1: quando})
    notas = [item.get("cidade_leilao") and f"cidade do leilão no site (pode ser a do fórum): {item['cidade_leilao']}"]
    if quando and quando < datetime.now().isoformat():     # aberto com a 1ª data no passado: a próxima está só no edital
        datas.update(data_encerramento=None, praca_atual=None)
        notas.append("a 1ª data já passou e o site segue aberto: ver a data seguinte no edital")
    descricao, regras = (txt(acha(rf"(?s)<h2>{nome}</h2><p>(.*?)</p>", resumo) or "") or None for nome in ("Descrição", "Informações do leilão"))
    if (descricao or "").endswith("..."):
        notas.append("descrição cortada pelo site")
    direta = "venda direta" in (item.get("modalidade") or "") or "proposta" in (c.get("Local") or "").lower()
    contexto = f"{item.get('leilao_titulo')} {c.get('Leilão')} {c.get('Categoria')}"
    judicial = False if re.search(r"(?i)extrajudicial|particular", contexto) else True if re.search(r"(?i)\bvara\b|judicial|justi[çc]a", contexto) else None
    anexos = re.findall(r'(?s)<a href="([^"]+(?:\.pdf|/edital|/publicacao(?:-oficial)?))">(.*?)</a>', resumo)
    return {
        "lote_id": acha(r"/lote/(\d+)", url), "leilao_id": acha(r'href="/leilao/(\d+)/', resumo), "leilao_titulo": c.get("Leilão"), "tipo_imovel": c.get("Categoria"),
        "status_leilao": item.get("situacao"), "status_lote": c.get("Status"), "judicial": judicial,
        "modalidade": "Venda direta" if direta else {True: "Judicial", False: "Extrajudicial"}.get(judicial), "venda_direta": direta, "descricao": descricao, "_edital": regras,
        "valor_avaliacao": float(c["Avaliação"].split()[-1]) if re.fullmatch(r"R\$ \d+(?:\.\d+)?", c.get("Avaliação") or "") else None,
        "ocupado": {"ocupado": True, "desocupado": False}.get((c.get("Situação") or "").lower()), "observacao": "; ".join(n for n in notas if n) or None, **datas,
        **colunas_documentos([("Edital" if "edita" in (u + nome).lower() else txt(nome), u if u.startswith("http") else orig + u) for u, nome in anexos]),
        **colunas_fotos(re.findall(r'"image":"(https://(?![^"]*/logos/)[^"]+)"', h.replace("\\/", "/")), orig), "_pagina": resumo,
        "_matricula": acha(r"(?i)\bmatr[íi]cula\s*(?:n[º°.o]*)?\s*[–-]?\s*(\d[\d.]{2,})", descricao)}


LEILOTECH_SITES = (
    "topoleiloes.com.br", "abrantesleiloes.com", "alleiloes.com.br", "amleiloeiro.com.br", "arrematabem.com.br", "bringelleiloes.com.br",
    "gelsonleiloes.com.br", "jorgemarcoleiloes.com.br", "ksleiloes.com.br", "lancejusto.com.br", "mariaclariceleiloes.com.br", "newtonleiloes.com.br",
    "rdleiloes.com.br", "spencerleiloes.com.br", "tesouroleiloes.com.br", "tulioleiloes.com.br", "vargasepintoleiloes.com.br",
    "vasconcelosleiloes.com.br", "vmleiloes.com.br", "dsleiloes.com.br", "lbleiloes.com.br", "marquesleiloes.com.br",
    "sfleiloes.com.br")


# --- gpleiloes.com.br --------------------------------------------------------------------
# O robots.txt libera para robôs o /leiloes.json, com todos os leilões ativos; só ele é lido. As fotos são proibidas lá, e
# do edital o arquivo só diz o nome (fica em json_original). Um leilão já encerrado pode continuar no arquivo.

def gp_listar(s: Sessao) -> dict:
    leiloes = json.loads(s.get("/leiloes.json") or "{}").get("leiloesAtivos")
    if not leiloes:
        raise RuntimeError("nenhum leilão em /leiloes.json: o site pode ter mudado")
    return {i["link"]: {"titulo": txt(x["titulo"]) if len(x["itens"]) == 1 else txt(i["descricao"])[:120], "_pedir": "/leiloes.json",
                        "leilao": {k: v for k, v in x.items() if k != "itens"}, "lote": i}
            for x in leiloes for i in x["itens"] if sem_acento(i.get("categoria") or "").upper().startswith("IMOVE")}


def gp_ler(h: str, url: str, item: dict, orig: str) -> dict:
    x, i = item["leilao"], item["lote"]
    descricao, n = i["descricao"].strip(), i.get("qtosLancesRecebidos")
    processo = acha(f"({PROCESSO})", descricao)
    cidade, uf = cidade_uf(acha(r"(?i)munic[íi]pio de ([^,;.]+/[A-Z]{2})", descricao) or item["titulo"])
    return {
        "lote_id": i["id"], "leilao_codigo": x["codigoLeilao"], "numero_lote": i["numeroLote"], "tipo_imovel": i.get("subcategoria"),
        "comitente": x.get("comitente"), "descricao": descricao, "cidade": cidade, "uf": uf,
        "processo": processo, "vara": acha(r"(\d+ª Vara .+?/[A-Z]{2})\b", descricao), "judicial": True if processo else None, "modalidade": "Judicial" if processo else None,
        **pracas({1: i["encerramento"].replace(" ", "T")}, {1: i.get("lanceMinimo")}), "qtd_lances": n, "maior_lance": i.get("valorAtual") if n else None,
        "_matricula": acha(r"(?i)matriculad[oa],? sob o n[.º°o ]*(\d[\d.]*)", descricao), "_pagina": f"<p>{html_lib.escape(descricao)}</p>"}


SITES = {
    "lancecertoleiloes.com.br": (lancecerto_listar, lancecerto_ler),
    "cristianoescolaleiloes.com.br": (cristiano_listar, cristiano_ler),
    "leiloesbrasilcassiano.com.br": (cassiano_listar, cassiano_ler),
    "manaleiloes.com.br": (mana_listar, mana_ler),
    "marcoleiloes.com.br": (suporte_categoria_listar, suporte_categoria_ler),
    "simoesleiloes.com.br": (suporte_categoria_listar, suporte_categoria_ler),
    "leiloesbonfadini.com.br": (bonfadini_listar, bonfadini_ler),
    "leiloeirobonatto.com": (bonatto_listar, bonatto_ler),
    "sumareleiloes.com.br": (sumare_listar, sumare_ler),
    "paulobotelholeiloeiro.com.br": (botelho_listar, botelho_ler),
    "gpleiloes.com.br": (gp_listar, gp_ler),
}
SITES.update(dict.fromkeys(LEILOTECH_SITES, (leilotech_listar, leilotech_ler)))
SITES_COM_JSON = {"gpleiloes.com.br", "cristianoescolaleiloes.com.br", *LEILOTECH_SITES}
