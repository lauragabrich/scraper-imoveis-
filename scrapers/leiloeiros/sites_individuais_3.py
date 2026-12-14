"""Sites individuais, 3ª parte (ver individuais.py e sites_individuais.py)."""
from __future__ import annotations

import html as html_lib
import json
import re
import time
from datetime import datetime, timedelta
from urllib.parse import urljoin

from .comum import num_br
from .html_util import (PAUSA, Sessao, acha, colunas_documentos, colunas_fotos, data_br, linhas, reais, sem_codigo, txt)
from .sites_individuais import PROCESSO, pracas
from .sites_individuais_2 import dados_next, hrefs, inteiro, numero


def data_utc(t: str | None) -> str | None:
    """Horário universal ('2026-12-16T18:00:00.000+00:00') -> horário de Brasília ('2026-12-16T15:00:00')."""
    m = re.match(r"(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})", t or "")
    return (datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}:00") - timedelta(hours=3)).isoformat() if m else None


def objeto(r: str, chave: str) -> dict:
    """Primeiro objeto JSON que vem depois de "chave": no texto."""
    for m in re.finditer(rf'"{chave}":(?=\{{)', r):
        try:
            return json.JSONDecoder().raw_decode(r[m.end():])[0]
        except ValueError:
            continue
    return {}


def documentos(h: str, orig: str, nome: str) -> list[tuple[str, str]]:
    """(nome, link) dos documentos cujo link não termina em .pdf: escolhe pelo nome escrito no link."""
    out = {}
    for u, b in re.findall(r'(?s)<a\b[^>]*?href="([^"#]+)"[^>]*>(.*?)</a>', h):
        if re.search(nome, txt(b)) and "javascript" not in u:
            out.setdefault(urljoin(orig + "/", html_lib.unescape(u)).replace(" ", "%20"), txt(b))
    return [(n, u) for u, n in out.items()]


def reais_antes(rotulo: str, t: str) -> float | None:
    """Valor que vem antes do rótulo ("R$ 277.000,00 Lance Mínimo")."""
    return num_br(acha(rf"R\$ ([\d.]+,\d{{2}}) {rotulo}", t)) or None


# --- kwara.com.br ------------------------------------------------------------------------
# O mapa "live" do site tem todos os lotes abertos (a maioria móveis e equipamentos): o nome do link diz o que é imóvel.

IMOVEL_NO_LINK = re.compile(
    r"/bens/(?:\d+-|lote-\d+-)?(?:[a-z0-9-]*-)?(?:apartamentos?|casas?|sobrados?|terrenos?|imove(?:l|is)|salas?-comercia(?:l|is)|"
    r"galpa(?:o|es)|galpoes|predios?|lotes?-(?:de-terreno|residencia(?:l|is)|comercia(?:l|is)|rura(?:l|is)|urbanos?|industria(?:l|is))|fazendas?|sitios?|chacaras?|glebas?|loteamento|vagas?-de-garagem|"
    r"area-(?:rural|urbana|de-terra|de-terreno)|lojas?-com|conjuntos?-comercia(?:l|is)|flats?|coberturas?)-")


def kwara_listar(s: Sessao) -> dict:
    links = re.findall(r"<loc>([^<]+/bens/[^<]+)</loc>", s.get("/bens/sitemaps/live-1.xml"))
    return {u: {} for u in links if IMOVEL_NO_LINK.search(u) and "consorcio" not in u}


def kwara_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    r = dados_next(h)
    j, lei = objeto(r, "lotDetails"), objeto(r, "listing")
    if not j or j.get("type") != "REAL_ESTATE":
        return None
    j = {k: v for k, v in j.items() if k != "bids" and "Buyer" not in k and v != "$undefined"}
    produto = {}
    for bloco in re.findall(r'(?s)<script[^>]*application/ld\+json[^>]*>(.*?)</script>', h):
        for x in (lambda v: v if isinstance(v, list) else [v])(json.loads(bloco)):
            if x.get("@type") == "Product":
                produto = x
    ficha = {k: v for k, v in (j.get("characteristics") or {}).items() if isinstance(v, str)}
    descricao = linhas(produto.get("description")) or ""
    processo = acha(PROCESSO, descricao)
    datas, valores, fins = {}, {}, {}
    for n, p in enumerate(sorted(j.get("lotAuctionSettings") or [], key=lambda p: p["listingPhase"]["endsAt"]), 1):
        datas[n] = fins[n] = data_utc(p["listingPhase"]["endsAt"])             # o que vale é o encerramento da praça
        valores[n] = (p.get("startingBidCents") or 0) / 100 or None
    atual = j.get("currentLotAuctionSetting") or {}
    venda = ficha.pop("Condição de Venda", None)
    parcelas, judicial = lei.get("installmentTerms") or {}, "JUDICIAL" in (lei.get("type") or "") or bool(processo)
    regras = lei.get("termsSummary")
    regras = "\n".join(str(v) for v in regras.values()) if isinstance(regras, dict) else None
    local = re.match(r"(.+)/([A-Z]{2})$", lei.get("location") or "")
    coord = j.get("coordinates") or {}
    paginas = txt(sem_codigo(h))
    colunas = pracas(datas, valores, fins)
    if not datas and data_utc(j.get("currentEndAt")):
        colunas["data_1_praca"] = colunas["data_encerramento"] = data_utc(j["currentEndAt"])
    fotos = produto.get("image") or [f["url"] for f in j.get("images") or [] if f.get("url")]
    return {
        "lote_id": str(j["id"]), "leilao_id": str(lei.get("id") or "") or None, "numero_lote": j.get("number"),
        "titulo": j.get("title"), "leilao_titulo": lei.get("title"),
        "descricao": "\n".join([descricao] + [f"{k.strip()}: {v}" for k, v in ficha.items()]).strip() or None,
        "modalidade": "Judicial" if judicial else "Extrajudicial", "judicial": judicial,
        "status_lote": "Encerrado" if j.get("isEnded") else "Aberto" if j.get("status") == "ACTIVE" else j.get("status"),
        "cidade": local.group(1) if local else None, "uf": local.group(2) if local else j.get("propertyState"),
        "endereco": j.get("locationAddress") or j.get("locationObservations"),
        "latitude": None if coord.get("isApproximate") else coord.get("latitude"),
        "longitude": None if coord.get("isApproximate") else coord.get("longitude"),
        "processo": processo, "comitente": (j.get("seller") or {}).get("displayName"),
        "valor_avaliacao": (j.get("estimatedValueCents") or 0) / 100 or None,
        "incremento": (atual.get("minimumIncrementCents") or 0) / 100 or None,
        "qtd_lances": j.get("cachedBidsCount"), "visitas": j.get("views"),
        "comissao_pct": round(lei["buyerComissionPercent"] * 100, 2) if lei.get("buyerComissionPercent") else None,
        "aceita_parcelamento": True if parcelas.get("maxInstallments") else None,
        "parcelas_max": inteiro(parcelas.get("maxInstallments")), "entrada_min_pct": numero(parcelas.get("minDownPaymentPercent")),
        "condicoes_pagamento": " ".join(x for x in (venda, acha(r"(Entrada mínima de \d+% e saldo em até [^.]+\.)", paginas)) if x) or None,
        "data_publicacao": data_utc(lei.get("createdAt")), **colunas,
        **colunas_documentos([("Edital", lei["termsUrl"])] * bool(lei.get("termsUrl")) +
                             [(f.get("title") or "", f["url"].replace(" ", "%20")) for f in j.get("files") or [] if f.get("url")]),
        **colunas_fotos(fotos, orig), "_edital": regras, "_json": {"lote": j, "leilao": lei},
        "_pagina": sem_codigo(h[max(h.find("Compartilhar"), 0):].split("Como funciona o leilão")[0])}


