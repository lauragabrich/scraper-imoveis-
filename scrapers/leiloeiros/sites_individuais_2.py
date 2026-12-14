"""
Sites individuais, 2ª parte (ver individuais.py e sites_individuais.py).

Chave auxiliar da lista: "_pedir" = endereço a baixar quando os dados não estão na página pública do lote.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import time
from datetime import date
from urllib.parse import quote

from .comum import num_br
from .html_util import (PAUSA, Sessao, acha, colunas_documentos, colunas_fotos, data_br, linhas, links_de_arquivo, reais,
                        sem_codigo, txt)
from .sites_individuais import PROCESSO, SAIU, pracas

COMPREI = "Procuradoria-Geral da Fazenda Nacional"


def hrefs(h: str, rx: str) -> list[str]:
    return list(dict.fromkeys(html_lib.unescape(u) for u in re.findall(r'href=["\']([^"\']+)["\']', h) if re.search(rx, u)))


def numero(v) -> float | None:
    """Número que pode vir como texto ("3307500", "0", None) -> float, ou None quando é zero."""
    try:
        return float(v) or None
    except (TypeError, ValueError):
        return None


def inteiro(v) -> int | None:
    return int(numero(v) or 0) or None


# --- satoleiloes.com.br e montenegroleiloes.com.br (mesmo sistema) -----------------------
# A lista vem em JSON (api-publica, a mesma que a tela usa); a página do lote traz tudo num atributo HTML (data-page).

def sato_listar(s: Sessao) -> dict:
    out = {}
    for tipo in ("leilao", "venda_direta"):
        for pagina in range(1, 80):
            lotes = json.loads(s.get("/api-publica/stale/dados-home-lotes/imobiliario/categorias/imoveis",
                                     {"page": pagina, "type": tipo}) or "[]")
            for x in lotes:
                out[s.url(f"/leiloes/{x['id_leilao']}/lotes/{x['id']}")] = {
                    "titulo": x.get("titulo"), "situacao": (x.get("status_lote") or {}).get("nome"), "visitas": x.get("views")}
            if not lotes:
                break
            time.sleep(PAUSA)
    return out


def sato_arquivo(x: dict, orig: str) -> str | None:
    a = x.get("arquivo") or {}
    return a.get("signedUrl") or (f"{orig}/midia/{a['id']}" if a.get("id") else None)


def sato_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    m = re.search(r'data-page="([^"]+)"', h)
    j = json.loads(html_lib.unescape(m.group(1)))["props"].get("loteInit") if m else None
    if not j:
        return None
    j.pop("lances", None)                                # quem deu lance
    lei = j.get("leilao") or {}
    comitente = (lei.get("comitente") or {}).get("nome_fantasia")
    texto, edital = linhas(j.get("descricao")) or "", linhas(lei.get("descricao_do_pagamento"))
    comprei = bool(re.search(r"comprei|pgfn", f"{lei.get('titulo')} {comitente}", re.I))
    direta = comprei or str(lei.get("venda_direta")) == "1"
    nome = f"{j.get('titulo')} {lei.get('titulo')}\n{texto}\n{(edital or '')[:1500]}"
    extra = bool(re.search(r"extrajudicia|aliena[çc][ãa]o fiduci[áa]ria|9\.514", nome, re.I))
    processo = acha(PROCESSO, texto)
    judicial = True if comprei or processo else False if extra else None
    tipos = {"0": "Regulamento", "1": "Catálogo", "2": "Edital"}
    docs = [(x.get("descricao") or "Documento", sato_arquivo(x, orig)) for x in j.get("documentos_lote") or []]
    docs += [(tipos.get(str(x.get("tipo"))) or x.get("descricao") or "Documento", sato_arquivo(x, orig))
             for x in lei.get("arquivos_do_leilao") or []]
    # no Comprei a data do leilão é só um marcador (31/12/2025): a venda fica aberta
    datas = {} if comprei else {1: data_br(lei.get("data_hora_inicio")), 2: data_br(lei.get("data_hora_inicio_segundo_leilao"))}
    parcela = str(lei.get("permitir_parcelamento")) == "1"
    return {
        "lote_id": str(j["id"]), "leilao_id": str(lei.get("id") or "") or None, "leilao_titulo": lei.get("titulo"),
        "url_leilao": f"{orig}/leiloes/{lei.get('id')}", "titulo": j.get("titulo"), "descricao": texto or None,
        "modalidade": "Venda Direta" if direta else "Judicial" if judicial else "Extrajudicial" if extra else None,
        "venda_direta": direta, "judicial": judicial, "processo": processo, "comitente": comitente,
        "status_lote": (j.get("status_lote") or {}).get("nome"), "visitas": item.get("visitas"),
        "valor_avaliacao": numero(j.get("avaliacao_comitente")), "incremento": numero(j.get("incremento")),
        "comissao_pct": numero(lei.get("porcentagem_comissao")), "aceita_parcelamento": True if parcela else None,
        "parcelas_max": inteiro(lei.get("maximo_parcela")) if parcela else None,
        "entrada_min_pct": numero(lei.get("porcentagem_a_vista")) if parcela else None,
        **pracas(datas, {1: numero(j.get("lance_inicial")), 2: numero(j.get("lance_inicial_segundo_leilao"))}),
        **colunas_documentos([(n, u) for n, u in docs if u]),
        **colunas_fotos([u for u in (sato_arquivo(x, orig) for x in j.get("imagens_lote") or []) if u], orig),
        "_edital": edital, "_json": j, "_pagina": f"{j.get('descricao') or ''}<br>{lei.get('descricao_do_pagamento') or ''}"}


# --- rochaleiloes.com.br -----------------------------------------------------------------
# A lista é um POST da própria tela (com o código anti-falsificação da página); o lote vem em atributos HTML.

def rocha_listar(s: Sessao) -> dict:
    token = acha(r'name="csrf-token" content="([^"]+)"', s.get("/agenda"))
    out, inicio = {}, 0
    while True:
        j = json.loads(s.post("/leiloes/search", {"tipo_lote": "imovel", "search": "", "inicio": inicio, "tamanho": 100},
                              {"X-CSRF-TOKEN": token or ""}) or "{}")
        lotes = [x for lei in j.get("leiloes") or [] for x in (lei.get("lotes") or [lei])]
        for x in lotes:
            if x.get("lote_titulo") and x.get("lote_tipo") in ("imovel", None):
                out[s.url(f"/lote/{x['id']}")] = {"titulo": x["lote_titulo"], "situacao": x.get("lote_status")}
        inicio += 100
        if not lotes or inicio >= int(j.get("total") or 0):
            return out
        time.sleep(PAUSA)


def rocha_arquivo(x: dict, campo: str) -> str:
    pasta = x.get("path") or ""
    balde = "files" if "rochaleiloes2" in pasta else "old-files" if "rochaleiloes" in pasta else None
    raiz = f"https://portalrocha-{balde}-n-virginia-bucket.s3.us-east-1.amazonaws.com" if balde else \
        "https://rochaleiloes.com.br/storage"
    return f"{raiz}/{pasta.strip('/')}/{x.get(campo)}"


def sem_documento(t: str | None) -> str | None:
    """Nome sem o CPF/CNPJ da pessoa."""
    t = re.sub(r"\s*[\(,-]?\s*(?:CPF|CNPJ)[^\d]{0,12}[\d./-]{11,18}\)?", "", t or "", flags=re.I)
    return t.strip(" ,;-") or None


def rocha_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    dados = {}
    for k in ("fotos", "leilao", "lote"):
        m = re.search(rf'\s:{k}="([^"]*)"', h)
        dados[k] = json.loads(html_lib.unescape(m.group(1))) if m else None
    j, lei = dados["lote"], dados["leilao"] or {}
    if not j or j.get("lote_tipo") not in ("imovel", None):
        return None
    for d in (j, lei):                                   # quem arrematou ou fez proposta
        for k in [k for k in d if re.search(r"lote_lance_|edp|user|arremat", k)]:
            d.pop(k)
    pr = j.get("processo") if isinstance(j.get("processo"), dict) else {}
    partes = {k: sem_documento(pr.get(f"processo_{k}") or lei.get(f"processo_{k}")) for k in ("executado", "exequente")}
    for d in (pr, lei):
        for k in partes:
            if d.get(f"processo_{k}"):
                d[f"processo_{k}"] = partes[k]
    publicacao = linhas((pr.get("publicacao") or {}).get("conteudo"))
    comitente = lei.get("comitente")
    comitente = comitente.get("nome") if isinstance(comitente, dict) else comitente
    vara = comitente if re.search(r"vara|juizado|ju[íi]zo", comitente or "", re.I) else None
    modo = f"{lei.get('leilao_tipo')} {lei.get('leilao_titulo')}".lower()
    direta, extra = bool(re.search(r"venda.direta", modo)), "extrajudicial" in modo
    judicial = False if extra else True if "judicial" in modo or pr.get("processo_numero") else None
    parcela = bool(numero(j.get("lote_permitir_parcelamento")))
    comarca = lei.get("cidade") if isinstance(lei.get("cidade"), str) else None
    aqui = bool(comarca) and comarca.lower() in f"{j.get('lote_titulo')} {j.get('lote_descricao')}".lower()
    return {
        "lote_id": str(j["id"]), "leilao_id": str(lei.get("id") or "") or None,
        "numero_lote": str(j.get("lote_numero") or "") or None, "titulo": j.get("lote_titulo"),
        "leilao_titulo": lei.get("leilao_titulo"), "url_leilao": f"{orig}/leilao/{lei.get('id')}/lotes",
        "descricao": linhas(j.get("lote_descricao")), "observacao": linhas(j.get("lote_info_adicional")),
        "modalidade": "Venda Direta" if direta else "Extrajudicial" if extra else "Judicial" if judicial else None,
        "venda_direta": direta, "judicial": judicial, "status_lote": j.get("lote_status"),
        "ocupacao_texto": {"ocupado": "Ocupado", "desocupado": "Desocupado"}.get(j.get("lote_situacao")),
        "processo": pr.get("processo_numero"), "vara": vara, "comarca": comarca if vara else None,
        "cidade": comarca if aqui else None, "uf": lei.get("estado") if aqui else None, "comitente": None if vara else comitente,
        **partes,
        "valor_avaliacao": numero(j.get("lote_avaliacao")),
        "incremento": numero(re.split(r"[;,|]", str(j.get("lote_incrementos") or ""))[0]),
        "comissao_pct": numero(j.get("lote_comissao")), "aceita_parcelamento": True if parcela else None,
        "parcelas_max": inteiro(j.get("lote_max_parcelas")) if parcela else None,
        "entrada_min_pct": numero(j.get("lote_pct_entrada")) if parcela else None,
        **pracas({n: data_br(lei.get(f"leilao_{n}_data")) for n in (1, 2, 3)},
                 {n: numero(j.get(f"lote_valor_{n}")) for n in (1, 2, 3)}),
        **colunas_documentos([(d.get("nome") or "", rocha_arquivo(d, "file")) for d in j.get("documentos") or [] if d.get("file")]),
        **colunas_fotos([rocha_arquivo(f, "img") for f in dados["fotos"] or [] if f.get("img")], orig),
        "_edital": publicacao, "_json": {"lote": j, "leilao": {k: v for k, v in lei.items() if k not in ("processo", "lotes")}},
        "_pagina": f"{j.get('lote_descricao') or ''}<br>{j.get('lote_info_adicional') or ''}"}


# --- simonleiloes.com.br -----------------------------------------------------------------
# Site Next.js: os dados vão para a página em pedaços de JSON (self.__next_f.push).

def dados_next(h: str) -> str:
    return "".join(json.loads(f'"{x}"') for x in re.findall(r'(?s)self\.__next_f\.push\(\[1,"(.*?)"\]\)', h))


def simon_cartoes(h: str, tipo: str = "LOTE") -> tuple[list[dict], int]:
    r, out = dados_next(h), []
    for m in re.finditer(rf'\{{"card_type":"{tipo}"', r):
        try:
            out.append(json.JSONDecoder().raw_decode(r[m.start():])[0])
        except ValueError:
            continue
    return out, int(acha(r'"initialTotalItems":(\d+)', r) or 0)


def simon_listar(s: Sessao) -> dict:
    """A página mostra 12 lotes, os abertos primeiro. Se os 12 estão abertos pode haver mais: junta as outras listas."""
    out, paginas = {}, ["/leiloes/imoveis"]
    outras = ["/leiloes/judiciais", "/leiloes/extrajudiciais", "/leiloes/alienacao-fiduciaria"] + [
        f"/leiloes/onde/{uf}" for uf in ("pr", "sc", "rs", "mt", "ms", "go", "sp", "mg", "ba", "to")]
    while paginas:
        u = paginas.pop(0)
        cartoes, total = simon_cartoes(s.get(u))
        abertos = [c for c in cartoes if not c.get("finalizado")]
        for c in abertos:
            if (c.get("categoria") or {}).get("categoria_pai") == "IMOVEIS":
                out[s.url("/lotes/" + c["slug"])] = {"situacao": "Suspenso" if c.get("suspenso") else None}
        if u == "/leiloes/imoveis" and cartoes and len(abertos) == len(cartoes) < total:
            paginas = outras
        time.sleep(PAUSA)
    vistos, total = set(), 0
    for u in ("/vendas-diretas/imoveis", "/vendas-diretas"):         # a venda direta tem lista e página próprias
        cartoes, n = simon_cartoes(s.get(u), "VENDA_DIRETA")
        total = total or n
        for c in cartoes:
            if (c.get("categoria") or {}).get("categoria_pai") == "IMOVEIS":
                vistos.add(c["slug"])
                out[s.url("/vendas-diretas/" + c["slug"])] = {
                    "situacao": "Vendido" if c.get("vendido") else "Encerrado" if c.get("finalizado") else None}
        time.sleep(PAUSA)
    if len(vistos) < total:                              # a página só mostra 12; o "ver mais" depende do navegador
        print(f"    venda direta: {len(vistos)} de {total} imóveis na lista do site", flush=True)
    return out


def simon_venda_direta(h: str, r: str, orig: str) -> dict | None:
    i = r.find('"vdData":{')
    if i < 0:
        return None
    j = json.JSONDecoder().raw_decode(r[i + len('"vdData":'):])[0]
    im, mapa = j.get("dados_imovel") or {}, j.get("dados_streetview") or {}
    if (j.get("categoria") or {}).get("categoria_pai") not in ("IMOVEIS", None):
        return None
    cidade, categoria = (j.get("cidade") or "").title() or None, (j.get("categoria") or {}).get("nome") or "Imóvel"
    valor = numero(j.get("valor_inicial")) or numero(j.get("valor_de_edital"))
    processo = acha(PROCESSO, j.get("numero_processo"))
    return {
        "lote_id": f"vd-{j['id']}", "titulo": f"{categoria} em {cidade}/{j.get('estado')}" if cidade else categoria,
        "descricao": linhas(j.get("descricao")), "tipo_imovel": categoria, "modalidade": "Venda Direta", "venda_direta": True,
        "judicial": True if processo else None, "status_lote": "Vendido" if j.get("vendido") else "Disponível",
        "ocupacao_texto": "Desocupado" if im.get("desocupado") else None, "endereco": re.sub(r"^[^,]+/[A-Z]{2},\s*", "", j.get("localizacao") or "").strip() or None,
        "cidade": cidade, "uf": j.get("estado"), "bairro": j.get("bairro") or None,
        "area_total": numero(im.get("area_total")) or numero(j.get("area")), "area_privativa": numero(im.get("area_privativa")),
        "area_terreno": numero(im.get("area_terreno")), "quartos": inteiro(im.get("quartos")),
        "banheiros": inteiro(im.get("banheiros")), "vagas": inteiro(im.get("vaga_garagem")),
        "latitude": numero(mapa.get("latitude")), "longitude": numero(mapa.get("longitude")),
        "processo": processo, "exequente": j.get("nome_exequente"), "executado": j.get("nome_executado"),
        "comitente": (j.get("vendedor") or {}).get("nome"), "valor_avaliacao": numero(j.get("avaliacao_total")),
        "lance_inicial_1": valor, "lance_inicial_atual": valor, "aceita_proposta": True,
        **colunas_documentos([(d.get("name") or "", d["url"]) for d in j.get("documentos") or [] if d.get("url")]),
        **colunas_fotos([f["url"] for f in j.get("imagens") or [] if f.get("url")], orig), "_json": j, "_pagina": sem_codigo(h)}


def simon_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    r = dados_next(h)
    if "/vendas-diretas/" in url:
        return simon_venda_direta(h, r, orig)
    i = r.find('"loteData":{')
    if i < 0:
        return None
    j = json.JSONDecoder().raw_decode(r[i + len('"loteData":'):])[0]
    if (j.get("categoria") or {}).get("categoria_pai") not in ("IMOVEIS", None):
        return None
    for k in ("lance_atual", "proposta_atual"):          # fica o valor, sem quem deu o lance
        if isinstance(j.get(k), dict):
            j[k] = {a: b for a, b in j[k].items() if re.search("valor|data|parcela", a)}
    maior = j.get("lance_atual")
    lei, leiloes = j.get("leilao") or {}, [x for x in j.get("leiloes") or [] if x.get("instancia")]
    cidade, uf = (j.get("cidade") or "").title() or None, j.get("estado")
    categoria, genero = (j.get("categoria") or {}).get("nome") or "Imóvel", j.get("genero") or ""
    judicial = False if re.search("extra", genero, re.I) else True if re.search("judicial", genero, re.I) else None
    orgao = (j.get("comitente") or {}).get("nome")
    parcela = bool(j.get("aceita_parcelamento"))
    return {
        "lote_id": str(j["id"]), "leilao_id": str(lei.get("id") or "") or None, "numero_lote": j.get("numero_formatado"),
        "titulo": f"{categoria} em {cidade}/{uf}" if cidade else categoria,
        "leilao_titulo": lei.get("titulo"), "url_leilao": f"{orig}/leiloes/{lei['slug']}" if lei.get("slug") else None,
        "descricao": linhas(j.get("descricao_completa")), "observacao": linhas(j.get("observacao")),
        "tipo_imovel": categoria, "modalidade": genero.capitalize() or None, "judicial": judicial,
        "status_lote": "Encerrado" if j.get("finalizado") else "Suspenso" if j.get("suspenso") else "Aberto",
        "ocupacao_texto": "Desocupado" if j.get("desocupado") else None,
        "cidade": cidade, "uf": uf, "bairro": j.get("bairro") or None, "area_total": numero(j.get("area")),
        "quartos": inteiro(j.get("quartos")), "banheiros": inteiro(j.get("banheiros")),
        "processo": acha(PROCESSO, j.get("numero_processo")),
        "exequente": j.get("nome_exequente"), "executado": j.get("nome_executado"),
        "vara": orgao if judicial else None, "comitente": None if judicial else orgao,
        "valor_avaliacao": next((numero(x.get("valor_avaliacao")) for x in leiloes if numero(x.get("valor_avaliacao"))), None),
        "incremento": numero(j.get("incremento")),
        "maior_lance": numero(maior.get("valor")) if isinstance(maior, dict) else numero(maior),
        "aceita_proposta": True if j.get("aceita_proposta") else None, "aceita_parcelamento": True if parcela else None,
        "aceita_financiamento": True if j.get("aceita_financiamento") else None,
        "parcelas_max": inteiro(j.get("numero_maximo_parcelas")) if parcela else None,
        "entrada_min_pct": numero(j.get("porcentagem_entrada_parcelada")) if parcela else None,
        "condicoes_pagamento": linhas(j.get("descricao_parcela")) if parcela else None,
        **pracas({x["instancia"]: data_br(x.get("data")) for x in leiloes}, {x["instancia"]: numero(x.get("lance")) for x in leiloes}),
        **colunas_documentos([(d.get("name") or "", d["url"]) for d in j.get("documentos") or [] if d.get("url")]),
        **colunas_fotos([f["url"] for f in j.get("imagens") or [] if f.get("url")], orig), "_json": j, "_pagina": sem_codigo(h)}


# --- turanileiloes.com.br ----------------------------------------------------------------
# A página pública monta o lote pelo navegador; os dados vêm em JSON de /lotes/<id>/atualiza-pagina.

TURANI_VD = "https://venda-direta.turanileiloes.com.br"


def turani_listar(s: Sessao) -> dict:
    out = {}
    for categoria in ("imoveis", "venda-direta"):
        lotes = json.loads(s.get("/busca", {"s": "", "categoria": categoria, "abertos": 1}, ajax="json") or "[]")
        out.update((x["link"], {"titulo": x["titulo"], "_pedir": f"/lotes/{x['id']}/atualiza-pagina"}) for x in lotes)
        time.sleep(PAUSA)
    ja = {acha(r"/(\d+)-[^/]*$", u) for u in out}
    # a compra direta tem um site à parte; lá o número é o lote do site principal e c/m/t... são de outras origens
    for ref in dict.fromkeys(re.findall(r'data-lot="([^"]+)"', s.get(TURANI_VD))):
        if ref not in ja:
            out[f"{TURANI_VD}/lote-{ref}.html"] = {}
    return out


def turani_compra_direta(h: str, url: str) -> dict:
    p = h[h.find("<body"):]
    f = {txt(a): txt(b) for a, b in re.findall(r'(?s)<div class="sprow">\s*<span>(.*?)</span>\s*<b>(.*?)</b>', p)}
    t = txt(p)
    bairro, _, cidade_uf = (f.get("Bairro / cidade") or f.get("Distrito / cidade") or "").rpartition(" · ")
    cidade, _, uf = cidade_uf.partition("/")
    minimo = numero(acha(r'data-count="([\d.]+)" data-prefix="R\$', p)) or num_br(acha(r"R\$ ([\d.,]+)", f.get("Lance mínimo")))
    prazo = re.search(r"propostas até (\d{2}/\d{2}/\d{4}),? ?(\d+h\d*)?", f.get("Modalidade") or "")
    onus = acha(r"Há ocupação, dívidas ou ônus\?(?: Posso financiar\?)? \+ (.+?)(?= [A-ZÀ-Ú][^.?]{5,70}\? \+ | [A-ZÀ-Ú][^.]{3,40} Fale|$)", t)
    onus = onus if onus and len(onus) < 900 else None
    oficial = acha(r'href="([^"]+)"[^>]*>\s*Ver an', p)
    sub = txt(acha(r'(?s)</h1>\s*(<p.*?</p>)', p))
    parcela = re.search(r"Entrada mínima de (\d+)% e saldo em até (\d+) parcelas", f.get("Parcelamento") or "")
    coord = re.search(r"(-\d{1,2}\.\d{5,}),\s*(-\d{1,2}\.\d{5,})", p)
    data = data_br(f"{prazo.group(1)} {(prazo.group(2) or '23h59')}") if prazo else None
    return {
        "lote_id": "vd-" + (acha(r"/lote-(.+)\.html", url) or ""), "titulo": txt(acha(r"(?s)<h1[^>]*>(.*?)</h1>", p)) or None,
        "descricao": "\n".join([sub or ""] + [f"{k}: {v}" for k, v in f.items()]).strip() or None,
        "tipo_imovel": f.get("Tipo"), "modalidade": "Venda Direta", "venda_direta": True,
        # o prazo só separa as propostas da venda imediata: passado ele, o primeiro lance leva o imóvel
        "status_lote": "Venda imediata" if data and data[:10] < date.today().isoformat() else "Recebendo propostas",
        "data_limite_propostas": data, "endereco": f.get("Localização") if f.get("Localização") != bairro else None, "bairro": bairro or None, "cidade": cidade or None,
        "uf": uf or None, "processo": acha(PROCESSO, f.get("Edital / processo")),
        "comitente": COMPREI if "comprei.pgfn" in (oficial or "") else None,
        "latitude": float(coord.group(1)) if coord else None, "longitude": float(coord.group(2)) if coord else None,
        "valor_avaliacao": num_br(acha(r"R\$ ([\d.,]+)", f.get("Avaliação"))), "lance_inicial_1": minimo, "lance_inicial_atual": minimo,
        "aceita_proposta": True, "condicoes_pagamento": f.get("Parcelamento") or "Proposta parcelada condicionada ao aceite do vendedor",
        "aceita_parcelamento": True if f.get("Parcelamento") else None,
        "entrada_min_pct": float(parcela.group(1)) if parcela else None, "parcelas_max": int(parcela.group(2)) if parcela else None,
        "visitas": inteiro((acha(r"([\d.]+) pessoas já visualizaram", t) or "").replace(".", "")),
        "observacao": f"Anúncio oficial: {oficial}" if oficial else None, "_texto": onus,
        "desocupacao_responsabilidade": "vendedor" if re.search(r"desocupação[^.]{0,30} (?:é )?feita pelo vendedor", t) else None,
        # só as fotos com a referência deste lote (a página mostra também as de outros)
        **colunas_fotos(re.findall(rf'(?:src|href)="(assets/{acha(r"/(lote-.+)[.]html", url)}-[^"]+)"', p), TURANI_VD),
        "_json": f, "_pagina": sem_codigo(h)}


def turani_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    if url.startswith(TURANI_VD):
        return turani_compra_direta(h, url)
    j = json.loads(h)
    lances = len(j.pop("lances", None) or []) + len(j.pop("lances_parcelados", None) or [])      # nomes de quem deu lance
    descricao = linhas(j.get("observacoes")) or ""
    ficha = {x["titulo"].strip().lower(): txt(x.get("descricao")) for x in j.get("informacoes") or [] if x.get("titulo")}
    modo = f"{j.get('bandeira_titulo') or ''} {j.get('bandeira_subtitulo') or ''} {ficha.get('modalidade') or ''}"
    comprei, extra = "comprei" in modo.lower(), bool(re.search("extrajudicial", modo, re.I))
    direta = comprei or bool(re.search(r"venda\s+direta", f"{modo} {j.get('titulo')}", re.I))
    processo = j.get("numero_processo")
    docs = [(n, j[k]) for n, k in (("Edital", "edital"), ("Documentos", "documentos"), ("Regulamento", "regulamento"))
            if isinstance(j.get(k), str) and j[k].startswith("http")]
    parcela = bool(j.get("installments_enabled"))
    minimo = numero(j.get("lance_minimo")) or num_br(j.get("lance_inicial"))
    return {
        "lote_id": str(j["id"]), "titulo": j.get("titulo"), "descricao": descricao or None,
        "modalidade": "Venda Direta" if direta else "Extrajudicial" if extra else "Judicial" if processo else None,
        "venda_direta": direta, "judicial": False if extra else True if processo or comprei else None,
        "status_lote": "Aberto" if j.get("aberto") else "Encerrado", "processo": processo,
        "comitente": COMPREI if comprei else None, "endereco": ficha.get("localização") or ficha.get("endereço"),
        "latitude": numero(j.get("latitude")), "longitude": numero(j.get("longitude")),
        "valor_avaliacao": num_br(j.get("avaliacao")), "incremento": num_br(j.get("incremento_minimo")),
        "comissao_pct": numero(j.get("comissao")), "visitas": j.get("analytics_count"), "qtd_lances": lances,
        "aceita_parcelamento": True if parcela else None, "parcelas_max": inteiro(j.get("max_installments")) if parcela else None,
        "entrada_min_pct": numero(j.get("installments_entry_fee")) if parcela else None,
        "observacao": f"Venda pelo Comprei/PGFN: {j['redirect_on_bid_url']}" if j.get("redirect_on_bid_url") else None,
        # no Comprei a data é só um marcador (o dia de hoje): a venda fica aberta
        **pracas({} if comprei else {1: data_br(j.get("data_primeiro_leilao")), 2: data_br(j.get("data_segundo_leilao"))}, {1: minimo},
                 {} if comprei else {1: data_br(j.get("data_final_primeiro_leilao")), 2: data_br(j.get("data_final_segundo_leilao"))}),
        "lance_inicial_atual": minimo, **colunas_documentos(docs),
        **colunas_fotos([f"{orig}/uploads/lotes/{x['thumbnail_principal']}" for x in j.get("imagens") or []
                         if x.get("thumbnail_principal")], orig),
        "_edital": linhas(j.get("edital_texto")), "_json": j, "_pagina": j.get("observacoes") or ""}


# --- schulmannleiloes.com.br e karlapepe.lel.br (mesmo sistema) --------------------------

def labasoft_listar(s: Sessao) -> dict:
    inicial, out = s.get("/"), {}
    listas = [u for u in hrefs(inicial, r"(?:thumbs|index)\.php\?tipo=") if not re.search("veiculo|agora|presencia", u)]
    for h in [inicial] + listas:
        if h is not inicial:
            time.sleep(PAUSA)
            h = s.get(h if h.startswith(("/", "http")) else f"/{h}")
        for b in re.split(r"<article\b", h)[1:]:
            n = acha(r"detalhe\.php\?id=(\d+)", b)
            if n:
                out.setdefault(s.url(f"/detalhe.php?id={n}"),
                               {"titulo": txt(acha(r'(?s)entry-title[^>]*>(.*?)</h\d>', b)) or None})
    return out


def labasoft_ler(h: str, url: str, item: dict, orig: str) -> dict:
    p = h[max(h.find("labasoft_h1"), 0):].split("<footer")[0]
    cab, t = txt(acha(r"(?s)>(.*?)</h1>", p)), txt(p)
    pr = {int(n): (data_br(a), data_br(b), num_br(v)) for n, a, b, v in re.findall(
        r"(\d)º Data Início: (\S+ \S+) Término: (\S+ \S+) A partir de R\$ ([\d.,]+)", t)}
    blocos = {k: linhas(acha(rf'(?s)<div[^>]*id="{k}"[^>]*>(.*?)</div>', p)) for k in ("edital", "dividas", "regras")}
    # a tabela dos últimos lances tem os nomes de quem deu lance: não é guardada
    limpo = re.sub(r"(?s)Últimos Lances.*?</table>", "", p)
    descricao = linhas(acha(r'(?s)<article[^>]*id="featured-post-2"[^>]*>(.*?)</article>', p)) or \
        acha(r"(?:Usu[áa]rio Quantidade Valor|Usu[áa]rio Valor) (.+?)(?: Leil[ãa]o Online\b| Edital\b| RGI\b|$)", t)
    titulo = re.sub(r"[\s-]+(?:Eletr[ôo]nico|Online|Presencial)\b.*$", "", cab) or item.get("titulo")
    direta, extra = bool(re.search(r"venda direta", f"{cab} {item.get('titulo')}", re.I)), "extrajudicial" in cab.lower()
    judicial = False if extra else True if "judicial" in cab.lower() else None
    docs = [("Matrícula" if "/rgi" in u else txt(b), u if u.startswith("http") else f"{orig}/{u.lstrip('/')}") for u, b in
            re.findall(r'(?s)<a[^>]+href="([^"#]+)"[^>]*>(.*?)</a>', p) if re.search(r"upload/(?!leilao)|\.pdf|\.docx?", u)]
    texto = f"{descricao or ''}\n{blocos['edital'] or ''}"
    return {
        "lote_id": acha(r"id=(\d+)", url), "titulo": titulo, "descricao": descricao, "observacao": blocos["dividas"],
        "modalidade": "Venda Direta" if direta else "Extrajudicial" if extra else "Judicial" if judicial else None,
        "venda_direta": direta, "judicial": judicial, "status_lote": "Encerrado" if "Leilão Online Finalizado" in t else None,
        "processo": acha(PROCESSO, texto),
        "vara": acha(r"(\d+ª VARA [A-ZÀ-Ú ]{3,60}?)(?:,| NA |\.| SITUAD|\n)", blocos["edital"]),
        "visitas": inteiro(acha(r"(\d+) visualizações", t)),
        **pracas({n: x[0] for n, x in pr.items()}, {n: x[2] for n, x in pr.items()}, {n: x[1] for n, x in pr.items()}),
        **colunas_documentos(docs),
        **colunas_fotos(re.findall(r'(?i)(?:src|href)="([^"]*upload/leilao/[^"]+\.(?:jpe?g|png|webp))"', p), orig),
        "_edital": "\n".join(x for x in (blocos["edital"], blocos["regras"]) if x) or None, "_pagina": limpo}


# --- leiloeiropublico.com.br -------------------------------------------------------------
# A lista oficial de imóveis está no mapa do site; boa parte é do Comprei/PGFN (leilão 22.190).

def publico_listar(s: Sessao) -> dict:
    return {html_lib.unescape(u): {} for u in re.findall(r"<loc>([^<]*DetalheLote[^<]*)</loc>", s.get("/sitemap-imoveis.xml"))}


def publico_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    t = txt(sem_codigo(h))
    i = max(t.rfind("Venda Pública:", 0, t.find("Tipo do Bem:")), 0)       # antes disso é a lista dos outros lotes
    p = t[i:].split("Histórico de Lances")[0]
    if acha(r"Tipo do Bem: (.+?) Valor de Avaliação", p) not in (None, "Imóveis"):
        return None
    venda = acha(r"^Venda Pública: (.+?\))", p) or ""
    comprei, direta, extra = "PGFN" in p[:1500], "Direta" in venda, "Extrajudicial" in venda
    m = re.search(r" Descrição (?:LOTE CANCELADO.{0,300}?)?([A-ZÀ-Ú][A-ZÀ-Ú' -]+) \(([A-Z]{2})\): (.{3,90}?)(?= Matrícula| Venda \d| Descrição)", p)
    titulo = f"{m.group(3)} em {m.group(1).title()}/{m.group(2)}" if m else \
        re.split(r" [|–] ", txt(acha(r"(?s)<title>(.*?)</title>", h)))[0]
    descricao = acha(r" Descrição ([A-ZÀ-Ú0-9].+?)(?: Próximos Passos| Condições Gerais| Visitação |$)", p)
    descricao = re.sub(r"(?:Acesse o imóvel no site do Leiloeiro|Foto do imóvel): \S+", "", descricao or "")
    descricao = re.sub(r"Ônus, Gravames e Penhoras: Clique no botão.+?tempo real\.", "", descricao).strip() or None
    pr = {int(n): (data_br(d), num_br(v)) for n, d, v in re.findall(
        r"(\d)º Leilão: (\d{2}/\d{2}/\d{4} às \d{2}h\d{2}) [–-] R\$ ([\d.]+,\d{2})", p)}
    dia = re.search(r" Data: (\d{2}/\d{2}/\d{4} \d{2}:\d{2})(?: \((\d)º Leilão\))?", p)
    if not pr and dia and not direta:
        pr[int(dia.group(2) or 1)] = (data_br(dia.group(1)), None)
    datas = pracas({n: x[0] for n, x in pr.items()}, {n: x[1] for n, x in pr.items()})
    minimo, ate = num_br(acha(r"Oferta Mínima: R\$ ([\d.]+,\d{2})", p)), data_br(acha(r" Data: Até (\d{2}/\d{2}/\d{4})", p))
    if minimo:
        datas["lance_inicial_atual"] = minimo
    if ate:
        datas["data_encerramento"] = ate[:10] + "T23:59:59"
    autos = acha(r"Autos: (\d[\d.\-]{14,})", p)
    if autos and re.fullmatch(r"\d{20}", autos):
        autos = re.sub(r"(\d{7})(\d\d)(\d{4})(\d)(\d\d)(\d{4})", r"\1-\2.\3.\4.\5.\6", autos)
    coord = re.search(r"Coordenadas Geográficas: (-?\d+\.\d+), ?(-?\d+\.\d+)", t)
    return {
        "lote_id": "-".join(re.findall(r"=([\w.]+)", url)), "leilao_id": acha(r"Leilao=([\d.]+)", url),
        "numero_lote": acha(r"&Lote=(\w+)", url), "leilao_titulo": acha(r" Título: (.+?) Comitente:", p),
        "titulo": titulo or None, "descricao": descricao,
        "endereco": acha(r" Descrição: ((?:Rua|R\.|Avenida|Av\.?|Travessa|Estrada|Rodovia|Alameda|Praça) .{5,150}?) Valor d", p),
        "modalidade": "Venda Direta" if direta else "Extrajudicial" if extra else "Judicial" if "Judicial" in venda else None,
        "venda_direta": direta, "judicial": False if extra else True if "Judicial" in venda or comprei else None,
        "comitente": COMPREI if comprei else acha(r" Comitente: (.+?)(?: \([\d.]+\))? (?:Local|Data|Contato):", p),
        "status_lote": acha(r" Status: (.+?) Visitas:", p), "visitas": inteiro(acha(r"Visitas: (\d+)", p)),
        "qtd_lances": int(acha(r"Lances Registrados: (\d+)", p) or 0),
        "maior_lance": num_br(acha(r"Oferta Atual: R\$ ([\d.]+,\d{2})", p)) or None,
        "valor_avaliacao": num_br(acha(r"Valor de Avaliação: R\$ ([\d.]+,\d{2})", p)),
        "processo": autos or acha(PROCESSO, p),
        "ocupacao_texto": acha(r"Situação de Ocupação: (.+?\.) ", p),
        "latitude": float(coord.group(1)) if coord else None, "longitude": float(coord.group(2)) if coord else None, **datas,
        **colunas_documentos([("Edital" if "/Edital/" in u else n, u) for n, u in links_de_arquivo(h, orig) if "/Mapa/" not in u]),
        **colunas_fotos(re.findall(r'["\'](https://arquivos\.leiloeiropublico\.com\.br/Foto/[^"\']+)["\']', h), orig),
        "_onus": acha(r"Ônus em Matrícula Imobiliária: (.+?)(?:Comitente|Informações do Laudo|Regime da Operação|$)", p),
        "_pagina": html_lib.escape(p)}


# --- celsocunhaleiloes.com.br ------------------------------------------------------------

def celso_listar(s: Sessao) -> dict:
    out = {}
    for u in hrefs(s.get("/agenda-de-leiloes"), r"/leilao/\d+/"):
        for pagina in range(1, 40):
            h = s.get(u, {"page": pagina} if pagina > 1 else None)
            novos = [x for x in hrefs(h, r"/lote/\d+/") if s.url(x) not in out]
            dia = acha(r"(\d{2}/\d{2}/\d{4} às \d{2}:\d{2})", txt(h))
            for x in novos:
                out[s.url(x)] = {"titulo": x.rstrip("/").rsplit("/", 1)[-1].replace("-", " "), "url_leilao": s.url(u), "data": dia}
            time.sleep(PAUSA)
            if not novos:
                break
    return out


def celso_ler(h: str, url: str, item: dict, orig: str) -> dict:
    t = txt(h)
    comprei = acha(r"(https://comprei\.pgfn\.gov\.br/anuncio/detalhe/\d+)", h)
    corpo = re.split(r"Histórico de lances|Documentos do leilão", re.split(r"(?i)Próximo (?:item|lote) »", t)[-1])[0]
    descricao = re.sub(r"Dê seu lance e aproveite esta oportunidade!.*?anuncio/detalhe/\d+", "", corpo).strip()
    titulo = acha(r"(?:Item|Lote):#\d+ - (.+?) \| Celso Cunha", t) or item.get("titulo")
    if f" Edital {titulo}" in descricao:                 # antes disso são os lances e os botões
        descricao = descricao.split(f" Edital {titulo}", 1)[1].strip()
    return {
        "lote_id": acha(r"/lote/(\d+)/", url), "numero_lote": acha(r"(?:ITEM|LOTE) (\d+)", t),
        "titulo": titulo, "endereco": acha(re.escape(f" Edital {titulo}") + r" (.{8,200}?) (?:/ )?CEP:", corpo),
        "leilao_titulo": acha(r"Leilão: (.+?) (?:Edital|Dê seu lance|Lance|Data)", corpo), "url_leilao": item.get("url_leilao"),
        "leilao_id": acha(r"/leilao/(\d+)", item.get("url_leilao")), "descricao": descricao or None,
        "modalidade": "Venda Direta" if comprei else None, "venda_direta": bool(comprei), "judicial": True if comprei else None,
        "comitente": COMPREI if comprei else None, "processo": acha(PROCESSO, descricao),
        "valor_avaliacao": reais("(?:Valor de )?[Aa]valiação:", t), "incremento": reais("Incremento:", t),
        "observacao": f"Venda pelo Comprei/PGFN: {comprei}" if comprei else None, "status_lote": acha(SAIU, corpo[:600]),
        **pracas({} if comprei else {1: data_br(item.get("data"))},
                 {1: reais(r"(?i)lance (?:inicial|m[íi]nimo):", t)}),
        **colunas_documentos(links_de_arquivo(h, orig)),
        **colunas_fotos(re.findall(r'(?i)(?:src|href)="([^"]*/imgTmp/[^"]+\.(?:jpe?g|png|webp))"', h), orig)}


# --- daux.com.br -------------------------------------------------------------------------

def daux_listar(s: Sessao) -> dict:
    out = {}
    for u in hrefs(s.get("/agenda") + s.get("/venda"), r"/(?:leilao|venda-direta)/\d+$"):
        time.sleep(PAUSA)
        for x in hrefs(s.get(u), r"/(?:leilao|venda-direta)/lote/\d+"):
            out[s.url(x)] = {"url_leilao": s.url(u)}
    return out


def daux_ler(h: str, url: str, item: dict, orig: str) -> dict:
    t, direta = txt(h), "/venda-direta/" in url
    texto = linhas(acha(r"(?s)DESCRI(?:ÇÃO|&Ccedil;&Atilde;O) DO LOTE(.*?)(?:Voltar|<footer)", h))
    docs = [(txt(b), u if u.startswith("http") else orig + u)
            for u, b in re.findall(r'(?s)<a[^>]+href="([^"]*/downloads/[^"]+)"[^>]*>(.*?)</a>', h)]
    tipo = acha(r"Tipo: (\w+)", t)
    return {
        "lote_id": ("vd-" if direta else "") + url.rsplit("/", 1)[-1], "numero_lote": acha(r"LOTE (\w+) Tipo:", t),
        "titulo": acha(r" Descrição: (.+?) (?:Valor da Avaliação|Lance Inicial|Valor)", t) or (texto or "")[:200] or None,
        "descricao": texto, "url_leilao": item.get("url_leilao"), "leilao_id": acha(r"/(\d+)$", item.get("url_leilao")),
        "modalidade": "Venda Direta" if direta else tipo, "venda_direta": direta,
        "judicial": {"judicial": True, "extrajudicial": False}.get((tipo or "").lower()),
        "status_lote": acha(r"Situação do Lote:? (.{3,40}?) (?:Fecha em|Comissão|Incremento|Lance)", t), "processo": acha(PROCESSO, texto),
        "exequente": acha(r"(?i)exequentes?\s*:\s*(.+?)\.?\s*(?:\n|executad)", texto),
        "executado": acha(r"(?i)executad[oa]s?\s*:\s*(.+?)\.?\s*(?:\n|bem\b)", texto),
        "valor_avaliacao": reais("Valor da Avaliação:", t), "incremento": reais("Incremento:", t),
        "comissao_pct": num_br(acha(r"Comissão: (\d+(?:,\d+)?)\s*%", t)), "visitas": inteiro(acha(r"Nº Visitas: (\d+)", t)),
        **pracas({1: data_br(acha(r"DIA E HORA DO ENCERRAMENTO: (\d{2}/\d{2}/\d{4} às \d{2}:\d{2})", t))},
                 {1: reais(r"Lance Inicial:", t) or reais(r"Valor(?: de [Vv]enda)?:", t)}),
        **colunas_documentos(docs),
        **colunas_fotos([u for u in re.findall(r'(?:src|href)="([^"]*/lote_img/[^"]+)"', h) if "default.png" not in u], orig)}


# --- benitosolucoesjudiciais.com.br ------------------------------------------------------

def benito_listar(s: Sessao) -> dict:
    out = {}
    for pagina in range(1, 30):
        h = s.get("/categoria-produto/imoveis/" + (f"page/{pagina}/" if pagina > 1 else ""))
        novos = [u for u in hrefs(h, r"/produto/[^/]+/$") if u not in out]
        out.update((u, {}) for u in novos)
        if not novos or f"/page/{pagina + 1}/" not in h:
            break
        time.sleep(PAUSA)
    return out


def benito_ler(h: str, url: str, item: dict, orig: str) -> dict:
    t = txt(h)
    descricao = acha(r" Detalhes (?:Detalhes )?(.+?) (?:Documentação/Editais|Localização|Lances Nenhum|Institucional)", t)
    regras = acha(r"(À VISTA.+?) (?:Em quantas vezes|Informe o valor|Detalhes)", t)
    docs = [("Edital" if re.search("edital", u, re.I) else "Matrícula" if re.search("matr", u, re.I) else n, u)
            for n, u in links_de_arquivo(h, orig)]
    return {
        "lote_id": url.rstrip("/").rsplit("/", 1)[-1][:120], "titulo": txt(acha(r"(?s)<h1[^>]*>(.*?)</h1>", h)) or None,
        "descricao": descricao, "modalidade": "Judicial", "judicial": True, "processo": acha(PROCESSO, descricao) or acha(PROCESSO, t),
        "valor_avaliacao": reais(r"VALOR TOTAL(?: \([^)]*\))?:", t),
        "condicoes_pagamento": regras,
        "status_lote": acha(r"\b(Leilão encerrado|Item encerrado|Lance encerrado|Esgotado|Vendido)\b", t[:4000]),
        "entrada_min_pct": num_br(acha(r"(\d+)%[^.%]{0,40}?(?:de entrada|à vista)", regras)),
        "parcelas_max": inteiro(acha(r"(?:em )?até (\d+) ", regras)),
        **pracas({1: data_br(acha(r"Encerramento do item: (\S+ \S+)", t))}, {1: reais("Inicial:", t)}),
        **colunas_documentos(docs), **colunas_fotos(re.findall(r'data-large_image="([^"]+)"', h), orig)}


# --- centraljudicial.com.br --------------------------------------------------------------

def central_listar(s: Sessao) -> dict:
    return {s.url(u): {} for u in hrefs(s.get("/"), r"/lote/id/\d+")}


def central_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    t = txt(h)
    p = t[max(t.find("ou criar sua conta"), 0):]
    m = re.search(r"Início (.+?) \( ID (\d+) \) Lote (\w+) (.+?) • ([^•]+?)/([A-Z]{2}) ", p)
    if m and not m.group(4).startswith("Im"):
        return None
    descricao = acha(r"Descrição: (?:0 \) )?(.+?)(?: Documentos e anexos| Anexos| Formas de pagamento| Histórico| Compartilh"
                     r"| LEILOEIRO OFICIAL|$)", p)
    nome, comarca = m.group(1) if m else "", acha(r"Comarca: ([A-ZÀ-Ú][A-Za-zÀ-ú ]{2,40}?) Descrição", p)
    judicial = True if re.search("processo", nome, re.I) or acha(PROCESSO, p) else None
    ini, fim = (data_br(re.sub(r"\s*•\s*", " ", acha(rf"{k}: (?:\S+ )?(\d{{2}}/\d{{2}}/\d{{4}} • \d{{2}}[h:]\d{{2}})", p) or ""))
                for k in ("Abertura", "Encerramento"))
    docs = [("Matrícula" if re.search(r"matr[íi]cula", u, re.I) else txt(b) or u, orig + quote(html_lib.unescape(u), safe="/%"))
            for u, b in re.findall(r'(?s)<a[^>]+href="(/anexo-[^"]+)"[^>]*>(.*?)</a>', h)]
    return {
        "lote_id": url.rsplit("/", 1)[-1], "leilao_id": m.group(2) if m else None, "numero_lote": m.group(3) if m else None,
        "titulo": acha(r"^(.{20,180}?)(?:,|;|\.| situad)", descricao) or nome or None, "leilao_titulo": nome or None,
        "descricao": descricao, "status_lote": acha(r"Status do lote: (.+?) (?:HABILITE|Tempo)", p),
        "modalidade": "Judicial" if judicial else None, "judicial": judicial, "processo": acha(PROCESSO, p), "comarca": comarca,
        "cidade": (comarca or (m.group(5) if m else "")).strip().title() or None, "uf": m.group(6) if m else None,
        "valor_avaliacao": reais(r"Avaliação:", p), "incremento": reais("Incremento mínimo:", p),
        "maior_lance": reais("Último lance ofertado:", p), "visitas": inteiro(acha(r"(\d+) visitas", p)),
        "qtd_lances": int(acha(r"gavel (\d+) lances", p) or 0), "_matricula": acha(r"Matrícula: (\d[\d.]*)", p),
        **pracas({1: ini}, {1: reais("Lance mínimo:", p)}, {1: fim}), **colunas_documentos(docs),
        **colunas_fotos([u for u in re.findall(r'(?i)(?:src|href)="([^"]*/acervo/[^"]+\.(?:jpe?g|png|webp))"', h)
                         if not re.search("logo|semImagem", u)], orig)}


# --- alvaroferreiraleiloeiro.com.br ------------------------------------------------------
# Uma página por operação, com todos os lotes no texto: vira uma linha por operação.

def alvaro_listar(s: Sessao) -> dict:
    out = {}
    for lista in ("/leiloes/", "/venda-direta/"):
        for b in re.split(r"<article\b", sem_codigo(s.get(lista)))[1:]:
            u, t = acha(rf'href="({lista}[^"/]+/?)"', b), txt(b)
            situacao = acha(r"\b(Aberto|Encerrado|Em preparação|Recebendo propostas)\b", t)
            if u and situacao != "Encerrado":
                out[s.url(u)] = {"titulo": txt(acha(r"(?s)<h\d[^>]*>(.*?)</h\d>", b)) or None, "situacao": situacao,
                                 "tipo": acha(r"\b(Judicial|Extrajudicial|Privado)\b", t)}
        time.sleep(PAUSA)
    return out


def alvaro_ler(h: str, url: str, item: dict, orig: str) -> dict:
    p = h[max(h.find("<main"), 0):].split("<footer")[0]
    t, direta = txt(p), "/venda-direta/" in url
    texto = linhas(p.split("Oportunidades relacionadas")[0]) or ""
    valores = [num_br(v) for v in re.findall(r"(?i)(?:valor|lance) (?:inicial|m[íi]nimo):?\s*R\$\s?([\d.]+,\d{2})", texto)]
    return {
        "lote_id": url.rstrip("/").rsplit("/", 1)[-1][:120], "titulo": item.get("titulo") or txt(acha(r"(?s)<h1[^>]*>(.*?)</h1>", p)),
        "descricao": texto or None, "modalidade": "Venda Direta" if direta else item.get("tipo"), "venda_direta": direta,
        "judicial": {"Judicial": True, "Extrajudicial": False}.get(item.get("tipo")), "processo": acha(PROCESSO, texto),
        "comitente": acha(r"Proprietário (.{3,80}?) Modalidade", t),
        "observacao": "Operação com vários lotes; ver descrição" if len(valores) > 1 else None,
        **pracas({1: data_br(acha(r"Data do leil[ãa]o:? (\d{2}/\d{2}/\d{4}(?: às \d{1,2}[:h]\d{2})?)", t))},
                 {1: min(valores) if valores else None}),
        **colunas_documentos([("Edital" if re.search("edital", u + n, re.I) else n, u) for n, u in links_de_arquivo(p, orig)]),
        **colunas_fotos([u for u in re.findall(r'(?i)(?:src|href)="(/[^"]+\.(?:jpe?g|png|webp))"', p) if "logo" not in u], orig)}


SITES = {
    "satoleiloes.com.br": (sato_listar, sato_ler),
    "montenegroleiloes.com.br": (sato_listar, sato_ler),
    "rochaleiloes.com.br": (rocha_listar, rocha_ler),
    "simonleiloes.com.br": (simon_listar, simon_ler),
    "turanileiloes.com.br": (turani_listar, turani_ler),
    "schulmannleiloes.com.br": (labasoft_listar, labasoft_ler),
    "karlapepe.lel.br": (labasoft_listar, labasoft_ler),
    "leiloeiropublico.com.br": (publico_listar, publico_ler),
    "celsocunhaleiloes.com.br": (celso_listar, celso_ler),
    "daux.com.br": (daux_listar, daux_ler),
    "benitosolucoesjudiciais.com.br": (benito_listar, benito_ler),
    "centraljudicial.com.br": (central_listar, central_ler),
    "alvaroferreiraleiloeiro.com.br": (alvaro_listar, alvaro_ler),
}
SITES_COM_JSON = {"simonleiloes.com.br", "turanileiloes.com.br"}
