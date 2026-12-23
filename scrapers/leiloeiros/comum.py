"""
Partes comuns aos coletores de sites de leiloeiros (uma plataforma = um leitor).

- Lista de sites: dados/leiloeiros_sites.csv (tirada da planilha limpa
  Leiloeiros_limpo_12_2026.xlsx: domínio, URL, plataforma pela pista, leiloeiros, estados).
- Gravação: um Parquet por site em
      leiloeiros/coleta=<data>/plataforma=<plataforma>/<dominio>.parquet
  (S3 ou pasta local ./saida_leiloeiros). Progresso em progress/leiloeiros/<plataforma>.json:
  qual coleta está em andamento e quais sites já foram. Se parar, continua do próximo site.
- Extração do texto: área, quartos, vagas, matrícula... quando o site não dá o campo
  separado. Colunas com sufixo _texto = tiradas da descrição (podem errar).

Todas as plataformas gravam as MESMAS colunas (COLUNAS); o que a plataforma não tem fica vazio.
"""
from __future__ import annotations

import html
import io
import json
import re
import unicodedata
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
SITES_CSV = RAIZ / "dados" / "leiloeiros_sites.csv"
REPETIDOS_CSV = RAIZ / "dados" / "leiloeiros_repetidos.csv"

# Colunas de saída, iguais para todas as plataformas (ordem do Parquet).
COLUNAS = {
    # origem
    "plataforma": "string", "site": "string", "leiloeiros_site": "string", "estados_site": "string",
    "catalogo_repetido_de": "string",    # site já lido que tem os mesmos imóveis (não contar duas vezes); ao gravar
    "grupo_repetido": "string",          # mesmo imóvel em outros sites: mesmo código no grupo (repetidos_lotes.py)
    "grupo_regra": "string",             # como o grupo foi formado: caixa / matricula / processo / endereco
    "lote_id": "string", "numero_lote": "string", "url_lote": "string",
    "url_leilao": "string",              # quando o site não deixa montar o link do lote
    # leilão
    "leilao_id": "string", "leilao_codigo": "string", "leilao_titulo": "string",
    "modalidade": "string",              # como o site escreve: Judicial / LEILÃO EXTRAJUDICIAL / Venda Direta ...
    "modalidade_padronizada": "string",  # um dos nomes de modalidade_padronizada(); preenchida ao gravar
    "judicial": "boolean", "venda_direta": "boolean",
    "status_lote": "string", "status_lote_codigo": "Int64", "status_leilao": "string",
    "praca_atual": "Int64",
    "data_1_praca": "string", "data_2_praca": "string", "data_3_praca": "string",
    "data_encerramento": "string", "data_limite_propostas": "string",
    "data_abertura_lances": "string",    # quando o lote passa a aceitar lances
    "data_publicacao": "string",         # quando o lote foi publicado/cadastrado no site
    "data_limite_habilitacao": "string",
    # valores
    "valor_avaliacao": "float64", "valor_mercado": "float64",
    "lance_inicial_1": "float64", "lance_inicial_2": "float64",
    "lance_inicial_3": "float64", "lance_inicial_atual": "float64", "incremento": "float64",
    "maior_lance": "float64", "qtd_lances": "Int64", "visitas": "Int64", "habilitados": "Int64",
    "comissao_pct": "float64", "comissao_valor": "float64",
    # pagamento (campo do site; se o site não tem, tirado do texto)
    "aceita_parcelamento": "boolean", "parcelas_max": "Int64", "entrada_min_pct": "float64",
    "aceita_financiamento": "boolean", "aceita_fgts": "boolean",
    "aceita_proposta": "boolean", "proposta_min_pct": "float64",
    "lance_condicional": "boolean",      # lance vencedor depende da aprovação do vendedor
    "condicoes_pagamento": "string",     # texto das condições de pagamento/parcelamento
    "debitos_responsabilidade": "string",    # arrematante / vendedor / pagos com o valor do lance
    "debitos_texto": "string",               # as frases do texto sobre débitos (IPTU, condomínio...)
    "desocupacao_responsabilidade": "string",  # arrematante / vendedor
    "ocupacao_texto": "string",              # as frases sobre ocupação/desocupação
    # imóvel
    "categoria": "string", "tipo_imovel": "string",
    "tipo_padronizado": "string",        # apartamento / casa / terreno / comercial / rural / garagem / outros
    "titulo": "string", "descricao": "string",
    "observacao": "string",
    "uf": "string", "cidade": "string", "bairro": "string", "cep": "string", "endereco": "string",
    "rua": "string",                     # logradouro sem o número (do campo do site ou do endereço)
    "numero": "string", "complemento": "string", "latitude": "float64", "longitude": "float64",
    "cidade_titulo": "string", "uf_titulo": "string",   # "…BRUSQUE/SC" no título (o campo do site às vezes erra)
    # áreas, quartos... em campo próprio do site (sem sufixo) ou tiradas do texto (_texto)
    "area_terreno": "float64", "area_construida": "float64", "area_privativa": "float64", "area_total": "float64",
    "quartos": "Int64", "banheiros": "Int64", "vagas": "Int64",
    "area_privativa_texto": "float64", "area_total_texto": "float64", "area_terreno_texto": "float64",
    "area_construida_texto": "float64",
    "area_texto": "float64",             # 1ª área do texto sem dizer de quê ("com área de 499 m²")
    "quartos_texto": "Int64", "suites_texto": "Int64", "banheiros_texto": "Int64", "vagas_texto": "Int64",
    "matricula_texto": "string", "cartorio": "string", "inscricao_iptu": "string",
    "numero_imovel_caixa": "string",     # "Número do bem" dos imóveis da CAIXA (liga com a coleta CAIXA)
    "caixa_cruzamento": "string",        # como o lote foi ligado à coleta CAIXA: "numero" / "cidade_valor" (cruza_caixa.py)
    "codigo_imovel_vendedor": "string",  # código do imóvel no banco/vendedor ("Código do imóvel 924430")
    "ocupado": "boolean", "condominio_valor": "float64", "iptu_valor": "float64",
    "valor_debitos": "float64",          # total de débitos do imóvel informado pelo site (IPTU, condomínio...)
    "em_condominio": "boolean",          # casa/terreno em condomínio fechado
    "andar": "Int64", "padrao_acabamento": "string", "estado_conservacao": "string",
    "em_construcao": "boolean",          # em construção / inacabado / obra parada
    "permite_visita": "boolean",
    "onus": "boolean",                   # penhora, hipoteca, indisponibilidade, alienação fiduciária... na matrícula
    "onus_texto": "string",              # as frases sobre ônus/gravames/averbações
    "direito_preferencia": "boolean",    # antigo dono pode recomprar (alienação fiduciária, Lei 9.514)
    "tipo_execucao": "string",           # alienação fiduciária / trabalhista / execução fiscal / falência / judicial / extrajudicial
    # processo e partes
    "processo": "string", "exequente": "string", "executado": "string", "vara": "string",
    "comarca": "string", "comitente": "string",
    # arquivos (só links)
    "fotos": "string", "qtd_fotos": "Int64", "url_edital": "string", "url_matricula": "string",
    "outros_documentos": "string",
    # controle
    "json_original": "string",
    "texto_pagina": "string",            # texto visível da página do lote (leitores que leem HTML)
    "data_coleta": "string",
    "escopo_coleta": "string",           # "abertos" (padrão) ou "todos" (--incluir-encerrados)
}


def linha_vazia() -> dict:
    """Todas as colunas com None: cada plataforma preenche o que tem."""
    return dict.fromkeys(COLUNAS)


# Lote que já saiu (vendido, retirado...), mesmo com o leilão ainda aberto.
LOTE_SAIU_PALAVRAS = ("vendido", "arrematado", "retirado", "cancelado", "sem licitante", "suspenso",
                      "prejudicado", "encerrad", "finalizado", "sustad")


VALORES_EM_REAIS = ("valor_avaliacao", "valor_mercado", "lance_inicial_1", "lance_inicial_2", "lance_inicial_3",
                    "lance_inicial_atual", "maior_lance")


def rotulo_saiu(*rotulos: str | None) -> bool:
    texto = " ".join(r for r in rotulos if r).lower()
    return any(p in texto for p in LOTE_SAIU_PALAVRAS)


SEM_PREGAO = re.compile(r"venda\s+direta|compra\s+direta|compre\s+j[áa]|propostas?\b|à venda\b|comprei\b|loteamento|"
                        r"iniciativa\s+particular", re.I)


VALOR_DE_VENDA = re.compile(r"(?:valor|pre[çc]o)\s+(?:m[íi]nimo\s+)?(?:d[ea]|para)\s+(?:a\s+)?(?:venda|proposta)s?\s*[:=\-–]?\s*"
                            r"R\$\s*([\d.]+,\d{2})", re.I)


def sem_pregao(linha: dict) -> bool:
    """Venda direta, recebendo proposta, "compre já"...: o imóvel está à venda mesmo sem data ou com a data do
    leilão no passado. Usar depois de rotulo_saiu (vendido, encerrado e cancelado continuam de fora)."""
    return bool(linha.get("venda_direta")) or any(
        SEM_PREGAO.search(str(linha.get(k) or "")) for k in ("status_lote", "status_leilao", "modalidade"))