# --- nordesteleiloes.com.br --------------------------------------------------------------
# A tela pede os lotes a uma função do próprio site (getLotsByCategory); o código dela muda a cada versão do site,
# por isso é lido do programa da página. arthurnunes.leilao.br e nordesteleiloes.com mostram os mesmos leilões.

def nordeste_listar(s: Sessao) -> dict:
    pagina = s.get("/categorias/imoveis")
    funcao = None
    for u in dict.fromkeys(re.findall(r'/_next/static/chunks/[^"\\]+?\.js', pagina)):
        funcao = acha(r'createServerReference\)\("([0-9a-f]+)",[^"]{0,90}"getLotsByCategory"', s.get(u))
        if funcao:
            break
    if not funcao:
        raise RuntimeError("função da lista não encontrada: o site pode ter mudado")
    out, n, total = {}, 1, 1
    while n <= total:
        filtro = {"keyword": None, "city": None, "state": None, "subcategory": None, "page": n}
        t = s.post("/categorias/imoveis", ["imoveis", filtro], {"Next-Action": funcao, "Accept": "text/x-component"})
        j = next((x for x in _objetos_da_resposta(t) if "totalPages" in x), {})
        for x in j.get("data") or []:
            out[s.url(f"/lotes/{x['slug']}")] = {"titulo": x["title"], "situacao": (x.get("status") or {}).get("name"), "_lote": x}
        total, n = int(j.get("totalPages") or 0), n + 1
        time.sleep(PAUSA)
    return out


def _objetos_da_resposta(t: str):
    for m in re.finditer(r"\b1:(?=\{)", t):
        try:
            yield json.JSONDecoder().raw_decode(t[m.end():])[0]
        except ValueError:
            continue


def nordeste_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    j = {k: v for k, v in (item.pop("_lote", None) or {}).items() if k != "bids"}
    lei = {k: v for k, v in (j.pop("auction", None) or {}).items() if k != "licenseDescription"}
    if not j:
        return None
    r, corpo = dados_next(h), h.split("Veja também")[0]
    t = txt(sem_codigo(corpo))
    comitente = ((lei.get("bidder") or {}).get("governament") or (lei.get("bidder") or {}).get("company") or {}).get("legalName")
    modo = (lei.get("modality") or {}).get("name") or ""
    direta, extra = "direta" in modo.lower(), "extra" in modo.lower()
    processo = j.get("process")
    publico = re.search(r"tribunal|justi[çc]a", comitente or "", re.I)
    lei["bidder"] = comitente
    fases = {p["type"].get("square") or n: p for n, p in enumerate(lei.get("squares") or [], 1) if p.get("type")}
    docs = [("Edital" if "/edital/" in u else "Anexo", u) for u in dict.fromkeys(
        re.findall(r'https://nordesteleiloes-files[^"\\]+/(?:edital|anexos)/[^"\\]+\.(?:pdf|docx?)', r))]
    endereco = f"{j.get('address') or ''}, {j.get('number') or 's/n'}, {j.get('district') or ''}" if j.get("address") else None
    return {
        "lote_id": str(j.get("code") or j["id"]), "leilao_id": str(lei.get("code") or "") or None,
        "numero_lote": str(j.get("numberCode") or "") or None, "titulo": j.get("title"),
        "leilao_titulo": " - ".join(x.strip() for x in (lei.get("title"), lei.get("subtitle")) if x),
        "descricao": acha(r" Descrição (.+?)(?: Observações | Matrícula do imóvel: | Documentos | Localização |$)", t),
        "observacao": linhas(j.get("observation")), "modalidade": modo or None, "venda_direta": direta,
        "judicial": False if extra else True if processo or publico else None, "status_lote": (j.get("status") or {}).get("name"),
        "status_leilao": (lei.get("status") or {}).get("name"),
        "endereco": endereco, "cidade": j.get("city"), "uf": j.get("state"), "bairro": j.get("district"),
        "processo": acha(PROCESSO, processo) or processo, "exequente": j.get("creditor"), "executado": j.get("executed"),
        "comitente": comitente, "valor_avaliacao": numero(j.get("avaliation")), "incremento": numero(j.get("increase")),
        "comissao_pct": numero(lei.get("commission")), "visitas": j.get("visits"),
        **pracas({n: data_utc(p.get("opening")) for n, p in fases.items()},
                 {x.get("square"): numero(x.get("bid")) for x in j.get("initialBids") or []},
                 {n: data_utc(p.get("closing")) for n, p in fases.items()}),
        "lance_inicial_atual": numero(j.get("initialBid")), "_matricula": acha(r"Matrícula do imóvel: (\d*[1-9]\d*) ", t),
        **colunas_documentos(docs),
        **colunas_fotos([x["image"]["origin"] for x in j.get("images") or [] if (x.get("image") or {}).get("origin")], orig),
        "_json": {"lote": j, "leilao": lei}, "_pagina": sem_codigo(corpo)}


# --- freitasleiloeiro.com.br -------------------------------------------------------------

def freitas_listar(s: Sessao) -> dict:
    out = {}
    for pagina in range(1, 200):
        h = s.get("/Leiloes/PesquisarLotes", {"Categoria": 2, "PageNumber": pagina, "TopRows": 12}, ajax=True)
        novos = 0
        for b in re.split(r'class="cardlote"', h)[1:]:
            u = acha(r'href="([^"]*LoteDetalhes[^"]*)"', b)
            if u and s.url(u) not in out:
                u = s.url(u)
                out[u] = {"situacao": acha(r'cardLote-btn[^>]*>\s*([^<]+?)\s*<', b),
                          "_fotos": s.url("/Leiloes/ListarFotosLote?" + html_lib.unescape(u.partition("?")[2]))}
                novos += 1
        if not novos:
            break
        time.sleep(PAUSA)
    return out


