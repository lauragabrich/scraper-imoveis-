"""Sites individuais, 5ª parte (ver individuais.py e sites_individuais.py).

Sites pequenos que muitas vezes não têm nenhum imóvel à venda. Aqui `listar` devolve None quando o próprio site diz que
não há nada aberto (não é falha) e só dá erro quando a página não tem mais o formato esperado.
"""
from __future__ import annotations

import base64
import html as html_lib
import json
import re
import time
from datetime import date
from urllib.parse import quote

from .comum import num_br, rotulo_saiu, sem_acento, texto_de_imovel, titulo_de_nao_imovel
from .html_util import PAUSA, UA, Sessao, acha, colunas_documentos, colunas_fotos, data_br, linhas, links_de_arquivo, reais, sem_codigo, txt
from .sites_individuais import PROCESSO, pracas
from .sites_individuais_2 import inteiro
from .sites_individuais_3 import data_utc, deseulance_ler, deseulance_listar, documentos, nordeste_ler, nordeste_listar, rossi_ler
from .sites_individuais_4 import cidade_uf as _cidade_uf, sumare_ler, sumare_listar

MESES = {m: n for n, m in enumerate(("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"), 1)}
_MES = r"(janeiro|fevereiro|mar[çc]o|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro|jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez)\b"


def data_escrita(t: str | None) -> str | None:
    """'30 / Dez / 2026 - 11:00', '18 Dez, 2026 - 15:16', '15 de outubro de 2026, às 13h' -> '2026-12-30T11:00:00'."""
    m = re.search(rf"(?i)\b(\d{{1,2}})[º°]?[\s/]*(?:de\s+)?{_MES}[\s/,]*(?:de\s+)?(\d{{4}})(?:\D{{0,25}}?(\d{{1,2}})\s*[:h]\s*(\d{{2}})?)?", t or "")
    if not m:
        return None
    mes = MESES[sem_acento(m.group(2)).lower()[:3]]
    return f"{m.group(3)}-{mes:02d}-{int(m.group(1)):02d}T{int(m.group(4) or 0):02d}:{m.group(5) or '00'}:00"


def datas_das_pracas(t: str) -> dict:
    """Datas das praças escritas no texto livre: "1º LEILÃO: 24-05-2026", "Dias 04 e 05 de março de 2026, às 16h"."""
    out = {}
    marca = r"(?i)\b([123])\s*[º°ªoa]\s*(?:leil[ãa]o|pra[çc]a)\b"
    for n, resto in re.findall(marca + r"(?=(.{0,70}))", t):
        resto = re.split(marca, resto)[0]                # a data da praça seguinte não é desta
        d = data_br(re.sub(r"(\d{2})[-.](\d{2})[-.](\d{4})", r"\1/\2/\3", resto)) or data_escrita(resto)
        hora = re.search(r"\b(\d{1,2}):(\d{2})\b", resto)
        if d and hora and d.endswith("T00:00:00"):       # "07-06-2026 – TERÇA FEIRA 15:00 HORAS"
            d = f"{d[:11]}{int(hora.group(1)):02d}:{hora.group(2)}:00"
        if d:
            out.setdefault(int(n), d)
    if not out:
        m = re.search(rf"(?i)\bdias?\s+(\d{{1,2}})(?:\s+e\s+(\d{{1,2}}))?\s+(de\s+{_MES}\s+de\s+\d{{4}}.{{0,40}})", t)
        if m:
            out = {n: data_escrita(f"{d} {m.group(3)}") for n, d in enumerate((m.group(1), m.group(2)), 1) if d}
    return out


def valores_das_pracas(t: str) -> dict:
    """"1° Leilão: R$3.947.740,00, mais as despesas" -> {1: 3947740.0}."""
    out = {}
    for n, v in re.findall(r"(?i)\b([123])\s*[º°ªoa]\s*(?:leil[ãa]o|pra[çc]a)\b[^$]{0,60}?R\$\s*([\d.]+,\d{2})", t):
        out.setdefault(int(n), num_br(v))
    return out


def cidade_uf(t: str | None) -> tuple[str | None, str | None]:
    """Como a da 4ª parte, sem levar junto o que vem antes: "Apartamento Florianópolis/SC" -> ("Florianópolis", "SC")."""
    cidade, uf = _cidade_uf(re.sub(r"(?i)\b(?:(?:vara .{0,40}?)?d?a? ?comarca d[eo]|munic[íi]pio de|apartamento|casa|terreno|sala|loja|im[óo]vel(?: rural| urbano)?|galp[ãa]o|pr[ée]dio|sobrado)\s+(?=[A-ZÀ-Ú])", ". ", t or ""))
    return (cidade.title().replace(" De ", " de ").replace(" Do ", " do ").replace(" Da ", " da ") if cidade and cidade.isupper() else cidade), uf


def titulo_de_imovel(titulo: str | None) -> str:
    """O site já disse que é imóvel, mas o título não: "COMPREI" -> "Imóvel - COMPREI"."""
    titulo = (titulo or "").strip()
    return titulo if texto_de_imovel(titulo) else f"Imóvel - {titulo}".strip(" -")


def conferir(h: str, marca: str) -> None:
    """A página ainda é a que o leitor conhece? Sem isso, "nenhum imóvel" poderia ser só uma mudança no site."""
    if not re.search(marca, h or ""):
        raise RuntimeError("a página da lista mudou: o leitor precisa ser revisto")


# --- claudiokussleiloes.com.br -----------------------------------------------------------
# Quase só veículos. A agenda diz quais leilões são de imóvel; o lote vem em JSON, pelo mesmo pedido que a tela faz.

KUSS_LOTE = ("le_id", "descLote", "descGeral", "tblTxtInfo", "incr", "retirado", "debitos", "dir_fotos", "numFotos", "linkVideo")


def kuss_listar(s: Sessao) -> dict | None:
    agenda = s.get("/proximos-leiloes")
    conferir(agenda, "Agenda de Leil")
    out = {}
    for b in re.split(r'<div class="panel panel-default">', agenda)[1:]:
        nome, link = txt(acha(r"(?s)<h2[^>]*>(.*?)</h2>", b)), acha(r'(?s)<a href="([^"]+)"[^>]*>(?:(?!</a>).)*Acessar', b)
        if not link or not re.search(r"im[óo]ve|terreno|apartamento|casa\b", nome, re.I):
            continue
        link = "/" + link.lstrip("/")
        h = s.get(link)
        ids, leilao = re.findall(r"\d+", acha(r"idArray\s*=\s*\[([^\]]*)\]", h) or ""), acha(r"leilaoID\s*=\s*(\d+)", h)
        if not ids or not leilao:
            raise RuntimeError(f"leilão de imóvel sem a lista de lotes: {link}")
        for i in ids:
            time.sleep(PAUSA)
            dados = {"op": "D", "leilaoID": leilao, "le_id": i, "loteado": acha(r'loteado\s*=\s*"(\w)"', h) or ""}
            j = json.loads(s.post("/json_lance_info_lote.php", dados, formulario=True))
            out[f"{s.url(link)}#{i}"] = {
                "titulo": txt(j["descLote"]), "leilao": leilao, "leilao_titulo": nome, "data": data_br(txt(b)),
                "local": acha(r"Local: (.+?) Visita", txt(b)), "_pedir": link, "lote": {k: j.get(k) for k in KUSS_LOTE}}
    return out or None


def kuss_ler(h: str, url: str, item: dict, orig: str) -> dict:
    j = item["lote"]
    numero, titulo = acha(r"(?i)^LOTE (\w+)", item["titulo"]), re.sub(r"(?i)^LOTE \w+ ?[-–] ?", "", item["titulo"])
    descricao = "\n".join(x for x in (linhas(j["descGeral"]), linhas(j.get("tblTxtInfo"))) if x)
    local = re.search(r"(?i)\bem ([^/-]+?)\s*/\s*([A-Z]{2})$", titulo)
    valor = num_br(acha(r"(?i)valor m[íi]nimo[^$]{0,120}R\$ ?([\d.]+,\d{2})", descricao))
    return {
        "lote_id": j["le_id"], "leilao_id": item["leilao"], "numero_lote": numero, "titulo": titulo, "leilao_titulo": item["leilao_titulo"],
        "status_lote": "Retirado" if j.get("retirado") == "S" else None, "descricao": descricao,
        "cidade": local.group(1).title() if local else None, "uf": local.group(2).upper() if local else None,
        "modalidade": "Extrajudicial" if re.search(r"(?i)consolidada|aliena[çc][ãa]o fiduci", descricao) else None, "incremento": num_br(j.get("incr")),
        "observacao": item.get("local") and f"Local do leilão: {item['local']}", **pracas({1: item["data"]}, {1: valor}),
        "valor_avaliacao": valor if re.search(r"(?i)valor de avalia[çc][ãa]o", descricao) else None,
        "url_edital": f"{orig}/{e}" if (e := acha(r'href="(editais/[^"]+)"', h)) else None,
        "_pagina": f"<p>{html_lib.escape(titulo)}</p><p>{html_lib.escape(descricao)}</p>"}


# --- evaleiloes.com.br, finattoleiloes.com.br e mendesleiloes.com.br (mesmo sistema) -----
# Leilões do Detran e de prefeituras. /eventos/proximos -> /evento/N -> /lote/N.

def evento_lotes(s: Sessao, ev: str) -> dict:
    h = sem_codigo(s.get(ev))
    t = txt(h.split("Catálogo do Evento")[0])
    m = re.search(r"(\d{2}/\d{2}/\d{4} - \d{2}:\d{2})(?::\d{2})? (?:Presencial|On-?Line|Simult[âa]neo|Eletr[ôo]nico)?\s*(.+?) Local do Leilão: (.*?) Leiloeiro:", t, re.I)
    comum = {"leilao": ev.rsplit("/", 1)[-1], "url_leilao": s.url(ev), "data": data_br(m.group(1)) if m else None,
             "leilao_titulo": m.group(2) if m else None, "local": m.group(3) if m else None,
             "docs": [(txt(n), u) for u, n in re.findall(r'(?s)href="([^"]+\.pdf)"[^>]*>(?:(?!<a ).)*?</a>\s*<small>(.*?)</small>', h)]}
    out = {}
    for b in re.split(r'(?=<a class="stretched-link")', h)[1:]:
        link = acha(r'href="([^"]*/lote/\d+)"', b)
        if link:
            out[s.url(link)] = {"titulo": txt(acha(r"(?s)<h4[^>]*>(.*?)</h4>", b)), "situacao": txt(acha(r'(?s)<p class="prise">(.*?)</p>', b)) or None,
                                "inicial": reais("Lance Mínimo Inicial:", txt(b)), "incremento": num_br((acha(r"Incremento Mínimo: R\$ ([\d.]+)", txt(b)) or "").replace(".00", "")), **comum}
    return out


def evento_listar(s: Sessao) -> dict | None:
    agenda = s.get("/eventos/proximos")
    conferir(agenda, r"Próximos Eventos")
    out = {}
    for ev in dict.fromkeys(re.findall(r'href="([^"]*/evento/\d+)"', agenda)):
        time.sleep(PAUSA)
        out.update(evento_lotes(s, ev))
    return out or None


def evento_ler(h: str, url: str, item: dict, orig: str) -> dict:
    corpo = "<div " + h.split('class="blog_details"', 1)[-1].split("<footer")[0]
    descricao = linhas(acha(r"(?s)Descrição:</h5>(.*?)<h5", corpo))
    ficha = {txt(a).rstrip(":"): txt(b) for a, b in re.findall(r"(?s)<tr>\s*<td>(.*?)</td>\s*<td>(.*?)</td>", corpo)}
    obs, t = linhas(acha(r"(?s)Observações:(.*?)</div>", corpo)), re.sub(r"Usuario: ?\S+", "", txt(corpo))
    cidade, uf = cidade_uf(descricao)
    return {
        "lote_id": url.rsplit("/", 1)[-1], "leilao_id": item["leilao"], "url_leilao": item["url_leilao"], "leilao_titulo": item["leilao_titulo"] or acha(r"Evento: (.+?) Código", t),
        "numero_lote": acha(r"Lote: (\w+)", t), "descricao": "\n".join(x for x in (descricao, obs) if x) or None, "cidade": cidade, "uf": uf,
        "observacao": " | ".join(f"{k}: {v}" for k, v in ficha.items() if v) or None, "processo": acha(f"({PROCESSO})", txt(descricao)), "incremento": item.get("incremento"),
        "maior_lance": reais("Lance atual:", t), **pracas({1: item["data"]}, {1: item.get("inicial")}),
        **colunas_documentos(item["docs"]), **colunas_fotos(re.findall(r'src="([^"]*/images/lotes/bens/[^"]+)"', h), orig), "_pagina": f"<p>{html_lib.escape(t)}</p>"}


