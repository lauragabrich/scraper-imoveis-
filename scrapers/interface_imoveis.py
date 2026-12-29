"""
Arquivo unico de imoveis para a interface (projeto-imoveis-ia): a coleta CAIXA mais
recente e o arquivo mais recente de cada site de leiloeiro, com as mesmas colunas e
um imovel por linha.

    python main.py --montar-interface            # monta e mostra os numeros (grava so local)
    python main.py --montar-interface --gravar   # grava tambem no S3: interface/imoveis.parquet

Rodar depois de --marcar-repetidos e --cruzar-caixa (usa as colunas deles).

Um imovel por linha:
  - CAIXA: sai o que a pagina ja dizia nao estar mais a venda ("pagina sem dados").
  - Leiloeiros: saem os sites espelho (catalogo_repetido_de).
  - Lote de leiloeiro que e imovel da CAIXA (numero_imovel_caixa presente na coleta):
    entra na linha da CAIXA, em `tambem_em`.
  - Mesmo imovel em varios leiloeiros (grupo_repetido): fica o lote com mais dados
    (fotos, valor, descricao); os outros vao para `tambem_em`.
Nada e apagado da base: so este arquivo e montado.
"""
from __future__ import annotations

import io
import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path

import pandas as pd

CHAVE_S3 = "interface/imoveis.parquet"
UFS = {"AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI",
       "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO"}
MAX_FOTOS = 8
MAX_DESCRICAO = 3000

COLUNAS = [
    "id", "fonte", "site", "url", "numero_imovel_caixa",
    "tipo", "titulo", "uf", "cidade", "bairro", "endereco", "cep", "latitude", "longitude",
    "modalidade", "modalidade_padronizada", "praca_atual", "data_1", "data_2", "data_encerramento",
    "valor_avaliacao", "valor_minimo_1", "valor_minimo_2", "valor_minimo_atual", "desconto_pct",
    "area", "area_construida", "area_privativa", "area_terreno", "quartos", "vagas",
    "aceita_financiamento", "aceita_fgts", "ocupacao", "gravame", "gravame_texto", "debitos_texto",
    "condicoes_pagamento", "descricao", "fotos", "qtd_fotos", "url_edital", "url_matricula",
    "processo", "comarca", "matricula", "leiloeiro", "tambem_em", "qtd_anuncios", "data_coleta",
]


def _sem_acento(texto) -> str:
    texto = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in texto if not unicodedata.combining(c)).lower()


def tipo_caixa(tipo) -> str | None:
    """Tipo da lista da CAIXA -> o mesmo tipo_padronizado dos leiloeiros."""
    t = _sem_acento(tipo)
    if not t:
        return None
    for chave, tipos in (("apartamento", ("apart", "flat", "kitnet")), ("casa", ("casa", "sobrado")),
                         ("terreno", ("terreno", "lote", "gleba")), ("rural", ("rural", "sitio", "chacara", "fazenda")),
                         ("garagem", ("garagem", "vaga")),
                         ("comercial", ("predio", "sala", "loja", "comercial", "galpao", "escritorio"))):
        if any(x in t for x in tipos):
            return chave
    return "outro"


def ocupacao_do_texto(*textos) -> str | None:
    """'Desocupado' / 'Ocupado' quando o texto diz; senao None."""
    t = " ".join(_sem_acento(x) for x in textos if x)
    if "desocupado" in t:
        return "Desocupado"
    if re.search(r"\bocupad[oa]\b", t):
        return "Ocupado"
    return None


def _fotos(texto) -> tuple[str | None, int]:
    """No maximo MAX_FOTOS links (' | '); e o total que o site tinha."""
    links = [x.strip() for x in str(texto or "").split("|") if x.strip()]
    return (" | ".join(links[:MAX_FOTOS]) or None), len(links)


def _num(v):
    try:
        v = float(v)
        return v if v == v and v > 0 else None
    except (TypeError, ValueError):
        return None


def _desconto(minimo, avaliacao):
    minimo, avaliacao = _num(minimo), _num(avaliacao)
    if not minimo or not avaliacao:
        return None
    return round((1 - minimo / avaliacao) * 100, 1)


def _registros(df: pd.DataFrame) -> list:
    """Linhas como dicionarios, com os vazios do pandas (NaN, NaT) como None."""
    return df.astype(object).where(df.notna(), None).to_dict("records")