def completar_modalidade(linha: dict) -> None:
    """Modalidade escrita só no título do lote ou do leilão (o campo do site, quando existe, fica como está)."""
    t = f"{linha.get('titulo') or ''} | {linha.get('leilao_titulo') or ''}"
    nome = next((n for rx, n in (
        (r"\b(?:venda|compra)\s+direta\b", "Venda Direta"),
        (r"aliena[çc][ãa]o\s+(?:por\s+)?(?:iniciativa\s+)?particular|iniciativa\s+particular",
         "Alienação por Iniciativa Particular"),
        (r"\blicita[çc][ãa]o\b|\bconcorr[êe]ncia\s+(?:p[úu]blica|eletr[ôo]nica|n[ºo°.]|\d)", "Licitação"),
        (r"\btomada\s+de\s+pre[çc]os?\b", "Tomada de Preço")) if re.search(rx, t, re.I)), None)
    if not nome:
        return
    if not linha.get("modalidade"):
        linha["modalidade"] = nome
    if nome.startswith(("Venda", "Alienação")):
        linha["venda_direta"] = True


_MODALIDADES = (                                         # a 1ª que aparecer na modalidade ou nos títulos
    ("proposta", r"\btomada\s+de\s+(?:pre[çc]o|proposta)s?\b|\b(?:venda|aliena[çc][ãa]o|im[óo]ve(?:l|is))\s+(?:por|mediante)\s+propostas?\b|"
                 r"\brecebimento\s+de\s+propostas?\b"),
    # Comprei = site da PGFN para vender por iniciativa particular os bens penhorados nas execuções fiscais
    ("iniciativa particular", r"aliena[çc][ãa]o\s+(?:por\s+)?(?:iniciativa\s+)?particular|iniciativa\s+particular|aliena[çc][ãa]o\s+p\.|"
                              r"\bcomprei\b"),
    ("licitação", r"\blicita[çc][ãa]o\b|\bconcorr[êe]ncia\s+(?:p[úu]blica|eletr[ôo]nica|n[ºo°.]|\d)"),
    ("venda direta", r"\b(?:venda|compra|aliena[çc][ãa]o)\s+direta\b"),
)


_PREFEITURA = r"\bprefeitura\b|\bc[âa]mara municipal\b"   # "município de" sozinho costuma ser só o endereço


def modalidade_padronizada(linha: dict) -> str:
    """proposta / iniciativa particular / licitação / venda direta / leilão judicial / leilão extrajudicial /
    leilão (tipo não informado). Se a venda é da Justiça ou não, nas quatro primeiras, está na coluna `judicial`."""
    titulos = " | ".join(str(linha.get(k) or "") for k in ("modalidade", "titulo", "leilao_titulo"))
    status = str(linha.get("status_lote") or "")
    if re.match(r"\s*(?:recebendo |aberto para |envie sua |em )?propostas?\b", status, re.I):
        return "proposta"
    for nome, rx in _MODALIDADES:
        if re.search(rx, f"{titulos} | {status}", re.I):
            return nome
    if linha.get("venda_direta") or re.match(r"\s*à venda\b", status, re.I):
        return "venda direta"
    judicial, processo, origem = linha.get("judicial"), linha.get("processo"), linha.get("tipo_execucao")
    if not processo and re.search(r"\bextra-?judicial", titulos, re.I):
        judicial = False
    if judicial is None:                                 # o site não diz: pelo começo da descrição
        texto = f"{titulos} | {str(linha.get('descricao') or '')[:800]}"
        if origem in ("alienação fiduciária", "extrajudicial") or re.search(r"\bextra-?judicial", texto, re.I):
            judicial = False
        elif not processo and not linha.get("vara") and (re.search(_PREFEITURA, titulos, re.I)
                                                                 or re.search(rf"{_PREFEITURA}|\bmunic[íi]pio\b", linha.get("comitente") or "", re.I)):
            judicial = False                             # imóvel da prefeitura vendido por ela mesma, sem processo
        elif processo or origem or re.search(
                r"\bjudicial\b|\d{7}-?\d{2}\.\d{4}\.\d\.\d{2}\.\d{4}|\bvara (?:c[íi]vel|d[aeo]\b|federal|[úu]nica)|\bbem penhorado\b", texto, re.I):
            judicial = True
    return "leilão (tipo não informado)" if judicial is None else "leilão judicial" if judicial else "leilão extrajudicial"


def lote_de_teste(titulo: str | None) -> bool:
    """Lotes de demonstração dos sites ("Simulador de Leilão - Pratique!", "LEILÃO TESTE PARA DEMONSTRAÇÃO",
    "LEILÃO SIMULAÇÃO", "comitente para teste", "(SIMULADO) Sobrado...", "SIMULADO - NÃO PARTICIPE")."""
    return bool(re.search(r"\bsimula[çc][ãa]o\b(?! de financ)|\bfins de treinamento\b|^\W*treinamento\W*$|^\W*(?:teste\W*)+$|"
                          r"\bcomitente para teste\b|\bim[óo]vel teste\b|^\W*lorem ipsum\b|\bsimulador\b|\bpratique\b|\blote (de )?teste\b|\bteste\b.*\bleil[aã]o\b|"
                          r"\bleil[aã]o (de )?teste\b|\bpara demonstra[çc][ãa]o\b|\(simulad[oa]\)|^\W*(?:oculto\W+)?\(?simulad[oa]\b",
                          titulo or "", re.I))


def lote_de_bem_movel(titulo: str | None) -> bool:
    """Objeto ou máquina que o site pôs junto dos imóveis ("LOTE COM UTENSILIOS DE CASA", "RARO PRATO PORCELANA...",
    "Equipamento - Máquina Colheitadeira") e aviso sem lote ("EM ATUALIZAÇÃO IMÓVEIS E VEÍCULOS")."""
    t = titulo or ""
    if re.search(r"\b(?:pratos?|porcelanas?|utens[íi]lios|processador(?:es)?)\b|^\W*em atualiza[çc][ãa]o\b|^\W*cotas? de cons[óo]rcio\b", t, re.I):
        return True
    return bool(re.search(r"\b(?:colheitadeiras?|retroescavadeiras?|escavadeiras?|empilhadeiras?|pulverizador(?:es)?|semirreboques?|semi-reboques?)\b",
                          t, re.I)) and not _TEXTO_IMOVEL.search(re.sub(r"(?i)\bm[áa]quina\b", "", t))


def lote_de_veiculo(titulo: str | None) -> bool:
    """Veículo cadastrado pelo site numa categoria de imóvel: título que começa com "VEÍCULO ..."
    ou traz a placa ("PLACA HRY6630", "placa JGP5J81")."""
    return bool(re.search(r"^\W*ve[íi]culos?\b(?!\s+(?:e|de)\s+im[óo]ve)|\bplaca:?\s*[A-Z]{3}-?\d[A-Z0-9]\d{2}\b",
                          titulo or "", re.I))


# Imóvel pelo texto, para as plataformas sem categoria no lote.
_TEXTO_IMOVEL = re.compile(
    r"\b(apartamento|apto|casa|sobrado|resid[êe]ncia|terreno|im[óo]ve(l|is)|sala comercial|salas? n?[º°.]*\s*\d+|loja|"
    r"galp[ãa]o|pavilh[ãa]o|fazenda|s[íi]tio|ch[áa]cara|pr[ée]dio|gleba|edif[íi]cio|kitnet|cobertura|flat|"
    r"lote urbano|lote de terreno|lote n?[º°o.]*\s*\d+\s*,?\s*(da )?quadra|quadra \d+|[áa]rea de terras?|"
    r"fra[çc][ãa]o (ideal|de terras?)|hectares?|matr[íi]cula|(?:vagas?|box(?:es)?) de (?:garagem|estacionamento)|unidade aut[ôo]noma|"
    r"[áa]rea (privativa|constru[íi]da|[úu]til|total)|\d+\s*(dormit[óo]rios?|quartos?|su[íi]tes?))\b",
    re.I)
_TEXTO_NAO_IMOVEL = re.compile(
    r"^\s*(ve[íi]culos?|carro|moto(cicleta)?|caminh[ãa]o|[ôo]nibus|trator|sucata|reboque|semirreboque|"
    r"m[áa]quina|equipamento|lote de (bens|materiais|sucatas?|ve[íi]culos))\b|\b(placa|chassi|renavam)\b"
    r"|\b(fiat|volkswagen|vw|chevrolet|ford|honda|yamaha|toyota|renault|hyundai|nissan|mercedes|scania|volvo|"
    r"citro[ëe]n|peugeot|jeep|kia|mitsubishi|iveco|husqvarna|xcmg|caterpillar|john deere)\b", re.I)


def texto_de_imovel(titulo: str | None, descricao: str | None = None) -> bool:
    """O título (ou, se ele for vago, a descrição) fala de imóvel e não de veículo/máquina."""
    titulo = titulo or ""
    if _TEXTO_NAO_IMOVEL.search(titulo):
        return False
    if _TEXTO_IMOVEL.search(titulo):
        return True
    d = descricao or ""
    m = re.search(r"\bBEM\s*:", d)               # "PROCESSO ... EXECUTADA: ... BEM: Uma bomba a vácuo..."
    d = d[m.end():] if m else d
    d = re.split(r"\bdeposit[áa]ri[oa]\b", d, maxsplit=1, flags=re.I)[0][:600]   # endereço do depositário não conta
    return bool(_TEXTO_IMOVEL.search(d)) and not _TEXTO_NAO_IMOVEL.search(d)