# --- leiloesfreire.com.br ----------------------------------------------------------------
# /leiloes -> /leilao/N, com todos os lotes -> /leilao/lote/N, com a ficha em JSON no atributo data-lote. O JSON também
# traz nome e apelido de quem deu lance: só entram na saída os campos de FREIRE_LOTE.

FREIRE_LOTE = ("id", "leilao", "lote", "nome", "descricao", "valor_avaliacao", "valor_lance_minimo", "valor_incremento_minimo", "taxa_administrativa",
               "porcentagem_leiloeiro", "informacoes_complementares", "observacoes", "venda_direta", "midia", "situacao", "situacao_situacao", "valor_lance", "praca", "imposto")


def atributo_json(h: str, nome: str) -> dict:
    return json.loads(html_lib.unescape(acha(rf'(?s)\b{nome}="([^"]+)"', h) or "null")) or {}


def freire_listar(s: Sessao) -> dict | None:
    agenda, direta = s.get("/leiloes"), s.get("/vendasdireta")
    conferir(agenda, r"/vendasdireta")
    conferir(direta, r"(?i)venda direta")
    out = {s.url(u): {"venda_direta": True} for u in re.findall(r'href="([^"]*/leilao/lote/\d+)"', direta)}
    for u in dict.fromkeys(re.findall(r'href="([^"]*/leilao/\d+)"', agenda)):
        for pagina in range(1, 200):
            time.sleep(PAUSA)
            h = s.get(u, {"page": pagina})
            conferir(h, "LOTES DO LEILÃO")
            for link, titulo in re.findall(r'(?s)<div class="leilao_titulo">\s*<a href="([^"]*/leilao/lote/\d+)">(.*?)</a>', h):
                out.setdefault(s.url(link), {"titulo": txt(titulo)})
            ate, total = re.search(r"(\d+) de (\d+) Lotes", h).groups() if re.search(r"(\d+) de (\d+) Lotes", h) else (0, 0)
            if int(ate) >= int(total):
                break
    return out or None


def freire_ler(h: str, url: str, item: dict, orig: str) -> dict:
    j, x = {k: v for k, v in atributo_json(h, "data-lote").items() if k in FREIRE_LOTE}, atributo_json(h, "data-leilao")
    descricao = "\n".join(t for t in (linhas(j.get("descricao")), linhas(j.get("informacoes_complementares")), linhas(j.get("observacoes"))) if t)
    tipo = acha(r"Leilão (Extra-?Judicial|Judicial)", txt(h))
    avaliacao, minimo = num_br(j.get("valor_avaliacao")) or None, num_br(j.get("valor_lance_minimo")) or None
    direta = bool(item.get("venda_direta") or j.get("venda_direta"))
    taxas = [f"{n}: {j[k]}%" for n, k in (("Comissão do leiloeiro", "porcentagem_leiloeiro"), ("Taxa administrativa", "taxa_administrativa")) if num_br(j.get(k))]
    cidade, uf = cidade_uf(txt(descricao))
    editais = [a for a in json.loads(x.get("arquivo_edital") or "[]") if a.get("download_link")]
    return {                                             # 1ª praça pela avaliação, 2ª pelo lance mínimo (conta da tela do site)
        "lote_id": str(j["id"]), "leilao_id": str(j["leilao"]), "numero_lote": j.get("lote"), "titulo": item.get("titulo") or j.get("nome"), "leilao_titulo": x.get("titulo"),
        "url_leilao": f"{orig}/leilao/{j['leilao']}", "modalidade": "Venda Direta" if direta else tipo, "venda_direta": direta,
        "judicial": None if not tipo else not tipo.lower().startswith("extra"), "status_lote": j.get("situacao_situacao"),
        "descricao": descricao or None, "cidade": cidade, "uf": uf, "processo": acha(f"({PROCESSO})", descricao),
        "valor_avaliacao": avaliacao, "incremento": num_br(j.get("valor_incremento_minimo")) or None, "maior_lance": num_br(j.get("valor_lance")) or None,
        "observacao": " | ".join(taxas) or None, **pracas({1: data_utc(x.get("data_leilao")), 2: data_utc(x.get("data_segunda_praca"))}, {1: avaliacao, 2: minimo}),
        **colunas_documentos([("Edital " + (a.get("original_name") or ""), f"{orig}/storage/{a['download_link']}") for a in editais]),
        **colunas_fotos([f"{orig}/storage/{f}" for f in json.loads(j.get("midia") or "[]")], orig), "_json": j, "_pagina": f"<p>{html_lib.escape(descricao)}</p>"}


# --- leiloesbrasilto.com.br --------------------------------------------------------------
# /leiloes -> /leilao/N (bens separados por tipo: "Imóveis", "Veículos"...) -> /bem/N. Leilão terminado = "FINALIZADO".

def brasilto_bens(s: Sessao, link: str) -> dict:
    h = sem_codigo(s.get(link))
    t = txt(h)
    comum = {"leilao": link.rsplit("/", 1)[-1], "leilao_titulo": txt(acha(r'(?s)<th colspan="2"><h1>(.*?)</h1>', h)), "data": data_br(acha(r"DATA / HORA: (\d{2}/\d{2}/\d{4} \d{2}:\d{2})", t)),
             "comitente": acha(r"COMITENTE: (.+?) LOCAL", t), "edital": acha(r'href="(/edital/\d+)"', h), "situacao": acha(r"DATA / HORA: [\d/: ]+ - (\w+)", t)}
    imoveis = acha(r'(?s)<strong>Im[óo]veis</strong>(.*?)(?=<td style="border: none;"><strong>|$)', h) or ""
    return {s.url(f"/bem/{n}"): {"titulo": re.sub(r"^\d+\. ", "", txt(titulo)), "_fotos": f"/bem_galeria/{n}", **comum}
            for n, titulo in re.findall(r"(?s)javascript:bem\((\d+)\)[^>]*>(.*?)</a>", imoveis)}


def brasilto_listar(s: Sessao) -> dict | None:
    agenda = s.get("/leiloes")
    conferir(agenda, "leiloes-grade")
    out = {}
    for b in re.findall(r"(?s)<li>\s*<div>(.*?)</li>", agenda.split("leiloes-grade", 1)[-1]):
        link = acha(r'href="(/leilao/\d+)"', b)
        if link and not re.search("(?i)finalizado", b):
            time.sleep(PAUSA)
            out.update(brasilto_bens(s, link))
    return out or None


def brasilto_ler(h: str, url: str, item: dict, orig: str) -> dict:
    ficha = {txt(a).rstrip(":"): b for a, b in re.findall(r"(?s)<td[^>]*>([^<]+:)</td>\s*<td>(.*?)</td>", h)}
    def valor(*nomes: str) -> float | None:
        return next((num_br(acha(r"([\d.]+,\d{2})", txt(ficha[n]))) for n in nomes if n in ficha), None)
    descricao, fotos = linhas(ficha.get("Descrição")) or "", item.pop("fotos_html", None) or ""
    processo, local = acha(f"({PROCESSO})", descricao), re.search(r"([^,–-]+?)\s*[/-]\s*([A-Z]{2})$", item["titulo"])
    direta = "direta" in (item["leilao_titulo"] or "").lower()
    partes = dict(re.findall(r"(?m)^(DEPRECANTE|EXEQUENTE|DEPRECADO|EXECUTADO|RECLAMANTE|RECLAMADO): (.+(?:\n(?!ART|[A-Z]+:).+)?)", descricao))
    parte = lambda *nomes: next((partes[k].replace("\n", " ") for k in nomes if k in partes), None)
    return {
        "lote_id": url.rsplit("/", 1)[-1], "leilao_id": item["leilao"], "url_leilao": f"{orig}/leilao/{item['leilao']}", "leilao_titulo": item["leilao_titulo"], "comitente": item["comitente"],
        "titulo": titulo_de_imovel(item["titulo"][:300]), "descricao": f"{item['titulo']}\n{descricao}".strip(), "endereco": txt(ficha.get("Endereço")) or None,
        "cidade": local.group(1).strip().title() if local else None, "uf": local.group(2) if local else None, "processo": processo, "vara": acha(r"(?i)(\d+ª vara [^\n]+)", descricao),
        "judicial": True if processo or "Tribunal" in (item["comitente"] or "") else None, "modalidade": "Venda Direta" if direta else "Judicial" if processo else None, "venda_direta": direta,
        "exequente": parte("EXEQUENTE", "DEPRECANTE", "RECLAMANTE"), "executado": parte("EXECUTADO", "DEPRECADO", "RECLAMADO"),
        "valor_avaliacao": valor("Valor Avaliado"), **pracas({1: item["data"]}, {1: valor("Lançe Inicial", "Lance Inicial")}),
        "url_edital": f"{orig}{item['edital']}" if item.get("edital") else None,
        **colunas_fotos([u for u in re.findall(r'(?i)(?:href|src)="([^"]+\.(?:jpe?g|png))"', fotos) if "/ico/" not in u], orig)}


# --- loteleiloes, maleiloesro, saleiloes e superdiasleiloes (mesmo sistema, /site/) -------
# A página do leilão já traz cada lote inteiro (a janela do lote só repete). A categoria diz o que é imóvel.

BUSCA_IVAN = ("/site/index.php?pg=busca_rs&pagina_busca={}&leilao_busca={}&subs_busca=&fav_busca=&ml_busca=ml_busca&vd_busca="
              "&uf_busca=&leilaoini_busca=s&busca_new=")


def ivan_lotes(s: Sessao, n: str) -> dict:
    out, vistos = {}, set()
    for pagina in range(60):
        time.sleep(PAUSA)
        h = s.get(BUSCA_IVAN.format(pagina, n))
        total = acha(r"Há\s*<strong>(\d+)</strong>", h)
        if total is None:
            if "Status do leil" in h and "divLoteNew_" not in h:
                break                                    # leilão sem lote nenhum (ex.: suspenso)
            raise RuntimeError(f"leilão {n} sem a lista de lotes: o site pode ter mudado")
        blocos = dict(re.findall(rf'(?s)id="divLoteNew_{n}_(\w+)"(.*?)(?=id="divLoteNew_|name="lista_lotes"|$)', h))
        if not set(blocos) - vistos:
            break
        for numero, b in blocos.items():
            if numero not in vistos and re.search(r"(?i)<b>Categoria</b>:\s*im[óo]ve", b):
                resumo = txt(acha(r'(?s)<div class="leilao_loteresumo"\s*>(.*?)</div>', b))
                out[s.url(f"/site/index.php?pg=leilao_lote&rsm=1&idleilao={n}&lote={numero}")] = {
                    "titulo": titulo_de_imovel(resumo[:150]), "situacao": txt(acha(r'(?s)id="RecStatusTxt_\d+"[^>]*>(.*?)</span>', b)), "_pedir": BUSCA_IVAN.format(pagina, n)}
        vistos |= set(blocos)
        if len(vistos) >= int(total):
            break
    return out


def ivan_listar(s: Sessao) -> dict | None:
    inicial = s.get("/site/")
    conferir(inicial, "tituloHomeAb")
    abertos = acha(r'(?s)id="tituloHomeAb"(.*?)(?=Leilões encerrados|$)', inicial) or ""
    out = {}
    for n in dict.fromkeys(re.findall(r"detalhesLeilao\((\d+)\)", abertos)):
        out.update(ivan_lotes(s, n))
    return out or None


def ivan_ler(h: str, url: str, item: dict, orig: str) -> dict:
    n, numero = re.search(r"idleilao=(\d+)&lote=(\w+)", url).groups()
    b = "<div " + (acha(rf'(?s)id="divLoteNew_{n}_{numero}"(.*?)(?=id="divLoteNew_|name="lista_lotes"|$)', h) or "")
    t, topo = txt(b), txt(h.split("Relação de Lotes do Leilão")[0])
    descricao = linhas(acha(r'(?s)<div class="leilao_loteresumo"\s*>(.*?)</div>', b))
    local = re.search(r"Localização: ?:\s*(.*?)\s*/\s*([^/]+?)\s*/\s*([A-Z]{2}) Leiloeiro", t)
    nome, valor, sem_lance = acha(r"Leilão: (.+?) Tipo de leilão", t), num_br(acha(r'(?s)id="RecProxLance_\d+"[^>]*>\s*([\d.]+,\d{2})', b)), "Sem licitante" in t
    direta = bool(re.search(r"(?i)venda direta", nome or ""))
    tipo = "Venda Direta" if direta else "Extrajudicial" if re.search(r"(?i)extra.?judicial", nome or "") else "Judicial" if re.search(r"(?i)judicial", nome or "") else None
    fotos = [f"{orig}/site/{u.replace('/mini_', '/')}" for u in re.findall(r'src="(fotos/lotes/[^"]+)"', b)]
    return {
        "lote_id": f"{n}-{numero}", "leilao_id": n, "numero_lote": numero, "url_leilao": orig + BUSCA_IVAN.format(0, n), "leilao_titulo": nome, "titulo": item["titulo"],
        "tipo_imovel": acha(r"Categoria ?: [^/]+/ (.+?) Localização", t), "descricao": descricao, "endereco": local.group(1) or None if local else None,
        "cidade": local.group(2).title() if local else None, "uf": local.group(3) if local else None, "status_leilao": acha(r"Status do leilão: (\w+)", topo),
        "modalidade": tipo, "judicial": {"Judicial": True, "Extrajudicial": False}.get(tipo), "venda_direta": direta, "processo": acha(f"({PROCESSO})", descricao),
        "maior_lance": None if sem_lance else valor, "observacao": acha(r"\+ ([\d,.]+% comiss .+? taxas)", t),
        **pracas({1: data_escrita(acha(r"Encerramento: (.{10,25})", t))}, {1: valor if sem_lance else None}), **colunas_fotos(fotos, orig),
        "_pagina": f"<p>{html_lib.escape(nome or '')}</p><p>{html_lib.escape(descricao or '')}</p>"}


