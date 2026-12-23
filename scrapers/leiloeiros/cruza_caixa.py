"""Liga os lotes dos leiloeiros aos imóveis da coleta CAIXA (o mesmo imóvel vendido nos dois lugares).

Duas formas, nesta ordem:
  "numero"       — um número de 13 dígitos no lote (campo numero_imovel_caixa, código do vendedor, título,
                   descrição, texto da página ou link) que existe na coleta CAIXA;
  "cidade_valor" — UF + cidade + valor de avaliação exato iguais aos de UM ÚNICO imóvel da CAIXA
                   (conferido em 23/12/2026: acertou 2.402 de 2.402 pares já ligados pelo número).

Grava numero_imovel_caixa (quando achou) e caixa_cruzamento ("numero" / "cidade_valor" / vazio).
Nenhuma linha é apagada: quem usa a base decide se tira os lotes ligados à CAIXA.

Ao gravar um site, o Gravador marca com a coleta CAIXA mais recente que houver. Depois de uma coleta
CAIXA nova, rode `python main.py --portal leiloeiros --cruzar-caixa` para refazer a marcação.
"""
import io
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

import pandas as pd

NUMERO = re.compile(r"(?<!\d)(\d[\d.\-]{11,20}\d)(?!\d)")
CAMPOS_TEXTO = ("numero_imovel_caixa", "codigo_imovel_vendedor", "titulo", "descricao", "texto_pagina", "url_lote")


def _norm(v) -> str:
    if v is None or (isinstance(v, float) and v != v) or v is pd.NA:
        return ""
    return unicodedata.normalize("NFKD", str(v)).encode("ascii", "ignore").decode().upper().strip()


def _chave(uf, cidade, valor) -> str | None:
    try:
        v = round(float(valor))
    except (TypeError, ValueError):
        return None
    if v != v or v < 1 or not _norm(uf) or not _norm(cidade):
        return None
    return f"{_norm(uf)}|{_norm(cidade)}|{v}"


class ReferenciaCaixa:
    """Números e chaves (UF|cidade|avaliação) de uma coleta CAIXA."""

    def __init__(self, caixa: pd.DataFrame, coleta: str | None = None):
        self.coleta = coleta
        nums = caixa["numero_imovel"].astype(str).str.replace(r"\D", "", regex=True)
        self.numeros = set(nums[nums.str.len() == 13])
        chaves = [_chave(u, c, v) for u, c, v in zip(caixa["uf"], caixa["cidade"], caixa["valor_avaliacao"])]
        contagem = pd.Series(chaves, dtype=object).dropna().value_counts()
        unicas = set(contagem[contagem == 1].index)
        self.por_chave = {k: n for k, n in zip(chaves, nums) if k in unicas}

    def numero_no_texto(self, *textos) -> str | None:
        for t in textos:
            if t is None or (isinstance(t, float) and t != t) or t is pd.NA:
                continue
            for m in NUMERO.findall(str(t)):
                n = re.sub(r"\D", "", m)
                if len(n) == 13 and n in self.numeros:
                    return n
        return None

    def ligar(self, linha: dict) -> tuple[str | None, str | None]:
        """(número CAIXA, forma) de um lote, ou (None, None)."""
        n = self.numero_no_texto(*(linha.get(c) for c in CAMPOS_TEXTO))
        if n:
            return n, "numero"
        n = self.por_chave.get(_chave(linha.get("uf"), linha.get("cidade"), linha.get("valor_avaliacao")))
        return (n, "cidade_valor") if n else (None, None)


def marcar(df: pd.DataFrame, ref: ReferenciaCaixa | None) -> pd.DataFrame:
    """Preenche numero_imovel_caixa e caixa_cruzamento. Pode rodar de novo sobre um arquivo já marcado:
    o número posto por "cidade_valor" é tirado antes (o achado pelo número está no próprio lote)."""
    df = df.copy()
    if "caixa_cruzamento" not in df:
        df["caixa_cruzamento"] = None
    antes = df["caixa_cruzamento"].astype("string")
    num = df["numero_imovel_caixa"].astype("string").mask((antes == "cidade_valor").fillna(False))
    forma = pd.Series(pd.NA, index=df.index, dtype="string")
    if ref is not None and len(df):
        achados = [ref.ligar({**r, "numero_imovel_caixa": num.iloc[i]}) for i, r in enumerate(df.to_dict("records"))]
        novo = pd.Series([a[0] for a in achados], index=df.index, dtype="string")
        forma = pd.Series([a[1] for a in achados], index=df.index, dtype="string")
        num = num.where((num.notna() & (num != "")).fillna(False), novo)
    df["numero_imovel_caixa"] = num.astype("string")
    df["caixa_cruzamento"] = forma
    return df


# --- de onde vem a coleta CAIXA ---------------------------------------------------------------