def titulo_de_nao_imovel(titulo: str | None) -> bool:
    """Título que já diz veículo/máquina: não precisa abrir a página do lote."""
    return bool(_TEXTO_NAO_IMOVEL.search(titulo or "")) and not _TEXTO_IMOVEL.search(titulo or "")


UFS = {"AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI",
       "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO"}


def cidade_do_titulo(titulo: str | None) -> tuple[str | None, str | None]:
    """'APTO | NOVO SÃO LUCAS | BELO HORIZONTE/MG' -> ('BELO HORIZONTE', 'MG');
    'Apartamento em Jacarepaguá no Rio de Janeiro/RJ' -> ('Rio de Janeiro', 'RJ')."""
    achados = [m for m in re.finditer(r"([^|/,;()\[\]]+?)\s*/\s*([A-Za-z]{2})\b", titulo or "")
               if m.group(2).upper() in UFS]
    if not achados:
        return None, None
    m = achados[-1]
    cidade = re.split(r"\s+[-–]\s+", m.group(1).strip())[-1]
    cidade = re.split(r"\s(?:em|no|na|nos|nas)\s", cidade, flags=re.I)[-1].strip(" -–:.")
    # "MUNICÍPIO DE X", "município e comarca de X", "na cidade de X", "do Registro de Imóveis de X", "em X" -> "X"
    cidade = re.sub(r"(?is)^.*?\b(?:registro de im[óo]veis|RI|(?:regi[ãa]o|zona) (?:urbana|rural))\s+d[eoa]\s+", "", cidade.strip())
    cidade = re.sub(r"(?i)^(?:(?:em|no|na|do|da|o|a)\s+)?(?:munic[íi]pio(?:\s+e\s+comarca)?|comarca|cidade)\s+d[eoa]\s+",
                    "", cidade)
    cidade = re.sub(r"(?i)^(?:em|no|na|de|do|da)\s+", "", cidade.strip()).strip(" -–:.")
    if not cidade or len(cidade) > 40 or re.search(r"\d", cidade):
        return None, m.group(2).upper()
    return cidade, m.group(2).upper()


_MUNICIPIOS: dict | None = None


def _chave_cidade(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", sem_acento(t).lower().replace("d'", "d").replace("d´", "d")).strip()


def municipios() -> dict:
    """{(nome sem acento, UF): nome oficial} da lista do IBGE (dados/municipios_ibge.csv)."""
    global _MUNICIPIOS
    if _MUNICIPIOS is None:
        m = pd.read_csv(SITES_CSV.parent / "municipios_ibge.csv", dtype=str)
        _MUNICIPIOS = {(_chave_cidade(n), uf): n for n, uf in zip(m.municipio, m.uf)}
    return _MUNICIPIOS


def _municipio(trecho: str, uf: str | None) -> tuple[str | None, str | None]:
    """O município do fim do trecho ('Mercado Municipal de Ourinhos' -> 'Ourinhos'), conferido na lista do IBGE."""
    palavras, mun = _chave_cidade(trecho).split(), municipios()
    for k in range(max(0, len(palavras) - 6), len(palavras)):
        nome = " ".join(palavras[k:])
        if uf:
            if (nome, uf) in mun:
                return mun[(nome, uf)], uf
        else:
            achados = [(n, u) for (c, u), n in mun.items() if c == nome]
            if len(achados) == 1:
                return achados[0]
            if achados:
                return achados[0][0], None
    return None, None


_PALAVRA = r"[A-ZÀ-Ú][\wÀ-ú'´`]*"
_NOME = rf"{_PALAVRA}(?:\s+(?:d[aeo]s?\s+|e\s+)?{_PALAVRA}){{0,6}}"


def cidade_do_texto(*textos: str | None) -> tuple[str | None, str | None]:
    """Cidade e UF quando o site não tem campo de cidade, na ordem dos textos (título, endereço, descrição):
    'Município de Monte do Carmo/TO', 'Município, Abelardo Luz/SC', 'Curitiba-PR', 'Bofete - SP', 'FRANCA (SP)'.
    Só vale nome que está na lista de municípios do IBGE (naquela UF, quando ela vem junto)."""
    for t in textos:
        if not t:
            continue
        t = re.sub(r"\s+", " ", t)[:3000]
        m = re.search(rf"(?i)\bmunic[íi]pio(?:\s+e\s+comarca)?\s*(?:d[eoa]\s+|,\s*)({_NOME})(?:\s*[/-]\s*([A-Z]{{2}})\b)?", t)
        if m and (r := _municipio(m.group(1), m.group(2) if m.group(2) in UFS else None))[0]:
            return r
        for m in re.finditer(rf"({_NOME})\s*(?:/|\s[-–]\s|-|\()\s*([A-Z]{{2}})\b(?![\w-])", t):
            if m.group(2) in UFS and (r := _municipio(m.group(1), m.group(2)))[0]:
                return r
    return None, None


# --- lista de sites ----------------------------------------------------------------------

def ler_sites() -> pd.DataFrame:
    return pd.read_csv(SITES_CSV, dtype=str).fillna("")


def descobrir_por_marca(marca, destino: Path, plataforma: str, dominios: list[str] | None = None,
                        confirmar=None) -> pd.DataFrame:
    """Abre a página inicial de cada domínio de dados/leiloeiros_sites.csv e guarda os que têm a marca
    da plataforma (endereço final, depois de redirecionamentos; o mesmo site com dois domínios entra uma vez).
    confirmar(origin) -> bool: teste extra quando a página inicial não basta (ex.: chamar a API)."""
    import requests
    from urllib.parse import urlsplit
    UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
          "Chrome/131.0 Safari/537.36")
    sites = ler_sites()
    if dominios:
        sites = sites[sites["dominio"].isin(dominios)]
    achados, origens = [], set()
    for i, s in enumerate(sites.itertuples(), 1):
        d = s.dominio.strip().lower()
        if not d or "/" in d:
            continue
        base = d[4:] if d.startswith("www.") else d
        for url in (f"https://www.{base}/", f"https://{base}/"):
            try:
                r = requests.get(url, headers={"User-Agent": UA}, timeout=30)
            except requests.RequestException:
                continue
            p = urlsplit(r.url)
            origin = f"{p.scheme}://{p.netloc}"
            if marca.search(r.text) and (confirmar is None or confirmar(origin)):
                if origin not in origens:
                    origens.add(origin)
                    achados.append({"dominio": d, "origin": origin, "leiloeiros": s.leiloeiros, "estados": s.estados,
                                    "plataforma_pista": s.plataforma_pista})
                    print(f"  [{i}/{len(sites)}] {d}: {origin}", flush=True)
                else:
                    print(f"  [{i}/{len(sites)}] {d}: mesmo site que {origin} (fica de fora)", flush=True)
                break
            if r.ok and r.text:                    # 404/erro no www.: tenta o domínio sem www
                break
        if i % 100 == 0:
            print(f"  ... {i}/{len(sites)} domínios testados, {len(achados)} da plataforma", flush=True)
    df = pd.DataFrame(achados)
    df.to_csv(destino, index=False, encoding="utf-8")
    print(f"[{plataforma}] {len(df)} sites da plataforma -> {destino}", flush=True)
    return df


# --- extração do texto -------------------------------------------------------------------

_NUM_EXTENSO = {"um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "três": 3, "quatro": 4, "cinco": 5,
                "seis": 6, "sete": 7, "oito": 8, "nove": 9, "dez": 10}


def num_br(v) -> float | None:
    """'1.234,56' / '1234.56' / '82,68' -> float."""
    if v is None:
        return None
    s = str(v).strip().rstrip(".,")
    if not s:
        return None
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif s.count(".") > 1 or re.fullmatch(r"\d{1,3}\.\d{3}", s):
        s = s.replace(".", "")              # 1.007 = mil e sete (milhar), não 1,007
    try:
        return float(s)
    except ValueError:
        return None


def _inteiro(t: str) -> int | None:
    t = t.lower()
    if t.isdigit():
        return int(t)
    return _NUM_EXTENSO.get(t)


_NUM = r"(\d[\d.]*(?:,\d+)?)"
_M2 = _NUM + r"\s*(?:m²|m2\b|metros quadrados)"
_LIGA = r"(?:\s+(?:estimad|aproximad)[ao])?\s*(?:de|com|c/|medindo|:)?\s*(?:(?:a )?[áa]rea (?:(?:estimad|aproximad)[ao] )?de\s*)?(?:(?:aproximadamente|aprox\.?|cerca de)\s*)?"
# (rótulo antes do número, rótulo depois do número: "180 m² de área construída")
_AREAS = {
    "area_privativa_texto": (r"[áa]rea (?:interna |real )*privativa(?: real)?(?: total)?",
                             r"(?:de )?[áa]rea (?:interna |real )*privativa"),
    "area_total_texto": (r"[áa]rea (?:real )?total", r"(?:de )?[áa]rea (?:real )?total"),
    "area_construida_texto": (r"[áa]rea (?:constru[íi]da|edificada)", r"(?:de )?[áa]rea (?:constru[íi]da|edificada)"),
    "area_terreno_texto": (r"(?:[áa]rea do terreno|terreno)", r"(?:de )?(?:[áa]rea de )?terreno"),
}
# só quando o rótulo principal não aparece no texto: "área útil" vale como privativa
_AREAS_RESERVA = {
    "area_privativa_texto": (r"[áa]rea (?:interna |real )*[úu]til(?: real)?(?: total)?", r"(?:de )?[áa]rea [úu]til"),
    "area_construida_texto": (r"[áa]rea total (?:constru[íi]da|edificada)", r"(?:de )?[áa]rea total (?:constru[íi]da|edificada)"),
}