def freitas_ler(h: str, url: str, item: dict, orig: str) -> dict:
    t = txt(h)
    leilao = txt(acha(r'(?s)<h4 class="mt-4">(.*?)</h4>', h)) or None
    titulo = txt(acha(r'(?s)<div class="text-secondary fs-5">(.*?)</div>', h)) or None
    tipo, _, local = (titulo or "").partition(" | ")
    cidade, _, uf = local.partition("/")
    descricao = acha(r"Descrição completa: (.+?) (?:ATENÇÃO: |Informações importantes:)", t)
    condicao = acha(r"CONDIÇÃO DE PAGAMENTO PARA ESTE IMÓVEL: (.+?) (?:R\$ [\d.]+,\d\d Lance M|Área de lances)", t) or \
        acha(r"(Condição de pagamento: .+?\.)", t)
    if re.search(r"SOMENTE À VISTA", descricao or ""):
        condicao = " ".join(x for x in ("SOMENTE À VISTA.", condicao) if x)
    pr = {int(n): (data_br(f"{d} {hora}"), num_br(v)) for n, d, hora, v in re.findall(
        r"(\d)º Leilão: (\d{2}/\d{2}/\d{4}), a partir das (\d{2}h\d{2})\. Lance mínimo: R\$ ([\d.]+,\d{2})", t)}
    atual = reais_antes("Lance (?:Mínimo|Inicial)", t)
    dia = re.search(r"Data do Leilão (\S+) Horário (\S+)", t)
    pr = pr or {1: (data_br(" ".join(dia.groups())) if dia else None, atual)}
    extra = bool(re.search(r"extrajudicial|fiduci", leilao or "", re.I))
    return {
        "lote_id": "-".join(re.findall(r"=(\d+)", url)), "leilao_id": acha(r"leilaoId=(\d+)", url), "numero_lote": acha(r"loteNumero=(\d+)", url),
        "titulo": titulo, "leilao_titulo": leilao, "tipo_imovel": tipo or None, "cidade": cidade or None, "uf": uf or None,
        "modalidade": "Extrajudicial" if extra else None, "judicial": False if extra else True if re.search("judicial", leilao or "", re.I) else None,
        "status_lote": acha(r"Maior lance: (?:R\$ [\d.,]+ )?(.{3,40}?) Área de lances", t) or item.get("situacao"),
        "descricao": descricao, "endereco": acha(r"Endereço: (.+?) Descrição completa:", t), "condicoes_pagamento": condicao,
        "observacao": acha(r"(ATENÇÃO: .+?) Informações importantes:", t), "incremento": reais_antes("Incremento Mínimo", t),
        "maior_lance": reais(r"Maior lance:(?= R\$)", t), "comissao_pct": num_br(acha(r"(\d+(?:,\d+)?)% referente à comissão", t)),
        "data_abertura_lances": data_br(acha(r"Abertura p/ lances: (\S+ \S+)", t)), "comitente": acha(r" - ([^-]+?(?:S/A|S\.A\.?|LTDA\.?))", leilao),
        **pracas({n: x[0] for n, x in pr.items()}, {n: x[1] for n, x in pr.items()}), "lance_inicial_atual": atual,
        **colunas_documentos(documentos(h, orig, r"^(?:Matrícula|Edital|Laudo|Anexo|Certidão)")),
        **colunas_fotos(re.findall(r'(?i)(?:src|href)="([^"]+/LEILOES/\d+/FOTOS/[^"]+)"', item.get("fotos_html") or ""), orig),
        "_pagina": h.split("Atendimento presencial de segunda")[0]}


# --- rossileiloes.com.br -----------------------------------------------------------------

def rossi_listar(s: Sessao) -> dict:
    out = {}
    for u in dict.fromkeys(re.findall(r'href="([^"]*/leilao/detalhe/\d+)"', s.get("/leilao/LeilaoPorCategoria/2/imoveis"))):
        time.sleep(PAUSA)
        for x in re.findall(r'href="([^"]*/lote/detalhe/\d+)"', s.get(u)):
            out[s.url(x)] = {"url_leilao": s.url(u)}
    return out


def rossi_ler(h: str, url: str, item: dict, orig: str) -> dict:
    t = txt(h)
    leilao = acha(r"habilitação especial\. (.+?) Anterior Próximo", t)
    corpo = acha(r"Especificações (.+?) (?:Local do lote|Últimos lances)", t) or ""
    descricao = re.sub(r"^Mais informações, favor entrar em contato: [()\d\s-]+(?:ou [()\d\s-]+)?", "", corpo).strip()
    pr = {int(n): (data_br(a), data_br(b), num_br(v)) for n, v, a, b in re.findall(
        r"(\d)º LEIL[ÃA]O\s*: R\$ ([\d.]+,\d{2}) .{0,40}?Dia (\d{2}/\d{2}/\d{4} às \d{2}h\d{2}) a (\d{2}/\d{2}/\d{4} às \d{2}h\d{2})", corpo)}
    if not pr:
        dia = acha(r" Data: (\d{2}\.\d{2}\.\d{4} às \d{2}:\d{2})", t)
        pr[1] = (data_br((dia or "").replace(".", "/")), None, reais("Lance inicial", t))
    extra = bool(re.search(r"extrajud|fiduc|9\.514", leilao or "", re.I))
    endereco = acha(r"Local do lote (.+?) Últimos lances", t)          # "Rua, bairro, nº, condomínio. Cidade, UF - CEP"
    cidade = re.search(r"\. ([^.,]+), ([A-Z]{2})(?: - [\d-]+)?$", endereco or "")
    return {
        "lote_id": url.rsplit("/", 1)[-1], "numero_lote": acha(r" Lote (\d+) x ", t), "titulo": acha(r"^(.{10,150}?) 1º LEIL", descricao) or leilao,
        "leilao_titulo": leilao, "url_leilao": item.get("url_leilao"), "leilao_id": acha(r"/(\d+)$", item.get("url_leilao")),
        "descricao": descricao or None, "modalidade": "Extrajudicial" if extra else None, "judicial": False if extra else None,
        "status_lote": acha(r"Anterior Próximo (.{3,30}?) (?:Restando|Lance inicial)", t), "visitas": inteiro(acha(r"Visitas (\d+)", t)),
        "qtd_lances": int(acha(r" Lances (\d+) ", t) or 0), "endereco": endereco,
        "cidade": cidade.group(1) if cidade else None, "uf": cidade.group(2) if cidade else None,
        "valor_avaliacao": reais(r"(?i)avalia[çc][ãa]o(?= R\$|: R\$)", corpo) or num_br(acha(r"R\$ ([\d.]+,\d{2}) Avaliação", corpo)),
        **pracas({n: x[0] for n, x in pr.items()}, {n: x[2] for n, x in pr.items()}, {n: x[1] for n, x in pr.items()}),
        **colunas_documentos(documentos(h, orig, r"^(?:Matr[íi]cula|Edital|Condições de venda)")),
        **colunas_fotos(re.findall(r'(?i)(?:src|href)="([^"]+/lotes/\d+/[^"]+\.(?:jpe?g|png|webp))"', h), orig)}


# --- parquedosleiloes.com.br -------------------------------------------------------------

