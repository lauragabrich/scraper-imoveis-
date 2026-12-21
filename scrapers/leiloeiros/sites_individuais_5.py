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


# --- webleiloes.com.br (sistema LeiloERP, desde dez/2026; antes FlexAuction) ---------------
# A página é montada pelo navegador a partir de uma API pública em JSON: /api/core/publico/busca?categoria=imoveis
# (24 por página, com total e número de páginas; só lotes ativos) e /api/core/publico/lotes/<id> (praças, avaliação,
# processo, partes, endereço com coordenadas, áreas, fotos e documentos). Horários em UTC. O robots.txt pede para o robô
# da IA não entrar: escrito a partir do HAR que ela gravou no navegador (20/12/2026), sem acesso do assistente ao site.

WEB_API = "/api/core/publico"


def webleiloes_listar(s: Sessao) -> dict | None:
    out, total = {}, None
    for pagina in range(1, 60):
        time.sleep(PAUSA)
        j = json.loads(s.get(f"{WEB_API}/busca", {"categoria": "imoveis", **({"pagina": pagina} if pagina > 1 else {})}) or "null")
        if not isinstance(j, dict) or "lotes" not in j:
            raise RuntimeError("a página da lista mudou: o leitor precisa ser revisto")
        total = j.get("total") or 0
        for x in j["lotes"]:
            if x.get("categoria") == "imoveis":
                out[s.url(f"/lote/{x['slug']}-{x['id']}/")] = {
                    "titulo": x.get("titulo"), "lote": str(x.get("numero") or "") or None, "_pedir": f"{WEB_API}/lotes/{x['id']}"}
        if pagina >= (j.get("paginas") or 1):
            break
    if total and len(out) != total:
        print(f"    o site diz {total} imóveis e a lista trouxe {len(out)}", flush=True)
    return out or None


def webleiloes_ler(h: str, url: str, item: dict, orig: str) -> dict:
    j = json.loads(h)
    lei, proc = j.get("leilao") or {}, j.get("processo") or {}
    if not re.search(r"[1-9]", re.sub(r"\.\d{4}$", "", proc.get("numero") or "")):   # extrajudicial: "0000000-00.0000.0.00.0002"
        proc = {}
    partes = lambda papel: "; ".join(p["nome"] for p in proc.get("partes") or [] if p.get("papel") == papel) or None
    pr = {p["numero"]: p for p in j.get("pracas") or []}
    docs = [(f"{d.get('tipo') or ''} - {d.get('nome') or ''}", orig + d["url"]) for d in j.get("documentos") or [] if d.get("url")]
    judicial = j.get("judicial", lei.get("judicial"))
    return {
        "lote_id": str(j["id"]), "leilao_id": str(j.get("leilaoId") or lei.get("id") or "") or None, "leilao_codigo": lei.get("codigo"),
        "leilao_titulo": lei.get("titulo"), "url_leilao": f"{orig}/leilao/?id={j['leilaoId']}" if j.get("leilaoId") else None,
        "numero_lote": item.get("lote"), "titulo": j.get("titulo") or item.get("titulo"), "tipo_imovel": j.get("tipo"),
        "status_lote": "Vendido" if (j.get("propostas") or {}).get("vendido") else None,
        "modalidade": "Judicial" if judicial else None, "judicial": judicial,
        "descricao": j.get("descricao"), "observacao": j.get("observacoes"), "debitos_texto": j.get("debitos"),
        "condicoes_pagamento": j.get("parcelamento"), "aceita_parcelamento": j.get("aceitaParcelado"),
        "processo": proc.get("numero"), "vara": proc.get("vara"), "comarca": proc.get("comarca"), "comitente": proc.get("comitente"),
        "exequente": partes("autor"), "executado": partes("reu"),
        "endereco": (j.get("endereco") or "").replace(" · ", ", ") or None, "bairro": j.get("bairro"), "cidade": j.get("cidade"), "uf": j.get("uf"),
        "latitude": j.get("latitude"), "longitude": j.get("longitude"), "cartorio": j.get("cartorio"),
        "area_privativa": j.get("areaUtil"), "area_total": j.get("areaTotal"),
        "quartos": j.get("quartos"), "banheiros": j.get("banheiros"), "vagas": j.get("vagas"), "ocupado": j.get("ocupado"),
        "valor_avaliacao": j.get("valorAvaliacao"), "incremento": j.get("valorIncremento"),
        "maior_lance": j.get("maiorLance"), "qtd_lances": j.get("totalLances"), "visitas": j.get("visitas"),
        "habilitados": j.get("habilitados"), "comissao_pct": num_br(acha(r"([\d,.]+)\s*%", j.get("comissao") or "")),
        "data_publicacao": data_utc(j.get("publicadoEm")),
        **pracas({n: data_utc(p.get("inicio")) for n, p in pr.items()}, {n: p.get("valor") for n, p in pr.items()},
                 {n: data_utc(p.get("termino")) for n, p in pr.items()}),
        **colunas_documentos(docs), **colunas_fotos([f["full"] for f in j.get("fotos") or [] if f.get("full")], orig),
        "_onus": j.get("onus"), "_matricula": j.get("matricula"),
        "_json": {k: v for k, v in j.items() if k not in ("lances", "parecidos", "anterior", "proximo", "agora")},
        "_pagina": f"<p>{html_lib.escape(j.get('titulo') or '')}</p><p>{html_lib.escape(j.get('descricao') or '')}</p>"}