def carregar_caixa(storage=None, pasta_local: str = "saida_caixa") -> ReferenciaCaixa | None:
    """Coleta CAIXA mais recente (S3 se houver storage; senão ./saida_caixa). None se não houver."""
    if storage:
        s3, b = storage.s3, storage.bucket
        pastas = s3.list_objects_v2(Bucket=b, Prefix="caixa/coleta=", Delimiter="/").get("CommonPrefixes", [])
        datas = sorted(p["Prefix"].split("=")[1].strip("/") for p in pastas)
        if not datas:
            return None
        chaves = [o["Key"] for pg in s3.get_paginator("list_objects_v2").paginate(Bucket=b, Prefix=f"caixa/coleta={datas[-1]}/")
                  for o in pg.get("Contents", []) if o["Key"].endswith(".parquet")]
        dfs = [pd.read_parquet(io.BytesIO(s3.get_object(Bucket=b, Key=k)["Body"].read()),
                               columns=["numero_imovel", "uf", "cidade", "valor_avaliacao"]) for k in chaves]
    else:
        raiz = Path(pasta_local) / "caixa"
        datas = sorted(p.name.split("=")[1] for p in raiz.glob("coleta=*"))
        if not datas:
            return None
        dfs = [pd.read_parquet(f, columns=["numero_imovel", "uf", "cidade", "valor_avaliacao"])
               for f in (raiz / f"coleta={datas[-1]}").glob("*.parquet")]
    if not dfs:
        return None
    ref = ReferenciaCaixa(pd.concat(dfs, ignore_index=True), datas[-1])
    print(f"[CAIXA x leiloeiros] usando a coleta CAIXA {ref.coleta}: {len(ref.numeros)} imóveis", flush=True)
    return ref


@lru_cache(maxsize=2)
def referencia(storage=None, pasta_local: str = "saida_caixa") -> ReferenciaCaixa | None:
    """Mesma coisa, lida uma vez por execução (o Gravador usa esta)."""
    try:
        return carregar_caixa(storage, pasta_local)
    except Exception as e:                      # sem acesso à CAIXA: grava o site sem a marcação
        print(f"[CAIXA x leiloeiros] não li a coleta CAIXA ({type(e).__name__}: {e}); sigo sem marcar", flush=True)
        return None


def cruzar_tudo(storage=None, pasta_local: str = "saida_leiloeiros", pasta_caixa: str = "saida_caixa") -> int:
    """Refaz a marcação nos arquivos da coleta atual de cada plataforma (a do progress/leiloeiros/<p>.json)."""
    ref = carregar_caixa(storage, pasta_caixa)
    if ref is None:
        print("[CAIXA x leiloeiros] nenhuma coleta CAIXA encontrada: nada a fazer", flush=True)
        return 2
    if storage:
        s3, b = storage.s3, storage.bucket
        progs = [o["Key"] for o in s3.list_objects_v2(Bucket=b, Prefix="progress/leiloeiros/").get("Contents", [])]
        ler = lambda k: s3.get_object(Bucket=b, Key=k)["Body"].read()
        escrever = lambda k, corpo: s3.put_object(Bucket=b, Key=k, Body=corpo)
        listar = lambda pref: [o["Key"] for pg in s3.get_paginator("list_objects_v2").paginate(Bucket=b, Prefix=pref)
                               for o in pg.get("Contents", []) if o["Key"].endswith(".parquet")]
    else:
        raiz = Path(pasta_local)
        progs = [str(p.relative_to(raiz)).replace("\\", "/") for p in (raiz / "progress" / "leiloeiros").glob("*.json")]
        ler = lambda k: (raiz / k).read_bytes()
        escrever = lambda k, corpo: (raiz / k).write_bytes(corpo)
        listar = lambda pref: [str(p.relative_to(raiz)).replace("\\", "/") for p in (raiz / pref).glob("*.parquet")]
    total = {"arquivos": 0, "linhas": 0, "numero": 0, "cidade_valor": 0}
    for kp in sorted(progs):
        plataforma = kp.rsplit("/", 1)[-1].removesuffix(".json")
        coleta = json.loads(ler(kp)).get("coleta")
        if not coleta:
            continue
        for k in listar(f"leiloeiros/coleta={coleta}/plataforma={plataforma}/"):
            df = marcar(pd.read_parquet(io.BytesIO(ler(k))), ref)
            buf = io.BytesIO()
            df.to_parquet(buf, index=False, engine="pyarrow")
            escrever(k, buf.getvalue())
            total["arquivos"] += 1
            total["linhas"] += len(df)
            for f in ("numero", "cidade_valor"):
                total[f] += int((df["caixa_cruzamento"] == f).sum())
        print(f"[CAIXA x leiloeiros] {plataforma} (coleta {coleta}) marcada", flush=True)
    print(f"[CAIXA x leiloeiros] {total['arquivos']} arquivos, {total['linhas']} lotes: "
          f"{total['numero']} ligados pelo número, {total['cidade_valor']} por cidade+valor", flush=True)
    return 0