# --- alanleiloeiro.lel.br ----------------------------------------------------------------
# Em 14/12/2026, só imóveis do Comprei (PGFN), na categoria BENS IMÓVEIS.

def alan_listar(s: Sessao) -> dict | None:
    inicial = s.get("/browse.php?id=0")
    conferir(inicial, r"browse\.php\?id=\d+")
    conferir(txt(inicial), r"Total dos items|Todos os itens|Página \d+ d|Nenhum item encontrado")
    return {s.url(u): {} for u in re.findall(r'href="(item\.php\?id=\d+)"', inicial)} or None


def alan_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    t = txt(h)
    categorias = " ".join(re.findall(r"(?:Categoria do artigo|Segunda categoria): (.+?)(?= Segunda categoria| Inicio |$)", t))
    descricao = linhas(acha(r"(?s)name=description></a>.*?</h3>\s*</div>\s*<div class=panel-body>(.*?)</div>", h))
    nome = acha(r"Leilão ID: \d+ Este item foi visualizado \d+ Vezes (.+?) Tipo de leilão", t) or ""
    if not re.search(r"(?i)im[óo]ve", categorias) and not texto_de_imovel(nome, descricao):
        return None
    endereco = next((x for x in (descricao or "").split("\n") if re.search(r"(?i)^(?:r\.|rua|av\.?|avenida|travessa|estrada|rodovia|pra[çc]a|alameda)\s", x)), None)
    local = re.search(r"([^\n/,-]+?)\s*/\s*([A-Z]{2})$", descricao or "", re.M)
    comprei = acha(r"(https://comprei\.pgfn\.gov\.br/\S+)", descricao)
    inicial, n = num_br(acha(r"Iniciando as Ofertas: BRL ([\d.]+,\d{2})", t)), inteiro(acha(r"# Dos lances: (\d+)", t))
    return {
        "lote_id": acha(r"id=(\d+)", url), "titulo": titulo_de_imovel(" - ".join(x for x in (nome, (endereco or "")[:120]) if x)), "descricao": descricao, "endereco": endereco,
        "cidade": local.group(1).strip() if local else None, "uf": local.group(2) if local else None,
        "modalidade": "Comprei" if comprei or "COMPREI" in nome else None, "comitente": "PGFN" if comprei else None, "observacao": comprei and f"Anúncio de origem: {comprei}",
        "processo": acha(r"(?i)processo\s+(\d[\d.-]{10,})", descricao), "_matricula": acha(r"(?i)matr[íi]cula do bem\s+(\d[\d.]*)", descricao), "qtd_lances": n,
        "maior_lance": num_br(acha(r"Oferta atual: BRL ([\d.]+,\d{2})", t)) if n else None,
        **pracas({1: data_escrita(acha(r"Iniciar Leilão: (.{10,25})", t))}, {1: inicial}, {1: data_escrita(acha(r"Finalizar Leilão: (.{10,25})", t))}),
        **colunas_fotos([u for u in re.findall(r'(?i)"(uploaded/\d+/[^"]+\.(?:jpe?g|png|webp))"', h)], orig), "_pagina": f"<p>{html_lib.escape(descricao or '')}</p>"}


# --- fauthleiloes.com.br, luizcampolina.com.br e ghisimachadoleiloes.com.br --------------
# Lojas WooCommerce: a lista pública da loja (wc/store) traz os leilões em JSON, inclusive os que já passaram.

WOO_LOTE = ("id", "name", "short_description", "description", "prices", "price_html", "categories", "images")


def woo_listar(s: Sessao) -> dict | None:
    out = {}
    for pagina in range(1, 60):
        params = {"per_page": 100, "page": pagina, "orderby": "date", "order": "desc"}
        lista = json.loads(s.get("/wp-json/wc/store/v1/products", params) or "null")
        if lista is None:                                # versões do WooCommerce sem o "/v1" no caminho
            lista = json.loads(s.get("/wp-json/wc/store/products", params) or "null")
        if not isinstance(lista, list):
            raise RuntimeError("a lista da loja não respondeu como antes: o site pode ter mudado")
        for x in lista:
            rotulo = " ".join([txt(x.get("price_html")), (x.get("add_to_cart") or {}).get("text") or "", *(c["name"] for c in x.get("categories") or [])])
            if not re.search(r"(?i)expirad|finalizad|vencedor|realizad", rotulo) and not rotulo_saiu(txt(x["name"])):
                out[x["permalink"]] = {"titulo": txt(x["name"]), "lote": {k: x.get(k) for k in WOO_LOTE}}
        time.sleep(PAUSA)
        if len(lista) < 100:
            break
    return out or None


def woo_ler(h: str, url: str, item: dict, orig: str) -> dict:
    j = item["lote"]
    curta, longa = linhas(j.get("short_description")) or "", linhas(j.get("description")) or ""
    descricao = longa if curta[:80] in longa else f"{curta}\n{longa}"
    t = re.sub(r"\s+", " ", descricao)
    processo, (cidade, uf) = acha(f"({PROCESSO})", t), cidade_uf(item["titulo"])
    direta = bool(re.search(r"(?i)venda direta", f"{item['titulo']} {t[:300]}"))
    tipo = "Venda Direta" if direta else "Extrajudicial" if re.search(r"(?i)leil[ãa]o extra.?judicial", t) else "Judicial" if processo else None
    valores, preco = valores_das_pracas(t), int((j.get("prices") or {}).get("price") or 0) / 100
    return {
        "lote_id": str(j["id"]), "descricao": descricao, "cidade": cidade, "uf": uf, "processo": processo, "modalidade": tipo, "venda_direta": direta,
        "judicial": True if processo else False if tipo == "Extrajudicial" else None, "exequente": acha(r"(?i)\bexequente: (.+)", descricao), "executado": acha(r"(?i)\bexecutad[oa]s?: (.+)", descricao),
        **pracas(datas_das_pracas(t), valores or ({1: preco} if preco else {})), **colunas_documentos(links_de_arquivo(f"{j.get('short_description')} {j.get('description')}", orig)),
        **colunas_fotos([i["src"] for i in j.get("images") or []], orig), "_pagina": f"<p>{html_lib.escape(descricao)}</p>"}


# --- lancemaiorleiloes.com.br ------------------------------------------------------------
# O menu tem uma categoria só de imóveis.

def lancemaior_listar(s: Sessao) -> dict | None:
    categoria = acha(r'href="(/categorias/imoveis/[^"]+)"', s.get("/pesquisar-lotes"))
    if not categoria:
        raise RuntimeError("categoria de imóveis não encontrada no menu: o site pode ter mudado")
    h = s.get(categoria)
    out = {s.url(u.split("#")[0].rstrip("/")): {} for u in re.findall(r'href="(/lotes/[^"]+)"', h)}
    if not out:
        conferir(txt(h), r"(?i)n[ãa]o existem? (?:lotes?|leil[õo]es) dispon")
    return out or None


def lancemaior_ler(h: str, url: str, item: dict, orig: str) -> dict:
    antes, _, corpo = h.partition('itemprop="name"')
    topo, t = txt(antes + ">"), txt("<a " + corpo)
    titulo, descricao = txt(acha(r"(?s)^>(.*?)</h2>", corpo)), acha(r"Descrição: (.+?) (?:Indisponível|Compartilhe este lote)", t) or ""
    datas = [data_br(d) for d in re.findall(r"\d{2}/\d{2}/\d{4} \d{2}:\d{2}", acha(r"Abertura Fechamento Lance Inicial (.{0,60})", topo) or "")]
    processo, (cidade, uf) = acha(f"({PROCESSO})", descricao), cidade_uf(f"{titulo}. {descricao}")
    valor = lambda rotulo: num_br(acha(rf"{rotulo} ([\d.]+,\d{{2}})", t))
    return {
        "lote_id": acha(r"Lote ID: (\d+)", topo), "leilao_id": acha(r"Leilão ID: ?(\d+) Lote ID", topo), "leilao_titulo": acha(r"Lote ID: \d+ (.+?) Modalidade", topo), "numero_lote": acha(r" Lote (\w+) Compartilhe", t),
        "titulo": titulo, "status_lote": acha(r"Next (\w+) Status", t), "descricao": descricao or None, "cidade": cidade, "uf": uf, "processo": processo,
        "judicial": True if processo else None, "modalidade": "Judicial" if processo else None,
        "valor_avaliacao": valor("Avaliação"), "incremento": valor("Incremento"), "maior_lance": valor("Maior Lance"),
        **pracas({1: datas[0]} if datas else {}, {1: valor("Lance Inicial")}, {1: datas[-1]} if datas else {}),
        **colunas_documentos(documentos(h, orig, r"(?i)^edital")), **colunas_fotos(re.findall(r'href="(/leiloes/lotes/imagens/[^"]+)"', h), orig),
        "_pagina": f"<h2>{html_lib.escape(titulo)}</h2><p>{html_lib.escape(descricao)}</p>"}


# --- coliseumleiloes.com.br --------------------------------------------------------------
# O filtro "Imóveis" da agenda não filtra nada: quem diz o que é cada leilão é o título do cartão. Os lotes vêm em JSON;
# do histórico de lances (que traz apelidos) só fica a quantidade.

SO_MOVEIS = re.compile(r"(?i)^(?:ve[íi]culos?|equipamentos?|motos?|sucatas?|materiais)(?:(?:,| e) (?:ve[íi]culos?|equipamentos?|motos?|sucatas?|materiais))*$")
COLISEUM_LOTE = ("id", "nlote", "marcaModelo", "observacao", "comitente", "lance", "incremento", "estadoBem", "situacaoLote", "descricao", "dataHora", "local")


def coliseum_lotes(s: Sessao, n: str, nome: str) -> dict:
    out = {}
    for pagina in range(1, 60):
        time.sleep(PAUSA)
        r = json.loads(s.post("/site/buscarLotes.php", {"idLeilao": n, "page": pagina, "idTipo": "", "idSucata": ""}, formulario=True) or "[]")
        novos = 0
        for x in (r[0].get("lote") or []) if r else []:
            url = f"{s.origin}/site/listar-lotes.php?codLeilao={n}&lote={x['id']}"
            if url in out:
                continue
            novos += 1
            time.sleep(PAUSA)
            ficha, fotos, historico = json.loads(s.post("/site/detalheLote.php", {"idLote": x["id"]}, formulario=True))[:3]
            j = {k: ficha["lote"].get(k) for k in COLISEUM_LOTE}
            titulo = " ".join(y for y in (txt(j["descricao"]).strip(" /"), txt(j["observacao"])) if y)
            out[url] = {"titulo": titulo[:150], "leilao": n, "leilao_titulo": nome, "fotos": [f["url"] for f in fotos["fotos"] if f.get("url")],
                        "lances": len(historico["historico"]), "_pedir": f"/site/listar-lotes.php?codLeilao={n}", "lote": j}
        if not novos:
            break
    return {u: i for u, i in out.items() if not titulo_de_nao_imovel(i["titulo"])}


def coliseum_listar(s: Sessao) -> dict | None:
    agenda = s.get("/site/agenda-leiloes.php")
    conferir(agenda, "(?i)agenda de leil")
    out = {}
    for antes, n in re.findall(r"(?s)(.*?)listar-lotes\.php\?codLeilao=(\d+)", agenda):
        nome = (re.findall(r"\d{2}/\d{2}/\d{4} \d{2}:\d{2} (.+?) Local:", txt(antes[-4000:])) or [""])[-1]
        if not SO_MOVEIS.search(nome):
            out.update(coliseum_lotes(s, n, nome))
    return out or None


