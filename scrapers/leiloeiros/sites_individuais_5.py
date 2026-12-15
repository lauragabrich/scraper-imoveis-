"""Sites individuais, 5ª parte (ver individuais.py e sites_individuais.py).

Sites pequenos que muitas vezes não têm nenhum imóvel à venda. Aqui `listar` devolve None quando o próprio site diz que
não há nada aberto (não é falha) e só dá erro quando a página não tem mais o formato esperado.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import time

from .comum import num_br, rotulo_saiu, sem_acento, texto_de_imovel, titulo_de_nao_imovel
from .html_util import PAUSA, Sessao, acha, colunas_documentos, colunas_fotos, data_br, linhas, links_de_arquivo, reais, sem_codigo, txt
from .sites_individuais import PROCESSO, pracas
from .sites_individuais_2 import inteiro
from .sites_individuais_3 import data_utc, deseulance_ler, deseulance_listar, documentos, nordeste_ler, nordeste_listar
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
    conferir(txt(inicial), r"Total dos items|Todos os itens|Página \d+ d")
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
        lista = json.loads(s.get("/wp-json/wc/store/v1/products", {"per_page": 100, "page": pagina, "orderby": "date", "order": "desc"}) or "null")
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


# Sites que repetem o catálogo de outro já lido: entram com o mesmo leitor e saem marcados em catalogo_repetido_de.
REPETIDOS = {
    "pedrooliveiraleiloeiro.com.br": (sumare_listar, sumare_ler),
    "willianquencaleiloeiro.com.br": (sumare_listar, sumare_ler),
    "nordesteleiloes.com": (nordeste_listar, nordeste_ler),
    "deseulance.com.br": (deseulance_listar, deseulance_ler),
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
}
SITES.update(dict.fromkeys(("evaleiloes.com.br", "finattoleiloes.com.br", "mendesleiloes.com.br"), (evento_listar, evento_ler)))
SITES.update(dict.fromkeys(("loteleiloes.com.br", "maleiloesro.com.br", "saleiloes.com.br", "superdiasleiloes.com.br"), (ivan_listar, ivan_ler)))
SITES.update(dict.fromkeys(("fauthleiloes.com.br", "luizcampolina.com.br", "ghisimachadoleiloes.com.br"), (woo_listar, woo_ler)))
SITES_COM_JSON = {"nordesteleiloes.com"}