def limpar_html(texto: str | None) -> str | None:
    """Tira tags (<p>, <strong>...) e entidades (&nbsp;) das descrições."""
    if not texto:
        return texto
    t = html.unescape(re.sub(r"<br\s*/?>|</p>", "\n", texto, flags=re.I))
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"[ \t\xa0]+", " ", t).strip()


# "150,34,80 ha" (também com ponto ou traço) e "150 hectares, 34 ares e 80 centiares": 1 ha = 100 ares = 10.000 centiares
_HECTARES = re.compile(
    r"(?<![\d.,/-])(\d{1,3}(?:\.\d{3})+|\d+)(?:[.,](\d\d)[.,](\d\d)|-(\d\d)-(\d\d))(?:,\d+)?\s*(?:ha\b|hectares?\b)"
    r"|(?<![\d.,/-])(\d{1,3}(?:\.\d{3})+|\d+)\s*(?:ha|hectares?)[\s,]*(?:e\s+)?(\d{1,2})\s*(?:ares?|a)(?:[\s,]*(?:e\s+)?(\d{1,2})(?:,\d+)?\s*(?:centiares?|ca))?\b",
    re.I)


def hectares_decimais(t: str) -> str:
    """'150,34,80 ha' -> '150,3480 ha', para a área não ser lida só pelo final."""
    def trocar(m):
        g = [x for x in m.groups() if x]
        return f"{g[0].replace('.', '')},{g[1]:0>2}{g[2] if len(g) > 2 else '0':0>2} ha"
    return _HECTARES.sub(trocar, t)


def extrair_do_texto(texto: str | None) -> dict:
    """Campos que muitos sites só têm na descrição. Pega a 1ª ocorrência de cada um.
    area_texto = área sem dizer de quê ("Casa c/ 95 m²"); só é preenchida se nenhum
    dos rótulos principais (_AREAS) apareceu."""
    out = {k: None for k in ("area_privativa_texto", "area_total_texto", "area_terreno_texto",
                             "area_construida_texto", "area_texto", "quartos_texto", "vagas_texto",
                             "matricula_texto")}
    if not texto:
        return out
    t = hectares_decimais(re.sub(r"\s+", " ", limpar_html(texto)))

    def procurar(areas):
        for campo, (antes, depois) in areas.items():
            # "Área comum: 24,93 m² Área total: 72,93 m²": o rótulo seguido de ":" é do número que vem depois dele
            m = None if out[campo] else re.search(antes + _LIGA + _M2, t, re.I) or \
                re.search(_M2 + r"\s*" + depois + r"\b(?!(?: [\wÀ-ú]+){0,2}\s*:\s*(?:aprox\w*\.?\s*)?\d)", t, re.I)
            if m:
                out[campo] = num_br(m.group(1))

    procurar(_AREAS)
    if not out["area_terreno_texto"]:
        m = re.search(_NUM + r"\s*(?:ha\b|hectares?)", t, re.I)
        if m and num_br(m.group(1)):
            out["area_terreno_texto"] = round(num_br(m.group(1)) * 10000, 2)     # hectare -> m²
    if not any(out[c] for c in _AREAS):
        m = re.search(r"(?:[áa]rea|c/|com|medindo|mede|perfaz(?:em)?|\|)" + _LIGA + _M2, t, re.I)
        if m:
            out["area_texto"] = num_br(m.group(1))
    procurar(_AREAS_RESERVA)        # depois da area_texto: a área sem rótulo (muitas vezes a do lote) não se perde
    m = re.search(r"\b(\d{1,2}|uma?|dois|duas|tr[eê]s|quatro|cinco|seis)\s*(?:\(\w+\)\s*)?"
                  r"(?:quartos?|dormit[oó]rios?|qtos?\b|qts?\b)", t, re.I)
    if m:
        out["quartos_texto"] = _inteiro(m.group(1))
    m = re.search(r"\b(\d{1,2}|uma|duas|tr[eê]s|quatro|cinco)\s*(?:\(\w+\)\s*)?vagas?\b", t, re.I)
    if m:
        out["vagas_texto"] = _inteiro(m.group(1))
    elif re.search(r"\b(?:uma|com) vaga\b|vaga de (?:garagem|estacionamento)", t, re.I):
        out["vagas_texto"] = 1
    m = re.search(r"matr[íi]cula(?:d[oa]s?)?(?: sob)?(?: o)?(?: n[º°o.]*| número)?\s*:?\s*(?:n[º°o.]+\s*)?(\d[\d.\-/]*\d|\d)", t, re.I)
    if m:
        out["matricula_texto"] = m.group(1).replace(".", "")
    return out


_NUM_PEQ = r"(\d{1,2}|uma?|dois|duas|tr[eê]s|quatro|cinco|seis)"
_SIM_NAO = {True: "sim", False: "não"}


def _frases(t: str, rx: str) -> list[str]:
    """Frases (até ponto/;/•/quebra) que têm o padrão."""
    partes = re.split(r"(?<=[;!?•])\s+|(?<=\.)\s+(?=[A-ZÀ-Ú\d•])|\s+•\s*|\n", t)   # "a.a. (Tabela" não corta
    return [f.strip() for f in partes if re.search(rx, f, re.I)]


def _sim_nao(t: str, assunto: str) -> bool | None:
    """'aceita financiamento' -> True; 'não é aceito ... financiamento' / 'vedada a utilização de FGTS' -> False."""
    neg = (rf"(?:n[ãa]o|nem|sem|vedad[ao]s?|proibid[ao]s?|exceto)\b[^.;•,]{{0,45}}\b{assunto}|"
           rf"\b{assunto}\w*\s*:\s*n[ãa]o\b|\b{assunto}\w*[^.;•]{{0,25}}\bn[ãa]o (?:é |são )?(?:aceit|permitid|admitid)|"
           rf"somente [àa] vista|apenas [àa] vista|exclusivamente [àa] vista")
    pos = (rf"\b(?:aceita\w*|permite\w*|admite\w*|possibilidade de(?: utiliza[çc][ãa]o de)?|pass[íi]ve(?:l|is) de|"
           rf"poder[áa] ser (?:pago|feito)[^.;•]{{0,30}}|com)\s+(?:o |a |uso de |utiliza[çc][ãa]o de |"
           rf"financiamento (?:banc[áa]rio |habitacional )?e |recursos do )?{assunto}|\b{assunto}\w*\s*:\s*sim\b")
    if re.search(neg, t, re.I):
        return False
    if re.search(pos, t, re.I):
        return True
    return None


def _responsavel(frases: list[str]) -> str | None:
    """Quem paga/faz, pelas frases: 'arrematante', 'vendedor', 'pagos com o valor do lance' (vários: ' | ')."""
    achou = set()
    for f in frases:
        if re.search(r"sub-?roga|art(?:igo)?\.?\s*130|art(?:igo)?\.?\s*908|produto da (?:arremata|venda)|"
                     r"pre[çc]o (?:da|de) arremata|valor (?:da|de) arremata[çc][ãa]o[^.]{0,40}(?:quita|abat|deduz)", f, re.I):
            achou.add("pagos com o valor do lance")
        elif re.search(r"\b(?:arrematante|comprador|adquirente|proponente|interessado)\b", f, re.I):
            achou.add("arrematante")
        elif re.search(r"\b(?:vendedor[a]?|comitente|credor[a]?|banco|caixa|propriet[áa]rio)\b", f, re.I):
            achou.add("vendedor")
    return " | ".join(sorted(achou)) or None