# --- sodresantoro.com.br -------------------------------------------------------------------
# A lista de imóveis vem de uma busca em JSON (POST /api/search-lots, índices "imoveis" e "judiciais-imoveis", 48 por
# vez, com o total), com praça, lances, datas (hora de Brasília), endereço, comitente, processo e fotos. A página de cada
# lote (leilao.sodresantoro.com.br/leilao/<leilão>/lote/<lote>/) traz a descrição completa, a avaliação, as partes e
# os documentos. O site é protegido contra robôs: escrito a partir do HAR que ela gravou no navegador (20/12/2026), sem
# acesso do assistente ao site; só coleta se o site permitir.

SODRE_FILTRO = {"bool": {"filter": [
    {"bool": {"should": [{"bool": {"must": [{"term": {"auction_status": "online"}}]}},
                         {"bool": {"must": [{"term": {"auction_status": "aberto"}}], "must_not": [{"terms": {"lot_status_id": [5, 7]}}]}},
                         {"bool": {"must": [{"term": {"auction_status": "encerrado"}}, {"terms": {"lot_status_id": [6]}}]}}],
              "minimum_should_match": 1}},
    {"bool": {"should": [{"bool": {"must_not": {"term": {"lot_status_id": 6}}}},
                         {"bool": {"must": [{"term": {"lot_status_id": 6}}, {"term": {"segment_id": 1}}]}}], "minimum_should_match": 1}},
    {"bool": {"should": [{"bool": {"must_not": [{"term": {"lot_test": True}}]}}], "minimum_should_match": 1}}]}}


def _sodre_data(d: str | None) -> str | None:
    return d.replace(" ", "T") if d else None


def sodre_listar(s: Sessao) -> dict | None:
    out, inicio, total = {}, 0, None
    while total is None or inicio < total:
        time.sleep(PAUSA)
        j = json.loads(s.post("/api/search-lots", {"indices": ["imoveis", "judiciais-imoveis"], "query": SODRE_FILTRO, "from": inicio,
                                                   "size": 48, "sort": [{"lot_status_id_order": {"order": "asc"}}, {"auction_date_init": {"order": "asc"}}]},
                              {"Origin": s.origin, "Referer": s.url("/imoveis/lotes")}) or "null")
        if not isinstance(j, dict) or "results" not in j:
            raise RuntimeError("a página da lista mudou: o leitor precisa ser revisto")
        total = j.get("total") or 0
        for x in j["results"]:
            if x.get("lot_test") or x.get("lot_is_property") is False:
                continue
            out[f"https://leilao.sodresantoro.com.br/leilao/{x['auction_id']}/lote/{x['lot_id']}/"] = {
                "titulo": x.get("lot_title"), "situacao": x.get("lot_status"), "_busca": x}
        if not j["results"]:
            break
        inicio += len(j["results"])
    return out or None