def parque_listar(s: Sessao) -> dict:
    """Abre os leilões não encerrados (a categoria do leilão nem sempre diz imóvel: "CASA GUARÁ")."""
    out = {}
    for lista in ("/leiloes", "/leiloes-judiciais"):
        for b in re.split(r'class="card auction-card"', s.get(lista))[1:]:
            u, cabeca = acha(r'href="([^"]+/leilao/\d+/detalhes)"', b), txt(b[:b.find('class="details"')])
            if not u or "Encerrado" in cabeca or re.search(r"VE[ÍI]CULOS?$|BENS E EQUIPAMENTOS$|SUCATAS?$", cabeca, re.I):
                continue
            for pagina in range(1, 30):
                time.sleep(PAUSA)
                h = s.get(u, {"page": pagina} if pagina > 1 else None)
                novos = [x for x in dict.fromkeys(re.findall(r'href="([^"]+/leilao/\d+/lote/\d+)"', h)) if x not in out]
                out.update((x, {"url_leilao": u, "leilao": acha(r'class="name">(.*?)</span>', b), "observacoes": linhas(
                    acha(r'(?s)class="comments-text">(.*?)</div>', b))}) for x in novos)
                if not novos or f"page={pagina + 1}" not in h:
                    break
    return out


def parque_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    t = txt(h)
    dados = re.search(r'data-json="auctionLot">(.*?)</div>', h)
    j = json.loads(html_lib.unescape(dados.group(1))) if dados else {}
    grupo = acha(r'(?s)data-json="auctionLot">.*?</div>(.{0,1500})', h)
    if j and not re.search("Im[óo]ve", txt(grupo), re.I) and "/storage/properties/" not in h:
        return None
    obs, pr = item.get("observacoes") or "", {}
    for n, a, b in re.findall(r"(\d)ª Praça Abertura: (\S+ \S+) Encerramento: (\S+ \S+)", t):
        pr[int(n)] = [data_br(a), data_br(b)]
    atual = max((n for n in pr if pr[n][1] == data_br(j.get("ended_at"))), default=1)
    pr = pr or {1: [data_br(j.get("started_at")), data_br(j.get("ended_at"))]}
    minimo = numero(j.get("min_bid_value")) or reais("Lance inicial", t)
    processo = acha(PROCESSO, f"{t} {obs}")
    leilao = html_lib.unescape(item.get("leilao") or "") or None
    vara = acha(r"(\d+ª VARA [A-ZÀ-Ú ]+?)(?: - |$)", leilao)
    endereco = acha(r" Endereço: (.+?)(?:, Brasil)? (?:Documentos|Voltar Para Lotes)", t)
    so_cidade = re.fullmatch(r"([^,\d]+), ([A-Z]{2})", endereco or "")        # às vezes o "endereço" é só "Teresópolis, RJ"
    return {
        "lote_id": url.rsplit("/", 1)[-1], "leilao_id": acha(r"/leilao/(\d+)/", url), "numero_lote": acha(r"seg (\w+) lote", t),
        "titulo": acha(r"Informações Título: (.+?) Descrição:", t), "leilao_titulo": leilao, "url_leilao": item.get("url_leilao"),
        "descricao": acha(r"Título: .+? Descrição: (.+?) (?:Endereço:|Documentos|Voltar Para Lotes)", t), "observacao": obs or None,
        "endereco": None if so_cidade else endereco,
        "cidade": so_cidade.group(1) if so_cidade else None, "uf": so_cidade.group(2) if so_cidade else None,
        "modalidade": "Judicial" if vara or processo else None, "judicial": True if vara or processo else None, "vara": vara, "processo": processo,
        "status_lote": j.get("status_name"), "incremento": numero(j.get("increment_value")),
        "valor_avaliacao": reais(r"AVALIAÇÃO(?: LOTE 01)?", obs),
        **pracas({n: x[0] for n, x in pr.items()}, {atual: minimo}, {n: x[1] for n, x in pr.items()}), "lance_inicial_atual": minimo,
        **colunas_documentos([("Edital", f"{orig}/leilao/{acha(r'/leilao/(\d+)/', url)}/edital")] + documentos(h, orig, r"(?i)^(?:matr|laudo|anexo|certid)")),
        **colunas_fotos(re.findall(r'"(https://[^"]+/storage/properties/[^"]+)"', h), orig), "_json": j or None,
        "_pagina": re.sub(r"(?s)Últimos lances.*?Informações</", "</", h)}


# --- versão antiga da Suporte Leilões (darosleiloes, matchleiloes, pineiroleiloes) ---------
# /buscador só mostra as categorias que têm lote: sem "Imóveis" na tela, não há imóvel. Em 13/12/2026 os três só tinham
# veículos ou o lote de exemplo do sistema.

def suporte_antigo_listar(s: Sessao) -> dict:
    inicial, out = s.get("/buscador"), {}
    if "/build/" not in inicial:
        raise RuntimeError("buscador não encontrado: o site pode ter mudado")
    for n in dict.fromkeys(re.findall(r'(?s)href="/buscador\?categoria=(\d+)"[^>]*>\s*(?:<[^>]+>\s*)*Im[óo]ve', inicial)):
        for pagina in range(1, 50):
            h = s.get("/buscador", {"categoria": n, "page": pagina})
            novos = [s.url(u) for u in re.findall(r'href="(/eventos/leilao/[^"]+/lote/[^"]+)"', h) if s.url(u) not in out]
            out.update((u, {}) for u in novos)
            if not novos:
                break
            time.sleep(PAUSA)
    return out or {s.url("/buscador"): {}}                # a lista vazia é normal aqui


def suporte_antigo_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    t = txt(h)
    if "/lote/" not in url or "Leiloeiro Oficial Exemplo" in t:
        return None
    m = re.search(r'(?s)class="local">\s*<strong>([^<]+?) - ([A-Z]{2})</strong>', h)
    pr = {int(n): (data_br(a), data_br(b)) for n, a, b in re.findall(
        r"(\d)ª (?:Leilão|Praça) Abertura (\S+ \S+) Fechamento (\S+ \S+)", t)}
    tipo = acha(r"Habilitados \d+ Tipo (\w+)", t)
    return {
        "lote_id": acha(r"Código Lote (\w+)", t) or url.rstrip("/").rsplit("/", 2)[-2], "leilao_id": acha(r"Código Leilão (\S+)", t),
        "numero_lote": acha(r"Número Lote (?:LOTE )?(\w+)", t), "url_leilao": url.split("/lote/")[0], "modalidade": tipo,
        "judicial": {"judicial": True, "extrajudicial": False}.get((tipo or "").lower()),
        "titulo": txt(acha(r'(?s)class="row1-lote".*?<h1>(.*?)</h1>', h)) or None,
        "cidade": m.group(1) if m else None, "uf": m.group(2) if m else None,
        "endereco": acha(r"Localização e Proximidades (.+?) Histórico de Lances", t), "comitente": acha(r" Comitente (.+?) Código Leilão", t.split("Voltar para o evento")[-1]),
        "descricao": acha(r" Descrição (.+?) (?:Direito de Preferência|Formas de pagamento|Localização e Proximidades)", t),
        "condicoes_pagamento": acha(r"Formas de pagamento (.+?) Localização e Proximidades", t), "processo": acha(PROCESSO, t),
        "valor_avaliacao": reais("Avaliação", t), "incremento": reais("Incremento", t), "habilitados": inteiro(acha(r"Habilitados (\d+)", t)),
        **pracas({n: x[0] for n, x in pr.items()}, {1: reais(r"(?:1ª (?:Leilão|Praça)|Lance (?:inicial|mínimo))", t.split("Voltar para o evento")[-1])},
                 {n: x[1] for n, x in pr.items()}),
        **colunas_documentos(documentos(h, orig, r"(?i)^(?:edital|matr|laudo|anexo)")),
        **colunas_fotos(re.findall(r'"(https://static\.suporteleiloes\.com\.br/[^"]+/bens/[^"]+\.(?:jpe?g|png|webp))"', h), orig),
        "_pagina": re.sub(r"(?s)Histórico de Lances.*?Precisa de ajuda", "", h)}