def extrair_condicoes(texto: str | None) -> dict:
    """Condições de venda que os sites quase sempre só escrevem no texto (descrição, observações,
    condições de pagamento): financiamento, FGTS, parcelamento, ocupação, débitos, cartório, código CAIXA..."""
    out = dict.fromkeys(("aceita_financiamento", "aceita_fgts", "aceita_parcelamento", "parcelas_max",
                         "entrada_min_pct", "aceita_proposta", "lance_condicional", "condicoes_pagamento",
                         "debitos_responsabilidade", "debitos_texto", "desocupacao_responsabilidade",
                         "ocupacao_texto", "ocupado",
                         "suites_texto", "banheiros_texto", "cartorio", "inscricao_iptu", "numero_imovel_caixa",
                         "codigo_imovel_vendedor", "iptu_valor", "condominio_valor", "em_condominio", "andar",
                         "padrao_acabamento", "estado_conservacao", "em_construcao", "permite_visita", "onus",
                         "onus_texto", "direito_preferencia", "bairro", "endereco"))
    if not texto:
        return out
    t = re.sub(r"[ \t\xa0]+", " ", limpar_html(texto))
    t1 = re.sub(r"\s+", " ", t)
    out["aceita_financiamento"] = _sim_nao(t1, r"financiamento")
    out["aceita_fgts"] = _sim_nao(t1, r"fgts")
    # parcelamento
    if re.search(r"n[ãa]o (?:se )?(?:aceita|admite|permite|haver[áa])\w*[^.;•]{0,20}parcel|"
                 r"(?:somente|apenas|exclusivamente) [àa] vista|sem parcelamento", t1, re.I):
        out["aceita_parcelamento"] = False
    elif re.search(r"\bparcelad[oa]|\bparcelamento\b|\bem (?:at[ée] )?\d{1,3}\s*(?:parcelas|presta[çc][õo]es|vezes)|"
                   r"\b\d{1,3}\s*(?:\(\w+\)\s*)?(?:parcelas|presta[çc][õo]es)\b|"
                   r"saldo (?:em|até) \d{1,3}", t1, re.I):
        out["aceita_parcelamento"] = True
    parc = [int(n) for n in re.findall(r"\b(\d{1,3})\s*(?:\(\w+\)\s*)?(?:parcelas|presta[çc][õo]es|vezes)\b", t1, re.I)
            if 1 < int(n) <= 420]
    if parc and out["aceita_parcelamento"] is not False:
        out["parcelas_max"] = max(parc)
    ent = [float(n.replace(",", ".")) for n in
           re.findall(r"(?:entrada|sinal)(?: m[íi]nim[ao])?(?: de)?(?: no m[íi]nimo)?\s*(\d{1,2}(?:,\d+)?)\s*%", t1, re.I) +
           re.findall(r"(\d{1,2}(?:,\d+)?)\s*%\s*(?:\(\w+(?: \w+)?\)\s*)?(?:de |a título de |como )?(?:entrada|sinal)", t1, re.I)]
    if ent:
        out["entrada_min_pct"] = min(ent)
    if re.search(r"venda (?:por|mediante) proposta|compra por proposta|aceita\w* propostas?|envie sua proposta", t1, re.I):
        out["aceita_proposta"] = True
    if re.search(r"lance condicional|venda condicional|maior lance condicional|condicionad[oa] [àa] aprova[çc][ãa]o|"
                 r"sujeit[oa] [àa] aprova[çc][ãa]o|aprova[çc][ãa]o (?:expressa )?d[oa] (?:vendedor|comitente)", t1, re.I):
        out["lance_condicional"] = True
    pag = _frases(t, r"pagamento|parcel|[àa] vista|financiamento|fgts|\bsinal\b|\bentrada\b|presta[çc][õo]es")
    if pag:
        out["condicoes_pagamento"] = " ".join(dict.fromkeys(pag))[:3000]
    # débitos (IPTU, condomínio...) e desocupação: quem paga
    deb = [f for f in _frases(t, r"d[ée]bitos?|\biptu\b|condom[íi]nio|tributos|propter rem")
           if re.search(r"responsabilidade|por conta|a cargo|arcar|quitad|pag[oa]s?\b|suportad|sub-?roga|"
                        r"art(?:igo)?\.?\s*(?:130|908)|livre de d[ée]bitos|isent", f, re.I)]
    out["debitos_responsabilidade"] = _responsavel(deb)
    out["debitos_texto"] = " ".join(dict.fromkeys(deb))[:2000] or None
    ocup = _frases(t, r"\b(?:des)?ocupa(?:d[oa]s?|[çc][ãa]o)\b|imiss[ãa]o (?:na|de) posse")
    out["ocupacao_texto"] = " ".join(dict.fromkeys(ocup))[:2000] or None
    out["desocupacao_responsabilidade"] = _responsavel(
        [f for f in ocup if re.search(r"desocupa[çc][ãa]o|imiss[ãa]o", f, re.I)
         and re.search(r"responsabilidade|por conta|a cargo|arcar|providenci|promover", f, re.I)])
    talvez = r"(?<![-\w])(?:se(?! encontra)|caso|quando)\b[^.]{0,40}ocupad|pode(?:r[áa])? estar ocupad|poss[íi]vel(?:mente)? ocupad|eventualmente ocupad"
    if re.search(r"im[óo]vel(?: (?:encontra-se|se encontra|est[áa]|consta(?: como)?))?(?: \w+){0,2} desocupad|"
                 r"situa[çc][ãa]o\s*:?\s*desocupad|(?:^|[.•;:]\s|\(\w{1,4}\)\s|\b[a-d]\.\s)desocupad[oa]\b|"
                 r"im[óo]vel (?:livre|vago)\b|livre de ocupa|totalmente desocupad", t1, re.I):
        out["ocupado"] = False
    elif re.search(r"im[óo]vel(?: (?:encontra-se|se encontra|est[áa]|consta(?: como)?))? ocupad|situa[çc][ãa]o\s*:?\s*ocupad|"
                   r"ocupad[oa] (?:por|pel[oa]s?) (?:terceiros|ex-?mutu|inquilin|locat|morador|famíl|invasor|devedor|executad|propriet)|"
                   r"(?:^|[.•;:]\s|\(\w{1,4}\)\s|\b[a-d]\.\s)ocupad[oa]\b", t1, re.I) and not re.search(talvez, t1, re.I):
        out["ocupado"] = True
    # cômodos
    m = re.search(rf"\b{_NUM_PEQ}\s*(?:\(\w+\)\s*)?su[íi]tes?\b|su[íi]tes?\s*:\s*(\d{{1,2}})\b|sendo (uma?) su[íi]te", t1, re.I)
    if m:
        out["suites_texto"] = _inteiro(next(g for g in m.groups() if g))
    m = re.search(rf"\b{_NUM_PEQ}\s*(?:\(\w+\)\s*)?(?:banheiros?|wcs?|bwcs?)\b|banheiros?\s*:\s*(\d{{1,2}})\b", t1, re.I)
    if m:
        out["banheiros_texto"] = _inteiro(next(g for g in m.groups() if g))
    # registro e cadastro
    m = re.search(r"((?:\d{1,2}\s*[ºª°o]\s*)?(?:Of[íi]cio|Cart[óo]rio|Servi[çc]o|Circunscri[çc][ãa]o)(?: de| do| da)?"
                  r"(?: Registro)?(?: Geral)? de Im[óo]veis(?: d[aeo]s?)?(?: Comarca d[aeo])?"
                  r"(?: [A-ZÀ-Ú][\wÀ-ú'\-]*(?: d[aeo]s?)?){0,5}(?:\s*/\s*[A-Z]{2})?|\d{1,2}\s*[ºª°o]?\s*C\.?R\.?I\.?\b"
                  r"(?: d[aeo] [A-ZÀ-Ú][\wÀ-ú'\-]*(?: [A-ZÀ-Ú][\wÀ-ú'\-]*){0,3})?)", t1)
    if m:
        out["cartorio"] = re.sub(r"\s+(?:Cart[óo]rio|Matr[íi]cula|Inscri|CNPJ|Endere|Situa|Lote|Rua|Av)\b.*$", "", m.group(1)).strip()[:120]
    m = re.search(r"(?:inscri[çc][ãa]o(?: imobili[áa]ria| municipal| cadastral| fiscal)?|inscr\.\s*iptu|contribuinte|"
                  r"cadastro (?:municipal|imobili[áa]rio)|\biptu\b)\s*(?:n[º°o.]*|sob o n[º°o.]*|n[úu]mero)?\s*:?\s*"
                  r"(\d[\d.\-/ ]{3,28}\d)", t1, re.I)
    if m and not re.fullmatch(r"\d{1,3}(?:\.\d{3})*,\d{2}|\d{3}\.\d{3}\.\d{3}-\d{2}|\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}",
                                  m.group(1).strip()):
        out["inscricao_iptu"] = re.sub(r"\s+", "", m.group(1))
    m = re.search(r"\b(?:n[úu]mero|n[º°o.]*) do (?:bem|im[óo]vel)\s*:?\s*(\d{13})\b", t1, re.I)
    if m:
        out["numero_imovel_caixa"] = m.group(1)
    m = re.search(r"c[óo]digo do im[óo]vel\s*:?\s*([\w\-]{3,20})", t1, re.I)
    if m:
        out["codigo_imovel_vendedor"] = m.group(1)
    out["iptu_valor"] = _conta_do_mes(t1, r"(?:valor do )?iptu")
    out["condominio_valor"] = _conta_do_mes(t1, r"(?:valor do |taxa de )?condom[íi]nio")
    out.update(_caracteristicas(t, t1))
    return out


_DIVIDA = (r"d[ée]bit|d[íi]vida|em aberto|em atraso|atrasad|inadimpl|pend[êe]nc|devid|exequend|atualizad"
           r"|\b(?:19|20)\d{2}\s*(?:/|a|at[ée])\s*(?:19|20)\d{2}\b")       # "IPTU 2021/2026: R$ ...": soma de vários anos
_ANUAL = r"\banual|\bao ano\b|\bpor ano\b|/ano\b"