def coliseum_ler(h: str, url: str, item: dict, orig: str) -> dict:
    j = item["lote"]
    descricao = "\n".join(x for x in (txt(j.get("descricao")).strip(" /"), linhas(j.get("observacao"))) if x)
    (cidade, uf), valor = cidade_uf(descricao), num_br(j.get("lance")) or None
    return {
        "lote_id": j["id"], "leilao_id": item["leilao"], "numero_lote": j.get("nlote"), "leilao_titulo": item["leilao_titulo"], "descricao": descricao, "comitente": j.get("comitente"),
        "endereco": j.get("local"), "cidade": cidade, "uf": uf, "processo": acha(f"({PROCESSO})", descricao), "incremento": num_br(j.get("incremento")) or None,
        "qtd_lances": item["lances"], "maior_lance": valor if item["lances"] else None, **pracas({1: data_br(j.get("dataHora"))}, {1: None if item["lances"] else valor}),
        **colunas_fotos([f"{orig}/{u.removeprefix('../')}" for u in item["fotos"]], orig), "_pagina": f"<p>{html_lib.escape(descricao)}</p>"}


# --- murilochaves.com.br -----------------------------------------------------------------
# Página inicial -> Lotes.aspx?Leilao=<id> (30 por página; as outras vêm reenviando o formulário da página, como o botão
# dela faz) -> LoteMC.aspx?LoteId=<id>. O lote traz a categoria antes da situação: "DIVERSOS - LIBERADO PARA LANCE".

def murilo_listar(s: Sessao) -> dict | None:
    inicial = s.get("/default.aspx")
    conferir(inicial, "Agenda:")
    out = {}
    for leilao in dict.fromkeys(re.findall(r"Lotes\.aspx\?Leilao=([\w-]+)", inicial)):
        u = f"/Lotes.aspx?Leilao={leilao}"
        h, pagina = s.get(u), 1
        conferir(h, "RadGrid1")
        topo = txt(sem_codigo(h)).split("Legenda:")[-1]
        comum = {"leilao": leilao, "data": data_br(acha(r"(\d{2}/\d{2}/\d{4} \d{2}:\d{2})", topo)), "leilao_titulo": acha(r"\d{2}:\d{2} (.+?) (?:BAIXE|Lote descri)", topo)}
        while True:
            for b in re.split(r"(?=<div id=\"ctl00_ContentPlaceHolder1_RadGrid1_ctl00_ctl\d+_item)", h)[1:]:
                def campo(nome: str) -> str:
                    return txt(acha(rf'(?s)_{nome}"[^>]*>(.*?)</p>', b))
                categoria, _, situacao = campo("titulolote").partition(" - ")
                lote = acha(r"LoteId=([\w-]+)", b)
                if lote and (re.search(r"(?i)im[óo]ve(?:l|is)\b", categoria) or texto_de_imovel(campo("descricao"))):
                    out[s.url(f"/LoteMC.aspx?LoteId={lote}&Leilao={leilao}")] = {
                        "titulo": titulo_de_imovel(re.sub(r"^\([\d,]+ \w+\) ", "", campo("descricao"))[:150]), "situacao": situacao or None, "categoria": categoria, "numero": campo("divlote"), **comum}
            pagina += 1
            alvo = acha(rf'PostBackOptions\(&quot;([^&]+)&quot;[^>]*>{pagina}</a>', h)
            if not alvo or pagina > 60:
                break
            dados = {html_lib.unescape(acha(r'name="([^"]+)"', x)): html_lib.unescape(acha(r'value="([^"]*)"', x) or "") for x in re.findall(r'<input[^>]*type="hidden"[^>]*>', h)}
            time.sleep(PAUSA)
            h = s.post(u, {**dados, "__EVENTTARGET": html_lib.unescape(alvo)}, formulario=True)
    return out or None


def murilo_ler(h: str, url: str, item: dict, orig: str) -> dict:
    t = txt(h)
    ficha = {txt(a).rstrip(":"): linhas(b) for a, b in re.findall(r'(?s)<a class="Titulo">(.*?)</a><br />\s*<a class="Descricao">(.*?)</a>', h)}
    descricao = re.sub(r"^\([\d,]+ \w+\) ", "", ficha.get("Descrição do Lote") or "")
    tecnica, visita = ficha.get("Especificações Técnicas"), ficha.get("Local de Visita")
    valor = lambda rotulo: num_br(acha(rf"{rotulo}: ?R\$ ?([\d.]+,\d{{2}})", t)) or None
    (cidade, uf), lances = cidade_uf(f"{descricao} {visita or ''}"), num_br(acha(r"Lance ([\d.]+,\d{2}) Atual ganhador", t)) or None
    return {
        "lote_id": acha(r"LoteId=([\w-]+)", url), "leilao_id": item["leilao"], "url_leilao": f"{orig}/Lotes.aspx?Leilao={item['leilao']}", "numero_lote": item["numero"], "leilao_titulo": item["leilao_titulo"],
        "descricao": "\n".join(x for x in (descricao, tecnica) if x), "endereco": visita, "cidade": cidade, "uf": uf, "processo": acha(f"({PROCESSO})", descricao), "incremento": valor("Incremento"),
        "maior_lance": lances, **pracas({1: item["data"]}, {1: valor("Lance Inicial")}),
        **colunas_fotos(re.findall(r'(?i)(?:src|href)="(https://admin\.murilochaves\.com\.br/Uploads/[^"]+\.(?:jpe?g|png))"', h), orig), "_pagina": f"<p>{html_lib.escape(descricao)}</p>"}


# --- barrosleiloes.com.br (plataforma Doulhe) --------------------------------------------
# /lotes?tipo=IMOVEL -> /lote/<id>. Escrito com um lote de material: ainda não houve imóvel no site para conferir.

def barros_listar(s: Sessao) -> dict | None:
    h = s.get("/lotes", {"tipo": "IMOVEL"})
    conferir(h, "lotes? encontrados?")
    out = {}
    for u, b in re.findall(r'(?s)<a class="lot-card" href="(/lote/\w+)">(.*?)</a>', h):
        tipo, _, local = txt(acha(r'(?s)lot-card__eyebrow">(.*?)</span>', b)).partition(" · ")
        if sem_acento(tipo).lower().startswith("imove"):
            out[s.url(u)] = {"titulo": titulo_de_imovel(txt(acha(r"(?s)<h3[^>]*>(.*?)</h3>", b))), "local": local or None}
    total = int(acha(r"(\d+) lotes? encontrados?", txt(h)) or 0)
    if total != len(out):
        raise RuntimeError(f"o site diz {total} imóveis e a lista trouxe {len(out)}: o leitor precisa ser revisto")
    return out or None


def barros_ler(h: str, url: str, item: dict, orig: str) -> dict:
    corpo = h.split('class="lot-tag"', 1)[-1].split("<footer")[0]
    t = txt("<a " + corpo)
    ficha = [(txt(a), linhas(b)) for a, b in re.findall(r'(?s)<th scope="row">(.*?)</th>\s*<td>(.*?)</td>', corpo)]
    valores = dict(ficha)
    valor = lambda rotulo: num_br(next((acha(r"([\d.]+,\d{2})", v) for k, v in valores.items() if re.search(rotulo, k, re.I)), None))
    descricao = "\n".join(f"{k}: {v}" for k, v in ficha if "R$" not in v and k != "Comissão")
    cabeca = re.search(r"(\S+/\d{4}) · (.+?) · (\d{2}/\d{2}/\d{4}, \d{2}:\d{2})", t)
    cidade, uf = cidade_uf(re.sub(r" - [A-Z]{2}(?=/[A-Z]{2}$)", "", item.get("local") or ""))
    tipo = acha(r"Leilão ((?:extra)?judicial)", t)
    return {
        "lote_id": url.rsplit("/", 1)[-1], "numero_lote": acha(r"LOTE (\w+)", t), "leilao_codigo": cabeca and cabeca.group(1), "leilao_titulo": cabeca and cabeca.group(2),
        "status_lote": txt(acha(r'(?s)result__label">.*?<span class="pill[^"]*">(.*?)</span>', corpo)) or None, "modalidade": tipo and tipo.capitalize(), "judicial": tipo == "judicial" if tipo else None,
        "descricao": descricao or None, "cidade": cidade, "uf": uf, "processo": acha(f"({PROCESSO})", descricao),
        "valor_avaliacao": valor("avalia"), "incremento": valor("^incremento"), "maior_lance": valor("maior lance|lance atual"),
        **pracas({1: data_br(cabeca.group(3).replace(",", "")) if cabeca else None}, {1: valor("^lance inicial")}),
        "url_edital": acha(r'(?s)href="([^"]+\.pdf)"[^>]*>\s*Abrir edital', corpo),
        **colunas_fotos(list(dict.fromkeys(re.findall(r'src="(https://files\.doulhe\.com\.br/[^"]+)"', corpo))), orig), "_pagina": f"<p>{html_lib.escape(t)}</p>"}


# --- batistaleiloes.com.br ---------------------------------------------------------------
# Site em Firebase. O índice público "catalogIndex" lista todos os lotes (categoria, praças, cidade); a ficha do lote
# fica fechada, mas a do leilão é pública e traz a descrição, o processo, a vara e o edital (um lote por leilão).
# A chave e o projeto são os que o próprio site manda ao navegador, lidos do programa dele a cada coleta.

FIRESTORE = "https://firestore.googleapis.com/v1/projects/{}/databases/(default)/documents/{}"
BATISTA_ABERTO = ("scheduled", "open", "live")
_SO_DO_SITE = ("updatedBy", "updatedByEmail", "participationProtocol")      # quem editou a ficha: não vai para a base


def firestore(v):
    """Valor no formato do Firestore ({"stringValue": ...}) -> valor comum do Python."""
    if not isinstance(v, dict):
        return v
    if "mapValue" in v:
        return {k: firestore(x) for k, x in (v["mapValue"].get("fields") or {}).items()}
    if "arrayValue" in v:
        return [firestore(x) for x in v["arrayValue"].get("values") or []]
    if "fields" in v:
        return {k: firestore(x) for k, x in v["fields"].items()}
    tipo, valor = next(iter(v.items()), (None, None))
    return int(valor) if tipo == "integerValue" else None if tipo == "nullValue" else valor


def batista_listar(s: Sessao) -> dict | None:
    js = acha(r'src="(/assets/index-[\w-]+\.js)"', s.get("/"))
    codigo = s.get(js) if js else ""
    chave, projeto = acha(r'apiKey:"(AIza[\w-]+)"', codigo), acha(r'projectId:"([\w-]+)"', codigo)
    if not (chave and projeto):
        raise RuntimeError("chave do site não encontrada: o site pode ter mudado")
    indice = json.loads(s.get(FIRESTORE.format(projeto, "catalogIndex"), {"key": chave, "pageSize": 300}) or "{}")
    if "documents" not in indice:
        raise RuntimeError("índice de lotes não encontrado: o site pode ter mudado")
    out = {}
    for doc in indice["documents"]:
        for lote in (firestore(doc).get("lots") or {}).values():
            if lote.get("status") not in BATISTA_ABERTO:
                continue
            if lote.get("category") != "Imóveis" and not texto_de_imovel(lote.get("title"), lote.get("snippet")):
                continue
            out[s.url(f"/lotes/{lote['id']}")] = {
                "titulo": lote.get("title"), "situacao": lote.get("status"), "_lote": lote,
                "_pedir": FIRESTORE.format(projeto, f"auctions/{lote['auctionId']}") + f"?key={chave}"}
    return out or None


def batista_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    lote = item.pop("_lote", None) or {}
    lei = {k: v for k, v in (firestore(json.loads(h or "{}")) or {}).items() if k not in _SO_DO_SITE}
    if not lote or not lei:
        return None
    fases = sorted(lote.get("phases") or [], key=lambda f: f.get("startsAt") or "")
    datas = {n: data_utc(f.get("startsAt")) for n, f in enumerate(fases, 1)}
    fins = {n: data_utc(f.get("endsAt")) for n, f in enumerate(fases, 1)}
    valores = {n: f.get("value") for n, f in enumerate(fases, 1)}
    tipo = (lei.get("type") or lote.get("auctionType") or "").lower()
    docs = [((d.get("title") or d.get("type") or "Documento"), d.get("fileUrl")) for d in lei.get("documents") or [] if d.get("fileUrl")]
    return {
        "lote_id": lote.get("id"), "numero_lote": lote.get("number"), "leilao_id": lei.get("id") or lote.get("auctionId"),
        "url_leilao": f"{orig}/leiloes/{lei.get('id') or lote.get('auctionId')}", "titulo": lote.get("title"),
        "leilao_titulo": lei.get("title"), "descricao": linhas(lei.get("description")) or lote.get("snippet"),
        "modalidade": tipo.capitalize() or None,
        "judicial": True if tipo == "judicial" else False if tipo == "extrajudicial" else None,
        "status_lote": lote.get("status"), "status_leilao": lei.get("status"),
        "cidade": lote.get("city") or lei.get("city"), "uf": lote.get("state") or lei.get("state"),
        "processo": lei.get("processNumber"), "vara": lei.get("courtBranch") or acha(r"(?i)(.*\bvara\b.*)", lei.get("sellerOrCourt")),
        "comitente": lei.get("sellerOrCourt"), "comissao_pct": lei.get("commissionPercent"),
        "condicoes_pagamento": lei.get("paymentTerms"), "qtd_lances": lote.get("bidCount"),
        "maior_lance": lote.get("currentBid"),
        **pracas(datas, valores, fins), **colunas_documentos(docs), "_json": lei,
    }