# --- arnaldoleiloes.com.br ---------------------------------------------------------------
# Datas, valores e situação não estão na página do lote: vêm de um pedido separado (o mesmo que a tela do site faz).

def arnaldo_listar(s: Sessao) -> dict:
    h, out = s.get("/lotes/?&cate[]=111"), {}                                # 111 = imóveis
    if "cate[]=111" not in html_lib.unescape(h) and "IMÓVEIS" not in h:
        raise RuntimeError("lista de imóveis não encontrada: o site pode ter mudado")
    for u in dict.fromkeys(re.findall(r'href="(/lote/[^"]+/(?:\d+)/?)"', h)):
        n = u.rstrip("/").rsplit("/", 1)[-1]
        time.sleep(PAUSA)
        r = s.post("/app/Ajax/Leiloes/atualizar_leiloes.php", {"leiloes": "", "lotes": "", "lote": n}, formulario=True)
        j = (json.loads(r or "{}").get("item") or {}).get(n) or {}
        out[s.url(u)] = {"titulo": txt(j.get("nome")) or None, "ficha": {k: v for k, v in j.items() if "cronometro" not in k}}
    return out or {s.url("/lotes/"): {}}                                     # a lista vazia é normal aqui


def arnaldo_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    if "/lote/" not in url:
        return None
    j, t = item.get("ficha") or {}, txt(h)
    pr = {n: j.get(f"praca{n}") or {} for n in (1, 2, 3)}

    def quando(n: int, ponta: str) -> str | None:
        d = pr[n].get("data") or {}
        return data_br(f"{(d.get(ponta) or '')[:10]} {d.get('hora_' + ponta) or ''}")
    lance = {n: num_br(acha(r"([\d.]+,\d{2})", txt((p.get("lance") or {}).get("ini")))) for n, p in pr.items()}
    atual = num_br(acha(r"([\d.]+,\d{2})", txt((j.get("lance") or {}).get("ini"))))
    n, natureza = url.rstrip("/").rsplit("/", 1)[-1], j.get("natureza") or acha(r"Data de Término: .{5,25}? ((?:Extraj|J)udicial)", t)
    local = re.fullmatch(r"(.+?),\s*([A-Z]{2})", j.get("local") or "")
    # tira os <span>, que cortam palavras no meio ("<span>I</span><span>móvel")
    descricao = linhas(re.sub(r"</?span[^>]*>", "", acha(r'(?s)<div class="editor taj">(.*?)</div>', h) or ""))
    # "local" é a vara; a cidade do imóvel está na descrição
    local = re.search(r"munic[íi]pio de ([^/,.]{3,40})/([A-Z]{2})", txt(descricao)) or local
    colunas = pracas({k: quando(k, "ini") for k in pr}, lance, {k: quando(k, "fim") for k in pr})
    return {
        "lote_id": n, "titulo": item.get("titulo") or acha(r"^(.+?) (?:\ufeff )?Cadastre-se", t), "leilao_codigo": j.get("codigo"),
        "numero_lote": acha(r"Informações Lote: /? ?(\w+)", t), "leilao_titulo": acha(r"\d{4} - ((?:LEIL|VENDA).+?) Comitente:", t),
        "comitente": acha(r"Comitente: (.+?)\.? Data de início", t), "modalidade": natureza,
        "judicial": {"judicial": True, "extrajudicial": False}.get((natureza or "").lower()),
        "cidade": local.group(1) if local else None, "uf": local.group(2) if local else None,
        "endereco": acha(r"Localização: (.+?)(?:\.? (?:Total|Obs|Data|Ônus|Depositári)|$)", txt(descricao)), "descricao": descricao,
        "processo": acha(PROCESSO, f"{item.get('titulo')} {t}"), "visitas": j.get("count"), "qtd_lances": j.get("count_lances"),
        "maior_lance": num_br(acha(r"([\d.]+,\d{2})", txt((j.get("lance") or {}).get("atual")))) or None,
        "valor_avaliacao": reais("Total da avaliação:", txt(descricao)),
        **colunas, "lance_inicial_atual": colunas["lance_inicial_atual"] or atual,
        "data_encerramento": colunas["data_encerramento"] or data_br(f"{(j.get('data') or {}).get('fim')} {(j.get('data') or {}).get('hora_fim')}"),
        **colunas_documentos([(b, u) for b, u in documentos(h, orig, ".") if "/web/fotos/" in u and u.endswith(".pdf")]),
        **colunas_fotos(re.findall(r'"(/web/fotos/(?:lotes|mais-fotos)_[^"]+\.(?:png|jpe?g|webp))"', h), orig), "_json": j or None}


# --- deseulance.com ----------------------------------------------------------------------
# A categoria guarda lotes de leilões antigos: a data do cartão diz quais ainda não passaram.

def deseulance_listar(s: Sessao) -> dict:
    h, hoje, out = sem_codigo(s.get("/imoveis/2/categoria")), datetime.now().isoformat()[:10], {}
    for b in h.split('class="lote_visitacao_lista_border_second_column"')[1:]:
        u, d = acha(r'href="([^"]+/lote/\d+/[^"]*)"', b), data_br(txt(acha(r'(?s)id="lot-close-date">(.*?)</span>', b)))
        if u:
            out[s.url(u)] = {"titulo": txt(acha(r'(?s)<p>\s*<a [^>]*>(.*?)</a>', b)) or None, "data": d, "cidade": txt(acha(r'(?s)id="lot-city">(.*?)</span>', b)),
                             "situacao": "Encerrado" if d and d[:10] < hoje else None, "evento": txt(acha(r"(?s)evento:\s*<a [^>]*>(.*?)</a>", b)) or None}
    return out