def sodre_ler(h: str, url: str, item: dict, orig: str) -> dict:
    x = item.pop("_busca", None) or {}
    info = {m.group(1): txt(m.group(2)) for m in re.finditer(r'id="aditionalInfoLot_(\w+)"[^>]*>(.*?)</div>', h, re.S)}
    campo = lambda k: (re.sub(r"^[^:]{0,40}:\s*", "", info.get(k) or "").strip() or None)
    param = lambda k: html_lib.unescape(acha(rf'data-params-{k}="([^"]*)"', h) or "").strip() or None
    desc = txt(acha(r'(?s)id="detail_info_lot_description"[^>]*>(.*?)</div>', h)) or x.get("lot_description")
    aval = (acha(r"(?i)avalia[çc][ãa]o atualizada:?\s*R\$\s*([\d.,]+)", desc) or acha(r"(?i)avalia[çc][ãa]o:?\s*R\$\s*([\d.,]+)", desc)
            or acha(r"(?i)avalia[çc][ãa]o:\s*(?:<[^>]+>\s*)*R\$\s*([\d.,]+)", html_lib.unescape(h)))   # lotes sem praça: num trecho comentado da página
    num = lambda v: float(v) if v not in (None, "", "0.00") else None
    praca = acha(r"(\d)ª", x.get("lot_praca_label") or info.get("type_auction") or "")
    atual = int(praca) if praca else 1
    outra = 1 if atual == 2 else 2
    datas, valores = {atual: _sodre_data(x.get("auction_date_init"))}, {atual: num(x.get("bid_initial"))}
    if praca:                                              # a outra praça: a 1ª já passou ou a 2ª ainda vem
        datas[outra], valores[outra] = _sodre_data(x.get("auction_date_2")), num(x.get("tj_praca_value"))
    docs = [(txt(n) or "", u) for u, n in re.findall(r'href="(https://arquivos\.sodresantoro\.com\.br/[^"]+)"[^>]*>(.*?)</a>', h, re.S)]
    judicial = x.get("lot_is_judicial")
    return {
        "lote_id": str(x.get("lot_id") or acha(r"/lote/(\d+)", url)), "leilao_id": str(x.get("auction_id") or acha(r"/leilao/(\d+)", url)),
        "leilao_titulo": re.sub(r"^\d+\s*-\s*", "", campo("auction") or "") or None,
        "url_leilao": f"{orig}/leilao/{x['auction_id']}/" if x.get("auction_id") else None,
        "numero_lote": str(x.get("lot_number") or campo("lot_number") or "") or None, "codigo_imovel_vendedor": campo("internal_code"),
        "titulo": x.get("lot_title") or item.get("titulo"), "tipo_imovel": param("categoria") or x.get("lot_category"),
        "modalidade": "Judicial" if judicial else None, "judicial": judicial, "descricao": desc,
        "comitente": param("comitente") or x.get("client_name"),
        "processo": re.sub(r"^n[º°]\s*", "", campo("tj_number_process") or x.get("lot_judicial_process") or "") or None, "vara": campo("tj_vara") or x.get("lot_judicial_court"),
        "tipo_execucao": campo("tj_action") or x.get("lot_judicial_action"), "exequente": campo("tj_n_exequente") or x.get("lot_judicial_executor"),
        "executado": campo("tj_n_executed") or x.get("lot_judicial_executed"),
        "endereco": campo("lot_address") or x.get("lot_street"), "bairro": param("bairro") or x.get("lot_neighborhood"),
        "cidade": param("cidade") or x.get("lot_city"), "uf": (param("estado") or acha(r"/\s*([a-z]{2})$", x.get("lot_location")) or "").upper() or None,
        **dict(zip(("latitude", "longitude"), (float(v) for v in re.findall(r"-?\d+\.\d+", x.get("lot_coordinates") or "")[:2]))),
        "area_privativa": num(param("mt-area-contruida") or x.get("lot_useful_area")), "area_total": num(param("mt-total") or x.get("lot_total_area")),
        "quartos": int(x["lot_dormitories"]) or None if str(x.get("lot_dormitories") or "").isdigit() else None,
        "ocupado": {"ocupado": True, "desocupado": False}.get((param("ocupacao") or x.get("lot_occupied") or "").lower()),
        "valor_avaliacao": num_br(aval), "maior_lance": num(x.get("bid_actual")) if x.get("bid_has_bid") else None,
        "visitas": x.get("lot_visits"), "comissao_pct": num_br(acha(r"([\d.,]+)\s*%", x.get("lot_rate_information") or "")),
        **pracas(datas, valores, {atual: _sodre_data(x.get("lot_date_end"))}),
        **colunas_documentos(docs), **colunas_fotos([f for f in x.get("lot_pictures") or [] if isinstance(f, str)], orig),
        "_json": x, "_pagina": f"<p>{html_lib.escape(x.get('lot_title') or '')}</p><p>{html_lib.escape(desc or '')}</p>"}


# --- mgl.com.br ----------------------------------------------------------------------------
# A busca de imóveis é um POST em JSON (/apiplugin/GetBusca/<página>/1/0, ID_Modelo 91 = imóveis, 24 por página, com o
# total em CountTotal), que já traz praças, valores, endereço, processo, partes, comitente e fotos. A página do lote
# (/lote/<nome>/<id>/) traz a descrição, os ônus, as condições de pagamento e os documentos. Os lotes do Comprei (PGFN)
# levam ao site do governo: deles fica só o que vem na busca. O site é protegido contra robôs: escrito a partir do HAR
# que ela gravou no navegador (20/12/2026), sem acesso do assistente ao site; só coleta se o site permitir.

MGL_BUSCA = {"RangeValores": 0, "Scopo": 0, "IgnoreScopo": 0, "OrientacaoBusca": 0, "Mapa": "", "Busca": "", "ID_Categoria": 0,
             "ID_Modelo": 91, "ID_Estado": 0, "ID_Cidade": 0, "Bairro": "", "ID_Regiao": 0, "ValorMinSelecionado": 0,
             "ValorMaxSelecionado": 0, "CFGs": "", "sInL": "", "Ordem": 0, "QtdPorPagina": 24, "SubStatus": [],
             "ID_Leiloes_Status": [], "PaginaIndex": 1, "BuscaProcesso": "", "NomesPartes": "", "CodLeilao": "", "TiposLeiloes": [],
             "PracaAtual": 0, "DataAbertura": "", "DataEncerramento": "", "CamposDinamicos": [], "Filtro": {}}