def _praca(data_1, data_2, agora: datetime):
    """1 se o 1o leilao ainda nao passou, 2 se so o 2o; None sem datas."""
    for etapa, data in ((1, data_1), (2, data_2)):
        t = _sem_fuso(data)
        if t is not None and t >= _sem_fuso(agora):
            return etapa
    return None


def _sem_fuso(valor):
    """Data como Timestamp sem fuso (os sites misturam com e sem); None se invalida."""
    if valor is None or (not isinstance(valor, str) and pd.isna(valor)) or valor == "":
        return None
    try:
        t = pd.Timestamp(valor)
    except (ValueError, TypeError):
        return None
    if pd.isna(t):
        return None
    return t.tz_convert("America/Sao_Paulo").tz_localize(None) if t.tzinfo else t


def _primeiro(*valores):
    for v in valores:
        if v is not None and not (isinstance(v, float) and v != v) and not (v is pd.NA) and str(v).strip() != "":
            return v
    return None


def linhas_caixa(caixa: pd.DataFrame, agora: datetime) -> pd.DataFrame:
    """Coleta CAIXA -> colunas da interface (sem os que ja sairam de venda)."""
    c = caixa[caixa["situacao_coleta"].fillna("") != "pagina sem dados"].copy()
    saida = []
    for r in _registros(c):
        fotos, qtd = _fotos(r.get("fotos"))
        texto_pag = r.get("formas_pagamento_texto") or ""
        praca = _praca(r.get("data_1_leilao"), r.get("data_2_leilao"), agora)
        # no leilao SFI o minimo do 1o leilao e a divida e o do 2o e menor: segue a etapa atual
        minimo = (_num(r.get("lance_minimo_2")) if praca == 2 else None) or _num(r.get("preco")) \
            or _num(r.get("valor_minimo_venda"))
        saida.append({
            "id": f"caixa:{r['numero_imovel']}", "fonte": "CAIXA", "site": "CAIXA", "url": r.get("link"),
            "numero_imovel_caixa": str(r["numero_imovel"]),
            "tipo": tipo_caixa(r.get("tipo_pagina") or r.get("tipo")), "titulo": r.get("tipo"),
            "uf": r.get("uf"), "cidade": r.get("cidade"), "bairro": r.get("bairro"), "endereco": r.get("endereco"),
            "cep": r.get("cep"), "latitude": None, "longitude": None,
            "modalidade": r.get("modalidade"), "modalidade_padronizada": r.get("modalidade_padronizada"),
            "praca_atual": praca,
            "data_1": r.get("data_1_leilao"), "data_2": r.get("data_2_leilao"),
            "data_encerramento": r.get("data_encerramento"),
            "valor_avaliacao": _num(r.get("valor_avaliacao")), "valor_minimo_1": _num(r.get("lance_minimo_1")),
            "valor_minimo_2": _num(r.get("lance_minimo_2")), "valor_minimo_atual": minimo,
            "desconto_pct": _desconto(minimo, r.get("valor_avaliacao")),
            "area": _num(_primeiro(r.get("area_privativa_pagina"), r.get("area_privativa"), r.get("area_total_pagina"),
                                   r.get("area_total"), r.get("area_terreno_pagina"), r.get("area_terreno"))),
            "area_construida": None,
            "area_privativa": _num(_primeiro(r.get("area_privativa_pagina"), r.get("area_privativa"))),
            "area_terreno": _num(_primeiro(r.get("area_terreno_pagina"), r.get("area_terreno"))),
            "quartos": _num(_primeiro(r.get("quartos_pagina"), r.get("quartos"))),
            "vagas": _num(_primeiro(r.get("vagas_pagina"), r.get("vagas"))),
            "aceita_financiamento": bool(r.get("aceita_financiamento")) if pd.notna(r.get("aceita_financiamento")) else None,
            "aceita_fgts": ("fgts" in _sem_acento(texto_pag)) if texto_pag else None,
            "ocupacao": ocupacao_do_texto(r.get("descricao_lista"), r.get("descricao_pagina")),
            "gravame": bool(r.get("gravame")) if pd.notna(r.get("gravame")) else None,
            "gravame_texto": r.get("gravame_texto"), "debitos_texto": r.get("regras_despesas"),
            "condicoes_pagamento": texto_pag or None,
            "descricao": (str(_primeiro(r.get("descricao_pagina"), r.get("descricao_lista")) or "")[:MAX_DESCRICAO]) or None,
            "fotos": fotos, "qtd_fotos": qtd, "url_edital": r.get("pdf_edital_url"),
            "url_matricula": r.get("pdf_matricula_url"), "processo": None, "comarca": r.get("comarca"),
            "matricula": r.get("matricula"), "leiloeiro": r.get("leiloeiro"),
            "data_coleta": r.get("data_coleta"),
        })
    return pd.DataFrame(saida)