def deseulance_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    t = txt(h)
    corpo = t.split("Local do leilão:")[-1]
    titulo = item.get("titulo") or acha(r"^Lote - (.+?) - deseulance\.com", t)
    if re.search(r"(?i)\bde lona\b|desmont[áa]ve|cont[êe]iner", titulo or ""):                          # galpão de lona é bem móvel
        return None
    m = re.fullmatch(r"(.+?)/([A-Z]{2})", item.get("cidade") or acha(r"\(([A-ZÀ-Ú' -]+/[A-Z]{2})\)", corpo) or "")
    quando = data_br(acha(r"(\d{2}/\d{2}/\d{4} \d{2}:\d{2}) BRT", t)) or item.get("data")
    visita = acha(r"^.*?Visitação: (.+?) \*?(?:Informações adicionais|Catálogo)", corpo)
    descricao = linhas(acha(r"(?s)Descrição do Lote\s*(.*?)\(Clique nas imagens", h))
    return {
        "lote_id": acha(r"/lote/(\d+)", url), "leilao_id": acha(r"/leilao/(\d+)", url), "numero_lote": acha(r" LOTE (\w+) ", corpo),
        "titulo": titulo, "leilao_titulo": item.get("evento"), "comitente": item.get("evento"), "descricao": descricao,
        "cidade": m.group(1) if m else None, "uf": m.group(2) if m else None, "observacao": f"Visitação: {visita}" if visita else None,
        "permite_visita": True if re.search(r"(?i)agendad|agendar|das \d", visita or "") else None,
        "status_lote": acha(r"BRT \(? ?((?:Encerrad|Cancelad|Suspens)\w+)", t), "incremento": reais("Incremento mínimo:", t),
        **pracas({1: quando}, {1: reais("Painel de Lances", t)}),
        **colunas_documentos([("Edital", u) for u in re.findall(r'"([^"]*/midia/[^"]+\.pdf)"', h)[:1]]),
        **colunas_fotos(re.findall(r'"(/midia/\d+/\d+/\d+\.(?:jpe?g|png))"', h), orig)}


# --- flaviogarcia.lel.br -----------------------------------------------------------------
# Leilões e vendas diretas estão na página inicial; a página do leilão traz os lotes, os valores e os documentos.

def flavio_listar(s: Sessao) -> dict:
    leiloes = dict.fromkeys(hrefs(s.get("/"), r"/leilao/[^/]+/\d+$"))
    if not leiloes:
        raise RuntimeError("nenhum leilão na página inicial: o site pode ter mudado")
    out = {}
    for lei in leiloes:
        time.sleep(PAUSA)
        h = sem_codigo(s.get(lei))
        lista, _, modal = h.partition('id="modal_arquivos"')
        topo = txt(lista.split('<table')[0])
        docs = [(txt(n), u) for n, u in re.findall(r'(?s)<td>(.*?)</td>\s*<td>\s*<a href="([^"]+\.pdf)"', modal)]
        for b in re.split(r"<tr>\s*(?=<td class=\"col-md-2\">)", lista)[1:]:
            u, t = acha(r'href="([^"]+/lote/[^"]+/\d+)"', b), txt(b)
            n = acha(r"Lote nº (\d+)", t)
            if u:
                deste = [(a, x) for a, x in docs if "LOTE" not in a.upper() or re.search(rf"\b0*{n}\b", a.upper().split("LOTE", 1)[1])]
                out[s.url(u)] = {"titulo": acha(r"Lote nº \d+ .*?(?:À VISTA|PARCELADO|PARCELAD[OA]S?)? ?([A-ZÀ-Ú].+?) - ", t), "numero": n, "leilao": lei, "topo": topo,
                                 "avaliacao": reais("Avaliação:", t), "minimo": reais("Lance M[íi]nimo:", t), "lance": reais("Lance atual:", t),
                                 "pagamento": acha(r"Lote nº \d+ (À VISTA|PARCELAD\w+)", t), "documentos": deste}
    return out


def flavio_ler(h: str, url: str, item: dict, orig: str) -> dict:
    t, topo = txt(h), item.get("topo") or txt(h).split("Versão para impressão")[0]
    corpo = t.split(" Arquivos ", 1)[-1]
    titulo = acha(r"^(.{5,200}?) (?:Imóvel|Avaliação:|constitu|BOX)", corpo) if not item.get("titulo") else item["titulo"]
    direta = "venda-direta" in (item.get("leilao") or "")
    fim = acha(r"AT[ÉE] [ÀA]?S? ?(\d{1,2}) ?HORAS", topo.upper())
    pr = {int(n): data_br(d) for n, d in re.findall(r"(\d)º Leilão: (\d{2}/\d{2}/\d{4} - \d{2}:\d{2})", topo)}
    fins = {n: f"{d[:10]}T{int(fim):02d}:00:00" for n, d in pr.items() if d and fim}
    aval, minimo = item.get("avaliacao") or reais("Avaliação:", corpo), item.get("minimo")
    if direta:
        campos = {"modalidade": "Venda Direta", "venda_direta": True, "lance_inicial_atual": minimo,
                  "data_abertura_lances": data_br(acha(r"De: (\d{2}/\d{2}/\d{4} - \d{2}:\d{2})", topo)),
                  "data_limite_propostas": data_br(acha(r"Até: (\d{2}/\d{2}/\d{4} - \d{2}:\d{2})", topo))}
        campos["data_encerramento"] = campos["data_limite_propostas"]
    else:                                                # a lista mostra só o menor lance, que é o do 2º leilão
        campos = pracas(pr, {1: aval, 2: minimo} if len(pr) > 1 else {1: minimo or aval}, fins)
    titulo_leilao = acha(r"/leilao/([^/]+)/", item.get("leilao"))
    descricao = acha(rf"^(?:{re.escape(titulo or '')} )?(.+?) Avaliação: R\$", corpo)
    local = re.search(r"(?:, |- |em |de )([A-ZÀ-Ú][a-zà-ú]+(?: (?:d[aeo]s? )?[A-ZÀ-Ú][a-zà-ú]+)*)\s?[/-]\s?(RS|SC)\b", descricao or "")
    regras = acha(r"(SENHORES USUÁRIOS .+?)(?: Versão para impressão|$)", topo)
    return {
        "lote_id": url.rsplit("/", 1)[-1], "leilao_id": (item.get("leilao") or "").rsplit("/", 1)[-1] or None, "numero_lote": item.get("numero"),
        "url_leilao": item.get("leilao"), "leilao_titulo": (titulo_leilao or "").replace("-", " ").capitalize() or None, "titulo": titulo,
        "descricao": descricao, "observacao": regras, "cidade": local.group(1) if local else None, "uf": local.group(2) if local else None,
        "judicial": True if direta and "justica" in (item.get("leilao") or "") else None,
        "valor_avaliacao": aval, "maior_lance": item.get("lance") or None, "incremento": reais("Incremento:", corpo), "condicoes_pagamento": item.get("pagamento"),
        "visitas": inteiro(acha(r"N° visitas: (\d+)", corpo)), "qtd_lances": inteiro(acha(r"N° lances: (\d+)", corpo)),
        **campos, **colunas_documentos([(a, u) for a, u in item.get("documentos") or []]),
        **colunas_fotos(re.findall(r'"([^"]+/arquivos/bens/[^"]+)"', h), orig),
        "_pagina": re.sub(r"(?s)Últimos lances superados.*", "", h)}