_MGL_PRACAS = ("Primeira", "Segunda", "Terceira")


def _mgl_data(d: str | None) -> str | None:
    return d[:19] if d and not d.startswith("1900") else None


def mgl_listar(s: Sessao) -> dict | None:
    out, total, pagina = {}, None, 0
    while total is None or pagina <= total // 24 + 1:      # a 1ª página é a 0; repetidos saem pelo id
        time.sleep(PAUSA)
        j = json.loads(s.post(f"/apiplugin/GetBusca/{pagina}/1/0?", dict(MGL_BUSCA, Pagina=pagina),
                              {"Origin": s.origin, "Referer": s.url("/busca/")}) or "null")
        if not isinstance(j, dict) or "Lotes" not in j:
            raise RuntimeError("a página da lista mudou: o leitor precisa ser revisto")
        total = j.get("CountTotal") or 0
        if not j["Lotes"]:
            break
        for x in j["Lotes"]:
            rt = (x.get("GetLoteRealTime") or [{}])[0]
            out[s.url("/" + x["URLlote"])] = {"titulo": x.get("Lote"), "situacao": rt.get("Lote_SubStatus_Label"), "_busca": x}
        pagina += 1
    if total and len(out) != total:
        print(f"    o site diz {total} imóveis e a lista trouxe {len(out)}", flush=True)
    return out or None


def mgl_ler(h: str, url: str, item: dict, orig: str) -> dict:
    x = item.pop("_busca", None) or {}
    rt = (x.get("GetLoteRealTime") or [{}])[0]
    info = {txt(k).rstrip(": "): txt(v) for k, v in re.findall(r'(?s)class="dg-lote-descricao-info-item">\s*<strong>(.*?)</strong>(.*?)</div>', h)}
    bloco = lambda cl: txt(acha(rf'(?s)<div class="{cl}dg-desc-block">(.*?)</div>', h)) or None
    desc, onus = bloco(""), re.sub(r"^Ônus\s*", "", bloco("dg-lote-onus-txt ") or "") or None
    cond = re.sub(r"^Condições\s*|\s*Importante:.*$", "", bloco("dg-lote-Condicoes-txt ") or "") or None   # sem o aviso padrão do site
    docs = [(txt(n), u) for u, n in re.findall(r'(?s)<a href="(https://www\.mgl\.com\.br/preview/[^"]+\.pdf)"[^>]*>(.*?)</a>', h)]
    fins = {n: _mgl_data(rt.get(f"DataHoraEncerramento{p}Praca")) for n, p in enumerate(_MGL_PRACAS, 1)}
    # Sem data de abertura (vem como 1900 nos leilões que só têm encerramento): a praça vale pelo encerramento.
    datas = {n: _mgl_data(rt.get(f"DataHoraAbertura{p}Praca")) or fins[n] for n, p in enumerate(_MGL_PRACAS, 1)}
    valores = {n: x.get(f"ValorInicial{p}Praca") or rt.get(f"ValorMinimoLance{p}Praca") for n, p in enumerate(_MGL_PRACAS, 1)}
    if x.get("ValorVendaDireta") and not valores[1]:
        valores[1] = x["ValorVendaDireta"]
    cfg = {f.get("Label"): f.get("Value") for f in x.get("CFGForms") or [] if f.get("Value")}
    coord = re.findall(r"-?\d+\.\d+", x.get("Coordenadas") or "")
    end = ", ".join(v for v in (x.get("Lote_Endereco"), x.get("Lote_Numero"), x.get("Lote_Complemento")) if v) or None
    venda = bool(rt.get("IsVendaDireta")) or x.get("LabelModalidade") == "Venda Direta"
    return {
        "lote_id": str(x.get("ID_Leiloes_Lote") or acha(r"/(\d+)/?$", url)), "leilao_id": str(x.get("ID_Leilao") or "") or None,
        "leilao_codigo": x.get("CodLeilao"), "leilao_titulo": (x.get("Leilao") or "").strip() or None,
        "url_leilao": s_url(orig, x.get("URLleilao")), "numero_lote": x.get("LoteNumero"), "titulo": x.get("Lote") or item.get("titulo"),
        "status_lote": rt.get("Lote_SubStatus_Label") or rt.get("StatusLote"), "modalidade": x.get("LabelModalidade"),
        "judicial": True if rt.get("IsJudicial") else (False if rt.get("IsExtraJudicial") or rt.get("IsParticular") else None),
        "venda_direta": venda, "descricao": desc or x.get("Lote"), "condicoes_pagamento": cond,
        "processo": x.get("NumeroProcesso") or info.get("Número do Processo") or cfg.get("Processo"),
        "vara": x.get("Vara") or info.get("Vara"), "comarca": x.get("Foro") or info.get("Comarca"),
        "exequente": x.get("Autor") or info.get("Autor"), "executado": x.get("Reu") or info.get("Réu"), "comitente": x.get("Comitente"),
        "endereco": end, "bairro": x.get("Lote_Bairro"), "cep": x.get("Lote_CEP"), "cidade": x.get("Cidade"), "uf": x.get("UF"),
        **(dict(latitude=float(coord[0]), longitude=float(coord[1])) if len(coord) >= 2 else {}),
        "valor_avaliacao": x.get("ValorAvaliacao") or x.get("GetValorAvaliacao"), "incremento": rt.get("ValorIncremento"),
        "maior_lance": rt.get("ValorLanceAtual") or None, "qtd_lances": x.get("Lances"), "visitas": x.get("Visitas"),
        "habilitados": x.get("Habilitacoes"), "comissao_pct": x.get("Comissao") or rt.get("Comissao"),
        "aceita_parcelamento": True if rt.get("IsLanceParcelado") else None,
        **pracas(datas, valores, fins),
        **colunas_documentos(docs), **colunas_fotos([f"/imagens/1300x1300/{f['Foto']}" for f in x.get("Fotos") or [] if f.get("Foto")], orig),
        "_onus": onus, "_json": x,
        "_pagina": "".join(f"<p>{html_lib.escape(t)}</p>" for t in (x.get("Lote"), desc, onus, cond) if t)}