def _conta_do_mes(t: str, rotulo: str) -> float | None:
    """Valor de IPTU/condomínio que é a conta, não a dívida ('Débitos de condomínio: R$ 64.692,51')."""
    for m in re.finditer(rotulo + r"[^.;:R]{0,30}:?\s*(?:aproximado\s*:?\s*)?R\$\s*(\d[\d.]*,\d{2})", t, re.I):
        # "Débitos informados: IPTU: R$ ... Condomínio: R$ ...": a frase toda fala de dívida
        antes = re.split(r"[.;•](?=\s)", t[max(0, m.start() - 90):m.start()])[-1]
        depois = re.split(r"[.;•](?=\s)", t[m.end():m.end() + 40])[0]
        if not re.search(_DIVIDA, antes + " " + m.group(0) + " " + depois, re.I):
            v = num_br(m.group(1))
            # "IPTU anual R$ 938,11", "IPTU: R$ 2.700,00 ao ano": a coluna é por mês
            return round(v / 12, 2) if v and re.search(_ANUAL, m.group(0) + " " + depois[:15], re.I) else v
    return None


_PADRAO = {"alto": "alto", "luxo": "alto", "superior": "alto", "fino": "alto", "medio": "médio", "normal": "médio",
           "baixo": "baixo", "simples": "baixo", "popular": "baixo", "economico": "baixo", "minimo": "baixo"}
_CONSERVACAO = {"novo": "novo", "otimo": "bom", "bom": "bom", "boa": "bom", "regular": "regular", "razoavel": "regular",
                "ruim": "ruim", "precario": "ruim", "pessimo": "ruim", "mau": "ruim"}


def _caracteristicas(t: str, t1: str) -> dict:
    """Condomínio, andar, padrão, conservação, obra, visita, ônus, direito de preferência, bairro (só 'Bairro: X')."""
    out = {}
    if re.search(r"condom[íi]nio (?:fechado|horizontal)|(?:casa|sobrado|resid[êe]ncia|lote|terreno)s? (?:t[ée]rre[oa] )?"
                 r"(?:em|no|dentro de|localizad[oa] (?:em|no)) condom[íi]nio|loteamento fechado|condom[íi]nio de casas", t1, re.I):
        out["em_condominio"] = True
    m = re.search(r"\b(\d{1,3})\s*[º°ª]\s*(?:andar|pavimento)\b|\b(\d{1,3})\s*o\.?\s*andar\b|\bandar\s*:?\s*(\d{1,3})\b", t1, re.I)
    if m:
        out["andar"] = int(next(g for g in m.groups() if g))
    elif re.search(r"\b(?:apartamento|apto|unidade)[^.]{0,60}\bt[ée]rreo\b|\bandar t[ée]rreo\b", t1, re.I):
        out["andar"] = 0
    m = re.search(r"padr[ãa]o(?: de acabamento| construtivo| de constru[çc][ãa]o)?\s*:?\s*(alto|m[ée]dio|normal|baixo|simples|"
                  r"popular|luxo|superior|fino|econ[ôo]mico|m[íi]nimo)\b|(alto|m[ée]dio|baixo) padr[ãa]o", t1, re.I)
    if m:
        out["padrao_acabamento"] = _PADRAO.get(sem_acento(next(g for g in m.groups() if g)))
    m = re.search(r"(?:estado de conserva[çc][ãa]o|conserva[çc][ãa]o)\s*:?\s*(?:em\s+)?(?:estado\s+)?(novo|[óo]timo|bom|boa|regular|"
                  r"razo[áa]vel|ruim|prec[áa]rio|p[ée]ssimo|mau)\b|\b(novo|[óo]timo|bom|regular|razo[áa]vel|ruim|prec[áa]rio|"
                  r"p[ée]ssimo|mau) estado(?: de conserva[çc][ãa]o| geral)?\b", t1, re.I)
    if m:
        out["estado_conservacao"] = _CONSERVACAO.get(sem_acento(next(g for g in m.groups() if g)))
    if re.search(r"\bem constru[çc][ãa]o\b|inacabad[oa]|obra (?:paralisada|inacabada|em andamento|n[ãa]o conclu[íi]da)|"
                 r"constru[çc][ãa]o (?:paralisada|inacabada|n[ãa]o conclu[íi]da)|em fase de (?:constru|acabamento)|"
                 r"semiacabad[oa]|im[óo]vel na planta|venda na planta", t1, re.I):
        out["em_construcao"] = True
    if re.search(r"n[ãa]o (?:[ée] |ser[áa] )?(?:poss[íi]vel|permitid[ao]|autorizad[ao]|h[áa])[^.]{0,25}visita|sem visita[çc][ãa]o|"
                 r"visita[çc][ãa]o\s*:?\s*n[ãa]o\b|vedada a visita|visita\s*:\s*n[ãa]o\b", t1, re.I):
        out["permite_visita"] = False
    elif re.search(r"visita[çc][ãa]o\s*:?\s*sim\b|agende (?:sua|uma) visita|visitas? (?:mediante|com|sob) (?:pr[ée]vio )?agendamento|"
                   r"poder[áa] ser visitad|visita[çc][ãa]o (?:permitida|liberada|mediante|autorizada)|visita\s*:\s*sim\b", t1, re.I):
        out["permite_visita"] = True
    onus = _frases(t, r"penhora|hipoteca|indisponibilidade|aliena[çc][ãa]o fiduci|arresto|usufruto|[ôo]nus|gravame|"
                      r"leil[õo]es negativos|averba[çc][ãa]o premonit|a[çc][ãa]o (?:judicial|de execu)[^.]{0,30}averbad")
    if onus:
        out["onus_texto"] = " ".join(dict.fromkeys(onus))[:3000]
        livre = r"livres? (?:e desembara[çc]ad[oa]s? )?de (?:quaisquer )?(?:[ôo]nus|gravames|d[íi]vidas)|sem [ôo]nus|n[ãa]o (?:h[áa]|consta|possui)\w*[^.]{0,20}[ôo]nus|inexist[êe]ncia de [ôo]nus"
        out["onus"] = not all(re.search(livre, f, re.I) for f in onus)
    pref = [f for f in _frases(t, r"direito de prefer[êe]ncia|§\s*2[º°]?-?B")
            if not re.search(r"loca[çc][ãa]o|locat[áa]ri|inquilin|cond[ôo]min|copropriet|co-?propriet", f, re.I)]
    if pref:
        out["direito_preferencia"] = True
    _LOGR = r"(?:rua|r\.|avenida|av\.?|alameda|al\.|travessa|tv\.|rodovia|estrada|pra[çc]a|largo|quadra|setor|via|beco|servid[ãa]o)"
    ta = re.sub(_ABREV, r"\1 ", t)                   # "Rua Cel. Fulano": o ponto da abreviação não fecha a frase
    m = re.search(r"endere[çc]o(?: do im[óo]vel)?\s*:\s*([^;\n|]{8,160}?)(?=\.\s|;|\n|\||$)", ta, re.I) or \
        re.search(rf"localiza[çc][ãa]o(?: exata)?\s*:\s*({_LOGR}\s[^;\n|]{{3,160}}?)(?=\.\s|;|\n|\||$)", ta, re.I) or \
        re.search(rf"(?:situad[oa]s?|localizad[oa]s?|sito|sita|com frente para a)\s+(?:na|no|à|a)\s+({_LOGR}\s[^;\n]{{3,140}}?)"
                  r"(?=\.\s|;|\n|\s+(?:com|contendo|registrad|matr[íi]cula|objeto|cadastrad|inscri))", ta, re.I)
    if m and re.search(r"[A-Za-zÀ-ú]{3}", m.group(1)):
        out["endereco"] = m.group(1).strip(" ,.-")
    m = re.search(r"\bbairro\s*:\s*([A-ZÀ-Úa-zà-ú0-9][\wÀ-ú'. ]{2,40}?)\s*(?=[,;.\n|]|\s+-|\s+(?:cidade|munic|cep|uf|estado)\b)", t, re.I)
    if m:
        out["bairro"] = m.group(1).strip()
    return out


def data_habilitacao(texto: str | None) -> str | None:
    """'habilitando-se ... até as 10:00hs do dia 14/12/2026' / 'habilitação até o dia 14/12/2026 às 10h' -> ISO."""
    t = re.sub(r"\s+", " ", texto or "")
    m = re.search(r"habilita\w*(?:[^.]|\.(?=\S)){0,160}?at[ée] (?:[àa]s |as )?(\d{1,2})[:h](\d{2})?\s*(?:hs?|horas)?\s*(?:do dia|de|,)\s*"
                  r"(\d{2})/(\d{2})/(\d{4})", t, re.I)
    if m:
        h, mi, d, mes, a = m.groups()
        return f"{a}-{mes}-{d}T{int(h):02d}:{mi or '00'}:00"
    m = re.search(r"habilita\w*(?:[^.]|\.(?=\S)){0,160}?at[ée] (?:o dia )?(\d{2})/(\d{2})/(\d{4})(?:\D{1,8}(\d{1,2})[:h](\d{2})?)?", t, re.I)
    if m:
        d, mes, a, h, mi = m.groups()
        return f"{a}-{mes}-{d}T{int(h or 0):02d}:{mi or '00'}:00"
    return None