# --- jorgebrasil.lel.br ------------------------------------------------------------------
# O site é uma página só, com uma linha de tabela por imóvel.

def sem_acento_quebrado(h: str) -> str:
    """Parte da página tem os acentos codificados duas vezes ("LeilÃ£o")."""
    def certo(m: re.Match) -> str:
        for cod in ("latin-1", "cp1252"):
            try:
                return m.group(0).encode(cod).decode("utf-8")
            except UnicodeError:
                continue
        return m.group(0)
    return re.sub(r"[ÂÃ][\u0080-\u00bf\u0152-\u2122]", certo, h)


def jorge_linhas(h: str) -> list[str]:
    return [b for b in re.findall(r"(?s)<tr>.*?</tr>", sem_acento_quebrado(sem_codigo(h))) if re.search(r"\dº Leilão:", txt(b))]


def jorge_listar(s: Sessao) -> dict:
    h = s.get("/")
    if "AGENDA DE LEIL" not in html_lib.unescape(h):
        raise RuntimeError("agenda não encontrada: o site pode ter mudado")
    out = {}
    for b in jorge_linhas(h):
        codigo = acha(r'href="([^"]+)\.pdf"', b) or txt(b)[:40]
        out[f"{s.url('/')}#{codigo.replace(' ', '%20')}"] = {"_pedir": "/", "codigo": codigo}
    return out or {s.url("/"): {}}                       # a agenda vazia é normal aqui


def jorge_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    b = next((b for b in jorge_linhas(h) if item.get("codigo") in (acha(r'href="([^"]+)\.pdf"', b), txt(b)[:40])), None)
    if not b:
        return None
    celulas = re.findall(r"(?s)<td\b[^>]*>(.*?)</td>", b)
    descricao, t = txt(celulas[1]).split(" EDITAL")[0], txt(celulas[2])
    pagina = txt(sem_acento_quebrado(h))
    ref = data_br(acha(r"Atualizado em (\d{2}/\d{2}/\d{4})", pagina)) or datetime.now().isoformat()
    datas, valores = {}, {}
    for n, dia, mes, ano, v in re.findall(r"(\d)º Leilão: (\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?.*?R\$ ?([\d.]+,\d{2})", t):
        # sem o ano escrito: é o próximo dia/mês depois da última atualização da página
        ano = f"20{ano[-2:]}" if ano else str(int(ref[:4]) + (int(mes) < int(ref[5:7]) - 2))
        datas[int(n)], valores[int(n)] = f"{ano}-{int(mes):02d}-{int(dia):02d}T00:00:00", num_br(v)
    return {
        "lote_id": item["codigo"].rsplit("/", 1)[-1], "titulo": re.split(r",| medindo| possuindo|/RS", descricao)[0][:150], "descricao": descricao, "comitente": txt(celulas[0]) or None,
        "valor_avaliacao": reais(r"avaliado (?:em \d{2}/\d{2}/\d{4} )?por", descricao), "leilao_titulo": txt(celulas[0]) or None, "cidade": "Porto Alegre" if re.search(r"\bPoa\b|P\.A\.", descricao) else None,
        "uf": "RS", "condicoes_pagamento": acha(r"(Pagamento preferencialmente a vista\..+?30 VEZES)", pagina), **pracas(datas, valores),
        **colunas_documentos([(n or "Edital", u) for n, u in documentos(celulas[1], orig, r"EDITAL")]),
        **colunas_fotos(re.findall(r'href="([^"]+\.(?:jpe?g|png))"', celulas[1]), orig), "_pagina": b}


# --- mnleilao.com.br ---------------------------------------------------------------------
# A busca por imóveis traz os leilões, do mais novo para o mais antigo. A 1ª e a 2ª praça são leilões separados no site.

def mn_listar(s: Sessao) -> dict:
    leiloes, hoje = {}, datetime.now().isoformat()[:10]
    for filtro in ({}, {"judicial": 2}):                 # 2 = venda direta, que continua aberta com a data no passado
        for pagina in range(1, 50):
            h = sem_codigo(s.get("/busca", {"lot_type_id[]": 2, **filtro, "page": pagina}))
            atuais = 0
            for b in re.split(r'(?=<a href="[^"]+/show/\d+")', h)[1:]:
                u, t = acha(r'href="([^"]+)"', b), txt(b.split("</ul>")[0])
                d = data_br(acha(r"(\d{2}/\d{2}/\d{4} \d{2}:\d{2})", t))
                if filtro or not d or d[:10] >= hoje:
                    leiloes[u] = {"leilao": u, "leilao_titulo": txt(acha(r"(?s)<h4>(.*?)</h4>", b)) or None, "data": d, "venda_direta": bool(filtro),
                                  "judicial": True if t.startswith("JUDICIAL") else None, "chamada": txt(acha(r"(?s)</h4>\s*<p>(.*?)</p>", b))}
                    atuais += 1
            time.sleep(PAUSA)
            if not atuais or f"page={pagina + 1}" not in h:
                break
    out = {}
    for u, item in leiloes.items():
        for pagina in range(1, 50):
            h = sem_codigo(s.get(u, {"page": pagina}))
            item["edital"] = acha(r'href="([^"]+\.pdf)"[^>]*class="btn-edital"', h)
            for b in h.split('<div class="item mb-5 pb-5">')[1:]:
                if lote := acha(r'href="([^"]+/show/lot/\d+)"', b):
                    out[lote] = {"titulo": txt(acha(r"(?s)<h2>(.*?)</h2>", b)) or None, **item}
            time.sleep(PAUSA)
            if f"/show/{u.rsplit('/', 1)[-1]}?page={pagina + 1}" not in h:
                break
    return out or {s.url("/busca"): {}}                  # sem leilão marcado, a lista vazia é normal aqui


