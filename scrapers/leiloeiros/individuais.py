"""
Sites de um leiloeiro só, cada um com o seu sistema.

A parte comum (baixar, montar a linha, gravar) fica aqui; cada site tem duas funções curtas em sites_individuais*.py:
    listar(sessao)          -> {link do lote: o que a lista já diz (título, situação...)}; None quando o próprio site diz
                               que não há nada aberto (lista vazia sem essa certeza é tratada como falha)
    ler(h, url, item, orig) -> as colunas que a página do lote traz (None = não é para coletar)
Áreas, quartos, matrícula, pagamento etc. saem do texto, em `montar`.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import date, datetime

from . import sites_individuais, sites_individuais_2, sites_individuais_3, sites_individuais_4, sites_individuais_5
from .comum import (RAIZ, UFS, Gravador, cidade_do_titulo, completar_pelo_texto, extrair_condicoes, linha_vazia,
                    lote_de_teste, num_br, rotulo_saiu, sem_pregao, texto_da_pagina, texto_de_imovel,
                    titulo_de_nao_imovel)
from .html_util import PAUSA, Sessao, acha, reais, sem_codigo, txt
from .navegador import Navegador
from .rotulos import completar_pelos_rotulos, sem_falso_onus

PLATAFORMA = "individuais"
SITES_PLATAFORMA = RAIZ / "dados" / "individuais_sites.csv"
_PARTES = (sites_individuais, sites_individuais_2, sites_individuais_3, sites_individuais_4, sites_individuais_5)
SITES = {dominio: funcoes for parte in _PARTES for dominio, funcoes in parte.SITES.items()}
SITES_COM_JSON = set().union(*(parte.SITES_COM_JSON for parte in _PARTES))
# Sites com proteção contra robôs (403 a requests/curl_cffi): lidos por um Chrome de verdade (navegador.py)
SITES_COM_NAVEGADOR = set().union(*(getattr(parte, "SITES_COM_NAVEGADOR", set()) for parte in _PARTES))

REGRAS_DA_VENDA = ("aceita_financiamento", "aceita_fgts", "aceita_parcelamento", "parcelas_max", "entrada_min_pct",
                   "lance_condicional", "condicoes_pagamento", "debitos_responsabilidade", "debitos_texto",
                   "desocupacao_responsabilidade", "permite_visita", "direito_preferencia")


def montar(site: dict, url: str, pagina: str, item: dict, campos: dict) -> dict:
    """Linha completa: colunas do site + o que dá para tirar do texto.
    Chaves auxiliares de `campos`, que não vão para a saída: _texto (texto extra sobre este imóvel), _edital (edital do
    leilão, que pode falar de vários lotes: dele só saem pagamento, débitos e outras regras da venda), _json, _pagina
    (parte da página que vale guardar, quando o resto tem dados de outras pessoas), _onus (trecho do edital sobre os
    ônus deste imóvel) e _matricula."""
    extra, original = campos.pop("_texto", None), campos.pop("_json", None)
    onus, edital = campos.pop("_onus", None), campos.pop("_edital", None)
    matricula, visivel = campos.pop("_matricula", None), campos.pop("_pagina", None)
    linha = linha_vazia()
    linha.update({
        "plataforma": PLATAFORMA, "site": site["dominio"], "leiloeiros_site": site.get("leiloeiros"),
        "estados_site": site.get("estados"), "url_lote": url, "categoria": "Imóveis", "titulo": item.get("titulo"),
        "status_lote": item.get("situacao"), "texto_pagina": texto_da_pagina(visivel or pagina),
        "data_coleta": datetime.now().isoformat(timespec="seconds")})
    linha.update({k: v for k, v in campos.items() if v not in (None, "")})
    linha["json_original"] = json.dumps({"lista": item, "lote": original}, ensure_ascii=False, default=str)
    if linha["venda_direta"] is None:
        linha["venda_direta"] = bool(re.search("venda direta", linha["modalidade"] or "", re.I))
    if not linha["cidade_titulo"]:
        linha["cidade_titulo"], linha["uf_titulo"] = cidade_do_titulo(linha["titulo"])
    if not linha["valor_avaliacao"]:
        linha["valor_avaliacao"] = reais(
            r"(?i)\b(?:avaliad[oa]s?(?: judicialmente)? (?:em|por|no valor de)|(?:valor d[ae] )?avalia[çc][ãa]o):?(?=[^$\d]{0,25}R\$)",
            txt(linha["descricao"]))
    for campo in ("cidade", "cidade_titulo"):            # "no Município de Presidente Getúlio", "em São José"
        if linha[campo]:
            linha[campo] = re.sub(r"^(?:(?:em|no|na)\s+)?(?:(?:munic[íi]pio|cidade) de\s+)?", "", linha[campo], flags=re.I)
    if linha["endereco"]:                                # "nº 1.751": o ponto é de milhar
        linha["endereco"] = re.sub(r"(n[º°.]+\s*\d{1,2})\.(\d{3})\b", r"\1\2", linha["endereco"])
        m = re.search(r"([^,/–-]{3,40}?)\s*/\s*([A-Z]{2})$", linha["endereco"])
        if m and m.group(2) in UFS and not linha["cidade"]:
            linha["cidade"], linha["uf"] = m.group(1).strip(), m.group(2)
    pagamento = linha["condicoes_pagamento"]
    descricao = re.sub(r"(?i)fra[çc][ãa]o m[íi]nima de parcelamento", "fração mínima", linha["descricao"] or "")
    d, p = sem_falso_onus("\n".join(x for x in (descricao, extra) if x), pagamento)
    completar_pelo_texto(linha, linha["titulo"], d, p)
    completar_pelos_rotulos(linha, linha["descricao"])
    if edital:
        regras = extrair_condicoes(sem_falso_onus(edital)[0])
        linha.update({k: regras[k] for k in REGRAS_DA_VENDA if linha[k] is None and regras[k] is not None})
    # "com entrada comum pela dita rua" não é condição de pagamento
    if not pagamento and not re.search(r"pagamento|parcela|vista|financi|fgts|sinal", linha["condicoes_pagamento"] or "", re.I):
        linha["condicoes_pagamento"] = None
    # ônus: só do que fala deste imóvel; edital e regulamento falam de ônus em geral
    sobre = f"{descricao}\n{onus or ''}"
    nada = re.search(r"(?i)(?:[ôo]nus|gravames?)(?: reais)?\s*[:–-]?\s*(?:nada consta|n[ãa]o (?:h[áa]|consta\w*)|inexist\w+|sem [ôo]nus)", sobre)
    cond = extrair_condicoes(sem_falso_onus(re.sub(r"(?i)\blivre (?:e desembara[çc]ado )?de [ôo]nus", "livre", sobre))[0])
    linha["onus"], linha["onus_texto"] = (False, nada.group(0)) if nada else (cond["onus"], cond["onus_texto"])
    if not linha["matricula_texto"]:
        m = re.search(r"(?i)\bmatriculad[oa]s?\b[^;]{0,90}?\bsob\s+(?:o\s+)?n[º°.o]*\s*(\d[\d.]*)", txt(descricao))
        linha["matricula_texto"] = m.group(1).replace(".", "") if m else None
    if not any(linha[c] for c in linha if c.startswith("area_")):
        linha["area_texto"] = num_br(acha(r"(?i)[áa]rea\s+superficial\s+(?:total\s+)?(?:de\s+)?(\d[\d.]*(?:,\d+)?)\s*m", txt(descricao)))
    m = re.search(r"(?i)\bmatr[íi]cula n[oº°.]* \d+[oº°ª]? of[íi]cio.{0,70}?\bsob n[oº°.]* ?(\d[\d.]+)", txt(descricao))
    if m:                                                # "Matrícula no 3o Ofício de Registro de Imóveis sob no 32.438"
        linha["matricula_texto"] = m.group(1).replace(".", "")
    if matricula:
        linha["matricula_texto"] = re.sub(r"\D", "", matricula) or linha["matricula_texto"]
    return linha


def lote_aberto(linha: dict, hoje: str | None = None) -> bool:
    if rotulo_saiu(linha.get("status_lote")):
        return False
    d = linha.get("data_encerramento")
    return not d or sem_pregao(linha) or d >= (hoje or date.today().isoformat())


def ler_lote(site: dict, url: str, pagina: str, item: dict) -> dict | None:
    """Página do lote -> linha, ou None se o leitor do site diz que não é imóvel."""
    h = pagina if site["dominio"] in SITES_COM_JSON else sem_codigo(pagina)
    campos = SITES[site["dominio"]][1](h, url, item, site["origin"].rstrip("/"))
    return None if campos is None else montar(site, url, pagina, item, campos)


class IndividuaisColetor:
    def __init__(self, storage=None, pasta_local: str = "saida_leiloeiros", incluir_encerrados: bool = False):
        self.gravador = Gravador(PLATAFORMA, storage=storage, pasta_local=pasta_local)
        if incluir_encerrados:
            print("[individuais] --incluir-encerrados não implementado: coleta só os leilões atuais", flush=True)
        self.escopo = "abertos"
        self.nav = Navegador()                  # o Chrome só abre se algum site de SITES_COM_NAVEGADOR for coletado

    def coletar_site(self, site: dict) -> list[dict]:
        com_nav = site["dominio"] in SITES_COM_NAVEGADOR
        if com_nav and os.environ.get("GITHUB_ACTIONS"):
            raise RuntimeError("site com proteção contra robôs: precisa do Chrome com tela; rode "
                               "tools/rodar_sites_protegidos.ps1 no seu computador")
        if com_nav:
            print("    site com proteção contra robôs: lido pelo Chrome (janela fora da tela)", flush=True)
        sessao = Sessao(site["origin"], navegador=self.nav.iniciar() if com_nav else None)
        lista = SITES[site["dominio"]][0](sessao)
        if lista is None:
            print("    nenhum imóvel à venda agora", flush=True)
            return []
        if not lista:
            raise RuntimeError("nenhum lote na lista: o site pode ter mudado")
        saida = []
        for url, item in lista.items():
            if lote_de_teste(item.get("titulo")) or titulo_de_nao_imovel(item.get("titulo")) \
                    or rotulo_saiu(item.get("situacao")):
                continue
            time.sleep(PAUSA)
            fotos = item.pop("_fotos", None)                # sites em que as fotos vêm em um pedido separado
            h = sessao.get(item.pop("_pedir", url))
            if h and fotos:
                time.sleep(PAUSA)
                item["fotos_html"] = sessao.get(fotos, ajax=True)
            linha = ler_lote(site, url, h, item) if h else None
            if linha and texto_de_imovel(linha["titulo"], linha["descricao"]) and lote_aberto(linha):
                saida.append(dict(linha, escopo_coleta=self.escopo))
        print(f"    {len(lista)} lotes na lista, {len(saida)} imóveis abertos", flush=True)
        return saida

    def run(self, dominios: list[str] | None = None, limite: int | None = None, refazer: bool = False) -> int:
        try:
            return self.gravador.rodar(SITES_PLATAFORMA, self.escopo, self.coletar_site, dominios, limite, refazer)
        finally:
            self.nav.fechar()