# --- odarlicanezinleiloes.com.br ---------------------------------------------------------
# Site em Supabase: a tabela pública "auctions" tem um imóvel por linha (sem valores; eles ficam no edital). A situação
# não é atualizada pelo site ("upcoming" depois de encerrar), então vale a data. A chave é a pública do próprio site.

def odarli_listar(s: Sessao) -> dict | None:
    js = acha(r'src="(/assets/index-[\w-]+\.js)"', s.get("/"))
    codigo = s.get(js) if js else ""
    api, chave = acha(r'"(https://[a-z0-9]+\.supabase\.co)"', codigo), acha(r'"(eyJ[\w-]+\.[\w-]+\.[\w-]+)"', codigo)
    if not (api and chave):
        raise RuntimeError("chave do site não encontrada: o site pode ter mudado")
    s.s.headers.update({"apikey": chave, "Authorization": f"Bearer {chave}"})
    hoje = date.today().isoformat()
    out = {}
    for x in json.loads(s.get(f"{api}/rest/v1/auctions", {"select": "*", "order": "start_date.desc"}) or "[]"):
        fim = max(d for d in (x.get("end_date"), x.get("end_date_second"), x.get("start_date_second"), x.get("start_date"), "") if d)
        if fim[:10] >= hoje and x.get("status") not in ("finished", "closed", "cancelled", "sold"):
            out[s.url(f"/leilao/{x['id']}")] = {"titulo": x.get("title"), "situacao": x.get("status"),
                                                "_pedir": f"{api}/rest/v1/auctions?select=*&id=eq.{x['id']}"}
    return out or None


def odarli_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    x = next(iter(json.loads(h or "[]")), None)
    if not x:
        return None
    x = {k: v for k, v in x.items() if not k.startswith("meet_url")}
    datas = {1: data_utc(x.get("start_date")), 2: data_utc(x.get("start_date_second"))}
    fins = {1: data_utc(x.get("end_date")), 2: data_utc(x.get("end_date_second"))}
    processo = x.get("edital_number") or acha(PROCESSO, x.get("observations"))
    docs = [(d.get("name") or "Documento", d.get("url")) for d in x.get("attachments") or [] if d.get("url")]
    return {
        "lote_id": str(x["id"]), "titulo": " - ".join(t for t in (x.get("title"), x.get("subtitle")) if t),
        "descricao": x.get("description"), "observacao": x.get("observations"), "status_lote": x.get("status"),
        "processo": processo, "judicial": True if processo else None, "visitas": x.get("view_count"),
        **pracas(datas, None, fins), **colunas_documentos(docs), **colunas_fotos(x.get("images") or [], orig),
        "_json": x,
    }


# --- LeilãoWeb (fernandafreireleiloes.com.br; lorranaleiloes e ruamgotardoleiloes mostram o catálogo da Nova Serrana) --
# Aplicativo que lê uma API com um "token de visitante": o site pede o token com o client_id e o client_secret públicos
# que estão no próprio programa dele (/js/app.*.js), e o endereço da API está no programa ou em /runtime-config.js.

LEILAOWEB_FIM = ("encerrado", "cancelado", "sustado", "suspenso", "finalizado", "vendido", "arrematado")
_CAT_IMOVEL = r"(?i)im[óo]ve|casa|apartament|terreno|sala|loja|galp|pr[ée]dio|ch[áa]cara|s[íi]tio|fazenda|[áa]rea|rural|urbano|box|garage"


def leilaoweb_listar(s: Sessao) -> dict | None:
    h = s.get("/")
    codigo = "".join(s.get(u) for u in dict.fromkeys(re.findall(r'src="(/(?:js/app\.[\w.]+\.js|runtime-config\.js))"', h)))
    api = acha(r"WEB_API_URL:\s*'(https://[^']+?)/?'", codigo) or acha(r'"(https://api\.[\w.-]+?)/?"', codigo)
    ident = acha(r"WEB_IDENTITY_URL:\s*'(https://[^']+?)/?'", codigo) or acha(r'"(https://id\.[\w.-]+?)/?"', codigo)
    cliente, segredo = acha(r'"client_id","([^"]+)"', codigo), acha(r'"client_secret","([^"]+)"', codigo)
    if not (api and ident and cliente and segredo):
        raise RuntimeError("endereço ou chave da API não encontrados: o site pode ter mudado")
    token = json.loads(s.post(f"{ident}/connect/token", {"client_id": cliente, "client_secret": segredo,
                                                          "grant_type": "client_credentials"}, formulario=True))
    s.s.headers["Authorization"] = f"Bearer {token['access_token']}"
    leiloes, n, total = [], 1, 1
    while n <= total:
        j = json.loads(s.get(f"{api}/leilao", {"pageSize": 50, "pageNumber": n}))
        leiloes += j.get("data") or []
        total, n = int(j.get("totalPages") or 0), n + 1
        time.sleep(PAUSA)
    out = {}
    for lei in leiloes:
        if (lei.get("status") or "").lower() in LEILAOWEB_FIM or not lei.get("qtdLotes"):
            continue
        lotes, n, total = [], 1, 1
        while n <= total:
            time.sleep(PAUSA)
            j = json.loads(s.get(f"{api}/lote", {"LeilaoId": lei["id"], "PageSize": 100, "PageNumber": n}))
            lotes += j.get("data") or []
            total, n = int(j.get("totalPages") or 0), n + 1
        imoveis = [x for x in lotes if (x.get("status") or "").lower() not in LEILAOWEB_FIM and (
            re.search(_CAT_IMOVEL, x.get("categoria") or "") or re.search(_CAT_IMOVEL, lei.get("categoria") or ""))]
        if not imoveis:
            continue
        time.sleep(PAUSA)
        detalhe = json.loads(s.get(f"{api}/leilao/{lei['id']}") or "{}")
        detalhe = detalhe.get("data", detalhe) or lei
        for x in imoveis:
            out[s.url(f"/lote/{x['loteId']}")] = {"titulo": linhas(x.get("descricao")), "situacao": x.get("status"),
                                                  "_leilao": detalhe, "_pedir": f"{api}/Lote/{x['loteId']}"}
    return out or None


def leilaoweb_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    j = json.loads(h or "{}")
    j, lei = j.get("data", j) or {}, item.pop("_leilao", None) or {}
    if not j.get("loteId"):
        return None
    j = {k: v for k, v in j.items() if k != "campos"}          # campos "sensíveis" vêm mascarados ("R$ ******")
    lei = {k: v for k, v in lei.items() if k not in ("regrasHabilitacao", "linkYoutube")}
    pr = sorted(lei.get("pracas") or [], key=lambda p: p.get("numeroPraca") or 0)
    datas = {p.get("numeroPraca") or i: data_utc(p.get("dataExecucao")) for i, p in enumerate(pr, 1)}
    valores = {p.get("numeroPraca") or i: p.get("valorLanceInicial") for i, p in enumerate(j.get("pracasValorLanceInicial") or [], 1)}
    if not valores:
        valores = {p.get("numeroPraca") or i: p.get("lanceInicial") for i, p in enumerate(pr, 1)}
    if not datas and lei.get("dataLeilao"):
        datas = {1: data_utc(lei["dataLeilao"])}
    end = ((j.get("local") or {}).get("endereco")) or {}
    rua = ", ".join(str(x) for x in (end.get("logradouro"), end.get("numero"), end.get("complemento"), end.get("bairro")) if x)
    parcela = lei.get("configuracaoParcela") or {}
    tipo = (lei.get("tipo") or "").lower()
    docs = [(a.get("nome") or "Documento", (a.get("arquivo") or {}).get("url")) for a in j.get("anexos") or []]
    docs = [(("Matrícula" if re.search(r"(?i)\brgi\b|matr", n) else n), u) for n, u in docs if u]
    fotos = [(f.get("arquivo") or {}).get("url") for f in j.get("fotos") or []]
    ocupacao = (j.get("tipoLote") or {}).get("descricao")
    return {
        "lote_id": str(j["loteId"]), "numero_lote": str(j.get("numeroLote") or "") or None,
        "leilao_id": str(lei.get("id") or j.get("leilaoId") or "") or None,
        "url_leilao": f"{orig}/lotes/{lei.get('id') or j.get('leilaoId')}",
        "titulo": linhas(j.get("descricao")), "leilao_titulo": lei.get("titulo"),
        "descricao": linhas(j.get("descricaoDetalhada")) or linhas(j.get("observacao")),
        "modalidade": tipo.capitalize() or None,
        "judicial": True if tipo == "judicial" or j.get("judicial") else False if "extra" in tipo else None,
        "status_lote": (j.get("status") or {}).get("descricao") if isinstance(j.get("status"), dict) else j.get("status"),
        "status_leilao": lei.get("status"), "categoria": "Imóveis", "tipo_imovel": (j.get("categoria") or {}).get("descricao")
        if isinstance(j.get("categoria"), dict) else j.get("categoria"),
        "valor_avaliacao": j.get("valorAvaliacao") or None, "incremento": j.get("valorIncremento") or None,
        "processo": (j.get("loteJudicial") or {}).get("numProcesso"),
        "vara": (j.get("loteJudicial") or {}).get("vara") if isinstance((j.get("loteJudicial") or {}).get("vara"), str) else None,
        "comitente": lei.get("nome") if lei.get("nome") and not re.match(r"(?i)comitente \d", lei.get("nome")) else None,
        "comissao_pct": lei.get("comissao") or None,
        "aceita_parcelamento": bool(lei.get("lanceParcelado")) or None,
        "parcelas_max": parcela.get("maximoParcelas"), "entrada_min_pct": parcela.get("minimoEntrada"),
        "endereco": rua or None, "bairro": end.get("bairro"), "cidade": end.get("cidade"), "uf": end.get("estado"),
        "cep": end.get("cep"), "ocupado": False if ocupacao and re.match(r"(?i)desocupad", ocupacao) else
        True if ocupacao and re.match(r"(?i)ocupad", ocupacao) else None, "ocupacao_texto": ocupacao,
        **pracas(datas, valores), **colunas_documentos(docs), **colunas_fotos([f for f in fotos if f], orig),
        "_json": {"lote": j, "leilao": lei},
    }


# --- leiloeiro.lel.br (André Menegat, RS) ------------------------------------------------
# Aplicativo Ionic (/mob/), sem robots.txt. A lista "ListaBens" traz todos os bens à venda (tipoItem IMOVEIS, VEICULOS...) e "GetItem"
# a ficha de cada um. Fotos e editais ficam num S3 público. Não pede chave.

MENEGAT_API = "/app/v1/TLeilao.php?svc="
MENEGAT_S3 = "https://leiloeiro.s3-sa-east-1.amazonaws.com"


def menegat_listar(s: Sessao) -> dict | None:
    j = json.loads(s.get(MENEGAT_API + "ListaBens&") or "{}")
    if not j.get("status"):
        raise RuntimeError("lista de bens não encontrada: o site pode ter mudado")
    # a página do bem só abre por dentro do aplicativo (o link direto dá 404): o link do lote é a ficha que ele lê
    return {s.url(f"{MENEGAT_API}GetItem&id={x['id']}"): {"titulo": x.get("descricao")}
            for x in j.get("itens") or [] if x.get("tipoItem") == "IMOVEIS"} or None


def menegat_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    x = (json.loads(h or "{}") or {}).get("item")
    if not x:
        return None
    tipo = x.get("tipoEdital") or ""
    datas = {n: f"{d}T{x.get('hora') or '00:00'}:00" for n, d in
             enumerate((x.get("data"), x.get("data2"), x.get("data3"), x.get("data4")), 1) if d}
    fim = (x.get("dhEncerramento") or x.get("dhTermino") or "").replace(" ", "T")[:16]
    docs = [("Edital", f"{MENEGAT_S3}/editais/{quote(x['linkPdf'])}")] if x.get("linkPdf") else []
    extra = "\n".join(t for t in (x.get("nomeDepositario"), x.get("enderecoDepositario")) if t)
    return {
        "lote_id": str(x["id"]), "leilao_id": x.get("edital"), "titulo": x.get("descricao"), "url_leilao": f"{orig}/mob/",
        "descricao": "\n".join(t for t in (x.get("descricao"), x.get("observacao")) if t),
        **dict(zip(("cidade", "uf"), menegat_cidade(x.get("descricao")))),    # o site não tem campo de cidade nem de UF
        "modalidade": tipo or None, "judicial": False if "EXTRAJUDICIAL" in tipo else True if "JUDICIAL" in tipo else None,
        "processo": x.get("numeroProcesso") or None, "vara": x.get("vara") or None,
        "exequente": x.get("exequente") if "JUDICIAL" in tipo and "EXTRA" not in tipo else None,
        "executado": x.get("executado") or None,
        "comitente": acha(r"(?i)comitente vendedora?:\s*(.+)", x.get("exequente")),
        "valor_avaliacao": _num_ponto(x.get("avaliacao")),
        "maior_lance": _num_ponto(x.get("ultimoLance")),
        **pracas(datas), "lance_inicial_atual": _num_ponto(x.get("lanceSugerido")),   # o site não diz de que praça é
        "data_encerramento": max([*datas.values(), *([f"{fim}:00"] if fim else [])], default=None),
        "data_publicacao": data_escrita(x.get("dtExpEdital")),
        **colunas_documentos(docs), **colunas_fotos([f"{MENEGAT_S3}/imgEditais/{quote(f)}" for f in x.get("fotos") or []], orig),
        "_texto": extra or None, "_json": x,
    }