def mn_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    if "/show/lot/" not in url:
        return None
    t = txt(h)
    ficha = acha(r"(CÓDIGO DO LEILÃO: .+? LOTE: )", t)
    titulo = re.sub(r"^LOTE \d+ - ", "", item.get("titulo") or "") or None
    descricao = linhas(acha(r"(?s)DESCRIÇÃO DETALHADA(.*?)(?:<section|RECEBA ALERTAS|$)", h))
    n = 2 if re.search(r"2ª PRAÇA|2º LEILÃO", item.get("chamada") or "") else 1
    quando = item.get("data") or data_br(acha(r" Data: (\d{2}/\d{2}/\d{4})", ficha))
    local = re.search(r"(?i)\b([A-ZÀ-Ú][A-ZÀ-Ú' ]+?)/([A-Z]{2})\b", (titulo or "").rsplit(",", 1)[-1])
    return {
        "lote_id": url.rsplit("/", 1)[-1], "leilao_id": (item.get("leilao") or "").rsplit("/", 1)[-1] or None, "leilao_codigo": acha(r"CÓDIGO DO LEILÃO: (\S+)", t),
        "url_leilao": item.get("leilao"), "leilao_titulo": item.get("chamada") or item.get("leilao_titulo"), "numero_lote": acha(r" LOTE: (?:LOTE )?(\w+)", t),
        "titulo": titulo, "descricao": descricao, "comitente": acha(r" -\s?(.+)$", item.get("leilao_titulo")), "status_lote": acha(r"Status do lote: (.+?) Tipo de leilão:", ficha),
        "modalidade": "Venda Direta" if item.get("venda_direta") else "Judicial" if item.get("judicial") else None, "judicial": item.get("judicial"),
        "cidade": re.sub(r"(?i)^.*\bcidade de ", "", local.group(1)).strip() if local else None, "uf": local.group(2).upper() if local else None,
        "valor_avaliacao": reais("Avaliação:", ficha), "incremento": reais("Incremento:", ficha), "maior_lance": reais("Maior lance:", t),
        "habilitados": inteiro(acha(r"Habilitados (\d+)", t)), "processo": acha(PROCESSO, txt(descricao)),
        "comissao_pct": num_br(acha(r"Comissão do Leiloeiro: ([\d,]+) ?%", t)), "condicoes_pagamento": acha(r"Formas de pagamento: (.+?) Comissão do Leiloeiro", t),
        **pracas({n: quando}, {n: reais("Lance inicial:", ficha)}),
        **colunas_documentos([("Edital", item["edital"].replace(" ", "%20"))] if item.get("edital") else documentos(h, orig, "(?i)edital")),
        **colunas_fotos(re.findall(r'"([^"]+/storage/images/[^"]+)"', h.split("CÓDIGO DO LEIL")[-1]), orig),
        "_pagina": re.sub(r"(?s)Maior lance:.*?DESCRIÇÃO DETALHADA", "DESCRIÇÃO DETALHADA", h)}


# --- eustacio.com.br ---------------------------------------------------------------------

def eustacio_listar(s: Sessao) -> dict:
    h = sem_codigo(s.get("/"))
    ls = [m for m in re.finditer(r'href="([^"]+/leilao/leilao\d+/)"', h)]
    out, antes = {}, 0
    for m in ls:
        titulo = txt(re.sub(r"(?s)^.*<h\d", "<h", h[antes:m.start()]).split("</h")[0]) or None
        out.setdefault(m.group(1), {"titulo": titulo, "situacao": "Vendido" if "VENDID" in (titulo or "").upper() else None})
        antes = m.end()
    return out


def eustacio_ler(h: str, url: str, item: dict, orig: str) -> dict:
    t = txt(h)
    miolo = acha(r"(?s)(Valor de mercado:.*?)(?:Relacionado|Aviso sobre utilização de cookies)", h)
    descricao = linhas(acha(r"(?s)Participante(.*)$", miolo) or miolo)
    if descricao:                                        # o endereço do escritório não é o do imóvel
        descricao = re.sub(r"(?s)no\s+escritório do Leiloeiro.{0,160}?CEP\W*[\d.-]+", "no escritório do Leiloeiro", descricao)
    d = txt(descricao)
    chamada = acha(r"Sair (?:.+? Sair )*(.+?) Valor mínimo do lance", t)
    cidade = acha(r"(?:[Dd][aeo] |[Ee][Mm] |📍 ?)([A-ZÀ-Ú][\wÀ-ú]+(?: (?:d[aeo]s? )?[A-ZÀ-Ú][\wÀ-ú]+){0,3}) ?[/–-] ?BA\b", f"{chamada} {d}")
    datas = {int(n): data_br(x) for n, x in re.findall(r"(\d)º LEILÃO\W{1,4}(\d{2}/\d{2}/\d{4} às \d{1,2}h)", d)}
    valores = {int(n): num_br(v) for n, v in re.findall(r"(\d)º LEILÃO\W{1,4}\d{2}/\d{2}/\d{4}[^º]*?Total: R\$ ?([\d.]+,\d{2})", d)}
    minimo = reais("Lance mínimo:", t)
    if not datas:                                        # "na data de 09.10.2025 ... a partir das 10:00 horas"
        dia = re.search(r"(?:data de|dia) (\d{2})[./](\d{2})[./](\d{4})(?:.{0,40}?(\d{1,2}):(\d{2}))?", d)
        datas = {1: f"{dia.group(3)}-{dia.group(2)}-{dia.group(1)}T{int(dia.group(4) or 0):02d}:{dia.group(5) or '00'}:00"} if dia else {}
    return {
        "lote_id": acha(r"/leilao(\d+)/", url), "titulo": acha(r"^(.+?) – EMN LEIL", t) or item.get("titulo"),
        "descricao": "\n".join(x for x in (chamada, descricao) if x), "cidade": cidade, "uf": "BA" if cidade else None, "processo": acha(PROCESSO, d),
        "vara": acha(r"(?i)LEIL[ÃA]O DA (\d+ª VARA .{3,60}?) (?:PROC|PARA|\W)", d), "judicial": True if re.search(r"(?i)\bvara\b", d) else False if re.search(r"(?i)leilão particular", d) else None,
        "status_lote": acha(r"(Leilão Encerrado)", t), "valor_avaliacao": reais("Valor de mercado:", t), "maior_lance": reais("Último lance:", t.split("Leilão Encerrado")[0]),
        "condicoes_pagamento": acha(r"FORMA DE PAGAMENTO (.+?) ━", d), **pracas(datas, valores or {1: minimo}), "lance_inicial_atual": minimo,
        **colunas_documentos(documentos(miolo or "", orig, "(?i)edital|matr")),
        **colunas_fotos([u for u in re.findall(r'"(https?://[^"]+/wp-content/uploads/[^"?]+\.(?:jpe?g|png|webp))"', h) if not re.search(r"cropped|logo|-\d+x\d+\.", u)], orig)}


SITES = {
    "kwara.com.br": (kwara_listar, kwara_ler),
    "nordesteleiloes.com.br": (nordeste_listar, nordeste_ler),
    "freitasleiloeiro.com.br": (freitas_listar, freitas_ler),
    "rossileiloes.com.br": (rossi_listar, rossi_ler),
    "parquedosleiloes.com.br": (parque_listar, parque_ler),
    "djanirleiloes.com.br": (suporte_antigo_listar, suporte_antigo_ler),
    "matchleiloes.com.br": (suporte_antigo_listar, suporte_antigo_ler),
    "pineiroleiloes.com.br": (suporte_antigo_listar, suporte_antigo_ler),
    "arnaldoleiloes.com.br": (arnaldo_listar, arnaldo_ler),
    "deseulance.com": (deseulance_listar, deseulance_ler),
    "flaviogarcia.lel.br": (flavio_listar, flavio_ler),
    "jorgebrasil.lel.br": (jorge_listar, jorge_ler),
    "mnleilao.com.br": (mn_listar, mn_ler),
    "eustacio.com.br": (eustacio_listar, eustacio_ler),
}
SITES_COM_JSON = {"kwara.com.br", "nordesteleiloes.com.br"}
