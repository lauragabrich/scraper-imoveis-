"""
D1 Lance (d1lance.com.br): site próprio (Laravel + Livewire), judicial, extrajudicial e venda direta.

Como funciona
-------------
Os dados vêm no HTML, dentro do atributo wire:snapshot de cada componente (JSON com as listas marcadas como
[valor, {"s": "arr"}], ver _limpar):
    /navegar-pelo-mapa?categoria_id=1    componente "listagem-de-leiloes": TODOS os lotes de imóveis de uma vez
                                         (id, título, status, modalidade, praças, latitude/longitude, categoria)
    /lote/<slug>/<id>                    componente "sidebar": ficha do lote (praças, último lance, incremento,
                                         endereço, leilão, processo, comitente, bens com avaliação, ocupação,
                                         matrícula, quartos, áreas, IPTU e condomínio mensais, fotos)
    /ver_documento_lote/<id>             JSON com o caminho do PDF (edital, matrícula, laudo...) no servidor
                                         de arquivos (MIDIA)
Os dados de quem deu lance ou se habilitou não são guardados.

Sites: dados/d1lance_sites.csv (um site).
"""
from __future__ import annotations

import html as html_lib
import json
import re
import time
from datetime import datetime

import requests

from .comum import (RAIZ, Gravador, cidade_do_titulo, completar_pelo_texto, limpar_html, linha_vazia, lote_de_teste,
                    num_br, texto_da_pagina)
from .rotulos import completar_pelos_rotulos, sem_falso_onus

PLATAFORMA = "d1lance"
SITES_PLATAFORMA = RAIZ / "dados" / "d1lance_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 1.0
LISTA = "/navegar-pelo-mapa?categoria_id=1"
MIDIA = "https://midia.d1lance.com.br/public/"
# Pedaços da ficha que não vão para o json_original: pessoas que deram lance e textos longos repetidos.
FORA_DO_JSON = {"ultimo_lance", "cliente_resumido", "cliente_resumido_do_ultimo_lance", "habilitacoesCliente",
                "habilitacao", "habilitacoes", "arrematacao", "arrematacoes_conjunto", "leilao_detalhes"}


class Sessao:
    def __init__(self, origin: str):
        self.origin = origin.rstrip("/")
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA})

    def get(self, caminho: str, tentativas: int = 4) -> str:
        url = caminho if caminho.startswith("http") else f"{self.origin}/{caminho.lstrip('/')}"
        erro = ""
        for t in range(tentativas):
            try:
                r = self.s.get(url, timeout=120)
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


def _limpar(x):
    """[valor, {"s": "arr"}] -> valor, em todos os níveis; textos que são JSON viram objetos."""
    if isinstance(x, list):
        if len(x) == 2 and isinstance(x[1], dict) and "s" in x[1]:
            return _limpar(x[0])
        return [_limpar(v) for v in x]
    if isinstance(x, dict):
        return {k: _limpar(v) for k, v in x.items()}
    if isinstance(x, str) and x[:1] in ("{", "["):
        try:
            return _limpar(json.loads(x))
        except ValueError:
            return x
    return x


def componente(h: str, nome: str) -> dict | None:
    """Dados do 1º componente Livewire com esse nome."""
    for m in re.finditer(r'wire:snapshot="([^"]*)"', h):
        try:
            j = json.loads(html_lib.unescape(m.group(1)))
        except ValueError:
            continue
        if (j.get("memo") or {}).get("name") == nome:
            return _limpar(j.get("data"))
    return None


def _data(t) -> str | None:
    m = re.match(r"(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})", str(t or ""))
    if not m or m.group(1) >= "2090":            # venda direta sem prazo vem como 2099-12-31
        return None
    return f"{m.group(1)}T{m.group(2)}"


def _num(v) -> float | None:
    """'1267073.16' (ponto decimal) ou '82,66' (vírgula); 0 = não informado."""
    if v in (None, "", False):
        return None
    if isinstance(v, (int, float)):
        return float(v) or None
    s = str(v).strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", s):
        return float(s) or None
    m = re.search(r"\d[\d.]*(?:,\d+)?", s)
    return (num_br(m.group(0)) or None) if m else None


def _int(v) -> int | None:
    m = re.search(r"\d+", str(v)) if v not in (None, "") else None
    return int(m.group(0)) if m else None


def _nome(v) -> str | None:
    """Campo de texto com HTML, vários nomes -> 'A | B'."""
    partes = re.split(r"<(?:div|br|p)[^>]*>|</(?:div|p)>|\n", html_lib.unescape(str(v or "")))
    nomes = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", p)).strip(" \xa0;") for p in partes]
    return " | ".join(dict.fromkeys(n for n in nomes if n and n not in ("-", "N/A"))) or None


