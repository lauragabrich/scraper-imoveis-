"""
Sites de leiloeiros feitos pela MSIS (msis.com.br; ASP clássico: Principal.asp, Leilao.asp).
Exemplos: mklance, tostesleiloeiro, onildobastos, octaviovianna (quase todos do RJ).

Como funciona
-------------
Não há API aberta: tudo sai das páginas HTML (a navegação é por formulário POST).
    /Principal.asp            (POST pag=N) cartões dos leilões, 12 por página, com a situação no botão
                              (ABERTO PARA LANCES, VENDIDO, ENCERRADO...) e o código abrirDetalhesLeilao('zz')
    /Leilao.asp?zz=<código>   (POST pag=N) página do leilão: modalidade, código, título (vara, processo),
                              resumo, edital (Edital.asp?na=N), visitas e os lotes, cada um com número, código,
                              descrição, situação, abertura dos lances / data do leilão / fechamento e lance
                              inicial de cada leilão (1º, 2º, 3º), incremento, visitação, retirada (posse),
                              observação e a 1ª foto
O lote não tem categoria: é imóvel pelo título e pela descrição (comum.texto_de_imovel).

1. --descobrir: reconhece a plataforma pela página Principal.asp (link msis.com.br).
   Resultado: dados/msis_sites.csv.
2. Coleta: por site, todas as páginas de leilões, a página de cada leilão aberto (e as páginas de lotes
   dele). Pausa de 0,5 s entre pedidos.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import time
from datetime import date, datetime
from urllib.parse import urljoin

import pandas as pd
import requests

from .comum import (RAIZ, Gravador, cidade_do_titulo, completar_pelo_texto, ler_sites, limpar_html, linha_vazia,
                    lote_de_teste, num_br, rotulo_saiu, sem_pregao, texto_da_pagina, texto_de_imovel)

PLATAFORMA = "msis"
SITES_PLATAFORMA = RAIZ / "dados" / "msis_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 0.5
MAX_PAGINAS = 60
MARCA = re.compile(r"www\.msis\.com\.br", re.I)
FORM = {"pesq": "", "dest": "", "pag": "", "n": "", "e": "", "acaoDest": ""}
CARTAO_FORA = re.compile(r"vendid|encerrad|arrematad|cancelad|suspens|retirad|prejudicad", re.I)


class Sessao:
    def __init__(self, origin: str):
        self.origin = origin.rstrip("/")
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA

    def pedir(self, caminho: str, dados: dict | None = None, tentativas: int = 4) -> str:
        url = caminho if caminho.startswith("http") else f"{self.origin}/{caminho.lstrip('/')}"
        erro = ""
        for t in range(tentativas):
            try:
                r = self.s.post(url, data=dados, timeout=90) if dados is not None else self.s.get(url, timeout=90)
                if r.status_code == 200:
                    return r.content.decode("utf-8", errors="replace")
                if r.status_code == 404:
                    return ""
                erro = f"HTTP {r.status_code}"
            except requests.RequestException as e:
                erro = type(e).__name__
            if t < tentativas - 1:
                espera = (5, 20, 60)[t]
                print(f"    {url}: {erro}; nova tentativa em {espera} s", flush=True)
                time.sleep(espera)
        raise RuntimeError(f"{url}: {erro}")


def descobrir(dominios: list[str] | None = None) -> pd.DataFrame:
    """A página inicial só redireciona por JavaScript para Principal.asp: testa essa página."""
    from urllib.parse import urlsplit
    sites = ler_sites()
    if dominios:
        sites = sites[sites["dominio"].isin(dominios)]
    achados = []
    for s in sites.itertuples():
        d = s.dominio.strip().lower()
        base = d[4:] if d.startswith("www.") else d
        for origin in (f"https://www.{base}", f"https://{base}"):
            try:
                r = requests.get(origin + "/Principal.asp", headers={"User-Agent": UA}, timeout=30)
            except requests.RequestException:
                continue
            if r.status_code == 200 and MARCA.search(r.text):
                p = urlsplit(r.url)
                achados.append({"dominio": d, "origin": f"{p.scheme}://{p.netloc}", "leiloeiros": s.leiloeiros,
                                "estados": s.estados, "plataforma_pista": s.plataforma_pista})
                print(f"  {d}", flush=True)
                break
    df = pd.DataFrame(achados)
    df.to_csv(SITES_PLATAFORMA, index=False)
    return df


def _texto(h: str | None) -> str | None:
    if not h:
        return None
    t = re.sub(r"\s+", " ", limpar_html(h) or "").strip()
    return t or None


def _valor(t: str | None) -> float | None:
    m = re.search(r"([\d.]+,\d{2})", t or "")
    v = num_br(m.group(1)) if m else None
    return v if v else None


def _data_br(t: str | None) -> str | None:
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})(?:\D{1,16}?(\d{1,2})[:h](\d{2}))?", t or "")
    if not m:
        return None
    d, mes, a, h, mi = m.groups()
    return f"{a}-{mes}-{d}T{int(h or 0):02d}:{mi or '00'}:00"


# --- página de leilões -----------------------------------------------------------------------------

def cartoes(h: str) -> list[dict]:
    """Cartões de Principal.asp: código zz, situação (botão) e o texto do cartão."""
    out = []
    for bloco in re.split(r'<div id="divAnuncio\d+_\d+"', h or "")[1:]:
        z = re.search(r"abrirDetalhesLeilao\('(\d+)'\)", bloco)
        if not z:
            continue
        st = re.search(r'value="([^"]+)" class="classBotao"', bloco)
        out.append({"zz": z.group(1), "situacao": st.group(1).strip() if st else None, "texto": _texto(bloco)})
    return out


def total_paginas(h: str) -> int:
    ns = [int(n) for n in re.findall(r"pagina\((\d+)\)", h or "")]
    return max(ns) if ns else 1


# --- página do leilão -> linhas ---------------------------------------------------------------------

def cabecalho(h: str) -> dict:
    m = re.search(r"Leil[ãa]o\s*<span class=\"Negrito\">([^<]+)</span>\s*c[óo]d\s*([\d/]+)", h)
    t = re.search(r'<span class="Letra26 CorBranca Negrito"[^>]*>(.*?)</span>', h, re.S)
    r = re.search(r'<div class="Letra18 CorCinzaEsc"[^>]*align="justify">(.*?)</div>', h, re.S)
    ed = re.findall(r"abrirEdital\((\d+)\);\"[^>]*>.*?<br>\s*([^<]+)</a>", h, re.S)
    v = re.search(r'<span class="Negrito">Visitas:</span>\s*([\d.]+)', h)
    return {"modalidade": m.group(1).strip() if m else None, "codigo": m.group(2) if m else None,
            "titulo": _texto(t.group(1)) if t else None, "resumo": _texto(r.group(1)) if r else None,
            "documentos": [(n.strip(), f"Edital.asp?na={i}") for i, n in ed],
            "visitas": num_br(v.group(1)) if v else None}


def blocos_de_lote(h: str) -> list[str]:
    return re.split(r'(?=<span class="Negrito">Lote n[ºo°])', h or "")[1:]


def _campo(bloco: str, rotulo: str) -> str | None:
    m = re.search(rf'<div class="Letra14 Negrito"[^>]*>\s*{rotulo}\s*:?\s*</div>\s*<div class="Letra14[^"]*"[^>]*>(.*?)</div>',
                  bloco, re.S | re.I)
    return _texto(m.group(1)) if m else None


def pracas(bloco: str) -> dict:
    """{1: {'abertura', 'data', 'fechamento', 'lance'}, ...} dos quadros '1° Leilão' e, na venda direta, '1ª Data'."""
    out = {}
    partes = re.split(r'<div class="Letra14 Negrito"[^>]*>\s*(\d)\s*(?:[°º]\s*Leil[ãa]o|ª\s*Data)\s*</div>', bloco)
    for n, corpo in zip(partes[1::2], partes[2::2]):
        corpo = re.split(r"Incremento m[íi]nimo|Visita&ccedil;|<div class=\"Letra14 Negrito\"[^>]*>\s*\d\s*(?:[°º]\s*Leil|ª\s*Data)", corpo)[0]
        lance = re.search(r"Lance inicial</div>\s*(?:<[^>]+>\s*)*([\d.]+,\d{2})", corpo)
        out[int(n)] = {"abertura": _data_br(_campo(corpo, "(?:Abertura dos lances|Data de Abertura)")),
                       "data": _data_br(_campo(corpo, "(?:Data do leil[ãa]o|In[íi]cio do preg[ãa]o ao vivo)")),
                       "fechamento": _data_br(_campo(corpo, "(?:Fechamento|Data de Encerramento)")),
                       "lance": num_br(lance.group(1)) if lance else None}
    return out


def linha_do_lote(bloco: str, pagina: str, site: dict, zz: str, cab: dict | None = None) -> dict:
    origin = site["origin"].rstrip("/")
    cab = cab or cabecalho(pagina)
    b = re.sub(r"<script\b.*?</script>|<style\b.*?</style>", "", bloco, flags=re.S | re.I)
    m = re.search(r'Lote n[ºo°]\s*([^<]+)</span>.*?c[óo]d do lote\s*([\d/]+)', b, re.S)
    numero, cod_lote = (m.group(1).strip(), m.group(2)) if m else (None, None)
    m = re.search(r'<div class="Letra14 CorCinzaEsc"[^>]*align="justify">(.*?)</div>', b, re.S)
    descricao = None
    if m:
        d = re.sub(r"<br\s*/?>|</p>", "\n", m.group(1))
        descricao = "\n".join(x for x in (re.sub(r"\s+", " ", ln).strip()
                                          for ln in html_lib.unescape(re.sub(r"<[^>]+>", " ", d)).splitlines()) if x) or None
    m = re.search(r'<div class="Letra18 CorBranca Negrito"[^>]*><div[^>]*>([^<]+)</div>', b)
    status = _texto(m.group(1)) if m else None
    pr = pracas(b)
    datas = {n: p.get("fechamento") or p.get("data") for n, p in pr.items() if p.get("fechamento") or p.get("data")}
    hoje = datetime.now().isoformat(timespec="minutes")
    abertas = [n for n in sorted(datas) if datas[n] >= hoje]
    praca_atual = abertas[0] if abertas else (max(datas) if datas else None)
    lances = {n: p["lance"] for n, p in pr.items() if p.get("lance")}
    # a foto fica antes do bloco do lote: procura na página pelo código (Arquivos/000607/000607_002385_02_1174.jpg)
    fotos = []
    if cod_lote and "/" in cod_lote:
        lei, lot = cod_lote.split("/")[:2]
        fotos = [urljoin(origin + "/", u) for u in dict.fromkeys(re.findall(
            rf'src="(Arquivos/0*{lei}/0*{lei}_0*{lot}_[^"]+\.(?:jpe?g|png|webp))"', pagina, re.I))]
    m = re.search(r"(\d+)\s+imagens?", b) or re.search(r"(\d+)\s+imagens?", pagina)
    qtd_fotos = int(m.group(1)) if m else len(fotos)
    observacao = _campo(b, "Observa(?:&ccedil;|ç)(?:&atilde;|ã)o")
    visitacao = _campo(b, "Visita(?:&ccedil;|ç)(?:&atilde;|ã)o")
    retirada = _campo(b, "Retirada")
    m = re.search(r"acessarAuditorio\('[^']*','([^']*)'", b)
    externo = m.group(1) if m and m.group(1).startswith("http") else None
    docs = [(n, urljoin(origin + "/", u)) for n, u in cab.get("documentos") or []]
    # PDFs do lote: abrirPDF('007487','007487_..._016553.pdf') com o nome embaixo do ícone ("RGI - Ônus Reais")
    docs += [(_texto(n) or "Documento", f"{origin}/Arquivos/{pasta}/{arq}") for pasta, arq, n in
             re.findall(r"abrirPDF\('([^']+)','([^']+)'\);?\"[^>]*>.*?<br>([^<]*)</a>", b, re.S)]
    titulo_leilao = cab.get("titulo") or ""
    if not status and not datas:                    # quadro sem data: "A MARCAR" / "EM BREVE"
        m = re.search(r">\s*(A MARCAR|EM BREVE)\s*<", b, re.I)
        status = m.group(1).upper() if m else None
    venda_direta = bool(re.search(r"venda direta", f"{status or ''} {titulo_leilao}", re.I))
    avaliacao = re.search(r"(?:AVALIA[ÇC][ÃA]O|AVALIAD[OA]S?\s+(?:EM|POR))\b[^R\d]{0,40}R\$\s*([\d.]+,\d{2})", descricao or "", re.I)
    processo = re.search(r"\d{7}-\d{2}\.\d{4}\.\d\.\d{2}\.\d{4}", titulo_leilao)

    modalidade = cab.get("modalidade")
    if re.fullmatch(r"(?i)\s*(?:online|presencial|on-?line\s*(?:/|e)\s*presencial|presencial\s*(?:/|e)\s*on-?line)\s*", modalidade or ""):
        modalidade = None                               # é a forma do leilão, não a modalidade
    tipo = re.search(r"(?i)\bleil[ãa]o\s+(extrajudicial|judicial)\b", f"{titulo_leilao} {cab.get('resumo') or ''} {(descricao or '')[:300]}")
    if not modalidade and tipo:
        modalidade = tipo.group(1).capitalize()
    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": cod_lote, "numero_lote": numero, "url_lote": f"{origin}/Leilao.asp?zz={zz}",
        "leilao_id": (cab.get("codigo") or "").split("/")[0] or None, "url_leilao": f"{origin}/Leilao.asp?zz={zz}",
        "leilao_titulo": titulo_leilao or None, "modalidade": modalidade,
        "judicial": False if modalidade == "Extrajudicial" else True if modalidade == "Judicial" or re.search(r"\bvara\b|\bVF\b|ju[íi]zo|tribunal|trabalho|\d{7}-\d{2}\.", titulo_leilao, re.I) else None,
        "venda_direta": venda_direta, "valor_avaliacao": num_br(avaliacao.group(1)) if avaliacao else None,
        "status_lote": status, "praca_atual": praca_atual,
        "data_abertura_lances": (pr.get(praca_atual) or {}).get("abertura") or (pr.get(1) or {}).get("abertura"),
        "data_1_praca": datas.get(1), "data_2_praca": datas.get(2), "data_3_praca": datas.get(3),
        "data_encerramento": datas[max(datas)] if datas else None,
        "lance_inicial_1": lances.get(1), "lance_inicial_2": lances.get(2), "lance_inicial_3": lances.get(3),
        "lance_inicial_atual": lances.get(praca_atual) if praca_atual in lances else (lances[max(lances)] if lances else None),
        "incremento": _valor(_campo(b, "Incremento m[íi]nimo")),
        "visitas": cab.get("visitas"),
        "titulo": cab.get("resumo") or (descricao or "")[:200] or None, "descricao": descricao,
        "processo": processo.group(0) if processo else None,
        "condicoes_pagamento": observacao,
        "fotos": " | ".join(fotos) or None, "qtd_fotos": qtd_fotos,
        "url_edital": " | ".join(u for n, u in docs if "edital" in n.lower()) or None,
        "url_matricula": " | ".join(u for n, u in docs if re.search(r"\brgi\b|matr[íi]c|[ôo]nus reais", n, re.I)) or None,
        "outros_documentos": " | ".join([u for n, u in docs if not re.search(r"edital|\brgi\b|matr[íi]c|[ôo]nus reais", n, re.I)] + ([externo] if externo else [])) or None,
        "json_original": json.dumps({"cabecalho": cab, "pracas": pr, "visitacao": visitacao, "retirada": retirada,
                                     "observacao": observacao, "link_externo": externo, "codigo_zz": zz},
                                    ensure_ascii=False),
        "texto_pagina": texto_da_pagina(bloco),
        "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    for t in (cab.get("resumo"), titulo_leilao, descricao):      # a cidade só aparece nos textos ("... - NITERÓI/RJ")
        linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(t)
        if linha["cidade_titulo"]:
            break
    completar_pelo_texto(linha, cab.get("resumo"), descricao, visitacao, retirada, observacao)
    return linha


def lote_aberto(linha: dict, hoje: str | None = None) -> bool:
    if rotulo_saiu(linha.get("status_lote")):
        return False
    d = linha.get("data_encerramento")
    return not d or sem_pregao(linha) or d >= (hoje or date.today().isoformat())


class MsisColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print("[msis] --incluir-encerrados não implementado: coleta só os leilões abertos", flush=True)
        self.escopo = "abertos"

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        h = sessao.pedir("Principal.asp")
        todos = cartoes(h)
        for pg in range(2, min(total_paginas(h), MAX_PAGINAS) + 1):
            time.sleep(PAUSA)
            todos += cartoes(sessao.pedir("Principal.asp", dict(FORM, pag=str(pg))))
        abertos = [c for c in {c["zz"]: c for c in todos}.values()
                   if not CARTAO_FORA.search(c.get("situacao") or "") and not lote_de_teste(c.get("texto"))]
        linhas, lidos = [], 0
        for c in abertos:
            time.sleep(PAUSA)
            pag = sessao.pedir(f"Leilao.asp?zz={c['zz']}", dict(FORM))
            cab = cabecalho(pag)
            paginas = [pag]
            m = re.search(r"Total:\s*\d+\s*lotes?\s*/\s*(\d+)\s*p[áa]gina", pag)
            for p in range(2, min(int(m.group(1)) if m else 1, MAX_PAGINAS) + 1):
                time.sleep(PAUSA)
                paginas.append(sessao.pedir(f"Leilao.asp?zz={c['zz']}", dict(FORM, pag=str(p))))
            for pg in paginas:
                for bloco in blocos_de_lote(pg):
                    lidos += 1
                    linha = linha_do_lote(bloco, pg, site, c["zz"], cab)
                    if not texto_de_imovel(linha["titulo"], linha["descricao"]) or lote_de_teste(linha["descricao"]):
                        continue
                    if lote_aberto(linha):
                        linhas.append(dict(linha, escopo_coleta=self.escopo))
        print(f"    {len(todos)} leilões ({len(abertos)} abertos); {lidos} lotes lidos, {len(linhas)} imóveis", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