def s_url(orig: str, caminho: str | None) -> str | None:
    return f"{orig}/{caminho.lstrip('/')}" if caminho else None


# --- pestanaleiloes.com.br ----------------------------------------------------------------
# A página é montada pelo navegador a partir de uma API pública em JSON: /api/v2/leilao (leilões em loteamento, com os
# ids dos lotes e os tipos de bem), /api/v2/lote/por-leilao?idLeilao=<id> (lotes do leilão, com valores, características,
# documentos e fotos) e /api/v2/lote/caracteristica/tipo (nome de cada característica). Tipo de bem 462 = imóveis.
# Leilões da Lei 9.514 têm duas datas e dois valores. Escrito a partir do HAR que ela gravou no navegador (20/12/2026),
# sem acesso do assistente ao site; o robots.txt libera robôs, mas o site já recusou o coletor (16/12).

PESTANA_IMOVEIS = 462
PESTANA_FOTOS = "https://ged.pestanaleiloes.com.br/ged/"


def _pestana_json(s: Sessao, caminho: str, params: dict | None = None):
    t = s.get(caminho, params, ajax="json")
    try:
        return json.loads(t or "null")
    except ValueError:                                     # veio uma página no lugar dos dados
        titulo = txt(acha(r"(?is)<title[^>]*>(.*?)</title>", t)) or re.sub(r"\s+", " ", t)[:120]
        raise RuntimeError(f"o site respondeu com uma página em vez dos dados (provável proteção contra robôs): {titulo}")


def pestana_listar(s: Sessao) -> dict | None:
    leiloes = _pestana_json(s, "/api/v2/leilao")
    if not isinstance(leiloes, list):
        raise RuntimeError("a página da lista mudou: o leitor precisa ser revisto")
    time.sleep(PAUSA)
    nomes = {t["id"]: t["nome"] for t in _pestana_json(s, "/api/v2/lote/caracteristica/tipo") or []}
    out = {}
    for lei in leiloes:
        if not any(t.get("tipoBem") == PESTANA_IMOVEIS for t in lei.get("subTipoBens") or []):
            continue
        time.sleep(PAUSA)
        for x in _pestana_json(s, "/api/v2/lote/por-leilao", {"idLeilao": lei["id"]}) or []:
            bem = (x.get("bens") or [{}])[0]
            if (bem.get("tipoBem") or {}).get("id") != PESTANA_IMOVEIS:
                continue
            url = s.url(f"/agenda-de-leiloes/{lei['id']}/{x['id']}/{re.sub(r'[^a-z0-9]+', '-', sem_acento(x.get('descricao') or '').lower()).strip('-')}")
            out[url] = {"titulo": x.get("descricao"), "situacao": x.get("status"), "_lote": x, "_leilao": lei, "_nomes": nomes}
    return out or None


