"""
Globo Leilões e Balbino Leilões (globoleiloes.com.br, balbinoleiloes.com.br): mesmo sistema (Laravel + React).

Como funciona
-------------
As páginas são montadas no navegador com dados destes endereços, que respondem JSON sem login:
    /api/lots?type=properties&per_page=100&page=N   imóveis em oferta, com os períodos de venda (values)
    /api/lots/<id>                                  ficha do lote: endereço, quartos, vagas, avaliação, débitos,
                                                    processo, descrição, parcelamento, leilão (comissão, condições
                                                    de pagamento, edital), fotos e documentos
A lista mistura três tipos de item:
    - lote próprio (sem "partner"): abre a ficha;
    - lote de parceiro ("partner" + url de outro portal): só há os dados do cartão. Fica de fora quando o
      portal já tem leitor (PARCEIROS_COBERTOS): um site mostra os lotes do outro e os do Bomvalor;
    - imóvel da CAIXA (o item é uma lista, com o número do imóvel): fica de fora, vem da coleta CAIXA.
As horas vêm em UTC ("2026-12-14T14:00:00Z" = 11h em Brasília). Os arquivos ficam em um CDN por site (CDN).
A descrição traz um "Relatório da região/do bairro" (comércio, população, preço do m² por nº de quartos): ele
fica na descricao, mas não entra no texto de onde saem quartos, áreas e condições.

Sites: dados/globoleiloes_sites.csv.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta
from urllib.parse import urlparse

import requests

from .comum import (RAIZ, Gravador, completar_pelo_texto, limpar_html, linha_vazia, lote_de_teste, num_br)
from .rotulos import completar_pelos_rotulos, sem_falso_onus

PLATAFORMA = "globoleiloes"
SITES_PLATAFORMA = RAIZ / "dados" / "globoleiloes_sites.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 1.0
POR_PAGINA = 100
CDN = {"globoleiloes.com.br": "https://d1etsb4iun2r36.cloudfront.net",
       "balbinoleiloes.com.br": "https://d1a1w08s93d4rh.cloudfront.net"}
PARCEIROS_COBERTOS = set(CDN) | {"mercado.bomvalor.com.br"}
# Dados de quem deu lance ou se habilitou: só a contagem interessa.
PESSOAS = ("clients", "bids", "installment_bids", "disputes", "habilitations")


class Sessao:
    def __init__(self, origin: str):
        self.origin = origin.rstrip("/")
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA, "Accept": "application/json"})

    def json(self, caminho: str, tentativas: int = 4, **params):
        """JSON da resposta; None se o endereço não existe (404)."""
        url, erro = f"{self.origin}/{caminho.lstrip('/')}", ""
        for t in range(tentativas):
            try:
                r = self.s.get(url, params=params or None, timeout=120)
                if r.status_code == 200:
                    return r.json()
                if r.status_code == 404:
                    return None
                erro = f"HTTP {r.status_code}"
            except (requests.RequestException, ValueError) as e:
                erro = type(e).__name__
            if t < tentativas - 1:
                espera = (5, 20, 60)[t]
                print(f"    {url}: {erro}; nova tentativa em {espera} s", flush=True)
                time.sleep(espera)
        raise RuntimeError(f"{url}: {erro}")


def _data(t: str | None) -> str | None:
    """'2026-12-14T14:00:00.000000Z' (UTC) -> '2026-12-14T11:00:00' (Brasília)."""
    m = re.match(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", t or "")
    if not m:
        return None
    return (datetime.fromisoformat(m.group(0)) - timedelta(hours=3)).isoformat()


def _int(v) -> int | None:
    m = re.search(r"\d+", str(v)) if v not in (None, "") else None
    return int(m.group(0)) if m else None


def sem_relatorio_da_regiao(texto: str | None) -> str:
    """Tira o 'Relatório da região/de bairro' (dados da cidade, não do imóvel)."""
    return re.sub(r"(?is)\brelat[óo]rio\s+d[aeo]s?\s+(?:regi[ãa]o|bairro|cidade)\b.*?"
                  r"(?=\bavalia[çc][ãa]o atualizada\s*:|\bvalor (?:de|da) avalia[çc][ãa]o\s*:|\bd[ée]bitos?\b[^.:\n]{0,40}:|\Z)",
                  " ", texto or "")


def itens_da_lista(resposta: dict) -> tuple[list[dict], list[dict], int]:
    """(lotes próprios, lotes de parceiros sem leitor, quantos ficaram de fora)."""
    dados = resposta.get("data") or []
    dados = dados if isinstance(dados, list) else list(dados.values())
    proprios, parceiros, fora = [], [], 0
    for x in dados:
        if not isinstance(x, dict):
            fora += 1
        elif "partner" not in x:
            proprios.append(x)
        elif urlparse(x.get("url") or "").netloc.lower().removeprefix("www.") in PARCEIROS_COBERTOS:
            fora += 1
        else:
            parceiros.append(x)
    return proprios, parceiros, fora


def _coordenadas(mapa: str | None):
    """Do mapa embutido: só quando ele aponta para um lugar (!3d<lat>!4d<lng> ou o centro !2d<lng>!3d<lat>)."""
    m = re.search(r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)", mapa or "")
    if m:
        lat, lng = float(m.group(1)), float(m.group(2))
    else:
        m = re.search(r"!2d(-?\d+\.\d+)!3d(-?\d+\.\d+)", mapa or "")
        if not m:
            return None, None
        lat, lng = float(m.group(2)), float(m.group(1))
    return (lat, lng) if -34 <= lat <= 6 and -74 <= lng <= -28 else (None, None)


def linha_do_lote(x: dict, site: dict) -> dict:
    """Ficha do lote próprio (/api/lots/<id>) ou cartão do lote de parceiro -> linha."""
    origin, cdn = site["origin"].rstrip("/"), CDN.get(site["dominio"])
    leilao = x.get("auction") or x.get("partner") or {}
    parceiro = "partner" in x
    tipo = (leilao.get("type") or {}).get("name")
    periodos = sorted(x.get("values") or [], key=lambda v: v.get("start") or "")
    fins = [_data(v.get("end")) for v in periodos]
    precos = [num_br(v.get("price")) for v in periodos]
    # status do período: 0 futuro, 1 atual, 2 passado
    i = next((n for n, v in enumerate(periodos) if v.get("status") == 1),
             next((n for n, v in enumerate(periodos) if v.get("status") == 0), len(periodos) - 1 if periodos else None))
    descricao = limpar_html(x.get("description"))
    pagamento = limpar_html(leilao.get("payment_conditions"))
    lat, lng = _coordenadas(x.get("maps_link"))
    fotos = [f"{cdn}/auctions/lots/images/{f['name']}" for f in x.get("images") or [] if f.get("name") and cdn]
    matriculas, outros = [], []
    for f in x.get("files") or []:
        if f.get("file") and cdn:
            alvo = matriculas if re.search(r"matr[íi]cula", f.get("name") or "", re.I) else outros
            alvo.append(f"{cdn}/auctions/lots/files/{f['file']}")
    lances = [num_br(b.get("price") or b.get("value")) for b in x.get("bids") or [] if isinstance(b, dict)]
    comitente = (leilao.get("company") or {}).get("name")
    judicial = None
    if re.search(r"extrajudicial", tipo or "", re.I):
        judicial = False
    elif x.get("process_number") or re.search(r"judicial|aliena[çc][ãa]o particular", tipo or "", re.I):
        judicial = True
    sub = x.get("subcategory") or {}

    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"),
        "lote_id": str(x["id"]),
        "numero_lote": (re.match(r"Lote (\w+)", x.get("full_title") or "") or [None, None])[1],
        "url_lote": x.get("url") if parceiro else f"{origin}/leiloes/{x.get('slug')}/{x['id']}",
        "leilao_id": str(leilao.get("id") or "") or None, "leilao_codigo": leilao.get("reference"),
        "leilao_titulo": leilao.get("title"),
        "modalidade": tipo, "judicial": judicial, "venda_direta": bool(re.search(r"venda direta", tipo or "", re.I)),
        "status_lote": x.get("situation") or {0: "em breve", 1: "aberto"}.get(x.get("status")),
        "status_lote_codigo": x.get("status"),
        "status_leilao": {0: "em breve", 1: "aberto"}.get(leilao.get("status")),
        "praca_atual": i + 1 if i is not None else None,
        "data_abertura_lances": _data(periodos[0].get("start")) if periodos else None,
        "data_encerramento": next((f for f in reversed(fins) if f), None),
        "data_publicacao": _data(x.get("created_at")),
        "valor_avaliacao": num_br(x.get("avaliation")), "valor_debitos": num_br(x.get("debts")) or None,
        "lance_inicial_atual": precos[i] if i is not None else None,
        "incremento": num_br(x.get("increment")),
        "maior_lance": max((v for v in lances if v), default=None),
        "qtd_lances": len(x["bids"]) if "bids" in x else None,
        "habilitados": len(leilao["habilitations"]) if "habilitations" in leilao else None,
        "visitas": x.get("views"), "comissao_pct": leilao.get("commission"),
        "aceita_proposta": x.get("accept_proposals"), "aceita_parcelamento": x.get("accept_installments"),
        "parcelas_max": x.get("installments") if x.get("accept_installments") else None,
        "entrada_min_pct": x.get("input_percentage") if x.get("accept_installments") else None,
        "condicoes_pagamento": pagamento or None,
        "categoria": (x.get("category") or {}).get("name") or sub.get("type"), "tipo_imovel": sub.get("name"),
        "titulo": x.get("full_title") or x.get("title"), "descricao": descricao or None,
        "observacao": limpar_html(x.get("visitation")) or None,
        "uf": x.get("uf"), "cidade": x.get("city"), "bairro": x.get("neighborhood"),
        "cep": x.get("zip_code"),
        "endereco": x.get("address") if x.get("street") else None, "rua": x.get("street"),
        "numero": str(x["number"]) if x.get("number") else None,
        "complemento": x.get("complement"), "latitude": lat, "longitude": lng,
        "quartos": _int(x.get("dormitories")), "banheiros": _int(x.get("bathrooms")), "vagas": _int(x.get("garage_spaces")),
        "processo": x.get("process_number"), "comitente": comitente,
        "fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos),
        "url_edital": f"{cdn}/auctions/{leilao['notices']}" if leilao.get("notices") and cdn else None,
        "url_matricula": " | ".join(matriculas) or None, "outros_documentos": " | ".join(outros) or None,
        "data_coleta": datetime.now().isoformat(timespec="seconds"),
    })
    for n in range(3):
        if n < len(periodos):
            linha[f"data_{n + 1}_praca"], linha[f"lance_inicial_{n + 1}"] = fins[n], precos[n]
    limpo = {k: v for k, v in x.items() if k not in PESSOAS}
    chave = "partner" if parceiro else "auction"
    if isinstance(limpo.get(chave), dict):              # as regras são iguais em todos; "lots" repete a lista
        limpo[chave] = {k: v for k, v in limpo[chave].items() if k not in PESSOAS + ("rules", "lots")}
    linha["json_original"] = json.dumps(limpo, ensure_ascii=False)
    m = re.search(r"Comarca d[eao] ([^()]+)", x.get("county") or "")
    linha["comarca"] = m.group(1).strip() if m else None
    texto = sem_relatorio_da_regiao(descricao)
    completar_pelo_texto(linha, linha["titulo"], *sem_falso_onus(texto, pagamento))
    return completar_pelos_rotulos(linha, texto)


class GloboLeiloesColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print("[globoleiloes] --incluir-encerrados não implementado: coleta só os abertos", flush=True)
        self.escopo = "abertos"

    def coletar_site(self, site: dict) -> list[dict]:
        sessao = Sessao(site["origin"])
        proprios, parceiros, fora, pagina, ultima = {}, {}, 0, 1, 1
        while pagina <= ultima:
            r = sessao.json("/api/lots", type="properties", per_page=POR_PAGINA, page=pagina)
            if r is None:
                raise RuntimeError("/api/lots não existe mais")
            ultima = int(r.get("last_page") or 1)
            a, b, n = itens_da_lista(r)
            proprios.update((x["id"], x) for x in a)
            parceiros.update((x["id"], x) for x in b)
            fora += n
            pagina += 1
            time.sleep(PAUSA)
        linhas = []
        for lote_id in proprios:
            ficha = sessao.json(f"/api/lots/{lote_id}")
            time.sleep(PAUSA)
            if ficha:
                linhas.append(linha_do_lote(ficha, site))
        linhas += [linha_do_lote(x, site) for x in parceiros.values()]
        # status acima de 1 = encerrado, suspenso ou vendido
        linhas = [dict(ln, escopo_coleta=self.escopo) for ln in linhas
                  if ln["status_lote_codigo"] in (0, 1) and not lote_de_teste(ln.get("titulo"))]
        print(f"    {len(proprios)} lotes próprios, {len(parceiros)} de parceiros, {fora} de portais já cobertos "
              f"ou da CAIXA; {len(linhas)} gravados", flush=True)
        return linhas

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