def _sem_pessoas(x):
    if isinstance(x, dict):
        return {k: _sem_pessoas(v) for k, v in x.items() if k not in FORA_DO_JSON}
    return [_sem_pessoas(v) for v in x] if isinstance(x, list) else x


def documentos_da_pagina(h: str) -> dict[str, str]:
    """id do documento -> nome ('matrícula', 'edital_completo...')."""
    out = {}
    for tag in re.findall(r"<a\b[^>]*download_documento_lote[^>]*>", h):
        nome, i = re.search(r'data-arquivo="([^"]*)"', tag), re.search(r'data-id="(\d+)"', tag)
        if i and 'data-restrito="1"' not in tag:
            out[i.group(1)] = html_lib.unescape(nome.group(1)) if nome else ""
    return out


def links_dos_lotes(h: str) -> dict[str, str]:
    return {i: u for u, i in re.findall(r'(https?://[^"\s&]+/lote/[^"/\s&]+/(\d+))', h)}


def linha_do_lote(h: str, item: dict, site: dict, url: str, documentos: dict[str, list[str]] | None = None) -> dict:
    """h = página do lote; item = o lote na lista do mapa; documentos = {'edital'|'matricula'|'outros': [urls]}."""
    dados = componente(h, "sidebar") or {}
    lote = dados.get("lote") or {}
    leilao = lote.get("leilao") or {}
    processo = leilao.get("processo") or {}
    bens = [b for b in lote.get("bens_do_lote") or [] if isinstance(b, dict)]
    imoveis = [b["imovel"] for b in bens if isinstance(b.get("imovel"), dict)]
    imovel = imoveis[0] if len(imoveis) == 1 else {}        # lote com vários bens: os campos não servem para o lote
    local = next((e for e in lote.get("localizacao_dos_bens") or [] if isinstance(e, dict)), {}) or \
        next((b["endereco"] for b in bens if isinstance(b.get("endereco"), dict)), {})
    modalidade = item.get("modalidade") or (lote.get("leilao_detalhes") or {}).get("modalidade")
    direta = lote.get("venda_direta") or item.get("venda_direta") or {}
    pracas = [p for p in lote.get("pracas_do_lote") or item.get("pracas_do_lote") or [] if isinstance(p, dict)]
    agora = datetime.now().isoformat(timespec="seconds")
    i = next((n for n, p in enumerate(pracas) if (_data(p.get("termino")) or "") > agora), len(pracas) - 1 if pracas else None)
    atual = pracas[i] if i is not None else {}
    fins = [_data(p.get("termino")) for p in pracas]
    descricao = limpar_html(lote.get("descricao_lote"))
    titulo = " - ".join(t for t in (lote.get("titulo_do_lote") or item.get("titulo_do_lote"),
                                    lote.get("subtitulo_do_lote") or item.get("subtitulo_do_lote")) if t) or None
    cidade = (local.get("cidade") or {}).get("nome") if isinstance(local.get("cidade"), dict) else None
    uf = (local.get("estado") or {}).get("sigla") if isinstance(local.get("estado"), dict) else None
    fotos = [MIDIA + m["midias"]["url"] for m in lote.get("midias_do_lote") or []
             if isinstance(m, dict) and (m.get("midias") or {}).get("url") and not re.search(r"\.pdf$", m["midias"]["url"], re.I)]
    avaliacao = _num(lote.get("valor_de_avaliacao")) or \
        sum(_num(b.get("valor_atual_do_bem")) or _num(b.get("valor_avaliacao")) or 0 for b in bens) or None
    proposta = bool(leilao.get("permite_proposta"))
    parcelado = bool(leilao.get("permite_lance_parcelado"))
    ocupacao = str(imovel.get("ocupacao") or "").upper()
    docs = documentos or {}
    comitente = leilao.get("comitente") or {}

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": str(item.get("lote_id") or lote.get("id")),
        "numero_lote": str(lote["ordem"]) if lote.get("ordem") else None, "url_lote": url,
        "leilao_id": str(item.get("leilao_id") or lote.get("leilao_id") or "") or None,
        "leilao_codigo": item.get("cod_leilao_composto") or leilao.get("cod_leilao_composto"),
        "leilao_titulo": leilao.get("titulo_leilao"),
        "modalidade": modalidade, "venda_direta": bool(direta) or modalidade == "VENDA DIRETA",
        "judicial": {"JUDICIAL": True, "EXTRAJUDICIAL": False}.get(modalidade),
        "status_lote": lote.get("status") or item.get("status"),
        "status_leilao": leilao.get("status_leilao") or item.get("status_leilao"),
        "praca_atual": i + 1 if i is not None else None,
        "data_abertura_lances": _data(pracas[0].get("inicio")) if pracas else None,
        "data_encerramento": next((f for f in reversed(fins) if f), None) or _data(direta.get("ate")),
        "valor_avaliacao": avaliacao, "valor_mercado": _num(imovel.get("valor_de_mercado")),
        "lance_inicial_atual": _num(direta.get("valor_sugerido")) if direta else
        _num(lote.get("valor_inicial_da_praca_atual_do_lote")) or _num(atual.get("valor")),
        "incremento": _num(atual.get("incremento_minimo_lote")),
        "maior_lance": _num((lote.get("ultimo_lance") or {}).get("valor_lance")),
        "qtd_lances": dados.get("contagemLances"), "visitas": dados.get("contagemVisualizacoes"),
        "habilitados": dados.get("contagemHabilitacoes"),
        "comissao_pct": _num(direta.get("comissao")) or _num(leilao.get("comissao_leilao")),
        "aceita_proposta": proposta or bool(direta),
        "aceita_parcelamento": parcelado or (proposta and bool(leilao.get("quantidade_maxima_parcelas_proposta"))),
        "parcelas_max": _int(lote.get("quantidade_maxima_parcelas")) or _int(leilao.get("quantidade_maxima_parcelas_proposta")),
        "entrada_min_pct": _num(lote.get("porcentagem_minima_entrada")) or _num(leilao.get("porcentagem_entrada_minima_proposta")),
        "permite_visita": bool(direta["aceita_visitacao"]) if direta and direta.get("aceita_visitacao") is not None else
        (bool(lote["aceita_visitacao"]) if lote.get("aceita_visitacao") is not None else None),
        "categoria": "Imóveis", "tipo_imovel": item.get("categoria_nome"),
        "titulo": titulo, "descricao": descricao,
        "observacao": limpar_html(leilao.get("observacoes_importantes")) or None,
        "uf": uf, "cidade": cidade, "bairro": local.get("bairro"), "cep": re.sub(r"[^\d-]", "", str(local.get("cep") or "")) or None,
        "rua": local.get("rua"), "numero": str(local.get("numero") or "") or None, "complemento": local.get("complemento"),
        "endereco": ", ".join(str(v) for v in (local.get("rua"), local.get("numero"), local.get("complemento"),
                                               local.get("bairro")) if v) or None,
        "latitude": _num_coord(local.get("latitude") or item.get("latitude")),
        "longitude": _num_coord(local.get("longitude") or item.get("longitude")),
        "area_construida": _num(imovel.get("area_construida")), "area_terreno": _num(imovel.get("area_terreno")),
        "quartos": _int(imovel.get("quartos")), "banheiros": _int(imovel.get("banheiros")),
        "vagas": _int(imovel.get("vagas_garagem")), "andar": _int(imovel.get("andar")),
        "iptu_valor": _num(imovel.get("mensal_iptu")), "condominio_valor": _num(imovel.get("mensal_condominio")),
        "inscricao_iptu": imovel.get("contribuinte"),
        "ocupado": None if not ocupacao else not ocupacao.startswith(("DESOC", "VAG")) if
        re.match(r"DESOC|VAG|OCUP|ALUG|LOCAD", ocupacao) else None,
        "processo": processo.get("numero_do_processo"), "exequente": _nome(processo.get("autor_exequente")),
        "executado": _nome(processo.get("reu_executado")),
        "vara": f"{processo['numero_vara']}ª Vara" if processo.get("numero_vara") else None,
        "comarca": (processo.get("comarca") or {}).get("nome") if isinstance(processo.get("comarca"), dict) else None,
        "comitente": (comitente.get("pessoa") or {}).get("nome") if isinstance(comitente.get("pessoa"), dict) else None,
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "url_edital": " | ".join(docs.get("edital", [])) or None,
        "url_matricula": " | ".join(docs.get("matricula", [])) or None,
        "outros_documentos": " | ".join(docs.get("outros", [])) or None,
        "json_original": json.dumps({"item": item, "lote": _sem_pessoas(lote)}, ensure_ascii=False),
        "texto_pagina": texto_da_pagina(h), "data_coleta": agora,
    })
    for n, p in enumerate(pracas[:3]):
        linha[f"data_{n + 1}_praca"], linha[f"lance_inicial_{n + 1}"] = fins[n], _num(p.get("valor"))
    tipo_vara = processo.get("tipo_de_vara")
    if isinstance(tipo_vara, dict) and linha["vara"]:
        nome = str(tipo_vara.get("nome") or tipo_vara.get("tipo") or "").strip()
        linha["vara"] = f"{processo['numero_vara']}ª {nome}" if re.match(r"vara", nome, re.I) else f"{linha['vara']} {nome}".strip()
    m = re.search(r"\d[\d.]*", str(imovel.get("matricula") or ""))
    if m:
        linha["matricula_texto"] = m.group(0).replace(".", "")
    linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(titulo)
    # os "Avisos importantes" são iguais em todos os lotes
    texto = re.split(r"Avisos importantes", descricao or "")[0]
    debitos, sem_debitos = separar_debitos(texto)
    linha["valor_debitos"] = debitos
    matricula = linha["matricula_texto"]
    completar_pelo_texto(linha, titulo, sem_falso_onus(sem_debitos)[0])
    if matricula:                                  # o texto às vezes cita antes a matrícula do prédio ou do terreno
        linha["matricula_texto"] = matricula
    elif linha["matricula_texto"]:
        m = re.search(r"Matr[íi]cula\s*:\s*(?:\(i\)\s*)?n[º°o.]*\s*(\d[\d.]*)", texto)
        linha["matricula_texto"] = m.group(1).replace(".", "") if m else linha["matricula_texto"]
    if re.search(r"arrematante n[ãa]o possui responsabilidade", texto, re.I) and linha.get("debitos_responsabilidade"):
        outros = [x for x in linha["debitos_responsabilidade"].split(" | ") if x != "arrematante"]
        linha["debitos_responsabilidade"] = " | ".join(outros) or None
    return completar_pelos_rotulos(linha, texto)