def pestana_ler(h: str, url: str, item: dict, orig: str) -> dict:
    x, lei, nomes = item.pop("_lote"), item.pop("_leilao"), item.pop("_nomes")
    bem = (x.get("bens") or [{}])[0]
    car = {nomes.get(c.get("tipo"), str(c.get("tipo"))): c.get("valor") for c in bem.get("caracteristicas") or []
           if c.get("valor") not in (None, "", "Não informado", "Vide Edital")}
    area = lambda k: num_br(acha(r"([\d.,]+)", car.get(k)))
    lei95, info = lei.get("informacoesLei9514") or {}, x.get("informacoesLei9514") or {}
    if info.get("pertenceLei"):
        datas = {1: (lei95.get("dataLeilao1") or "")[:19] or None, 2: (lei95.get("dataLeilao2") or "")[:19] or None}
        valores = {1: info.get("valorLeilao1"), 2: info.get("valorLeilao2")}
    else:
        datas, valores = {1: (lei.get("data") or "")[:19] or None}, {1: x.get("valorInicial") or x.get("lanceMinimo")}
    docs = [(d.get("nome") or "", d["link"]) for d in (bem.get("documentos") or []) + (x.get("documentos") or []) + (lei.get("documentos") or [])
            if d.get("link")]
    nome = lei.get("nome") or ""
    # status do leilão: "Loteamento" é a etapa interna do site (leilão montando os lotes), não venda de loteamento; fica
    # de fora para o filtro não tomar o lote como venda sem pregão (14 lotes de um leilão de 14/12 passaram em 21/12).
    judicial = True if re.search(r"(?i)judicial", nome) else (False if info.get("pertenceLei") or re.search(r"9\.?514", nome) else None)
    comissao = next((b.get("percentualComissao") for b in (x.get("valoresAdicionais") or {}).get("bens") or []), None)
    # Avaliação: a API só a publica em valoresAdicionais.bens[].avaliacaoLeiloeiro (1 de 386 imóveis em 20/12/2026); o texto
    # dos lotes não a cita. Vários bens no lote: soma das avaliações.
    avals = [num_br(str(b["avaliacaoLeiloeiro"])) if isinstance(b.get("avaliacaoLeiloeiro"), str) else b.get("avaliacaoLeiloeiro")
             for b in (x.get("valoresAdicionais") or {}).get("bens") or []]
    avaliacao = sum(a for a in avals if a) or None
    end = ", ".join(v for v in (car.get("Logradouro"), car.get("Nº"), car.get("Complemento")) if v) or None
    desc = car.get("Descrição completa") or bem.get("descricao")
    return {
        "lote_id": str(x["id"]), "leilao_id": str(lei.get("id")), "leilao_titulo": nome or None, "url_leilao": f"{orig}/agenda-de-leiloes/{lei.get('id')}",
        "numero_lote": x.get("numero"), "titulo": x.get("descricao"), "tipo_imovel": car.get("Tipo") or (bem.get("subTipoBem") or {}).get("nome"),
        "status_lote": x.get("status"), "status_leilao": None if lei.get("status") == "Loteamento" else lei.get("status"),
        "modalidade": nome or None, "judicial": judicial,
        "descricao": desc, "observacao": bem.get("observacao"), "debitos_texto": car.get("Débitos"),
        "cidade": car.get("Cidade") or (bem.get("cidade") or {}).get("name") or None, "uf": car.get("UF") or (bem.get("estado") or {}).get("name") or None,
        "bairro": car.get("Bairro"), "endereco": end, "matricula_texto": car.get("Matrícula"),
        "area_privativa": area("Área Privativa"), "area_terreno": area("Área de Terreno"), "area_total": area("Área Total"),
        "area_construida": area("Área Construída"),
        "ocupado": {"ocupado": True, "desocupado": False}.get((car.get("Situação") or "").lower()),
        "permite_visita": {"sim": True, "não": False}.get((car.get("Permite visitação") or "").lower()),
        "valor_avaliacao": avaliacao,
        "incremento": x.get("incrementoMinimo"), "maior_lance": x.get("valor") if x.get("idValor") else None, "comissao_pct": comissao,
        **pracas(datas, valores),
        **colunas_documentos(docs), **colunas_fotos([PESTANA_FOTOS + f["original"] for f in bem.get("imagens") or [] if f.get("original")], orig),
        "_json": {"lote": x, "leilao": {k: v for k, v in lei.items() if k != "lotes"}},
        "_pagina": "".join(f"<p>{html_lib.escape(t)}</p>" for t in (x.get("descricao"), desc, bem.get("observacao")) if t)}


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

# --- arremate.lel.br (Marcos Quadros, RS) ------------------------------------------------------------------------
# Sistema próprio (Studio317). Uma lista por tipo de leilão, com cartões ("Ordem do Leilão", "ITEM", Início/Final,
# Valor Atual, Lance Mínimo, situação) que levam a detalhes/<id>: descrição (processo, praças, avaliação), forma de
# pagamento, observação, edital e fotos. Nas listas há gado e veículos que os filtros comuns não reconhecem ("Lote de
# Gado", "Fiorino", "GOLF"): só os cartões com título de imóvel são abertos. A venda direta (venda da Justiça do
# Trabalho por iniciativa particular) não tem página de lote: cada cartão já traz título, descrição, edital e fotos.

