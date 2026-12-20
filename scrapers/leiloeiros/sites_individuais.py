"""
Funções de cada site individual (ver individuais.py): `<site>_listar` e `<site>_ler`. A tabela SITES fica no fim.

Dados de quem deu lance (nome, apelido, cidade) aparecem em alguns sites e não são guardados.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import time
from datetime import datetime

from .comum import cidade_do_titulo, num_br
from .html_util import (PAUSA, Sessao, acha, colunas_documentos, colunas_fotos, data_br, linhas, links_de_arquivo,
                        reais, sem_codigo, txt)

PROCESSO = r"(\d{7}-?\d{2}\.?\d{4}\.?\d\.?\d{2}\.?\d{4})\b"
SAIU = r"\b(Encerrado|Arrematado|Suspenso|Cancelado|Vendido|Retirado|Sem licitantes?)\b"


def pracas(datas: dict, valores: dict | None = None, fins: dict | None = None) -> dict:
    """Colunas das praças. datas = início (ou dia) de cada praça; fins = encerramento, quando o site diz."""
    datas = {n: d for n, d in datas.items() if d}
    valores = {n: v for n, v in (valores or {}).items() if v}
    ate = {n: (fins or {}).get(n) or d for n, d in datas.items()}
    agora = datetime.now().isoformat(timespec="seconds")
    atual = next((n for n in sorted(ate) if ate[n] >= agora), max(ate, default=None))
    return {"data_1_praca": datas.get(1), "data_2_praca": datas.get(2), "data_3_praca": datas.get(3),
            "data_encerramento": max(ate.values(), default=None), "praca_atual": atual,
            "lance_inicial_1": valores.get(1), "lance_inicial_2": valores.get(2), "lance_inicial_3": valores.get(3),
            "lance_inicial_atual": valores.get(atual) if atual else next(iter(valores.values()), None)}


# --- lucianleiloes.com.br ----------------------------------------------------------------
# A página inicial mostra destaques (muitos encerrados); a agenda (/agenda/leiloes/data/<dia>/<praça>), os próximos.

def lucian_listar(s: Sessao) -> dict:
    inicial = s.get("/")
    paginas = [inicial] + [s.get(u) for u in dict.fromkeys(re.findall(r'href="(/agenda/leiloes/[^"]+)"', inicial))]
    return {s.url("/" + u): {} for h in paginas
            for u in re.findall(r'href="/?(categoria/6/imoveis/leilao/\d+/[^"]+)"', h)}


def lucian_ler(h: str, url: str, item: dict, orig: str) -> dict:
    t = txt(h)
    pr = {int(n): (data_br(d), num_br(v)) for n, d, v in re.findall(
        r"(\d)° Leilão:\s*(\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2})\s*R\$\s*([\d.,]+)", t)}
    regras = linhas(acha(r'(?s)Regulamento do Leilão #\d+</h1>.*?<div class="modal-body">(.*?)</div>', h))
    judicial = True if re.search(r"Ju[íi]z titular|processo|executado", regras or "", re.I) else None
    return {
        "lote_id": acha(r"/leilao/(\d+)/", url), "numero_lote": acha(r"Lote: ([\w.\-]+)", t),
        "titulo": txt(acha(r"(?s)<h3>(.*?)</h3>", h)).lstrip("- ") or None,
        "tipo_imovel": txt(acha(r'(?s)<h2 class="pb-4">Imóveis(.*?)</h2>', h)) or None,
        "descricao": linhas(acha(r'(?s)<div class="resumo">(.*?)</div>', h)),
        "observacao": linhas(acha(r'(?s)<div class="observacoes">(.*?)</div>', h)),
        "status_lote": txt(acha(r'(?s)class="btn btn-enviar-lance[^"]*">(.*?)</a>', h)) or acha(SAIU, t),
        "modalidade": "Judicial" if judicial else None, "judicial": judicial,
        "incremento": reais("Incremento:", t), "condicoes_pagamento": regras,
        **pracas({n: d for n, (d, _) in pr.items()}, {n: v for n, (_, v) in pr.items()}),
        **colunas_documentos(links_de_arquivo(h, orig)),
        **colunas_fotos([u for u in re.findall(r'<a href="([^"]+)" data-fancybox="gallery"', h)
                         if "sem-imagem" not in u], orig)}


# --- marcusviniciusleiloes.com.br --------------------------------------------------------

def marcus_listar(s: Sessao) -> dict:
    out = {}
    for u in dict.fromkeys(re.findall(r'href="(leilao/\d+/[^"]+)"', s.get("/"))):
        time.sleep(PAUSA)
        h = s.get(u)
        leilao = {"leilao": txt(acha(r"(?s)<h1[^>]*>(.*?)</h1>", h)), "url_leilao": s.url(u)}
        for b in re.split(r'<div class="lt">', sem_codigo(h))[1:]:
            m = re.search(r'(?s)<h3><a href="(item/\d+/[^"]+)">(.*?)</a>', b)
            if m:
                valores = {int(n): num_br(v) for n, v in re.findall(
                    r"Valor inicial · (\d)º leilão\s*R\$\s*([\d.,]+)", txt(b))}
                out[s.url(m.group(1))] = {**leilao, "titulo": txt(m.group(2)), "valores": valores}
    return out


def marcus_ler(h: str, url: str, item: dict, orig: str) -> dict:
    t = txt(h)
    datas, fins = {}, {}
    dia = r"\d{2}/\d{2}/\d{4} às \d{2}h(?:\d{2})?"
    for n, ini, fim in re.findall(rf"(\d)º leilão ({dia})(?: até ({dia}))?", t):
        datas.setdefault(int(n), data_br(ini))
        fins.setdefault(int(n), data_br(fim))
    descricao = linhas(acha(r'(?s)<section class="lo-descricao">.*?<div class="lv-texto">(.*?)</div>', h))
    vara = txt(acha(r'(?s)<p class="lo-leilao">(.*?)·', h)) or None
    judicial = True if re.search(r"vara|comarca|ju[íi]z|tribunal", vara or "", re.I) else None
    return {
        "lote_id": acha(r"/item/(\d+)/", url), "numero_lote": acha(r'class="lo-numero">Lote (\w+)', h),
        "titulo": txt(acha(r"(?s)<h1>(.*?)</h1>", h)) or None, "descricao": descricao,
        "url_leilao": item.get("url_leilao"), "leilao_id": acha(r"/leilao/(\d+)/", item.get("url_leilao")),
        "leilao_titulo": item.get("leilao"),
        "status_lote": txt(acha(r'(?s)class="lc-status[^"]*">(.*?)</span>', h)) or None,
        "modalidade": "Judicial" if judicial else None, "judicial": judicial,
        "processo": acha(PROCESSO, descricao) or acha(PROCESSO, t), "vara": vara if judicial else None,
        "comarca": acha(r"(?i)(?:comarca d[ea]|vara do trabalho de) (.+?)(?:\s*[–-]\s*[A-Z]{2})?$", vara),
        "comitente": None if judicial else vara,
        "exequente": acha(r"(?m)^(?:Autor|Exequente|Requerente)\w*(?:\(\w+\))?:\s*(.+?)\.?$", descricao),
        "executado": acha(r"(?m)^(?:R[ée]u|Executad[oa]|Requerid[oa])s?(?:\(\w+\))?:\s*(.+?)\.?$", descricao),
        "incremento": reais("Incremento mínimo", t), **pracas(datas, item.get("valores"), fins),
        **colunas_documentos(links_de_arquivo(h, orig)),
        **colunas_fotos(re.findall(r'(?i)(?:src|href)="([^"]*upload/[^"]+\.(?:jpe?g|png|webp))"', h), orig)}


# --- benedettoleiloes.com.br -------------------------------------------------------------
# A página do lote traz todos os campos em JSON, dentro de um atributo HTML.

def benedetto_listar(s: Sessao) -> dict:
    out = {}
    for tipo in ("", "?type=VENDA_DIRETA"):
        for m in re.finditer(r'(?s)href="([^"]*/lance/\d+)"(.*?)(?=href="[^"]*/lance/\d+"|\Z)', s.get("/leiloes" + tipo)):
            sit = acha(r">\s*(FINALIZADO|EM BREVE|ABERTO|SUSPENSO|CANCELADO|ARREMATADO|VENDIDO)\s*<", m.group(2))
            velho = out.setdefault(s.url(m.group(1)), {"situacao": sit})
            velho["situacao"] = velho["situacao"] or sit
    return out


def benedetto_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    bruto = next((html_lib.unescape(x) for x in re.findall(r'="(\{&quot;.*?\})"', h) if "amount_evaluation" in x), None)
    if not bruto:
        return None
    j = json.loads(bruto)
    j.pop("bids", None)                                  # quem deu lance
    pr = j.get("proceeding") or {}
    tipo = {"JUDICIAL": "Judicial", "EXTRA_JUDICIAL": "Extrajudicial", "VENDA_DIRETA": "Venda Direta",
            "FEDERAL": "Judicial"}.get(j.get("type"), j.get("type"))
    fotos = j.get("pictures")
    fotos = [j.get("img_featured")] + ((json.loads(fotos) if isinstance(fotos, str) else fotos) or [])
    arquivos = {"url_edital": pr.get("file"), "url_matricula": pr.get("registration")}
    resumo = txt(j.get("excerpt"))
    return {
        "lote_id": str(j["id"]), "titulo": re.sub(r"\s*Avaliação:.*$", "", resumo)[:300] or None,
        "descricao": linhas(j.get("description")) or resumo, "modalidade": tipo,
        "judicial": {"Judicial": True, "Extrajudicial": False}.get(tipo), "venda_direta": tipo == "Venda Direta",
        "status_lote": item.get("situacao") or j.get("dateStatus") or j.get("status"),
        "valor_avaliacao": float(j.get("amount_evaluation") or 0) or None,
        "visitas": j.get("visits"), "processo": acha(PROCESSO, pr.get("proceeding")),
        "data_publicacao": data_br(j.get("created_at")), "observacao": txt(pr.get("description")) or None,
        **pracas({1: data_br(pr.get("start"))}, {1: float(j.get("amount_initial") or 0)}, {1: data_br(pr.get("end"))}),
        **{k: (orig + re.sub("/+", "/", v)).replace(" ", "%20") if v else None for k, v in arquivos.items()},
        **colunas_fotos([f for f in fotos if f], orig), "_json": j}


# --- nortedeminasleiloes.com.br ----------------------------------------------------------
# Quase tudo é imóvel da Fazenda Nacional vendido pelo Comprei (o site só anuncia).

def norte_listar(s: Sessao) -> dict:
    return {s.url(u): {} for h in (s.get("/"), s.get("/leilao")) for u in re.findall(r'href="(/leilao/\d+)"', h)}


def norte_ler(h: str, url: str, item: dict, orig: str) -> dict:
    t = txt(h)
    titulos = [txt(x) for x in re.findall(r"(?s)<h\d[^>]*>(.*?)</h\d>", h)]
    titulo = next((x for x in titulos if len(x) > 9 and not re.match("Leilão Detalhe|Formul", x)), None)
    comprei = acha(r"(https://comprei\.pgfn\.gov\.br/anuncio/detalhe/\d+)", t)
    return {
        "lote_id": acha(r"/leilao/(\d+)", url), "numero_lote": acha(r"Lote: (\w+)", t), "titulo": titulo,
        "descricao": acha(r"Descrição Ver Edital Descrição (.+?) (?:Ver Edital|Formulário de Contato)", t),
        "status_lote": acha(r"\b(Publicado \(Aberto\)|Encerrado|Suspenso|Cancelado|Arrematado|Vendido)", t),
        "processo": acha(r"Processo N° ([\d.\-]{15,30})", t), "incremento": reais(r"Incremento: R\$", t),
        "modalidade": "Venda Direta" if comprei else None, "venda_direta": bool(comprei),
        "judicial": True if comprei else None,
        "comitente": "Procuradoria-Geral da Fazenda Nacional" if comprei else None,
        "observacao": f"Venda pelo Comprei/PGFN: {comprei}" if comprei else None,
        **pracas({1: data_br(acha(r"Início Leilão: (\S+ \S+)", t))}, {1: reais(r"Valor in[ií]cial:", t)},
                 {1: data_br(acha(r"(?i)encerramento do Leilão: (\S+ \S+)", t))}),
        **colunas_documentos(links_de_arquivo(h, orig)),
        **colunas_fotos(re.findall(r'(?:src|href)="(/upload/leilao-\d[^"]+)"', h), orig)}


# --- alinemarquesleiloeira.lel.br --------------------------------------------------------
# Dois tipos de página: leilões do site (/leiloes/<tribunal>/<n>) e imóveis do Comprei/PGFN (/leiloes/externos/comprei/...).

def aline_listar(s: Sessao) -> dict:
    out = {}
    for lista in ("/lotes/imoveis", "/lotes/comprei"):
        for pagina in range(1, 60):
            h = s.get(lista if pagina == 1 else f"{lista}?page={pagina}")
            novos = [u for u in dict.fromkeys(re.findall(r'href="([^"]*/leiloes/[^"?]+/\d+)"', h)) if s.url(u) not in out]
            out.update((s.url(u), {}) for u in novos)
            if not novos or f"page={pagina + 1}" not in h:
                break
            time.sleep(PAUSA)
    return out


def aline_ler(h: str, url: str, item: dict, orig: str) -> dict:
    h = re.split(r"<h\d[^>]*>\s*Outros Lotes", h)[0]
    ficha = {txt(k).rstrip(":").strip().lower(): txt(v).strip(" ,") for k, v in
             re.findall(r"(?s)<li>\s*<span>(.*?)</span>(.*?)</li>", h)}
    t = txt(h)
    comprei = "/comprei/" in url
    # a 1ª aba "tab1" é a dos lances; a da descrição vem depois do menu "Descrição do Lote"
    abas = h[max(h.find("Descrição do Lote"), 0):]
    descricao = linhas(acha(r'(?s)<div id="tab1"[^>]*>(.*?)</div>', abas)) or \
        acha(r"Descrição do Lote (?:Edital Completo )?(.+?) (?:ATUAMOS EM TODO|Imprimir|Detalhes Leilão)", t)
    descricao = re.split(r"\nATUAMOS EM TODO O BRASIL|\nImprimir\b", descricao or "")[0].strip() or None
    edital = linhas(acha(r'(?s)<div id="tab2"[^>]*>(.*?)</div>', abas))
    datas, fins = {}, {}
    for n, rotulo in ((1, "primeiro leilão"), (2, "segundo leilão")):
        dias = re.findall(r"\d{2}/\d{2}/\d{4}(?: \d{2}:\d{2})?", ficha.get(rotulo, ""))
        if dias:
            datas[n], fins[n] = data_br(dias[0]), data_br(dias[-1])
            fins[n] = fins[n].replace("T00:00:00", "T23:59:00")     # só o dia: vale até o fim dele
    # a praça em andamento aparece com hora: "1º Leilão Tipo: Online Abertura: ... Encerramento: ..."
    m = re.search(r"(\d)º Leilão Tipo: \w+ Abertura: (\S+ \S+) Encerramento: (\S+ \S+)", t)
    if m:
        datas[int(m.group(1))], fins[int(m.group(1))] = data_br(m.group(2)), data_br(m.group(3))
    if comprei:
        datas, fins = {1: data_br(ficha.get("encerramento"))}, {}
    preco = reais("Preço Atual:", t) or num_br(acha(r"R\$\s*([\d.]+,\d{2})", t))
    parcelas = acha(r"(\d+)", ficha.get("quantidade máxima de parcelas"))
    documentos = colunas_documentos(links_de_arquivo(h, orig))
    if not comprei and not documentos["url_edital"] and " | " not in (documentos["outros_documentos"] or " | "):
        documentos = {"url_edital": documentos["outros_documentos"]}         # leilão judicial: o PDF único é o edital
    return {
        "lote_id": ("comprei-" if comprei else "") + url.rsplit("/", 1)[-1],
        "titulo": txt(acha(r"(?s)<h\d[^>]*>(.*?)</h\d>", h)) or None, "descricao": descricao,
        "modalidade": "Venda Direta" if comprei else "Judicial" if ficha.get("processo") else None,
        "venda_direta": comprei, "judicial": True if comprei or ficha.get("processo") else None,
        "valor_avaliacao": reais("Avaliado Em:", t), "incremento": reais(r"Incremento R\$", t),
        "processo": ficha.get("processo") or ficha.get("processos"), "vara": ficha.get("vara") or ficha.get("juízo"),
        "exequente": ficha.get("autor") or ficha.get("credor"), "executado": ficha.get("réu"),
        "comitente": ficha.get("credor"),
        "cartorio": re.sub(r"^[\d./-]+ - ", "", ficha.get("cartório") or "") or None, "endereco": ficha.get("endereço"),
        "aceita_parcelamento": {"sim": True, "não": False}.get((ficha.get("aceita parcelamento?") or "").lower()),
        "parcelas_max": int(parcelas) if parcelas else None,
        "entrada_min_pct": num_br(acha(r"(\d+(?:,\d+)?)\s*%", ficha.get("entrada"))),
        "observacao": "Venda pelo Comprei/PGFN" if comprei else None,
        **pracas(datas, {int(m.group(1)) if m else 1: preco}, fins),
        **documentos,
        **colunas_fotos(["/" + u.lstrip("/") if not u.startswith("http") else u for u in
                         re.findall(r'src="([^"]*frontend/images/770x350/[^"]+)"', h)], orig),
        "_texto": edital, "_json": ficha}


# --- leiloeirodian.com.br ----------------------------------------------------------------

def dian_listar(s: Sessao) -> dict:
    out = {}
    for pagina in ("/", "/agenda", "/venda-direta"):
        for u, b in re.findall(r'(?s)<a\b[^>]*?href="(/item/[0-9a-f\-]{36})"[^>]*>(.*?)</a>', s.get(pagina)):
            tipo = acha(r"(?:· )?\b(Imóvel|Veículo|Máquina)\b", txt(b))
            velho = out.setdefault(s.url(u), {"tipo": tipo})
            velho["tipo"] = velho["tipo"] or tipo
    return {u: i for u, i in out.items() if i["tipo"] in (None, "Imóvel")}


def dian_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    h = re.split(r"<h\d[^>]*>\s*(?:Leilões semelhantes|Outras vendas diretas)", h)[0]
    h = h[max(h.find("<h1"), 0):]
    t = txt(h)
    if acha(r"\bCategoria (\w+)", t) not in (None, "Imóvel"):
        return None
    direta = "Modalidade Venda direta" in t
    titulo = txt(acha(r"(?s)<h1[^>]*>(.*?)</h1>", h)) or None
    datas = {n: data_br(acha(rf"{n}ª praça (\d{{2}}/\d{{2}}/\d{{4}}, \d{{2}}:\d{{2}})", t)) for n in (1, 2)}
    valores = {n: reais(rf"{n}ª Praça \d+ de \w+\.? de \d{{4}}", t) for n in (1, 2)}
    # logo depois do título: "Rua Sergipe, 2195 — Vacaria/RS · # B38-35" ou "Lagoa Vermelha/RS · # 1VL025-8A"
    m = re.search(re.escape(titulo or "") + r" ([^#]{3,200}?)/([A-Z]{2}) · #", t)
    onde = re.split(r"\s+[—–]\s+", m.group(1)) if m else [None]
    fotos = [html_lib.unescape(x).replace("%2F", "/").replace("%3A", ":")
             for x in re.findall(r'_next/image\?url=([^&"]+)', h)]
    return {
        "lote_id": url.rsplit("/", 1)[-1], "numero_lote": acha(r"(?:Código do lote|Código) #(\S+)", t), "titulo": titulo,
        "descricao": acha(r"Localização(?: Documentos \d+)? (.+?) (?:Código do lote|Código) #", t),
        "modalidade": "Venda Direta" if direta else "Judicial", "venda_direta": direta, "judicial": True,
        "status_lote": acha(SAIU, t[t.find("Modalidade"):]), "cidade": onde[-1], "uf": m.group(2) if m else None,
        "endereco": onde[0] if len(onde) > 1 else None, "comarca": acha(r"Comarca / cidade (.+?) Modalidade", t),
        "valor_avaliacao": reais(r" avaliação", t),
        **(pracas({}, {1: reais("Valor de venda", t)}) if direta else pracas(datas, valores)),
        **colunas_documentos(links_de_arquivo(h, orig)),
        **colunas_fotos([f for f in fotos if "auction_files" in f and "/Leiloeiro_" not in f.split("_", 1)[0] + "/" + f.split("_", 2)[-1]], orig)}


# --- mvleiloes.com.br --------------------------------------------------------------------

def mv_listar(s: Sessao) -> dict:
    return {u: {} for u in re.findall(r'href="(https://mvleiloes\.com\.br/leilao_imoveis/[^"]+)"', s.get("/"))}


def mv_ler(h: str, url: str, item: dict, orig: str) -> dict:
    t = txt(h)
    dia = r"\d{2}/\d{2}/\d{4} \d{2}:\d{2}"
    datas, valores = {}, {}
    for n, d, v in re.findall(rf"(?:(\d)ª DATA|PRAÇA ÚNICA) ({dia})(?: (?:Lance|Valor) (?:inicial|mínimo))?(?: R\$\s*([\d.,]+))?", t, re.I):
        datas.setdefault(int(n or 1), data_br(d))
        valores.setdefault(int(n or 1), num_br(v) if v else None)
    if not any(valores.values()):           # sem data na página: só "Lance inicial R$700.000,00" por praça, em ordem
        valores = {i: num_br(v) for i, v in enumerate(re.findall(r"Lance inicial R\$\s*([\d.,]+)", t)[:3], 1)}
    titulo = re.split(r"\s+[–-]\s+Maicon", txt(acha(r"(?s)<title>(.*?)</title>", h)))[0] or None
    edital = acha(r"Condições de pagamento .+? Edital (.+)$", t)
    extra = bool(re.search("extrajudicial", titulo or "", re.I))
    m = re.search(r"proposta por (.{3,200}?),? em face de (.{3,200}?)(?: \(|, (?:na|assist|por|inscr)| e outr| em que)",
                  edital or "")
    docs = re.findall(r'(?s)<a[^>]+href="(https://mvleiloes[^"]+\.pdf)"[^>]*>(.*?)</a>', h)
    return {
        "lote_id": url.rstrip("/").rsplit("/", 1)[-1][:120], "titulo": titulo,
        "descricao": acha(r"O Imóvel (.+?) (?:FOTOS|Condições de pagamento)", t)
        or acha(r"(IMÓVEL.{50,3000}?)(?: DO RGI| Condições|$)", edital),
        "endereco": acha(r"Endereço (.{5,200}?)\.? O Imóvel", t),
        "modalidade": "Extrajudicial" if extra else "Judicial", "judicial": not extra,
        "processo": acha(PROCESSO, edital), "vara": acha(r"(?i)(\d+ª VARA .{3,80}?) (?:DA COMARCA|EDITAL)", edital),
        "comarca": acha(r"(?i)DA COMARCA D[EAO] (.{3,50}?) (?:[–-] [A-Z]{2}|EDITAL)", edital),
        "exequente": m.group(1) if m else None, "executado": m.group(2) if m else None,
        "status_lote": acha(SAIU, t[:1500]),
        "condicoes_pagamento": acha(r"Condições de pagamento (.+?)(?: Edital |$)", t), **pracas(datas, valores),
        **colunas_documentos([("Edital" if re.search("edital", txt(b), re.I) else txt(b), u) for u, b in docs]),
        **colunas_fotos(re.findall(r'class="e-gallery-item[^"]*" href="([^"]+)"', h), orig), "_texto": edital,
        "_onus": acha(r"(DO RGI:.{20,4000}?)(?: CONDIÇÕES| D[OA]S? (?!RGI)[A-ZÇÃÕÉÍ]{4,}|$)", edital)}


# --- centralsuldeleiloes.com.br ----------------------------------------------------------
# A página do lote traz tudo em JSON. Os lances vêm com o nome de quem deu: são descartados.

def centralsul_listar(s: Sessao) -> dict:
    out, paginas, vistas, leiloes = {}, ["/", "/leiloes", "/leilao/venda-direta"], set(), {}
    while paginas:
        u = paginas.pop(0)
        vistas.add(u)
        h = s.get(u)
        antes = len(out) + len(leiloes)
        for x in re.findall(r'href="(/leilao/\d+/lote/[^"]+)"', h):
            out.setdefault(s.url(x), {"lista": u})
        for x, n in re.findall(r'href="(/leilao/(\d+)/(?!lote/)[^"]+)"', h):
            leiloes.setdefault(n, (x, u))
        if "?page=" in u and len(out) + len(leiloes) == antes:
            time.sleep(PAUSA)
            continue                                     # página sem nada novo: o site sempre mostra "próxima"
        for x in re.findall(r'href="(/leilao/(?:venda-direta|by-owners)\?page=\d+[^"]*)"', h):
            x = html_lib.unescape(x)
            if x not in vistas and x not in paginas:
                paginas.append(x)
        time.sleep(PAUSA)
    com_lote = {acha(r"/leilao/(\d+)/", u) for u in out}
    for n, (x, u) in leiloes.items():                    # leilões que só aparecem pelo nome, sem os lotes
        if n not in com_lote:
            out.update((s.url(y), {"lista": u}) for y in re.findall(r'href="(/leilao/\d+/lote/[^"]+)"', s.get(x)))
            time.sleep(PAUSA)
    return out


def centralsul_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    m = re.search(r'(?s)<script id="[^"]*state"[^>]*>(.*?)</script>', h)
    j = next((v for k, v in json.loads(m.group(1)).items() if k.startswith("lot-details")), None) if m else None
    if not j:
        return None
    categorias = [c["full_label"] for c in j.get("categories") or []]
    if categorias and not any(c.startswith("Imóvel") for c in categorias):
        return None
    lances = j.pop("bids", None) or []
    maior = (j.pop("current_bid", None) or {}).get("bid_value")
    lei = j.get("auction") or {}
    nome = lei.get("title") or ""
    d1, d2 = data_br(lei.get("date1")), data_br(lei.get("date2"))
    minimo, avaliacao = float(j.get("minimum_bid") or 0) or None, float(j.get("value") or 0) or None
    if d1 and d2 and d1[:10] == d2[:10]:                 # começo e fim no mesmo dia: uma praça só
        n = 2 if re.search(r"2[ºª°] LEIL", nome, re.I) else 1
        datas = pracas({n: d1}, {n: minimo}, {n: d2})
    else:
        n = 2 if lei.get("active_date") == "date2" else 1
        datas = pracas({1: d1, 2: d2}, {1: avaliacao, 2: minimo if n == 2 else None})
        datas.update(lance_inicial_atual=minimo, praca_atual=n)
    direta = "venda-direta" in (item.get("lista") or "") or bool(re.search("venda direta", nome, re.I))
    extra = bool(re.search("extrajudicial", nome, re.I))
    arquivo, laudo = j.get("file") or {}, j.get("appraisal_report")
    docs = [("Matrícula" if "matriculas" in arquivo["download_url"] else arquivo.get("file_name") or "",
             arquivo["download_url"])] if arquivo.get("download_url") else []
    if isinstance(laudo, dict) and laudo.get("download_url"):
        docs.append(("Laudo", laudo["download_url"]))
    parcelas = j.get("max_installments")
    cidade, uf = cidade_do_titulo(j.get("title"))
    # a página mostra o apelido de quem deu lance: guarda só até a lista de lances
    visivel = re.split(r"(?i)hist[óo]rico de lances|[úu]ltimos lances|Lances efetuados", sem_codigo(h))[0]
    return {
        "lote_id": str(j["id"]), "leilao_id": str(j.get("auction_id") or "") or None, "titulo": j.get("title"),
        "leilao_titulo": nome or None, "url_leilao": lei.get("url"),
        "descricao": re.sub(r"^Descrição:\s*", "", linhas(j.get("description")) or "") or None,
        "processo": acha(PROCESSO, j.get("code")), "status_lote": (j.get("status") or {}).get("label"),
        "modalidade": "Venda Direta" if direta else "Extrajudicial" if extra else "Judicial", "venda_direta": direta,
        "judicial": False if extra else True if re.search("vara|juizado|comarca", nome, re.I) else None,
        "valor_avaliacao": avaliacao, "incremento": float(j.get("increment") or 0) or None,
        "maior_lance": float(maior) if maior else None, "qtd_lances": len(lances),
        "parcelas_max": int(parcelas) if parcelas else None, "aceita_parcelamento": True if parcelas else None,
        "entrada_min_pct": float(j["min_entry_percentage"]) if parcelas and j.get("min_entry_percentage") else None,
        "vara": acha(r"[-–] ([^-–]*(?:Vara|Juizado)[^-–]*)", nome), "comarca": acha(r"^([^/]{3,40})/[A-Z]{2} - ", nome),
        "cidade": cidade, "uf": uf,
        "tipo_imovel": " / ".join(c.replace("Imóvel: ", "") for c in categorias if c != "Imóvel") or None,
        "data_publicacao": data_br(lei.get("published_at")), **datas, **colunas_documentos(docs),
        **colunas_fotos([f["image_url"] for f in j.get("photos") or [] if f.get("image_url")], orig),
        "_json": j, "_pagina": visivel}


# --- alfaleiloes.com ---------------------------------------------------------------------
# O cartão da lista traz as praças e os valores; a página do lote, a descrição completa.

def alfa_cartoes(h: str) -> dict[str, dict]:
    """link -> dados do cartão. Leilão com vários lotes aponta para /leilao/<n>/ em vez de /lote/<n>/."""
    out = {}
    for b in sem_codigo(h).split('<div class="home-leiloes-cards">')[1:]:
        u = acha(r'href="(/(?:lote|leilao)/\d+/[^"]*)"', b)
        if not u:
            continue
        t = txt(b)
        blocos = re.findall(r"(?:(\d)ª Praça|Praça Única) (\d{2}/\d{2}/\d{4} às \d{2}:\d{2})"
                            r" LANCE MÍNIMO:\s*(\d[\d.,]*)?", t)
        out[u] = {
            "titulo": txt(acha(r'(?s)<div class="card-content swiper-no-swiping">(.*?)</div>', b)) or None,
            # "50% de Desconto À vista ou 25% (Sinal) + 30X"
            "chamada": txt(acha(r'(?s)<div class="card-imagem-text">(.*?)</div>', b)) or None,
            "modalidade": acha(r"\b(EXTRAJUDICIAL|JUDICIAL|ALIENAÇÃO PARTICULAR)\b", t),
            "datas": {int(n or 1): data_br(d) for n, d, _ in blocos},
            "valores": {int(n or 1): num_br(v) for n, _, v in blocos if v},
            "situacao": acha(r"\b(Aberto|Futuro|Em breve|Suspenso|Encerrado|Arrematado|Cancelado) ACESSAR", t)}
    return out


def alfa_listar(s: Sessao) -> dict:
    out = {}
    for pagina in range(1, 60):
        h = s.get("/leiloes/", {"tipo_leilao": ["JUDICIAL", "EXTRAJUDICIAL", "ALIENAÇÃO PARTICULAR"],
                                "status": ["Aberto", "Futuro", "Em breve"], "page": pagina})
        novos = {s.url(u): i for u, i in alfa_cartoes(h).items() if s.url(u) not in out}
        out.update(novos)
        if not novos or f"page={pagina + 1}" not in h:
            break
        time.sleep(PAUSA)
    for u in [u for u in out if "/leilao/" in u]:        # leilão com vários lotes: um cartão por lote na página dele
        pai = out.pop(u)
        for x, i in alfa_cartoes(s.get(u)).items():
            if "/lote/" in x:
                out.setdefault(s.url(x), {**i, "leilao": pai["titulo"], "url_leilao": u})
        time.sleep(PAUSA)
    return out


def alfa_ler(h: str, url: str, item: dict, orig: str) -> dict:
    principal = h.split("home-leiloes-cards")[0]         # depois vêm os cartões de outros leilões
    t = txt(principal)
    corpo = t[max(t.rfind("Ofertar Proposta"), 0):].split("Nossas Redes Sociais")[0]
    descricao, _, obs = corpo.partition("Observações:")
    descricao = re.sub(r"^.*?\bFotos(?: Videos)?\s*", "", descricao).strip()
    titulo = item.get("titulo") or re.split(r"\s*\|\s*Alfa", txt(acha(r"(?s)<title>(.*?)</title>", h)))[0]
    m = re.match(r"([^()]{2,40}) \(([A-Z]{2})\)", titulo or "")
    modalidade = {"JUDICIAL": "Judicial", "EXTRAJUDICIAL": "Extrajudicial",
                  "ALIENAÇÃO PARTICULAR": "Alienação Particular"}.get(item.get("modalidade"))
    processo = acha(PROCESSO, descricao)
    parcelas = acha(r"\+ (\d+)X", item.get("chamada")) or acha(r"parcelado em até (\d+) vezes", t)
    entrada = acha(r"(\d+)% \(Sinal\)", item.get("chamada")) or acha(r"mínimo (\d+)% do valor da proposta", t)
    return {
        "lote_id": acha(r"/lote/(\d+)/", url), "titulo": titulo, "descricao": descricao or None, "modalidade": modalidade,
        "leilao_titulo": item.get("leilao"), "url_leilao": item.get("url_leilao"),
        "judicial": True if processo or modalidade == "Judicial" else False if modalidade == "Extrajudicial" else None,
        "processo": processo, "vara": acha(r"determinação da (.+?) \(Processo", descricao),
        "cidade": m.group(1) if m else None, "uf": m.group(2) if m else None,
        "endereco": acha(r"Situad[oa] n[ao] (.+?)\.(?: Im[óo]vel em| Valor|$)", descricao),
        "valor_avaliacao": reais("Valor da Avaliação:", descricao), "condicoes_pagamento": obs.strip() or None,
        "comissao_pct": num_br(acha(r"valor correspondente a (\d+(?:,\d+)?)\s*%", obs)),
        "aceita_parcelamento": True if parcelas else None, "parcelas_max": int(parcelas) if parcelas else None,
        "entrada_min_pct": float(entrada) if entrada else None,
        "aceita_proposta": True if "PROPOSTA DE COMPRA" in obs else None,
        "valor_debitos": num_br(acha(r"Débitos Tributários: R\$\s*([\d.]+,\d{2})", descricao)),
        **pracas(item.get("datas") or {}, item.get("valores") or {1: reais("Lance Mínimo:", descricao)}),
        **colunas_documentos(links_de_arquivo(h, orig)),
        **colunas_fotos(re.findall(r'(?:src|href)="([^"]+/media/lote/fotos/[^"]+)"', principal), orig)}


SITES = {
    "lucianleiloes.com.br": (lucian_listar, lucian_ler),
    "marcusviniciusleiloes.com.br": (marcus_listar, marcus_ler),
    "benedettoleiloes.com.br": (benedetto_listar, benedetto_ler),
    "nortedeminasleiloes.com.br": (norte_listar, norte_ler),
    "alinemarquesleiloeira.lel.br": (aline_listar, aline_ler),
    "leiloeirodian.com.br": (dian_listar, dian_ler),
    "mvleiloes.com.br": (mv_listar, mv_ler),
    "centralsuldeleiloes.com.br": (centralsul_listar, centralsul_ler),
    "alfaleiloes.com": (alfa_listar, alfa_ler),
}
# sites em que os dados vêm dentro de um <script> (nos outros ele é tirado antes de ler)
SITES_COM_JSON = {"centralsuldeleiloes.com.br"}
