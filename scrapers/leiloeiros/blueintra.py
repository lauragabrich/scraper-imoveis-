"""
Sites no sistema Blueintra: Biasi e Frazão (bancos: Itaú, Santander, securitizadoras...).

Como funciona
-------------
Tudo sai do HTML. O sistema é o mesmo, mas cada site tem os seus endereços:
    /                                  página inicial: todos os leilões atuais (/leilao/<id>/<nome>)
    Biasi:  /leilao/<id>/<nome>/pagina/<n>                      lotes do leilão, 48 por página
            /lotes/<id>/<nome>                                  página do lote (documentos no fim)
    Frazão: /Sale/SearchLotResult?bid=<leilão>&page=<n>...      lotes do leilão, 48 por página
            /lote/<id>-<nome>                                   página do lote
            /Sale/LotDocs?loteId=<id>&leilaoId=<leilão>         documentos do lote
O valor de cada praça só vem na lista; a página do lote traz um "lance inicial" só, o da praça atual.
"Envio de Proposta" = venda direta. A página também mostra quem deu o último lance: isso não é guardado.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import time
from datetime import date, datetime

from .comum import (RAIZ, UFS, Gravador, cidade_do_titulo, completar_pelo_texto, limpar_html, linha_vazia,
                    lote_de_teste, num_br, rotulo_saiu, sem_pregao, texto_da_pagina, texto_de_imovel,
                    titulo_de_nao_imovel)
from .html_util import PAUSA, Sessao, acha as _acha, txt as _txt
from .rotulos import completar_pelos_rotulos, sem_falso_onus

PLATAFORMA = "blueintra"
SITES_PLATAFORMA = RAIZ / "dados" / "blueintra_sites.csv"
POR_PAGINA = 48


def _reais(rx: str, t: str) -> float | None:
    return num_br(_acha(rx + r"[^$\d]{0,25}R\$\s*([\d.]+(?:,\d{1,2})?)", t)) or None


def _pracas(t: str) -> dict[int, str]:
    """'1º Leilão dia 16/12/2026 às 14h00 2º Leilão: 23/12/2026 às 14h00' -> {1: ..., 2: ...}; sem número -> {0: ...}."""
    out: dict[int, str] = {}
    for n, d, m, a, hh, mm in re.findall(
            r"(?:(\d)\s*[ºª°]\s*(?:Leilão|Praça)|\bData|\bLeilão)\s*(?:dia|:|Início:)*\s*"
            r"(\d{2})/(\d{2})/(\d{4})(?:\s*(?:às|-)?\s*(\d{2})[h:](\d{2}))?", t):
        out.setdefault(int(n or 0), f"{a}-{m}-{d}T{hh or '00'}:{mm or '00'}:00")
    return out


def leiloes_da_inicial(h: str) -> dict[str, dict]:
    """link do leilão -> título e modalidade (etiqueta do cartão, só no Biasi)."""
    out = {}
    for u, resto, b in re.findall(r'(?s)<a href="(/leilao/\d+/[^"]+)"([^>]*)>(.*?)</a>', h or ""):
        titulo = _acha(r'title="([^"]*)"', resto) or _acha(r'(?s)<h3[^>]*>(.*?)</h3>', b)
        novo = {"titulo": _txt(titulo) or None,
                "modalidade": _txt(_acha(r'(?s)class="card-label">(.*?)</div>', b)) or None}
        velho = out.setdefault(u, novo)
        for k, v in novo.items():
            velho[k] = velho[k] or v
    return out


def cartoes(h: str) -> list[dict]:
    """Lotes da lista de um leilão."""
    partes = re.split(r'(?=<div class="col-xs-12 col-sm-6 col-md-4 col-lg-3)', h[max(h.find('id="leilao-lista-lote"'), 0):])
    out = []
    for b in partes:
        m = re.search(r'href="(/lotes?/(\d+)[^"]+)"', b)
        if not m:
            continue
        t = _txt(b)
        valores = {int(n): num_br(v) for n, v in re.findall(
            r"(\d)\s*[ºª°]\s*Leilão:\s*(?:\d{2}/\d{2}/\d{4}\s*às\s*\d{2}h\d{2}\s*)?R\$\s*([\d.]+,\d{2})", t)}
        area = re.search(r'title="Área Total:\s*([\d.]+(?:,\d+)?)\s*m', html_lib.unescape(b))
        lances = _acha(r"(\d+) Lances?\b", t) or _acha(r'(?s)fa-gavel"></i>\s*(\d+)\s*</span>', b)
        out.append({
            "url": m.group(1), "id": m.group(2), "numero": _acha(r"Lote (?:nº )?([\w.\-]+)", t),
            "titulo": _txt(_acha(r'<b title="([^"]+)"', b) or _acha(r"(?s)<h2[^>]*>(.*?)</h2>", b)) or None,
            "tipo": _txt(_acha(r'data-tipo="([^"]*)"', b)) or None,
            "comitente": re.sub(r"^Logo (?:de )?", "", _txt(_acha(r'alt="(Logo [^"]+)"', b))) or None,
            "situacao": _txt(_acha(r'(?s)class="label-md status-[^"]*">(.*?)</(?:div|span)>\s*(?:</|\Z)', b)) or None,
            "pracas": _pracas(t), "valores": valores, "area_total": num_br(area.group(1)) if area else None,
            "lances": int(lances) if lances else None,
            # quando aponta para fora, o lote é vendido por um leiloeiro parceiro
            "parceiro": _acha(r'\burl="(https?://[^"]+)"', b)})
    return out


def documentos(h: str) -> list[tuple[str, str]]:
    return list(dict.fromkeys((_txt(b), u) for u, b in re.findall(
        r'(?s)href="(https?://[^"]+/file/(?:lote|leilao)anexo/[^"]+)"[^>]*>(.*?)</a>', h or "")))


def _endereco(sub: str | None, titulo: str | None, descricao: str | None) -> tuple[str | None, str | None, str | None]:
    """Subtítulo do lote -> endereço, cidade, UF.
    Frazão: 'Rua X, 850, Centro, Araxá, MG'. Biasi: '<título>. Rua X, 306, Centro, Pérola/PR. Lance mínimo R$ ...'."""
    e = re.split(r"\s*\.?\s*Lance m[íi]nimo\b", sub or "", flags=re.I)[0].strip(" .,")
    if titulo and e.startswith(titulo.strip()):
        e = e[len(titulo.strip()):].strip(" .,")
    m = re.match(r"(.*?)[,\s]*([^,/]+?)\s*[,/]\s*([A-Z]{2})$", e)
    if not m or m.group(3) not in UFS:
        return e or None, None, None
    return e, m.group(2).strip(), m.group(3)


def linha_do_lote(html: str, site: dict, url: str, leilao: dict, item: dict | None = None,
                  docs: list[tuple[str, str]] | None = None) -> dict:
    item, origin = item or {}, site["origin"].rstrip("/")
    h = re.sub(r"(?s)<script.*?</script>|<style.*?</style>|<form.*?</form>|<!--.*?-->", "", html)
    i = h.find('<ol class="breadcrumb')
    h = h[i if i >= 0 else max(h.find('class="no-padding lot-title"') - 60, 0):]
    fim = [p for p in (h.find('id="lote_region_message"'), h.find('class="bid-preview"'), h.find('id="dialog-sendbid"')) if p > 0]
    h = h[:h.rfind("<", 0, min(fim) + 1)] if fim else h
    # o nome do leilão nem sempre vem no link da página inicial
    leilao = {**leilao, "titulo": leilao.get("titulo") or _txt(_acha(r'(?s)<a href="/leilao/[^"]+">(.*?)</a>', h)) or None}
    # quem deu o último lance, a lista de lances e o menu com os outros lotes do leilão ficam de fora
    h = re.sub(r'(?s)<span>(?:Usuário|Cidade|Enviado em)[:\s]*</span>\s*<span[^>]*id="(?:login_bid|city_bid|dtlance)"[^>]*>.*?</span>',
               "", h)
    h = re.sub(r'(?s)<div class="dropdown-menu.*?</div>', "", h)
    h = re.sub(r'(?s)<div id="content_(?:ranking_bid|bid_consolidated)".*?</nav>', "", h)

    titulo = _txt(_acha(r'(?s)<h1[^>]*lot-title"[^>]*>(.*?)</h1>', h)) or item.get("titulo")
    sub = _txt(_acha(r'(?s)<(?:h2|span) class="lot-subtitle[^"]*">(.*?)</(?:h2|span)>', h))
    m = re.search(r'(?s)<div class="panel-body col-md-6[^"]*">(.*?)</div>', h) or \
        re.search(r'(?s)order-lg-1">\s*<div class="card p-3">(.*?)</div>\s*</div>\s*<(?:div class="col-lg-4|a )', h)
    bruto = m.group(1) if m else ""
    descricao = re.sub(r"\s*\n\s*", "\n", limpar_html(bruto) or "").strip() or None
    d1linha = _txt(bruto)
    painel = _txt(h.replace(bruto, " ") if bruto else h)

    pracas = _pracas(painel) or item.get("pracas") or {}
    # "ABERTO PARA LANCES ATÉ 30/12": a data do leilão já passou, mas o prazo foi estendido
    ate = re.search(r"\bat[ée] (\d{2})/(\d{2})\b", leilao.get("titulo") or "", re.I)
    unica = pracas.get(0) if len(pracas) == 1 else None
    segunda = bool(unica and re.search(r"2\s*[ºª°]\s*leil[ãa]o", f"{leilao.get('titulo')} {titulo}", re.I))
    datas = {2 if segunda else 1: unica} if unica else {n: d for n, d in pracas.items() if n}
    valores = {n: v for n, v in (item.get("valores") or {}).items() if v}
    inicial = _reais(r"Lance Inicial", painel) or _reais(r"Lance inicial:", painel)
    agora = datetime.now().isoformat(timespec="seconds")
    atual = next((n for n in sorted(datas) if datas[n] >= agora), max(datas, default=None))
    if atual and not valores:
        valores = {atual: inicial}

    fim_leilao = max(datas.values(), default=None)
    if fim_leilao and ate:
        prazo = f"{fim_leilao[:4]}-{ate.group(2)}-{ate.group(1)}T23:59:00"
        fim_leilao = max(fim_leilao, prazo)

    status = _txt(_acha(r'(?s)class="label[^"]*big-label[^"]*">(.*?)</span>', h)) or item.get("situacao")
    modalidade = leilao.get("modalidade")
    textos = f"{leilao.get('titulo')} {modalidade} {titulo}"
    direta = bool(re.search(r"envi\w+ de proposta", status or "", re.I) or re.search(r"venda direta", textos, re.I))
    judicial = True if re.search(r"(?<!extra)(?<!extra-)\bjudicial", textos, re.I) else \
        False if re.search(r"extrajudicial|aliena[çc][ãa]o fiduci[áa]ria", f"{textos} {d1linha}", re.I) else None
    ocupacao = _txt(_acha(r'(?s)class="situacao-label">(.*?)</span>', h)) or _acha(r"(Imóvel (?:Des)?[Oo]cupado)", painel) or ""

    ocupado = not re.search("desocupad", ocupacao, re.I) if ocupacao else None
    if re.search(r"\bdesocupad[oa]\b", titulo or "", re.I):      # o título é escrito à mão; a etiqueta às vezes está errada
        ocupado = False

    comitente = re.sub(r"^Logo (?:de )?", "", _txt(_acha(r'alt="(Logo [^"]+)"', h))) or item.get("comitente")
    comitente = None if re.match("outros comitentes", comitente or "", re.I) else comitente
    pagamento = limpar_html(_acha(r'(?s)id="CondPagtoDrop">(.*?)\Z', h)
                            or _acha(r'(?s)Forma de pagamento</p>\s*</div>(.*?)</div>', h))
    pagamento = re.sub(r"\s*\n\s*", "\n", pagamento).strip() if pagamento else None
    if not pagamento:
        pagamento = _acha(r"(?is)Condições de Pagamento[:\s]*\n?(.{5,600})\Z", descricao)
    alvo = _acha(r"(Valor alvo (?:do Banco )?para venda:?.{0,200}?(?:aprovação do vendedor))", re.sub(r"(?i)valor alvo", "Valor alvo", painel)) \
        or _acha(r"(?i)(valor alvo (?:do banco )?para venda:?.{0,200}?aprovação do vendedor)", painel)

    endereco, cidade, uf = _endereco(sub, titulo, descricao)
    # Santander: a 1ª linha da descrição é o endereço completo, com o CEP
    m = re.search(r"(?m)^(.{10,250}?), ([^,\n]{3,40}), ([A-Z]{2}), (\d{5}-?\d{3})$", descricao or "")
    if m and m.group(3) in UFS:
        endereco, cidade, uf = f"{m.group(1)}, {m.group(2)}, {m.group(3)}", m.group(2), m.group(3)
    cep = m.group(4) if m else _acha(r"(?i)\bCEP:?\s*(\d{2}\.?\d{3}-?\d{3})\b", d1linha)
    cep = re.sub(r"\D", "", cep) if cep else None

    docs = documentos(h) if docs is None else docs
    matriculas = [u for n, u in docs if re.search(r"matr[íi]cula", n, re.I)]
    editais = [u for n, u in docs if re.search(r"edital", n, re.I)]
    fotos = list(dict.fromkeys(re.findall(r'(https?://[^"\s]+/images/lot/[\d/]+/500/\d+\.\w+)', h)))
    lat, lon = (_acha(rf'id="{c}" value="(-?\d+\.\d+)"', h) for c in ("lat", "long"))
    visitas = _acha(r"Visitas - ([\d.]+)", painel) or _acha(r"([\d.]+) Visitas", painel)
    lance = _reais(r"(?:Lance Atual|lance atual):", painel)
    codigo = _acha(r"(?i)\b(?:c[óo]digo do im[óo]vel|dossi[êe]|RGI)\s*(?:n[º°]\s*)?:?\s*(\d[\d.\-]{3,}\d)", d1linha)
    processo = _acha(r"(\d{7}-?\d{2}\.\d{4}\.\d\.\d{2}\.\d{4})", d1linha) if judicial else None

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"), "lote_id": item.get("id") or _acha(r"/lotes?/(\d+)", url),
        "numero_lote": item.get("numero") or _acha(r"Lote (\d[\w.\-]*)", painel), "url_lote": url,
        "url_leilao": origin + leilao["url"] if leilao.get("url") else None,
        "leilao_id": _acha(r"/leilao/(\d+)", leilao.get("url")), "leilao_titulo": leilao.get("titulo"),
        "modalidade": "Venda Direta" if direta else modalidade or {True: "Judicial", False: "Extrajudicial"}.get(judicial),
        "judicial": judicial, "venda_direta": direta, "status_lote": status, "praca_atual": atual,
        "data_1_praca": datas.get(1), "data_2_praca": datas.get(2), "data_3_praca": datas.get(3),
        "data_encerramento": fim_leilao,
        "valor_avaliacao": _reais(r"(?i)(?:valor avaliado|valor d[ae] avalia[çc][ãa]o|avaliad[oa] (?:em|por))", d1linha),
        "lance_inicial_1": valores.get(1), "lance_inicial_2": valores.get(2), "lance_inicial_3": valores.get(3),
        "lance_inicial_atual": inicial or valores.get(atual), "incremento": _reais(r"Incremento Mínimo", painel),
        "maior_lance": lance, "qtd_lances": item.get("lances"),
        "visitas": int(visitas.replace(".", "")) if visitas else None,
        "aceita_proposta": True if re.search(r"envi\w+ de proposta", status or "", re.I) else None,
        "lance_condicional": True if re.search(r"Lance Condicionado a Aprovação|precisam de aprovação do vendedor|"
                                               r"condicionado a aprovação do Vendedor", painel) else None,
        "condicoes_pagamento": pagamento, "observacao": alvo,
        "categoria": "Imóveis", "tipo_imovel": item.get("tipo"), "titulo": titulo, "descricao": descricao,
        "uf": uf, "cidade": cidade, "cep": cep, "endereco": endereco,
        "latitude": float(lat) if lat and float(lat) else None, "longitude": float(lon) if lon and float(lon) else None,
        "area_total": item.get("area_total"), "codigo_imovel_vendedor": codigo, "comitente": comitente,
        "ocupado": ocupado, "processo": processo,
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "url_edital": editais[0] if editais else None, "url_matricula": matriculas[0] if matriculas else None,
        "outros_documentos": " | ".join(u for _, u in docs if u not in editais[:1] + matriculas[:1]) or None,
        "json_original": json.dumps({"leilao": leilao, "lista": item, "documentos": docs}, ensure_ascii=False),
        "texto_pagina": texto_da_pagina(h), "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    m = re.search(r",\s*([^,]{3,40}?)\s+([A-Z]{2})$", titulo or "")            # Frazão: "... no Centro, São Vicente SP"
    if not linha["uf_titulo"] and m and m.group(2) in UFS:
        linha["cidade_titulo"], linha["uf_titulo"] = m.groups()

    # condições: a do lote (descrição) vale mais que a tabela do leilão, que junta as regras de todos os tipos
    do_lote = _acha(r"(?is)Condições de Pagamento[:\s]*\n?(.{5,600})\Z", descricao)
    regra = f"{do_lote or ''} {pagamento or ''}"
    parcelas = [int(x) for x in re.findall(r"(\d{1,3})(?: \([^)]*\))? (?:parcelas|meses|presta[çc][õo]es)", regra)]
    so_a_vista = bool(re.match(r"\W*(?:somente|apenas) [àa] vista", do_lote or "", re.I))
    if so_a_vista:
        linha.update(aceita_parcelamento=False, aceita_financiamento=False)
    elif parcelas and max(parcelas) > 1:
        linha.update(aceita_parcelamento=True, parcelas_max=max(parcelas))
    if not so_a_vista and re.search(r"cr[ée]dito imobili[áa]rio|financiamento (?:imobili[áa]rio|banc[áa]rio)", regra, re.I):
        linha["aceita_financiamento"] = True

    if re.search(r"leil[ãa]o de aliena[çc][ãa]o fiduci[áa]ria", descricao or "", re.I):
        linha["tipo_execucao"] = "alienação fiduciária"
    # nome do leilão, não ônus na matrícula
    sem_nome = re.sub(r"(?i)leil[ãa]o de aliena[çc][ãa]o fiduci[áa]ria", "leilão", descricao or "")
    d, p = sem_falso_onus(sem_nome, do_lote or pagamento)
    completar_pelo_texto(linha, titulo, d, p)
    completar_pelos_rotulos(linha, descricao)
    m = re.search(r"Matr[íi]cula(?:\(s\)|s)?\s*:\s*(\d[\d.]*\d)", d1linha)
    if m and not linha["matricula_texto"]:
        linha["matricula_texto"] = m.group(1).replace(".", "")
    linha["cartorio"] = _acha(r"Cart[óo]rio(?: de Registro)?:\s*(.{3,100}?)(?:\.|\s+Inscri)", d1linha) or \
        _acha(r"\bRGI:\s*(\D?\d?.{3,100}?)\s+(?:Inscri|CONSIDERA)", d1linha) or linha["cartorio"]
    linha["inscricao_iptu"] = _acha(r"Inscri[çc][ãa]o (?:Municipal|(?:d|n)?a? ?Prefeitura)(?: \(IPTU\))?:\s*(?:n[º°]\s*)?"
                                    r"(\d[\dA-Z.\-]*(?: \d[\d.\-]*)*)", d1linha) or linha["inscricao_iptu"]
    linha["inscricao_iptu"] = (linha["inscricao_iptu"] or "").rstrip(".-") or None
    sinal = _acha(r"(?i)sinal (?:de|não inferior a|mínimo de)?\s*(\d{1,2})\s*%", regra)
    if sinal and linha["aceita_parcelamento"]:
        linha["entrada_min_pct"] = float(sinal)
    anual = _reais(r"(?i)IPTU Anual:", d1linha)
    if anual:                                                   # a coluna é o valor por mês
        linha["iptu_valor"] = round(anual / 12, 2)
    return linha


def lote_aberto(linha: dict, hoje: str | None = None) -> bool:
    if rotulo_saiu(linha.get("status_lote")):
        return False
    d = linha.get("data_encerramento")
    # o site mantém lotes abertos depois da data do leilão ("Liberado para Lance", "Envio de Proposta")
    aberto = re.search(r"liberado para lance|proposta", linha.get("status_lote") or "", re.I)
    return not d or bool(aberto) or sem_pregao(linha) or d >= (hoje or date.today().isoformat())


class BlueintraColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print("[blueintra] --incluir-encerrados não implementado: coleta só os leilões atuais", flush=True)
        self.escopo = "abertos"

    @staticmethod
    def lotes_do_leilao(sessao: Sessao, url: str) -> list[dict]:
        frazao, lotes, pagina = "frazao" in sessao.origin, {}, 1
        while True:
            if frazao:
                h = sessao.get("/Sale/SearchLotResult", {
                    "bid": _acha(r"/leilao/(\d+)", url), "start": (pagina - 1) * POR_PAGINA, "limit": POR_PAGINA,
                    "page": pagina, "vendaDireta": 0, "FilterByNumber": "true"}, ajax=True)
            else:
                h = sessao.get(url if pagina == 1 else f"{url}/pagina/{pagina}")
            novos = [c for c in cartoes(h) if c["url"] not in lotes]
            lotes.update((c["url"], c) for c in novos)
            total = int(_acha(r'id="leilao-lista-lote"[^>]*total="(\d+)"', h) or 0)
            if not novos or len(lotes) >= total:
                if len(lotes) < total:
                    print(f"    {url}: {len(lotes)} de {total} lotes lidos", flush=True)
                return list(lotes.values())
            pagina += 1
            time.sleep(PAUSA)

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        leiloes = leiloes_da_inicial(sessao.get("/"))
        if not leiloes:
            raise RuntimeError("nenhum leilão na página inicial: o site pode ter mudado")
        linhas, total = {}, 0
        for u, leilao in leiloes.items():
            if lote_de_teste(leilao["titulo"]):
                continue
            time.sleep(PAUSA)
            for item in self.lotes_do_leilao(sessao, u):
                total += 1
                if item["id"] in linhas or lote_de_teste(item["titulo"]) or rotulo_saiu(item["situacao"]) \
                        or titulo_de_nao_imovel(item["titulo"]):
                    continue
                time.sleep(PAUSA)
                h = sessao.get(item["url"])
                if not h:
                    continue
                docs = documentos(sessao.get("/Sale/LotDocs", {"loteId": item["id"], "leilaoId": _acha(r"/leilao/(\d+)", u)},
                                             ajax=True)) \
                    if 'id="LotDocs"' in h else None
                linha = linha_do_lote(h, site, sessao.origin + item["url"], {**leilao, "url": u}, item, docs)
                if texto_de_imovel(linha["titulo"], linha["descricao"]) and lote_aberto(linha):
                    linhas[item["id"]] = dict(linha, escopo_coleta=self.escopo)
        print(f"    {len(leiloes)} leilões, {total} lotes, {len(linhas)} imóveis abertos", flush=True)
        return list(linhas.values())

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