ARREMATE_LISTAS = {"leiloes-judiciais": "Leilões judiciais", "leilao/judiciais-trt4": "Leilões judiciais TRT4",
                   "leiloes-particulares": "Leilão particular", "leiloes-governamentais": "Leilão de órgãos de governo"}
_ORDINAL = {"primeiro": 1, "segundo": 2, "terceiro": 3}


def _arremate_cartoes(h: str) -> list[dict]:
    out = []
    for c in re.split(r'<div class="meu-card', h)[1:]:
        i = acha(r'href="detalhes/(\d+)"', c)
        if not i:
            continue
        rot = {txt(k).rstrip(": "): txt(v) for k, v in re.findall(
            r'(?s)class="card-label">(.*?)</(?:div|span)>\s*<(?:div|span) class="(?:card-value|valor|titulo-item)[^"]*">(.*?)</(?:div|span)>', c)}
        out.append({"id": i, "titulo": rot.get("ITEM"), "situacao": txt(acha(r'(?s)class="status-[^"]*">(.*?)</span>', c)) or None,
                    "ordem": rot.get("Ordem do Leilão"), "inicio": rot.get("Início"), "final": rot.get("Final"),
                    "encerramento": rot.get("Encerramento"), "valor_atual": rot.get("Valor Atual"), "lance_minimo": rot.get("Lance Mínimo")})
    return out


def _arremate_vendas(h: str) -> dict:
    """{id: html do cartão} da venda direta."""
    return {acha(r'data-gallery="galeria-(\d+)"', c) or acha(r'<h4[^>]*>(.*?)</h4>', c): c
            for c in re.split(r'<div class="col-12 mt-10 galeria">', h)[1:] if "<h4" in c}


def arremate_listar(s: Sessao) -> dict | None:
    out, cartoes, vazias = {}, 0, 0
    for caminho, nome in ARREMATE_LISTAS.items():
        h = s.get(caminho)
        time.sleep(PAUSA)
        vazias += "No momento não há itens" in txt(h)
        for c in _arremate_cartoes(h):
            cartoes += 1
            if texto_de_imovel(c["titulo"]):
                out[s.url(f"/detalhes/{c['id']}")] = {"titulo": c["titulo"], "situacao": c["situacao"], "lista": nome, "cartao": c}
    h = s.get("venda-direta")
    vendas = _arremate_vendas(h)
    for i, c in vendas.items():
        titulo = txt(acha(r'(?s)<h4[^>]*>(.*?)</h4>', c))
        if texto_de_imovel(titulo, txt(c)):
            out[s.url(f"/venda-direta#{i}")] = {"titulo": titulo, "situacao": "Venda Direta", "lista": "Venda direta", "_pedir": "venda-direta", "id": i}
    if out:
        return out
    return None if cartoes + len(vendas) or vazias else {}     # nada nas listas e sem o aviso do site: o site mudou


def _arremate_texto(t: str, titulo: str | None) -> dict:
    """Comissão ("Taxa leiloeiro 5%", "5% pelo arrematante") e campo em hectares."""
    comissao = acha(r"(?i)taxa\D{0,25}?(\d+(?:,\d+)?)\s*%", t) or acha(r"(?i)(\d+(?:,\d+)?)\s*%\s*(?:pelo arrematante|ao leiloeiro)", t)
    return {"comissao_pct": num_br(comissao),
            "tipo_imovel": "Rural" if re.search(r"(?i)\bhectares?\b|\bfra[çc][ãa]o de campo\b", f"{titulo} {t}") else None}


def _arremate_docs_fotos(h: str, orig: str) -> dict:
    docs = [(txt(n), html_lib.unescape(u)) for u, n in re.findall(r'(?s)<a href="([^"]+/arquivos/[^"]+)"[^>]*>(.*?)</a>', h)]
    docs = [(n if re.search(r"(?i)edital|matr", n) else f"edital {n}" if re.search(r"(?i)edital", u) else n, u) for n, u in docs]
    fotos = [u for u in re.findall(r'href="([^"]+/fotos/[^"]+)"', h) if "semfoto" not in u and "/thumb_" not in u]
    return {**colunas_documentos(docs), **colunas_fotos(fotos, orig)}