def linhas_leiloeiros(lei: pd.DataFrame, agora: datetime) -> pd.DataFrame:
    """Lotes dos leiloeiros (sem os sites espelho) -> colunas da interface."""
    lei = lei[lei["catalogo_repetido_de"].fillna("") == ""]
    saida = []
    for r in _registros(lei):
        fotos, qtd = _fotos(r.get("fotos"))
        minimo = _num(_primeiro(r.get("lance_inicial_atual"), r.get("lance_inicial_1")))
        area = _primeiro(r.get("area_privativa"), r.get("area_construida"), r.get("area_total"), r.get("area_terreno"))
        ocupado = r.get("ocupado")
        saida.append({
            "id": f"lei:{r['site']}|{r.get('lote_id')}|{r.get('url_lote') or ''}", "fonte": "Leiloeiro",
            "site": r["site"], "url": _primeiro(r.get("url_lote"), r.get("url_leilao")),
            "numero_imovel_caixa": r.get("numero_imovel_caixa"),
            "tipo": r.get("tipo_padronizado"), "titulo": r.get("titulo"),
            "uf": r.get("uf"), "cidade": r.get("cidade"), "bairro": r.get("bairro"), "endereco": r.get("endereco"),
            "cep": r.get("cep"), "latitude": _num(r.get("latitude")) if r.get("latitude") is not None else None,
            "longitude": r.get("longitude") if pd.notna(r.get("longitude")) else None,
            "modalidade": r.get("modalidade"), "modalidade_padronizada": r.get("modalidade_padronizada"),
            "praca_atual": (int(r["praca_atual"]) if pd.notna(r.get("praca_atual"))
                            else _praca(r.get("data_1_praca"), r.get("data_2_praca"), agora)),
            "data_1": r.get("data_1_praca"), "data_2": r.get("data_2_praca"),
            "data_encerramento": _primeiro(r.get("data_encerramento"), r.get("data_limite_propostas")),
            "valor_avaliacao": _num(r.get("valor_avaliacao")), "valor_minimo_1": _num(r.get("lance_inicial_1")),
            "valor_minimo_2": _num(r.get("lance_inicial_2")), "valor_minimo_atual": minimo,
            "desconto_pct": _desconto(minimo, r.get("valor_avaliacao")),
            "area": _num(area), "area_construida": _num(r.get("area_construida")),
            "area_privativa": _num(r.get("area_privativa")), "area_terreno": _num(r.get("area_terreno")),
            "quartos": _num(r.get("quartos")), "vagas": _num(r.get("vagas")),
            "aceita_financiamento": bool(r["aceita_financiamento"]) if pd.notna(r.get("aceita_financiamento")) else None,
            "aceita_fgts": bool(r["aceita_fgts"]) if pd.notna(r.get("aceita_fgts")) else None,
            "ocupacao": (("Ocupado" if ocupado else "Desocupado") if pd.notna(ocupado)
                         else ocupacao_do_texto(r.get("ocupacao_texto"))),
            "gravame": bool(r["onus"]) if pd.notna(r.get("onus")) else None,
            "gravame_texto": r.get("onus_texto"), "debitos_texto": r.get("debitos_texto"),
            "condicoes_pagamento": r.get("condicoes_pagamento"),
            "descricao": (str(_primeiro(r.get("descricao"), r.get("observacao")) or "")[:MAX_DESCRICAO]) or None,
            "fotos": fotos, "qtd_fotos": qtd, "url_edital": r.get("url_edital"),
            "url_matricula": r.get("url_matricula"), "processo": r.get("processo"), "comarca": r.get("comarca"),
            "matricula": r.get("matricula_texto"), "leiloeiro": r.get("leiloeiros_site"),
            "data_coleta": r.get("data_coleta"),
            "_grupo": r.get("grupo_repetido"),
        })
    return pd.DataFrame(saida)


def _riqueza(linha: dict) -> tuple:
    """Para escolher o lote que representa um grupo: mais fotos, com valor, com descricao maior."""
    return (linha.get("qtd_fotos") or 0, linha.get("valor_minimo_atual") is not None,
            len(linha.get("descricao") or ""))