def menegat_cidade(t: str | None) -> tuple[str | None, str | None]:
    """'..., bairro Cidade Alta, Bento Gonçalves. Lances...' -> ('Bento Gonçalves', None): a cidade fecha a frase do
    endereço; a UF só vem quando o texto diz ('em Barra Velha/SC.')."""
    m = re.search(r"(?:,|\bem|munic[íi]pio de)\s*([A-ZÀ-Ú][a-zà-ú]+(?:\s+(?:d[aeo]s?|[A-ZÀ-Ú][a-zà-ú]+))*)"
                  r"(?:\s*[-/]\s*([A-Z]{2}))?\s*\.(?:\s|$)", t or "")
    return (m.group(1), m.group(2)) if m else (None, None)


def _num_ponto(v) -> float | None:
    """'26190.00' -> 26190.0."""
    try:
        return float(v) or None
    except (TypeError, ValueError):
        return None


# --- leilaoonline.com.br (na planilha: leilaoonline.net) ---------------------------------
# Mesmo sistema da Rossi Leilões (sites_individuais_3): a página de lote é lida pelo leitor dela, e aqui só se completa o
# que ela não acha neste site (título, cidade, leilão). A categoria Imóveis lista os lotes direto. O robots.txt pede
# para o robô da IA não entrar: escrito a partir de páginas salvas por ela no navegador (16/12/2026).

def leilaoonline_listar(s: Sessao) -> dict | None:
    h = s.get("/leilao/LeilaoPorCategoria/2/leilao-imoveis")
    conferir(h, "LeilaoPorCategoria")
    lotes = dict.fromkeys(re.findall(r'href="(?:https?://[^/"]+)?(/lote/detalhe/\d+)(?:/[^"]*)?"', h))
    if not lotes and re.search(r"(?i)n.o existem lotes em andamento", txt(h)):
        return None
    return {s.url(u): {} for u in lotes} or None


def leilaoonline_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    if "/lote/detalhe/" not in url or re.search(r"(?i)leil.es em destaque", txt(h)):
        return None                     # lote que já saiu do ar: o site devolve a página inicial
    x = rossi_ler(h, url, item, orig)
    titulo = html_lib.unescape(acha(r'class="bgbox-img"[^>]*\balt="([^"]+)"', h) or re.sub(r"^Leil.o Online - ", "", txt(acha(r"(?s)<title>(.*?)</title>", h))))
    local = re.search(r"\bem ([^/]+?)\s*/\s*([A-Z]{2})$", titulo) or re.search(r"- ([^-]+?) - ([A-Z]{2})$", titulo) \
        or re.search(r"^([^.,-]+?) - ([A-Z]{2})\.", x.get("descricao") or "")
    leilao = acha(r'href="([^"]*/leilao/detalhe/\d+)"', h)
    x.update({"titulo": titulo or x["titulo"], "url_leilao": leilao, "leilao_id": acha(r"/(\d+)$", leilao), "lote_id": acha(r"/lote/detalhe/(\d+)", url)})
    if local and not x.get("cidade"):
        x["cidade"], x["uf"] = local.group(1).strip(), local.group(2)
    return x


# --- webleiloes.com.br (sistema FlexAuction) ---------------------------------------------
# /imoveis lista todos os imóveis (32 por página, "?pagina=N"); a página do lote traz tudo em HTML: praças, avaliação,
# processo, vara, autor e réu, endereço com coordenadas, áreas, fotos e documentos (os de download vêm com o caminho em
# base64, "data-url"). O robots.txt pede para o robô da IA não entrar: escrito a partir de páginas salvas por ela no
# navegador (16/12/2026), sem acesso do assistente ao site.

WEB_AREAS = {"útil": "area_privativa", "privativa": "area_privativa", "total": "area_total", "construída": "area_construida", "terreno": "area_terreno"}


def webleiloes_listar(s: Sessao) -> dict | None:
    out, total = {}, None
    for pagina in range(1, 60):
        time.sleep(PAUSA)
        h = s.get("/imoveis", {"pagina": pagina} if pagina > 1 else None)
        if pagina == 1:
            conferir(txt(h), r"\d+ itens|Nenhum")
            total = inteiro(acha(r"de (\d+) itens", txt(h)))
        novos = 0
        for b in re.split(r'<div class="card-item ', h)[1:]:
            u = acha(r'class="card-title[^"]*" href="([^"]+)"', b)
            if u and s.url(u) not in out:
                novos += 1
                out[s.url(u)] = {"titulo": txt(acha(r'(?s)class="card-title[^"]*"[^>]*>(.*?)</a>', b)),
                                 "situacao": txt(acha(r'(?s)class="card-status[^"]*">(.*?)<', b)) or None,
                                 "lote": acha(r"Lote (\w+)", txt(acha(r'(?s)class="card-batch-id"[^>]*>(.*?)</a>', b)))}
        if not novos or total is None or len(out) >= total:
            break
    if total and len(out) != total:
        print(f"    o site diz {total} imóveis e a lista trouxe {len(out)}", flush=True)
    return out or None


def webleiloes_ler(h: str, url: str, item: dict, orig: str) -> dict:
    lote = acha(r"-(\d+)$", url)
    info = acha(r'(?s)class="product-info">(.*?)(?:compare-toggle|Valor atual)', h) or ""
    ficha = {txt(k): txt(v) for k, v in re.findall(r'(?s)<div class="product-detail">\s*([^<]+?)\s*<span[^>]*>(.*?)</span>', h)}
    campo = lambda rotulo: next((v for k, v in ficha.items() if re.fullmatch(rotulo, k, re.I)), None) or None
    tipo = txt(acha(r'(?s)class="product-card-type">(.*?)</span>', info)) or None
    pr = {int(n): (data_br(d), num_br(acha(r"([\d.]+,\d{2})", txt(v)))) for n, d, v in re.findall(
        r'(?s)instance-row-icon">\s*(\d)\s*</div>.*?instance-row-date">([^<]+)</div>\s*<div class="instance-row-value">(.*?)</div>', h)}
    endereco = txt(acha(r"(?s)Localiza\S+?</h2>\s*<div[^>]*>(.*?)</div>", h)) or None
    partes = [x.strip() for x in (endereco or "").split(",")]
    lat_lon = re.search(r"maps/embed/v1/place\?[^\"]*?q=(-?\d+\.\d+),(-?\d+\.\d+)", h)
    areas = {}
    for rotulo, valor in re.findall(r"(?s)<small>[ÁA]rea ([^<]+)</small>\s*<strong>([^<]+)</strong>", h):
        if col := next((c for k, c in WEB_AREAS.items() if k in rotulo.lower()), None):
            areas[col] = num_br(acha(r"([\d.]+(?:,\d+)?)", valor))
    docs = [(txt(n), s if s.startswith("http") else "https:" + s) for s, n in re.findall(
        r'(?s)<a class="d-block" href="([^"#]+)"[^>]*>(.*?)</a>', acha(r'(?s)class="mt-4 documents">(.*?)</div>\s*</div>', h) or "")]
    docs += [(txt(n), orig + base64.b64decode(c).decode()) for c, n in re.findall(r'(?s)data-url="([^"]+)"[^>]*>(.*?)</a>', h)]
    fotos = [u for u in dict.fromkeys(re.findall(rf'(?:src|href)="((?:https:)?//[^"]+/storage/batches/\w+/{lote}/[^"]+\.(?:png|jpe?g|webp))"', h))
             if "_thumb" not in u]
    lances = int(n) if (n := acha(r'title="Lances"></i>\s*(\d+)', info)) else None
    if not tipo and acha(f"({PROCESSO})", campo("Processo") or "") and campo("Vara"):
        tipo = "Judicial"                                 # sem o tipo na página, mas com processo e vara
    judicial = tipo == "Judicial" if tipo else None
    return {
        "lote_id": lote, "leilao_codigo": campo("Leil.o"), "numero_lote": item.get("lote"),
        "titulo": txt(acha(r"(?s)<h1[^>]*>(.*?)</h1>", h)) or item.get("titulo"), "status_lote": txt(acha(r'(?s)class="card-status[^"]*">(.*?)<', info)) or item.get("situacao"),
        "modalidade": tipo, "judicial": judicial, "venda_direta": bool(tipo and re.search(r"(?i)venda direta", tipo)),
        "descricao": linhas(acha(r"(?s)Descri\S+? do lote</h2>\s*<div[^>]*>(.*?)</div>", h)),
        "processo": acha(f"({PROCESSO})", campo("Processo") or ""), "exequente": campo("Autor"), "executado": campo("R.u"),
        "vara": campo("Vara"), "comarca": campo("Comarca"), "endereco": endereco,
        "bairro": partes[-3] if len(partes) >= 4 else None, "cidade": partes[-2] if len(partes) >= 3 else None, "uf": partes[-1] if len(partes) >= 3 else None,
        "latitude": float(lat_lon.group(1)) if lat_lon else None, "longitude": float(lat_lon.group(2)) if lat_lon else None,
        "valor_avaliacao": num_br(acha(r"([\d.]+,\d{2})", campo("Valor de avalia..o") or "")), "incremento": num_br(acha(r"([\d.]+,\d{2})", campo("Incremento") or "")),
        "maior_lance": num_br(acha(r"([\d.]+,\d{2})", campo("Valor atual") or "")) if lances else None, "qtd_lances": lances,
        "visitas": inteiro(acha(r'title="Visualiza\S+?"></i>\s*(\d+)', info)),
        "data_abertura_lances": data_br(acha(r"In.cio do leil.o: ([\d/]+ [\d:]+)", txt(h))),
        "data_publicacao": data_br(acha(r"Data da publica..o: ([\d/]+ [\d:]+)", txt(h))),
        **areas, **pracas({n: x[0] for n, x in pr.items()}, {n: x[1] for n, x in pr.items()}),
        **colunas_documentos(docs), **colunas_fotos(fotos, orig)}


# --- leilo.com.br ------------------------------------------------------------------------
# Leilo é sobretudo de veículos. A busca pública (api.leilo.com.br/v1/lote/busca-elastic, tipo "Imoveis") devolve os
# imóveis com valores das praças, datas, comissão, fotos e arquivos. A descrição e o edital só vêm pela conexão ao vivo
# do site (socket.io, evento "get-elastic-response"), aberta uma vez para todos os lotes; se ela falhar, o lote entra
# sem a descrição. O robots.txt pede para o robô da IA não entrar: escrito a partir de páginas salvas por ela no
# navegador (16/12/2026), sem acesso do assistente ao site.

LEILO_API = "https://api.leilo.com.br/v1"
LEILO_FORA = {"AgPagamento", "Vendido", "Finalizado", "Cancelado", "Retirado", "Arrematado", "Encerrado"}


def leilo_detalhes(veiculos: list[str]) -> dict:
    """{veiUid: lote completo}, pedido pela conexão ao vivo do site, como a página do lote faz."""
    try:
        from websockets.sync.client import connect
    except ImportError:
        print("    sem a biblioteca websockets: os imóveis entram sem a descrição", flush=True)
        return {}
    out = {}
    try:
        with connect("wss://api.leilo.com.br/socket.io/?EIO=4&transport=websocket", origin="https://leilo.com.br",
                     user_agent_header=UA, open_timeout=30) as ws:
            ws.recv(timeout=30)                          # "0{...}": abertura
            ws.send("40{}")
            while not ws.recv(timeout=30).startswith("40"):
                pass
            for n, v in enumerate(veiculos):
                ws.send(f'42{n}["get-elastic-response",{json.dumps({"veiUid": v})}]')
                fim = time.time() + 30
                while time.time() < fim:
                    m = ws.recv(timeout=30)
                    if m == "2":                         # sinal de vida do servidor
                        ws.send("3")
                    elif (r := re.match(rf"43{n}(\[.*)", m, re.S)):
                        lote = (json.loads(r.group(1)) or [None])[0]
                        if lote:
                            out[v] = lote
                        break
                time.sleep(PAUSA)
    except Exception as e:                               # a descrição é um extra: sem ela o lote ainda entra
        print(f"    conexão ao vivo da Leilo falhou ({type(e).__name__}): {len(out)} de {len(veiculos)} descrições", flush=True)
    return out