def arremate_ler(h: str, url: str, item: dict, orig: str) -> dict | None:
    if "#" in url:                                                   # venda direta: os dados estão no cartão
        c = _arremate_vendas(h).get(item["id"])
        if c is None:
            return None
        descricao = linhas(acha(r'(?s)<div class="descricao">(.*?)</div>', c))
        t = txt(c)
        processo = acha(r"Processo_(\d{7}-\d{2}_\d{4}_\d_\d{2}_\d{4})", c)
        return {
            "lote_id": f"vd-{item['id']}", "titulo": item["titulo"], "descricao": descricao, "modalidade": "Venda Direta",
            "venda_direta": True, "judicial": True if re.search(r"(?i)justi[çc]a do trabalho|\btrt", t) else None,
            "processo": processo.replace("_", ".") if processo else None,
            **_arremate_texto(t, item["titulo"]),
            "data_limite_propostas": data_br(acha(r"(?i)prazo[^.]{0,40}?propostas?\s+(?:em|at[ée](?: o)?(?: dia)?)\s+(\d{2}/\d{2}/\d{4})", t)),
            **_arremate_docs_fotos(c, orig),
            "_pagina": f"<p>{html_lib.escape(item['titulo'])}</p><p>{html_lib.escape(descricao or '')}</p>"}
    c = item["cartao"]
    corpo = h[h.find("item-conteudo"):h.find('id="lista-lances"')]
    descricao = linhas(acha(r'(?s)Descri\S+o:</span>(.*?)</div>', corpo))
    pagamento = linhas(acha(r'(?s)<div class="col-md-6 text-left fs-obs-8">(.*?)</div>', corpo))
    observacao = linhas(acha(r'(?s)Observa\S+o:</span>(.*?)</div>', corpo))
    t = txt(descricao)
    avaliacao = reais(r"(?i)avaliad[oa]s? em", t)
    # "dia 08 de março de 2027 a partir das 11h o encerramento dos lances relativos ao primeiro leilão"
    datas = {_ORDINAL[n.lower()]: data_escrita(f"{d} {hora}h") for d, hora, n in re.findall(
        r"(?i)\bdia\s+(\d{1,2}\s+de\s+\w+\s+de\s+\d{4})(?:\s+a partir das\s+(\d{1,2})\s*h)?.{0,80}?\b(primeiro|segundo|terceiro)\s+leil", t)}
    if not datas:
        datas = {1: data_br(c.get("final")) or data_br(c.get("inicio"))}
    regra = f"{t} {txt(observacao)}"
    valores = {1: avaliacao if re.search(r"(?i)primeiro leil\S+o[^.]{0,30}?valor da avalia", regra) else None,
               2: avaliacao / 2 if avaliacao and re.search(r"(?i)segundo leil\S+o[^.]{0,40}?(?:metade|50\s*%)", regra) else None}
    judicial = "judicia" in item["lista"]
    return {
        "lote_id": c["id"], "numero_lote": c.get("ordem"), "leilao_titulo": item["lista"],
        "modalidade": "Judicial" if judicial else item["lista"], "judicial": judicial or None,
        "descricao": descricao, "observacao": observacao, "condicoes_pagamento": pagamento,
        "processo": acha(PROCESSO, t), "valor_avaliacao": avaliacao,
        "exequente": acha(r"EXEQUENTE\s*:\s*(.+?)\s+EXECUTAD", t), "executado": acha(r"EXECUTAD[OA]S?\s*:\s*(.+?)(?:\s+dia\s+\d|$)", t),
        "incremento": num_br(acha(r"(?i)INCREMENTO.{0,30}?R\$\s*([\d.]+,\d{2})", txt(pagamento) + " " + txt(observacao))),
        **_arremate_texto(f"{t} {txt(pagamento)} {txt(observacao)}", item["titulo"]),
        **pracas(datas, valores),
        **_arremate_docs_fotos(corpo, orig)}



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
    "sodresantoro.com.br": (sodre_listar, sodre_ler),
    "mgl.com.br": (mgl_listar, mgl_ler),
    "pestanaleiloes.com.br": (pestana_listar, pestana_ler),
    "leilo.com.br": (leilo_listar, leilo_ler),
    "molgado.com.br": (molgado_listar, molgado_ler),
    "prosalemleiloes.com.br": (prosalem_listar, prosalem_ler),
    "arremate.lel.br": (arremate_listar, arremate_ler),
}

# Protegidos contra robôs (Sodré: Azion, 403; MGL: Cloudflare, 403; Pestana: Radware/perfdrive): o Chrome de verdade
# passou nos três em 20/12/2026 (individuais.py os lê por navegador.py)
SITES_COM_NAVEGADOR = {"sodresantoro.com.br", "mgl.com.br", "pestanaleiloes.com.br"}

SITES.update(dict.fromkeys(("evaleiloes.com.br", "finattoleiloes.com.br", "mendesleiloes.com.br"), (evento_listar, evento_ler)))
SITES.update(dict.fromkeys(("loteleiloes.com.br", "maleiloesro.com.br", "saleiloes.com.br", "superdiasleiloes.com.br"), (ivan_listar, ivan_ler)))
SITES.update(dict.fromkeys(("fauthleiloes.com.br", "luizcampolina.com.br", "ghisimachadoleiloes.com.br"), (woo_listar, woo_ler)))
SITES_COM_JSON = {"nordesteleiloes.com", "batistaleiloes.com.br", "odarlicanezinleiloes.com.br", "fernandafreireleiloes.com.br",
                  "lorranaleiloes.com.br", "ruamgotardoleiloes.com.br", "leiloeiro.lel.br", "webleiloes.com.br"}