def juntar(caixa_u: pd.DataFrame, lei_u: pd.DataFrame) -> pd.DataFrame:
    """Um imovel por linha, com os outros anuncios do mesmo imovel em `tambem_em` (JSON)."""
    numeros_caixa = set(caixa_u["numero_imovel_caixa"]) if len(caixa_u) else set()
    lei = _registros(lei_u)
    for r in lei:   # vazio vira None (NaN e "verdadeiro" num if)
        r["_grupo"] = _primeiro(r.get("_grupo"))
        r["numero_imovel_caixa"] = _primeiro(r.get("numero_imovel_caixa"))
    # Chave de cada lote: a CAIXA (se o numero existe na coleta), senao o grupo, senao ele mesmo.
    chave_do_grupo = {}
    for r in lei:
        if r.get("numero_imovel_caixa") in numeros_caixa and r.get("_grupo"):
            chave_do_grupo[r["_grupo"]] = f"caixa:{r['numero_imovel_caixa']}"
    for r in lei:
        if r.get("numero_imovel_caixa") in numeros_caixa:
            r["_chave"] = f"caixa:{r['numero_imovel_caixa']}"
        elif r.get("_grupo"):
            r["_chave"] = chave_do_grupo.get(r["_grupo"], f"grupo:{r['_grupo']}")
        else:
            r["_chave"] = r["id"]
    por_chave: dict[str, list[dict]] = {}
    for r in lei:
        por_chave.setdefault(r["_chave"], []).append(r)

    linhas = []
    for r in _registros(caixa_u):
        outros = por_chave.pop(r["id"], [])
        r["tambem_em"] = json.dumps([{"site": o["site"], "url": o["url"]} for o in outros], ensure_ascii=False)
        r["qtd_anuncios"] = 1 + len(outros)
        linhas.append(r)
    for membros in por_chave.values():
        principal = max(membros, key=_riqueza)
        outros = [m for m in membros if m is not principal]
        principal["tambem_em"] = json.dumps([{"site": o["site"], "url": o["url"]} for o in outros], ensure_ascii=False)
        principal["qtd_anuncios"] = len(membros)
        linhas.append(principal)
    saida = pd.DataFrame(linhas)
    for col in COLUNAS:
        if col not in saida.columns:
            saida[col] = None
    return saida[COLUNAS]


def _tipar(df: pd.DataFrame) -> pd.DataFrame:
    """Tipos fixos no parquet (texto vazio continua texto, numero continua numero)."""
    numericas = ["latitude", "longitude", "valor_avaliacao", "valor_minimo_1", "valor_minimo_2", "valor_minimo_atual",
                 "desconto_pct", "area", "area_construida", "area_privativa", "area_terreno", "quartos", "vagas"]
    inteiras = ["praca_atual", "qtd_fotos", "qtd_anuncios"]
    booleanas = ["aceita_financiamento", "aceita_fgts", "gravame"]
    df = df.copy()
    uf = df["uf"].astype("string").str.strip().str.upper().str[:2]
    df["uf"] = uf.where(uf.isin(UFS))
    for c in numericas:
        df[c] = pd.to_numeric(df[c], errors="coerce").astype("float64")
    for c in inteiras:
        df[c] = pd.to_numeric(df[c], errors="coerce").astype("Int64")
    for c in booleanas:
        df[c] = df[c].astype("boolean")
    for c in df.columns:
        if c not in numericas + inteiras + booleanas:
            df[c] = df[c].map(lambda v: None if v is None or (isinstance(v, float) and v != v) or v is pd.NA
                              else str(v)).astype("string")
    return df


def _ler_caixa(storage, pasta_local: str) -> pd.DataFrame:
    if storage:
        s3, b = storage.s3, storage.bucket
        pastas = s3.list_objects_v2(Bucket=b, Prefix="caixa/coleta=", Delimiter="/").get("CommonPrefixes", [])
        data = sorted(p["Prefix"].split("=")[1].strip("/") for p in pastas)[-1]
        chaves = [o["Key"] for pg in s3.get_paginator("list_objects_v2").paginate(Bucket=b, Prefix=f"caixa/coleta={data}/")
                  for o in pg.get("Contents", []) if o["Key"].endswith(".parquet")]
        return pd.concat([pd.read_parquet(io.BytesIO(s3.get_object(Bucket=b, Key=k)["Body"].read())) for k in chaves],
                         ignore_index=True)
    raiz = Path(pasta_local) / "caixa"
    data = sorted(p.name.split("=")[1] for p in raiz.glob("coleta=*"))[-1]
    return pd.concat([pd.read_parquet(f) for f in (raiz / f"coleta={data}").glob("*.parquet")], ignore_index=True)