_TIPOS = (   # (tipo, padrão) — vale o que aparece primeiro no texto
    ("rural", r"fazenda|s[íi]tio|ch[áa]cara|haras|rura(?:l|is)|gleba|est[âa]ncia"),
    ("apartamento", r"apartamento|\bapto\b|\bap\.?\s*\d|flat|kitnet|kitinete|quitinete|cobertura|studio|loft|unidade aut[ôo]noma"),
    ("casa", r"\bcasas?\b|sobrado|resid[êe]ncia\b|chal[ée]|ed[íi]cula|bangal[ôo]|geminad|im[óo]vel residencial"),
    ("terreno", r"terrenos?\b|lote urbano|lote de terreno|lote residencial|lotes? (?:n[º°o.]*\s*\d+\s*,?\s*)?da quadra|"
                r"\blotes?\b(?= e terrenos| vago| urbano| residencial| comercial)|[áa]rea de terras?|[áa]rea urbana"),
    ("comercial", r"sala comercial|\bsalas?\b|\blojas?\b|galp[ãa]o|pavilh[ãa]o|pr[ée]dio|comercia(?:l|is)|industria(?:l|is)|"
                  r"escrit[óo]rio|consult[óo]rio|ponto comercial|hotel|pousada|posto de combust|armaz[ée]m|dep[óo]sito"),
    ("garagem", r"(?:vagas?|box(?:es)?) de (?:garagem|estacionamento)|\bgaragem\b"),
)


SEU_TERRENO = re.compile(r"(?i)\b(?:(?:seu|sua|o|e|com)\s+)*(?:respectiv[oa]s?|pr[óo]prio)\s+terrenos?\b[^;]*?(?:\.(?=\s+[A-ZÀ-Ú])|;|$)|\bseu\s+terreno\b")


def tipo_padronizado(*textos: str | None) -> str | None:
    """'Apartamentos' / 'CASA' / 'Fazendas, sítios e chácaras' -> apartamento / casa / rural... Tenta cada texto
    na ordem (tipo do site, título, começo da descrição); no texto, vale o tipo citado primeiro."""
    for t in textos:
        if not t:
            continue
        t = SEU_TERRENO.sub(" ", t[:400])    # "imóvel com área construída de 531m², com seu respectivo terreno [que é o lote 115 da quadra 5]": não é terreno
        achados = [(m.start(), tipo) for tipo, rx in _TIPOS for m in [re.search(rx, t, re.I)] if m]
        if achados:
            tipos = {tp for _, tp in achados}
            if "rural" in tipos and tipos <= {"rural", "terreno"}:
                return "rural"          # "Terreno Rural" / "Imóveis Rurais / Terrenos"
            return min(achados)[1]
        if re.search(r"im[óo]ve(?:l|is)|outros", t[:60], re.I) and len(t) < 40:
            continue        # "Imóveis" / "Outros imóveis": tipo genérico, tenta o próximo texto
    return None


_ABREV = r"\b(Cel|Dr|Dra|Av|Prof|Profa|Gal|Gen|Pres|Des|Eng|Sen|Dep|Pe|Sta|Sto|Jd|Vl|Cap|Ten|Maj|Com|Min|Gov|Ver|Pref|Alm|Brig|Mal|Cons|Visc|Bar|Dom|Fr|Irm|Mons|Sr|Sra|St|R|Al|Tv|Rod|Est|Pça|Pç|Conj|Cj|Apto|Ap|Bl|Qd|Lt|Sl|conj|cj|apto|ap|bl|qd|lt|sl)\.\s"


def separar_endereco(endereco: str | None, cidade: str | None = None) -> dict:
    """'Rua Doutor Luiz Migliano, 1986, Jardim Caboré, São Paulo, SP' -> rua, numero, bairro;
    'RUA DA FE N. 265 Apto. 307' -> rua 'RUA DA FE', numero '265'; 'João Rodrigues, 82 - Vila Feliz' -> bairro."""
    out = {"rua": None, "numero": None, "bairro": None}
    e = re.sub(r"\s+", " ", endereco or "").strip(" ,-")
    if not e:
        return out
    # 'Apartamento nº 121, do Edifício X, situado na Rua Tucuna, nº 270, ...': começa pelo logradouro
    if re.match(r"(?i)(?:apartamento|apto|casa|sala|loja|unidade|box|vaga|lote|sobrado|pr[ée]dio|im[óo]vel)\b", e):
        m = re.search(r"(?i)\b(?:rua|avenida|av\.|travessa|alameda|estrada|rodovia|pra[çc]a|largo)\s+\S", e)
        if m:
            e = e[m.start():]
    m = re.match(r"(.+?)\s*(?:,\s*(?:n[º°o.]*\s*|n[úu]mero\s*)?|\s+(?:n[º°o.]+|n[úu]mero)\s*)(\d{1,3}(?:\.\d{3})+(?!\d|,\d)|\d{1,6}(?:-?[A-Za-z]\b)?|s/?n[º°o]?)\b(?!(?<=\b\d{5})-\d{3}\b)(.*)$",
                 e, re.I)
    if m and not re.fullmatch(r"(?:quadra|qd|lote|lt|km|br|rodovia)\.?", m.group(1).split()[-1], re.I):
        out["rua"], out["numero"], resto = m.group(1).strip(" ,-"), m.group(2).upper().replace(" ", "").replace(".", ""), m.group(3)
    else:
        out["rua"], resto = e.split(",")[0].strip(), ",".join(e.split(",")[1:])
    if out["rua"] and (len(out["rua"]) > 80 or not re.search(r"[A-Za-zÀ-ú]{3}", out["rua"])):
        out["rua"] = None
    partes = [p.strip(" -.") for p in re.split(r",|\s+-\s+|\s+[–—]\s+", resto or "") if p.strip(" -.")]
    explicito = next((re.sub(r"(?i)^bairro:?\s*", "", p) for p in partes if re.match(r"(?i)bairro\b", p)), None)
    if explicito:
        out["bairro"] = explicito[:60]
        return out
    partes = [p for p in partes if not re.match(r"(?i)(?:\(|ap(?:to?)?|apartamento|edif[íi]cio|bloco|bl|casa|cs|salas?|lojas?|cep|qd|quadra|lote|lt|conj|conjunto(?=\s+(?:n|\d))|cj|"
                                                 r"andar|unidade|box|torre|em|na|no|nesta|neste|e|esta|pav|pavimento|"
                                                 r"cidade|munic[íi]pio|comarca|matr[íi]cula)\b|^\d", p) and len(p) >= 3]
    cid = sem_acento(cidade or "")
    norm = [sem_acento(re.sub(r"\s*[/-]\s*[A-Za-z]{2}$", "", p)) for p in partes]
    if partes:
        if cid and cid in norm:
            i = norm.index(cid)
            out["bairro"] = partes[i - 1] if i > 0 else None
        elif len(partes) == 1 and len(partes[0]) <= 40 and not re.fullmatch(r"[A-Z]{2}", partes[0]) \
                and not re.search(r"/\s*[A-Z]{2}$", partes[0]):
            out["bairro"] = partes[0]
        elif len(partes) >= 2 and re.search(r"/\s*[A-Z]{2}$", partes[-1]) and len(partes[-2]) <= 40:
            out["bairro"] = partes[-2]           # "..., Centro, Rolândia/PR"
    return out


def tipo_execucao(linha: dict, texto: str) -> str | None:
    """Origem da venda: falência / trabalhista / execução fiscal / alienação fiduciária / judicial / extrajudicial."""
    ctx = " ".join(str(linha.get(k) or "") for k in ("titulo", "leilao_titulo", "modalidade", "vara", "comarca",
                                                      "comitente", "exequente"))
    if re.search(r"fal[êe]ncia|massa falida|recupera[çc][ãa]o judicial", ctx, re.I):
        return "falência / recuperação judicial"
    if re.search(r"trabalh|\btrt\b|tribunal regional do trabalho", ctx, re.I):
        return "trabalhista"
    if re.search(r"execu[çc][ãa]o fiscal|fazenda (?:p[úu]blica|nacional|estadual|municipal)|uni[ãa]o federal|"
                 r"\bpgfn\b|procuradoria", ctx, re.I):
        return "execução fiscal"
    if linha.get("judicial") is not True and re.search(
            r"lei (?:n[º°o.]*\s*)?9\.?514|consolida[çc][ãa]o da propriedade|leil[ãa]o (?:extrajudicial )?de aliena[çc][ãa]o fiduci|"
            r"leilaoalienacaofiduciaria|devedor(?:a|es)? fiduciante", f"{ctx} {texto}", re.I):
        return "alienação fiduciária"
    if linha.get("judicial") is True:
        return "judicial"
    if linha.get("judicial") is False:
        return "extrajudicial"
    return None