def leilo_listar(s: Sessao) -> dict | None:
    lotes, inicio = [], 0
    while True:
        pedido = {"from": inicio, "size": 100, "requisicoesBusca": [{"campo": "tipo", "tipo": "exata", "label": "Tipo", "valor": "Imoveis",
                  "range": {"min": 0, "max": 0}, "itensSelecionadosMultiplaEscolha": [], "itensSelecionadosMarca": []}],
                  "listaOrdenacao": [{"campo": "dataFim", "tipoCampo": "long", "tipoOrdenacao": "asc"}]}
        pagina = json.loads(s.post(f"{LEILO_API}/lote/busca-elastic", pedido, {"Origin": "https://leilo.com.br"}) or "[]")
        if not isinstance(pagina, list):
            raise RuntimeError("a busca da Leilo mudou de formato: o leitor precisa ser revisto")
        lotes += pagina
        if len(pagina) < 100:
            break
        inicio += 100
        time.sleep(PAUSA)
    lotes = [x for x in lotes if x.get("tipo") == "Imoveis" and x.get("situacao") not in LEILO_FORA]
    detalhes = leilo_detalhes([x["veiculo"]["id"] for x in lotes if (x.get("veiculo") or {}).get("id")])
    return {s.url(f"/lote/{x['id']}/"): {"titulo": (x.get("nome") or "").strip(), "situacao": x.get("situacao"), "lote": x,
                                         "_detalhe": detalhes.get((x.get("veiculo") or {}).get("id"))} for x in lotes} or None


def leilo_ler(h: str, url: str, item: dict, orig: str) -> dict:
    x = {**item["lote"], **(item.pop("_detalhe", None) or {})}
    leilao, valor = x.get("leilao") or {}, x.get("valor") or {}
    lance = valor.get("lance") or {}
    nome = (x.get("nome") or "").strip()
    local = re.match(r"\s*([^/]+?)\s*/\s*([A-Za-z]{2})\b", nome)                 # "Montividiu/GO - Casa com 228,50 m²"
    judicial = leilao.get("tipoUrl") == "judicial"
    docs = [(a.get("descricao") or "Arquivo", a["url"]) for a in x.get("arquivos") or [] if a.get("url")]
    if leilao.get("editalUrl"):
        docs.insert(0, ("Edital", leilao["editalUrl"]))
    primeira = data_utc(leilao.get("dataPrimeiraPraca") or leilao.get("data") or x.get("dataFim"))
    segunda = data_utc(leilao.get("dataSegundaPraca"))
    return {
        "lote_id": x.get("id"), "numero_lote": str(x.get("numero") or "") or None, "titulo": nome, "leilao_id": leilao.get("id"),
        "leilao_titulo": leilao.get("nome"), "status_lote": x.get("situacao"), "comitente": (x.get("comitente") or {}).get("nome"),
        "descricao": re.sub(r"(?i)\b(im[óo]vel):(?=\S)", r"\1: ", linhas(x.get("descricao")) or nome),   # "Imóvel:Ocupado"
        "cidade": local.group(1).title() if local else None, "uf": local.group(2).upper() if local else None,
        "judicial": judicial or None, "modalidade": "Judicial" if judicial else None,
        "incremento": valor.get("incremento") or None, "comissao_pct": valor.get("comissaoPorcentagem"),
        "maior_lance": lance.get("valor") or None, "qtd_lances": lance.get("quantidade"),
        "aceita_financiamento": x.get("permiteFinanciamento"),
        "observacao": leilao.get("local") and f"Local do leilão: {leilao['local']} ({leilao.get('cidade') or ''})".replace(" ()", ""),
        **pracas({1: primeira, 2: segunda}, {1: valor.get("minimo"), 2: valor.get("segundaPraca")}),
        **colunas_documentos(docs), **colunas_fotos(x.get("fotosUrls") or [], orig), "_json": x}


# --- capitalleiloes.com.br ---------------------------------------------------------------
# Site em JSF (PrimeFaces). A página inicial lista os leilões (vara ou comitente, situação, datas); a do leilão
# (detalhe-leilao.xhtml?seq=N) tem a tabela de lotes, as fotos e os documentos. Os valores (1ª e 2ª hasta, avaliação,
# incremento, lance atual) só vêm quando se clica na lupa do lote: um pedido AJAX com o ViewState da página, na mesma
# sessão. O lote não tem página própria: o link é o do leilão com "#lote<N>". O servidor declara UTF-8 mas pode mandar
# Latin-1, por isso o texto é lido aqui e não pelo Sessao.get.
# O robots.txt do site pede para o robô da IA não entrar: este leitor foi escrito a partir de páginas salvas por ela no
# navegador (16/12/2026), sem acesso do assistente ao site.

CAPITAL_FORA = r"(?i)encerrad|suspens|cancelad|arrematad|vendid|prejudicad|adiad|sustad|retirad"


def capital_pedir(s: Sessao, caminho: str, dados: dict | None = None) -> str:
    cab = {"Faces-Request": "partial/ajax", "X-Requested-With": "XMLHttpRequest"} if dados else None
    for t in range(3):
        r = s.s.request("POST" if dados else "GET", s.url(caminho), data=dados, headers=cab, timeout=90)
        if r.status_code == 200:
            try:
                return r.content.decode("utf-8")
            except UnicodeDecodeError:
                return r.content.decode("cp1252", errors="replace")
        time.sleep((5, 20, 60)[t])
    raise RuntimeError(f"{s.url(caminho)}: HTTP {r.status_code}")


def capital_valores(h: str) -> dict:
    return {txt(k): num_br(acha(r"([\d.]+,\d{2})", txt(v)))
            for k, v in re.findall(r'(?s)class="ui-panelgrid-cell colLabel15">(.*?)</td>\s*<td[^>]*>(.*?)</td>', h)}


def capital_listar(s: Sessao) -> dict | None:
    inicial = capital_pedir(s, "/")
    conferir(inicial, 'class="boxLeiloes"')
    out = {}
    for seq, b in re.findall(r'(?s)<a href="/public/detalhe-leilao\.xhtml(?:;jsessionid=[^?"]*)?\?seq=(\d+)" class="boxLeiloes">(.*?)</a>', inicial):
        quem, situacao = txt(acha(r"(?s)<h1[^>]*>(.*?)</h1>", b)), txt(acha(r"(?s)<h2[^>]*>(.*?)</h2>", b))
        if re.search(CAPITAL_FORA, situacao) or re.search(r"(?i)leil.o teste", txt(b)):
            continue
        caminho = f"/public/detalhe-leilao.xhtml?seq={seq}"
        time.sleep(PAUSA)
        h = capital_pedir(s, caminho)
        estado = acha(r'name="javax\.faces\.ViewState"[^>]*value="([^"]+)"', h)
        corpo = acha(r'(?s)id="formDetalheDadosLeilao:tableItemLeilao_data"[^>]*>(.*?)</tbody>', h)
        if not estado or corpo is None:
            raise RuntimeError(f"leilão sem a tabela de lotes: {s.url(caminho)}")
        if (n := re.search(r"\(\d+ - (\d+) de (\d+),", h)) and n.group(1) != n.group(2):
            print(f"    {s.url(caminho)}: o site diz {n.group(2)} lotes e mostra {n.group(1)}", flush=True)
        docs = [(txt(n), u) for u, n in re.findall(r"(?s)window\.open\('([^']+\.pdf)'[^>]*>(.*?)</button>", h)]
        fotos = re.findall(r'<img src="(https?://[^"]+/images/galeria/\d+/[^"?]+)"', h)
        datas = {int(n): data_br(f"{d} {hr}") for n, d, hr in
                 re.findall(r"(?s)<b>(\d)\S* Data:\s*</b>\s*(\d{2}/\d{2}/\d{4}).*?Hor\S+?:\s*</b>\s*(\d{1,2}:\d{2})", h)}
        if not datas and (d := acha(r"(?s)<b>Data:\s*</b>\s*(\d{2}/\d{2}/\d{4})", h)):
            datas = {1: data_br(d)}
        local = txt(acha(r"(?s)<b>Local:\s*</b>(.*?)<", h)) or None
        for linha in re.findall(r'(?s)<tr data-ri="\d+".*?</tr>', corpo):
            celulas = [txt(c) for c in re.findall(r"(?s)<td[^>]*>(.*?)</td>", linha)]
            botao = acha(r'<button id="(formDetalheDadosLeilao:tableItemLeilao:\d+:\w+)"', linha)
            if len(celulas) < 4 or not botao:
                raise RuntimeError(f"linha de lote em formato novo: {s.url(caminho)}")
            time.sleep(PAUSA)
            resposta = capital_pedir(s, "/public/detalhe-leilao.xhtml", {
                "javax.faces.partial.ajax": "true", "javax.faces.source": botao, "javax.faces.partial.execute": "@all",
                "javax.faces.partial.render": "formDetalheDadosLeilao:dadosItemLeilao formBase:divBotoesBase",
                botao: botao, "formDetalheDadosLeilao": "formDetalheDadosLeilao", "javax.faces.ViewState": estado})
            docs_lote = [(txt(n), u) for u, n in re.findall(r"(?s)window\.open\('([^']+\.pdf)'[^>]*>(.*?)</button>", resposta)]
            out[f"{s.url(caminho)}#lote{celulas[1]}"] = {
                "titulo": celulas[2], "situacao": celulas[3], "leilao": seq, "quem": quem, "situacao_leilao": situacao,
                "datas": datas, "local": local, "valores": capital_valores(resposta), "docs": docs_lote or docs,
                "fotos": fotos, "_pedir": caminho}
    return out or None


def capital_ler(h: str, url: str, item: dict, orig: str) -> dict:
    v, quem = item["valores"], item["quem"]
    valor = lambda rotulo: next((x for k, x in v.items() if re.search(rotulo, k, re.I)), None)
    judicial = bool(re.search(r"(?i)\bvara\b|ju[íi]zo", quem))
    direta = bool(re.search(r"(?i)venda direta", f"{quem} {item.get('situacao_leilao')}"))
    local = re.findall(r"(?:,|\bEM)\s+([^,]+?)\s*-\s*([A-Z]{2})\b", item["titulo"])     # "..., ÁGUAS LINDAS DE GOIÁS-GO"
    cidade, uf = (re.sub(r"^(?:AV(?:ENIDA)?\.?|RUA|ALAMEDA|ROD(?:OVIA)?\.?)\s+", "", local[-1][0].strip()).title().replace(" De ", " de ").replace(" Do ", " do ").replace(" Da ", " da "), local[-1][1]) if local else (None, None)
    datas = {int(n): d for n, d in item["datas"].items()}
    return {
        "lote_id": f"{item['leilao']}-{url.rsplit('#lote', 1)[-1]}", "leilao_id": item["leilao"], "numero_lote": url.rsplit("#lote", 1)[-1],
        "titulo": item["titulo"], "leilao_titulo": quem, "status_lote": item["situacao"], "descricao": item["titulo"],
        "cidade": cidade, "uf": uf, "vara": quem if judicial else None, "comitente": None if judicial else re.sub(r"\s*#+.*", "", quem) or None,
        "judicial": judicial or None, "modalidade": "Judicial" if judicial else "Venda Direta" if direta else None, "venda_direta": direta,
        "valor_avaliacao": valor("avalia"), "incremento": valor("incremento"), "maior_lance": valor("lance atual"),
        **pracas(datas, {1: valor("1. hasta"), 2: valor("2. hasta")}),
        "observacao": item.get("local") and f"Local do leilão: {item['local']}",
        **colunas_documentos(item["docs"]), **colunas_fotos(item["fotos"], orig),
        "_pagina": f"<p>{html_lib.escape(quem)}</p><p>{html_lib.escape(item['titulo'])}</p>"}