COLUNAS_LEILOEIROS = [
    "site", "catalogo_repetido_de", "grupo_repetido", "lote_id", "url_lote", "url_leilao", "numero_imovel_caixa",
    "tipo_padronizado", "titulo", "uf", "cidade", "bairro", "endereco", "cep", "latitude", "longitude", "modalidade",
    "modalidade_padronizada", "praca_atual", "data_1_praca", "data_2_praca", "data_encerramento",
    "data_limite_propostas", "valor_avaliacao", "lance_inicial_1", "lance_inicial_2", "lance_inicial_atual",
    "area_privativa", "area_construida", "area_total", "area_terreno", "quartos", "vagas", "aceita_financiamento",
    "aceita_fgts", "ocupado", "ocupacao_texto", "onus", "onus_texto", "debitos_texto", "condicoes_pagamento",
    "descricao", "observacao", "fotos", "url_edital", "url_matricula", "processo", "comarca", "matricula_texto",
    "leiloeiros_site", "data_coleta",
]


def _ler_leiloeiros(storage, pasta_local: str) -> pd.DataFrame:
    from scrapers.leiloeiros.repetidos_lotes import _arquivos_atuais
    if storage:
        s3, b = storage.s3, storage.bucket
        listar = lambda pref: [o["Key"] for pg in s3.get_paginator("list_objects_v2").paginate(Bucket=b, Prefix=pref)
                               for o in pg.get("Contents", []) if o["Key"].endswith(".parquet")]
        ler = lambda k: pd.read_parquet(io.BytesIO(s3.get_object(Bucket=b, Key=k)["Body"].read()))
    else:
        raiz = Path(pasta_local)
        listar = lambda pref: [str(p.relative_to(raiz)).replace("\\", "/") for p in (raiz / pref).rglob("*.parquet")]
        ler = lambda k: pd.read_parquet(raiz / k)
    dfs = []
    for k in _arquivos_atuais(listar):
        df = ler(k)
        dfs.append(df[[c for c in COLUNAS_LEILOEIROS if c in df.columns]])
    return pd.concat(dfs, ignore_index=True)


def montar(storage=None, gravar: bool = False, pasta_local_caixa: str = "saida_caixa",
           pasta_local_leiloeiros: str = "saida_leiloeiros", saida_local: str = "saida_interface/imoveis.parquet",
           agora: datetime | None = None) -> int:
    """Monta o arquivo, mostra os numeros e grava local (e no S3 com `gravar`)."""
    agora = agora or datetime.now()
    caixa = _ler_caixa(storage, pasta_local_caixa)
    lei = _ler_leiloeiros(storage, pasta_local_leiloeiros)
    caixa_u = linhas_caixa(caixa, agora)
    lei_u = linhas_leiloeiros(lei, agora)
    df = _tipar(juntar(caixa_u, lei_u))

    print(f"CAIXA: {len(caixa)} na coleta, {len(caixa_u)} ainda à venda", flush=True)
    print(f"Leiloeiros: {len(lei)} lotes, {len(lei_u)} sem os sites espelho", flush=True)
    print(f"Interface: {len(df)} imóveis ({(df['fonte'] == 'CAIXA').sum()} CAIXA, "
          f"{(df['fonte'] == 'Leiloeiro').sum()} leiloeiros); {(df['qtd_anuncios'] > 1).sum()} anunciados em "
          f"mais de um lugar", flush=True)
    print("Por tipo:", df["tipo"].fillna("sem tipo").value_counts().to_dict(), flush=True)
    for col in ("valor_minimo_atual", "valor_avaliacao", "cidade", "area", "fotos", "aceita_financiamento"):
        print(f"  com {col}: {df[col].notna().mean():.0%}", flush=True)

    corpo = io.BytesIO()
    df.to_parquet(corpo, index=False)
    Path(saida_local).parent.mkdir(parents=True, exist_ok=True)
    Path(saida_local).write_bytes(corpo.getvalue())
    print(f"Arquivo local: {saida_local} ({len(corpo.getvalue()) / 1e6:.1f} MB)", flush=True)
    if gravar:
        if not storage:
            print("--gravar precisa do S3 (sem --sem-s3).", flush=True)
            return 1
        storage.s3.put_object(Bucket=storage.bucket, Key=CHAVE_S3, Body=corpo.getvalue())
        print(f"Gravado em s3://{storage.bucket}/{CHAVE_S3}", flush=True)
    return 0