def separar_debitos(texto: str) -> tuple[float | None, str]:
    """Na seção "Débitos informados" (IPTU: R$ ..., Condomínio: R$ ...) os valores são dívidas, não a conta do
    mês ("Custos mensais"). Devolve (soma, texto sem esses valores)."""
    m = re.search(r"D[ée]bitos informados(.*?)(?=D[ée]bitos tribut[áa]rios\s*:|Demais D[ée]bitos|Custos mensais|"
                  r"Descri[çc][ãa]o da matr[íi]cula|Comiss[ãa]o do leiloeiro|\Z)", texto, re.S)
    if not m:
        return None, texto
    soma = sum(num_br(v) or 0 for v in re.findall(r":\s*R\$\s*(\d[\d.]*(?:,\d+)?)", m.group(1)))
    return round(soma, 2) or None, texto[:m.start()] + "\n" + texto[m.end():]


def _num_coord(v) -> float | None:
    try:
        return float(v) or None
    except (TypeError, ValueError):
        return None


class D1LanceColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print("[d1lance] --incluir-encerrados não implementado: coleta só os abertos", flush=True)
        self.escopo = "abertos"
        self._docs: dict[str, str | None] = {}      # o edital é o mesmo em vários lotes

    def _documento(self, sessao: Sessao, doc_id: str) -> str | None:
        if doc_id not in self._docs:
            try:
                caminho = json.loads(sessao.get(f"/ver_documento_lote/{doc_id}") or "{}").get("url")
            except (ValueError, RuntimeError):
                caminho = None
            self._docs[doc_id] = MIDIA + caminho.lstrip("/") if caminho else None
            time.sleep(PAUSA / 2)
        return self._docs[doc_id]

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        h = sessao.get(LISTA)
        lista = componente(h, "listagem-de-leiloes")
        if lista is None:
            raise RuntimeError("a lista de lotes mudou de formato")
        links, itens = links_dos_lotes(h), [x for x in lista.get("lotes") or [] if isinstance(x, dict)]
        for pagina in range(2, int(lista.get("lastPage") or 1) + 1):
            time.sleep(PAUSA)
            h = sessao.get(f"{LISTA}&page={pagina}")
            links.update(links_dos_lotes(h))
            itens += [x for x in (componente(h, "listagem-de-leiloes") or {}).get("lotes") or [] if isinstance(x, dict)]
        linhas, sem_link = [], 0
        for item in {x["lote_id"]: x for x in itens}.values():
            if item.get("leilao_teste") or lote_de_teste(item.get("titulo_do_lote")):
                continue
            url = links.get(str(item["lote_id"]))
            if not url:
                sem_link += 1
                continue
            time.sleep(PAUSA)
            pagina_lote = sessao.get(url)
            if not pagina_lote:
                continue
            docs: dict[str, list[str]] = {}
            for doc_id, nome in documentos_da_pagina(pagina_lote).items():
                u = self._documento(sessao, doc_id)
                if u:
                    tipo = ("edital" if re.match(r"edital", nome, re.I) else
                            "matricula" if re.match(r"matr[íi]cula", nome, re.I) else "outros")
                    docs.setdefault(tipo, []).append(u)
            linhas.append(dict(linha_do_lote(pagina_lote, item, site, url, docs), escopo_coleta=self.escopo))
        print(f"    {len(itens)} lotes na lista; {len(linhas)} gravados"
              + (f"; {sem_link} sem link" if sem_link else ""), flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