def completar_pelo_texto(linha: dict, *textos: str | None) -> dict:
    """Preenche as colunas *_texto e, onde o site não deu o campo, as condições tiradas do texto,
    o tipo padronizado, rua/número/bairro (do endereço) e o tipo de execução.
    Nunca troca um valor que veio de campo do site."""
    texto = " \n ".join(x for x in textos if x)
    completar_modalidade(linha)
    linha.update(extrair_do_texto(texto))
    for k, v in extrair_condicoes(texto).items():
        if v is not None and linha.get(k) is None:
            linha[k] = v
    if linha.get("venda_direta") and not linha.get("lance_inicial_atual") and not linha.get("lance_inicial_1"):
        m = VALOR_DE_VENDA.search(texto)            # sem pregão o preço costuma vir só escrito no texto
        if m:
            linha["lance_inicial_1"] = linha["lance_inicial_atual"] = num_br(m.group(1))
    if not linha.get("tipo_padronizado"):
        linha["tipo_padronizado"] = tipo_padronizado(linha.get("tipo_imovel"), linha.get("categoria"),
                                                     linha.get("titulo"), (linha.get("descricao") or "")[:300])
    if not linha.get("cidade"):                  # site sem campo de cidade: título, endereço, descrição
        c, uf = cidade_do_texto(linha.get("titulo"), linha.get("endereco"), linha.get("descricao"))
        if c:
            linha["cidade"] = c
            if uf and not linha.get("uf"):
                linha["uf"] = uf
    end = separar_endereco(linha.get("endereco"), linha.get("cidade"))
    for k in ("rua", "numero", "bairro"):
        if not linha.get(k) and end[k]:
            linha[k] = end[k]
    if not linha.get("tipo_execucao"):
        linha["tipo_execucao"] = tipo_execucao(linha, texto)
    if linha.get("tipo_padronizado") not in (None, "apartamento", "comercial", "garagem"):
        linha["andar"] = None                    # "casa com 2 pavimentos" não é andar
    return linha


def texto_da_pagina(pagina: str | None, limite: int = 300_000) -> str | None:
    """Texto visível de uma página HTML (sem scripts/estilos), uma linha por bloco."""
    if not pagina:
        return None
    h = re.sub(r"(?is)<(script|style|noscript|svg|template)\b.*?</\1>|<!--.*?-->", " ", pagina)
    h = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|h\d|section|article|td|th|dt|dd)>", "\n", h)
    t = html.unescape(re.sub(r"<[^>]+>", " ", h))
    t = re.sub(r"[ \t\xa0\r]+", " ", t)
    # sem as listas de navegação "LOTE 001 / LOTE 002 ..." (repetem em toda página)
    t = "\n".join(x.strip() for x in t.split("\n")
                  if x.strip() and not re.fullmatch(r"(?i)lote\s*\d{1,4}", x.strip()))
    return t[:limite] or None


def sem_acento(s: str) -> str:
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()


# --- gravação e progresso ----------------------------------------------------------------

@lru_cache(maxsize=1)
def catalogos_repetidos() -> dict:
    """{site: site que já traz os mesmos imóveis}, de dados/leiloeiros_repetidos.csv."""
    r = pd.read_csv(REPETIDOS_CSV, dtype=str)
    return {d: c.split(" ")[0].rstrip(",") for d, c in zip(r["dominio"], r["coberto_por"])}


class Gravador:
    """Grava os imóveis de um site e guarda o progresso da coleta da plataforma."""

    def __init__(self, plataforma: str, storage=None, pasta_local: str = "saida_leiloeiros"):
        self.plataforma = plataforma
        self.storage = storage
        self.pasta_local = Path(pasta_local)

    def _ler(self, chave: str) -> str | None:
        try:
            if self.storage:
                return self.storage.s3.get_object(Bucket=self.storage.bucket, Key=chave)["Body"].read().decode()
            return (self.pasta_local / chave).read_text(encoding="utf-8")
        except Exception:
            return None

    def _escrever(self, chave: str, corpo: bytes, tipo: str = "application/octet-stream"):
        if self.storage:
            self.storage.s3.put_object(Bucket=self.storage.bucket, Key=chave, Body=corpo, ContentType=tipo)
        else:
            destino = self.pasta_local / chave
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(corpo)

    # progresso: {"coleta": "AAAA-MM-DD", "feitos": {dominio: qtd}, "falhas": {dominio: erro}}
    @property
    def _chave_prog(self) -> str:
        return f"progress/leiloeiros/{self.plataforma}.json"

    def progresso(self, nova: bool = False) -> dict:
        p = json.loads(self._ler(self._chave_prog) or "{}")
        if nova or not p.get("coleta") or p.get("terminada"):
            p = {"coleta": date.today().isoformat(), "feitos": {}, "falhas": {}}
            self.salvar_progresso(p)
        return p

    def salvar_progresso(self, p: dict):
        p = dict(p, atualizado_em=datetime.now().isoformat(timespec="seconds"))
        self._escrever(self._chave_prog, json.dumps(p, ensure_ascii=False, indent=1).encode(), "application/json")

    def rodar(self, sites_csv: Path, escopo: str, coletar_site, dominios: list[str] | None = None,
              limite: int | None = None, refazer: bool = False, rotulo_site=None) -> int:
        """Laço comum das plataformas: site por site, grava o Parquet e o progresso.
        coletar_site(site) -> linhas; rotulo_site(site) -> texto extra no log (opcional).
        Devolve 0 se todos os sites pedidos foram, 2 se algum falhou (rodar de novo tenta outra vez)."""
        import time
        p = self.plataforma
        if not sites_csv.exists():
            raise SystemExit(f"Falta {sites_csv}: rode antes com --descobrir.")
        sites = pd.read_csv(sites_csv, dtype=str).fillna("")
        if dominios:
            sites = sites[sites["dominio"].isin(dominios)]
        prog = self.progresso(nova=refazer)
        if prog.get("escopo", escopo) != escopo:            # trocou abertos <-> todos: coleta nova
            print(f"[{p}] a coleta em andamento era '{prog['escopo']}'; começando outra '{escopo}'", flush=True)
            prog = self.progresso(nova=True)
        prog["escopo"] = escopo
        coleta = prog["coleta"]
        pendentes = [s for s in sites.to_dict("records") if s["dominio"] not in prog["feitos"]]
        if limite:
            pendentes = pendentes[:limite]
        print(f"[{p}] coleta {coleta} ({escopo}): {len(sites)} sites, já feitos "
              f"{sum(d in prog['feitos'] for d in sites['dominio'])}, agora {len(pendentes)}", flush=True)
        for i, site in enumerate(pendentes, 1):
            t0 = time.time()
            extra = f" ({rotulo_site(site)})" if rotulo_site else ""
            print(f"[{p}] {i}/{len(pendentes)} {site['dominio']}{extra}", flush=True)
            try:
                linhas = [x for x in coletar_site(site)
                          if not any(lote_de_teste(x.get(k)) for k in ("titulo", "leilao_titulo", "descricao"))
                          and not lote_de_veiculo(x.get("titulo")) and not lote_de_bem_movel(x.get("titulo"))]
            except Exception as e:
                prog["falhas"][site["dominio"]] = f"{type(e).__name__}: {e}"[:300]
                self.salvar_progresso(prog)
                print(f"  FALHOU: {prog['falhas'][site['dominio']]}", flush=True)
                continue
            chave = self.gravar_site(coleta, site["dominio"], linhas) if linhas else "(nenhum imóvel)"
            prog["feitos"][site["dominio"]] = len(linhas)
            prog["falhas"].pop(site["dominio"], None)
            self.salvar_progresso(prog)
            print(f"  {len(linhas)} imóveis em {time.time() - t0:.0f} s -> {chave}", flush=True)
        feitos = [d for d in sites["dominio"] if d in prog["feitos"]]
        faltam = [d for d in sites["dominio"] if d not in prog["feitos"]]
        if not faltam and not dominios:        # só a coleta completa fecha; a próxima começa outra
            prog["terminada"] = True
            self.salvar_progresso(prog)
        total = sum(prog["feitos"][d] for d in feitos)
        print(f"[{p}] coleta {coleta}: {len(feitos)} de {len(sites)} sites{' pedidos' if dominios else ''}, "
              f"{total} imóveis" + (f"; faltam {len(faltam)}" if faltam else
                                    ("; sites pedidos concluídos" if dominios else "; terminada")), flush=True)
        return 0 if not faltam else 2

    def gravar_site(self, coleta: str, dominio: str, linhas: list[dict]) -> str:
        repetido = catalogos_repetidos().get(dominio)
        linhas = [{**x, "modalidade_padronizada": modalidade_padronizada(x), "catalogo_repetido_de": repetido} for x in linhas]
        df = pd.DataFrame(linhas, columns=list(COLUNAS))
        from scrapers.leiloeiros.cruza_caixa import marcar, referencia
        df = marcar(df, referencia(self.storage))   # mesmo imóvel na coleta CAIXA (não apaga nada)
        for col in VALORES_EM_REAIS:            # R$ 0,01 é marcador do site ("a definir"), não preço
            df[col] = pd.to_numeric(df[col], errors="coerce").mask(lambda v: v < 1)
        for col, tipo in COLUNAS.items():
            if tipo == "float64":
                df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
            elif tipo == "Int64":
                df[col] = pd.to_numeric(df[col], errors="coerce").round().astype("Int64")
            elif tipo == "boolean":
                df[col] = df[col].map(lambda v: None if v is None or (isinstance(v, float) and v != v) else bool(v)) \
                    .astype("boolean")
            else:
                df[col] = df[col].map(lambda v: None if v is None or (isinstance(v, float) and v != v) else str(v)) \
                    .astype("string")
        buf = io.BytesIO()
        df.to_parquet(buf, index=False, engine="pyarrow")
        chave = f"leiloeiros/coleta={coleta}/plataforma={self.plataforma}/{dominio}.parquet"
        self._escrever(chave, buf.getvalue())
        return chave