# --- molgado.com.br ----------------------------------------------------------------------
# Site próprio em PHP: a página inicial lista os leilões (leilao.php?id=N), cada leilão lista os lotes (lote.php?id=N) e
# o lote traz descrição, endereço e as duas praças. O edital fica na página do leilão.
def molgado_listar(s: Sessao) -> dict | None:
    inicial = s.get("/")
    conferir(inicial, r"leilao-card|Leil\S+es Ativos")
    out = {}
    for n in dict.fromkeys(re.findall(r'href="leilao\.php\?id=(\d+)"', inicial)):
        time.sleep(PAUSA)
        h = s.get(f"/leilao.php?id={n}")
        secao = h.split("Documentos do Leil", 1)[-1].split("Lotes deste Leil", 1)[0] if "Documentos do Leil" in h else ""
        docs = [(txt(nome), s.url(u)) for nome, u in
                re.findall(r'(?s)<h6 class="mb-1[^"]*">(.*?)</h6>(?:(?!<h6).)*?<a href="(uploads/[^"]+\.pdf)"', secao)]
        for b in re.split(r'<div class="card leilao-card', h)[1:]:
            lote = acha(r'href="lote\.php\?id=(\d+)"', b)
            categoria = txt(acha(r'(?s)class="categoria-tag[^"]*">(.*?)</p>', b))
            if not lote or not re.search(_CAT_IMOVEL, categoria):
                continue
            out[s.url(f"lote.php?id={lote}")] = {
                "titulo": txt(acha(r'(?s)<h6 class="card-title">(.*?)</h6>', b)), "categoria": categoria, "leilao": n,
                "situacao": txt(acha(r'(?s)badge-leilao-status[^"]*">(.*?)</span>', b)) or None,
                "local": txt(acha(r'(?s)bi-geo-alt"></i>(.*?)</p>', b)) or None, "docs": docs}
    return out or None


def molgado_ler(h: str, url: str, item: dict, orig: str) -> dict:
    t = txt(h)
    rotulo = lambda r: txt(acha(rf"(?s)>\s*{r}:?\s*(?:</small>)?\s*<strong[^>]*>(.*?)</strong>", h)) or None
    descricao = linhas(acha(r"(?s)<h6>Descri\S+o</h6>(.*?)</div>", h))
    datas, fins, valores = {}, {}, {}
    for n, b in re.findall(r'(?s)bi-(\d)-circle"></i>\s*\d\S* Pra\S+a</strong>(.*?)(?=bi-\d-circle"></i>\s*\d\S* Pra|Como funcionam)', h):
        datas[int(n)] = data_br(rotulo_em(b, r"In\S+cio"))
        fins[int(n)] = data_br(rotulo_em(b, r"T\S+rmino"))
        valores[int(n)] = num_br(acha(r"R\$\s*([\d.]+,\d{2})", b))
    tipo = rotulo(r"Tipo")
    cidade, uf = cidade_uf((item.get("local") or "").replace(" - ", "/"))
    return {
        "lote_id": url.rsplit("=", 1)[-1], "leilao_id": item.get("leilao"), "leilao_codigo": rotulo(r"C\S+digo"),
        "titulo": txt(acha(r"(?s)<h3 class=\"mb-1\">(.*?)</h3>", h)) or item.get("titulo"),
        "status_lote": txt(acha(r'(?s)top:10px;right:10px[^>]*>(.*?)</span>', h)) or item.get("situacao"),
        "modalidade": tipo, "judicial": tipo == "Judicial" if tipo else None,
        "descricao": descricao, "endereco": txt(acha(r'(?s)bi-signpost"></i>(.*?)</p>', h)) or None,
        "cidade": cidade, "uf": uf, "processo": rotulo("Processo") or acha(f"({PROCESSO})", t),
        "comissao_pct": num_br(acha(r"([\d,]+)%", rotulo(r"Comiss\S+o"))),
        "incremento": num_br(acha(r"([\d.]+,\d{2})", rotulo("Incremento"))),
        "valor_avaliacao": num_br(acha(r"(?s)Valor de Avalia\S+o</small><strong[^>]*>R\$\s*([\d.]+,\d{2})", h)),
        "visitas": inteiro(rotulo("Visitas")),
        **pracas(datas, valores, fins),
        **colunas_documentos(item.get("docs") or []),
        **colunas_fotos(re.findall(r'<img src="(uploads/lotes/[^"]+)"', h), orig)}


def rotulo_em(b: str, r: str) -> str | None:
    """'<small ...><i ...></i> Início</small><strong>28/09/2026 13:00</strong>' -> '28/09/2026 13:00'."""
    return txt(acha(rf"(?s){r}</small>\s*<strong[^>]*>(.*?)</strong>", b)) or None


# --- prosalemleiloes.com.br --------------------------------------------------------------
# Sistema Àgata (PAE). A lista dos leilões abertos vem em JSON (/destaque/get_selectsdestaque.php); o site não tem página
# por lote: os lotes de cada leilão vêm num pedaço de página (listalotescards.php). Em 16/12/2026 não havia nenhum leilão
# aberto, e o leitor foi escrito com um leilão encerrado (terreno em Santa Maria de Jetibá).
AGATA_ARQUIVOS = "https://static-agata.nyc3.digitaloceanspaces.com/"


def prosalem_leiloes(s: Sessao) -> list[dict]:
    s.get("/")                                           # a sessão (cookie) vem da página inicial
    out = []
    for pagina in range(1, 30):
        time.sleep(PAUSA)
        r = json.loads(s.post("/destaque/get_selectsdestaque.php", {"qdestaque": "abertos", "pagina": pagina},
                              {"Referer": s.url("/")}, formulario=True) or "{}")     # sem o Referer, volta vazio
        if "abertos" not in r:
            raise RuntimeError("a lista de leilões mudou: o leitor precisa ser revisto")
        novos = [x for x in r["abertos"] if not x.get("vazio")]
        out += novos
        if len(novos) < len(r["abertos"]) or not novos:
            break
    return out


def prosalem_listar(s: Sessao) -> dict | None:
    out = {}
    for lei in prosalem_leiloes(s):
        n, praca = lei.get("leilao_id") or lei.get("id"), lei.get("praca_id")
        if lei.get("url_pai") or lei.get("link_patrocinado") or lei.get("is_leilao") == 0:
            continue                                     # anúncio de leilão de outro site
        time.sleep(PAUSA)
        h = s.post("/leiloes/encerrados/listalotescards.php", {
            "pagina": 0, "idLeilao": n, "idCompany": 0, "idPessoa": 0, "nickcompany": "", "praca": praca, "trekTipo": 0},
            {"Referer": s.url("/")}, formulario=True)
        if not re.search(r'id="descricao\d+"', h or ""):
            raise RuntimeError(f"leilão {n} sem a lista de lotes no formato conhecido: o leitor precisa ser revisto")
        partes = h.split('class="card no-gutters m-2"')
        comitente = txt(acha(r'(?s)col-md-4 no-gutters font-weight-bold btn2 my-auto">\s*<small[^>]*>(.*?)</small>', partes[0])) or None
        cabeca = txt(re.sub(r"(?s)<head>.*?</head>|<script.*?</script>|<style.*?</style>", "", partes[0]))
        cartoes = {}                                     # cada lote aparece duas vezes (computador e celular): fica o 1º
        for b in partes[1:]:
            cartoes.setdefault(acha(r"Lote:\s*(\d[\w-]*)", txt(b)), b.split('id="bem_id')[0])
        cartoes = list(cartoes.items())
        for k, desc in re.findall(r'id="descricao(\d+)"[^>]*value="([^"]*)"', h):
            if not re.search(r"(?i)^\(im[óo]ve", html_lib.unescape(desc)):
                continue
            numero, bloco = cartoes[int(k)] if int(k) < len(cartoes) else (None, "")
            numero = numero or str(int(k) + 1)
            out[s.url(f"/?idLeilao={n}&praca={praca}#lote{numero}")] = {
                "titulo": re.sub(r"^\([^)]*\)\s*-\s*", "", html_lib.unescape(desc)).strip(" ."), "leilao": n, "praca": praca,
                "situacao": acha(r"Lote:\s*\S+\s+(\S+)", txt(bloco)), "numero": numero, "lei": lei, "comitente": comitente,
                "_cabeca": cabeca, "_bloco": bloco, "_pedir": f"/?idLeilao={n}&praca={praca}"}
    return out or None


def prosalem_ler(h: str, url: str, item: dict, orig: str) -> dict:
    lei, cabeca, bloco = item["lei"], item.pop("_cabeca"), item.pop("_bloco")
    t = txt(bloco)
    titulo_leilao = txt(re.sub(r"<br\s*/?>.*", "", lei.get("linha_04") or "", flags=re.S)) or None
    tipo = (lei.get("linha_01") or "").strip() or None
    judicial = bool(re.search(r"(?i)judicial", tipo or "")) and not re.search(r"(?i)extrajudicial|fiduci", tipo or "")
    comitente = item.get("comitente")
    cidade, uf = cidade_uf(re.split(r"\s+[–-]\s+", titulo_leilao or "")[-1])
    datas = {n: data_br(lei.get(f"fim_p{n}")) for n in (1, 2, 3)}
    valores = valores_das_pracas(re.sub(r"R\$\s*R\$", "R$", cabeca))
    if not any(datas.values()):
        datas = {1: data_br(acha(r"Encerramento:?\s*(\d{2}/\d{2}/\d{4}-\d{2}:\d{2})", t))}
    if not valores:
        valores = {1: num_br(acha(r"Bras\S+lia\)\s+R\$\s*([\d.]+,\d{2})", t))}
    return {
        "lote_id": f"{item['leilao']}-{item['numero']}", "leilao_id": item["leilao"], "numero_lote": item["numero"],
        "leilao_titulo": titulo_leilao, "status_lote": item.get("situacao"), "modalidade": tipo, "judicial": judicial or None,
        "comitente": None if judicial else (comitente or None), "descricao": "\n".join(x for x in (item["titulo"], re.sub(r"[“”]", "", cabeca.split("Evento")[0]).strip()) if x),
        "cidade": cidade, "uf": uf,
        "incremento": num_br(acha(r"incr\. m\S+nimo:\s*R\$\s*([\d.]+,\d{2})", t)),
        "visitas": inteiro(acha(r"\((\d+)\)\s*visitas", t)),
        **pracas(datas, valores),
        "url_edital": AGATA_ARQUIVOS + lei["edital_url"] if lei.get("edital_url") else None,
        **colunas_fotos([u for u in re.findall(r'src="(https://static-agata[^"]+\.(?:jpe?g|png|webp))"', bloco)], orig),
        "_pagina": f"<p>{html_lib.escape(cabeca)}</p><p>{html_lib.escape(t)}</p>"}


# Sites que repetem o catálogo de outro já lido: entram com o mesmo leitor e saem marcados em catalogo_repetido_de.
REPETIDOS = {
    "pedrooliveiraleiloeiro.com.br": (sumare_listar, sumare_ler),
    "willianquencaleiloeiro.com.br": (sumare_listar, sumare_ler),
    "nordesteleiloes.com": (nordeste_listar, nordeste_ler),
    "deseulance.com.br": (deseulance_listar, deseulance_ler),
    "ruamgotardoleiloes.com.br": (leilaoweb_listar, leilaoweb_ler),
}

SITES = {
    **REPETIDOS,
    "barrosleiloes.com.br": (barros_listar, barros_ler),
    "murilochaves.com.br": (murilo_listar, murilo_ler),
    "claudiokussleiloes.com.br": (kuss_listar, kuss_ler),
    "leiloesfreire.com.br": (freire_listar, freire_ler),
    "leiloesbrasilto.com.br": (brasilto_listar, brasilto_ler),
    "alanleiloeiro.lel.br": (alan_listar, alan_ler),
    "lancemaiorleiloes.com.br": (lancemaior_listar, lancemaior_ler),
    "coliseumleiloes.com.br": (coliseum_listar, coliseum_ler),
    "batistaleiloes.com.br": (batista_listar, batista_ler),
    "odarlicanezinleiloes.com.br": (odarli_listar, odarli_ler),
    "fernandafreireleiloes.com.br": (leilaoweb_listar, leilaoweb_ler),
    "lorranaleiloes.com.br": (leilaoweb_listar, leilaoweb_ler),
    "leiloeiro.lel.br": (menegat_listar, menegat_ler),
    "capitalleiloes.com.br": (capital_listar, capital_ler),
    "leilaoonline.net": (leilaoonline_listar, leilaoonline_ler),
    "webleiloes.com.br": (webleiloes_listar, webleiloes_ler),
    "leilo.com.br": (leilo_listar, leilo_ler),
    "molgado.com.br": (molgado_listar, molgado_ler),
    "prosalemleiloes.com.br": (prosalem_listar, prosalem_ler),
}
SITES.update(dict.fromkeys(("evaleiloes.com.br", "finattoleiloes.com.br", "mendesleiloes.com.br"), (evento_listar, evento_ler)))
SITES.update(dict.fromkeys(("loteleiloes.com.br", "maleiloesro.com.br", "saleiloes.com.br", "superdiasleiloes.com.br"), (ivan_listar, ivan_ler)))
SITES.update(dict.fromkeys(("fauthleiloes.com.br", "luizcampolina.com.br", "ghisimachadoleiloes.com.br"), (woo_listar, woo_ler)))
SITES_COM_JSON = {"nordesteleiloes.com", "batistaleiloes.com.br", "odarlicanezinleiloes.com.br", "fernandafreireleiloes.com.br",
                  "lorranaleiloes.com.br", "ruamgotardoleiloes.com.br", "leiloeiro.lel.br", "webleiloes.com.br"}
