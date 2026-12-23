"""Mesmo imóvel oferecido por mais de um leiloeiro (não o site inteiro repetido: isso é catalogo_repetido_de).

Liga dois lotes de SITES DIFERENTES quando uma destas regras vale (da mais segura para a menos):
  "caixa"     — mesmo numero_imovel_caixa;
  "matricula" — mesma UF + cidade + número de matrícula E (um valor igual, até 2%, ou uma área igual, até 2%);
  "processo"  — mesmo número de processo (CNJ, 20 dígitos) E mesma avaliação (até 1%);
  "endereco"  — mesma UF + cidade + rua + número E um valor igual (até 2%), sem complementos diferentes.
Os lotes ligados, direta ou indiretamente, formam um grupo. Grava:
  grupo_repetido — o mesmo código em todos os lotes do grupo (site|lote_id do primeiro, em ordem alfabética);
  grupo_regra    — as regras que formaram o grupo ("matricula", "caixa+matricula"...).
Lote sem par fica com as duas colunas vazias. Nenhuma linha é apagada; os sites espelho
(catalogo_repetido_de preenchido) ficam de fora.
"""
import re
import unicodedata
from collections import defaultdict
from itertools import combinations

import pandas as pd

ORDEM = ("caixa", "matricula", "processo", "endereco")
LANCES = ("lance_inicial_atual", "lance_inicial_1", "lance_inicial_2")
AREAS = ("area_total", "area_privativa", "area_terreno", "area_construida", "area_total_texto",
         "area_privativa_texto", "area_terreno_texto", "area_construida_texto")


def _vazio(v) -> bool:
    return v is None or v is pd.NA or (isinstance(v, float) and v != v) or str(v).strip() == ""


def _norm(v) -> str:
    if _vazio(v):
        return ""
    t = unicodedata.normalize("NFKD", str(v)).encode("ascii", "ignore").decode().upper()
    return " ".join(re.sub(r"[^A-Z0-9 ]", " ", t).split())


def _digitos(v) -> str:
    return "" if _vazio(v) else re.sub(r"\D", "", str(v))


def _numeros(linha: dict, campos) -> list[float]:
    out = []
    for c in campos:
        try:
            v = float(linha.get(c))
        except (TypeError, ValueError):
            continue
        if v == v and v >= 1:
            out.append(v)
    return out


def _perto(a: list[float], b: list[float], tol: float) -> bool:
    return any(abs(x - y) <= tol * max(x, y) for x in a for y in b)


def _rua(v) -> str:
    t = _norm(v)
    t = re.sub(r"^(RUA|R|AVENIDA|AV|TRAVESSA|TV|ALAMEDA|AL|ESTRADA|EST|RODOVIA|ROD|PRACA)\s+", "", t)
    return t


def _chaves(linha: dict) -> dict:
    cidade = f"{_norm(linha.get('uf'))}|{_norm(linha.get('cidade'))}"
    tem_cidade = bool(_norm(linha.get("uf"))) and bool(_norm(linha.get("cidade")))
    mat = _digitos(linha.get("matricula_texto"))
    proc = _digitos(linha.get("processo"))
    num = _digitos(linha.get("numero"))
    rua = _rua(linha.get("rua"))
    caixa = _digitos(linha.get("numero_imovel_caixa"))
    return {
        "caixa": caixa if len(caixa) >= 8 else None,
        "matricula": f"{cidade}|{mat}" if tem_cidade and 3 <= len(mat) <= 8 else None,
        "processo": proc if len(proc) == 20 else None,
        "endereco": f"{cidade}|{rua}|{num}" if tem_cidade and len(rua) >= 4 and num else None,
    }


def _mesmo_valor(a: dict, b: dict, tol: float) -> bool:
    """Avaliação com avaliação, lance com lance (o site pode estar em outra praça)."""
    return _perto(a["_av"], b["_av"], tol) or _perto(a["_l"], b["_l"], tol)


def _ligam(regra: str, a: dict, b: dict) -> bool:
    if regra == "caixa":
        return True
    if regra == "matricula":
        return _mesmo_valor(a, b, 0.02) or _perto(a["_a"], b["_a"], 0.02)
    if a["_mat"] and b["_mat"] and a["_mat"] != b["_mat"]:      # matrículas diferentes: outro imóvel
        return False
    if regra == "processo":
        return _perto(a["_av"], b["_av"], 0.01)
    if regra == "endereco":                                     # prédio: mesmo número, unidades diferentes
        ca, cb = _norm(a.get("complemento")), _norm(b.get("complemento"))
        return (not ca or not cb or ca == cb) and _mesmo_valor(a, b, 0.02) and _perto(a["_a"], b["_a"], 0.02)
    return False


def agrupar(df: pd.DataFrame) -> pd.DataFrame:
    """Devolve df com grupo_repetido e grupo_regra (mesmo índice e ordem)."""
    df = df.copy()
    df["grupo_repetido"] = pd.Series(pd.NA, index=df.index, dtype="string")
    df["grupo_regra"] = pd.Series(pd.NA, index=df.index, dtype="string")
    espelho = df.get("catalogo_repetido_de", pd.Series(None, index=df.index)).map(lambda v: not _vazio(v))
    linhas = {i: dict(r, _av=_numeros(r, ("valor_avaliacao",)), _l=_numeros(r, LANCES), _a=_numeros(r, AREAS),
                      _mat=_digitos(r.get("matricula_texto")), _id=f"{r.get('site')}|{r.get('lote_id')}")
              for i, r in df[~espelho].to_dict("index").items()}
    pai = {i: i for i in linhas}
    sites = {i: {r["site"]} for i, r in linhas.items()}      # sites de cada grupo (na raiz)

    def raiz(i):
        while pai[i] != i:
            pai[i] = pai[pai[i]]
            i = pai[i]
        return i

    ligacoes = []                                     # (i, j, regra)
    for regra in ORDEM:
        por_chave = defaultdict(list)
        for i, r in linhas.items():
            k = _chaves(r)[regra]
            if k:
                por_chave[k].append(i)
        for ids in por_chave.values():
            if len(ids) < 2 or len(ids) > 60:        # chave genérica demais: não liga nada
                continue
            for i, j in combinations(ids, 2):
                ri, rj = raiz(i), raiz(j)
                if ri == rj:
                    ligacoes.append((i, j, regra))
                    continue
                # um site não anuncia o mesmo imóvel duas vezes: grupos que já têm o mesmo site não se juntam
                if sites[ri] & sites[rj] or not _ligam(regra, linhas[i], linhas[j]):
                    continue
                ligacoes.append((i, j, regra))
                pai[ri] = rj
                sites[rj] |= sites.pop(ri)
    grupos = defaultdict(list)
    regras = defaultdict(set)
    for i, j, regra in ligacoes:
        regras[raiz(i)].add(regra)
    for i in linhas:
        grupos[raiz(i)].append(i)
    for r, ids in grupos.items():
        if len(ids) < 2 or len({linhas[i]["site"] for i in ids}) < 2:
            continue
        codigo = min(linhas[i]["_id"] for i in ids)
        regra = "+".join(x for x in ORDEM if x in regras[r])
        df.loc[ids, "grupo_repetido"] = codigo
        df.loc[ids, "grupo_regra"] = regra
    return df


# --- base gravada: lê, agrupa e regrava -------------------------------------------------------

def _arquivos_atuais(listar) -> list[str]:
    """O arquivo mais recente de cada site (a Superbid, por ex., tem lojas em uma coleta e a SOLD em outra)."""
    por_site = {}
    for k in listar("leiloeiros/"):
        m = re.search(r"coleta=([^/]+)/plataforma=([^/]+)/([^/]+)\.parquet$", k)
        if m:
            coleta, plataforma, site = m.groups()
            if (plataforma, site) not in por_site or coleta > por_site[(plataforma, site)][0]:
                por_site[(plataforma, site)] = (coleta, k)
    return sorted(k for _, k in por_site.values())


def marcar_tudo(storage=None, pasta_local: str = "saida_leiloeiros") -> int:
    """Agrupa os lotes de todos os sites (arquivo mais recente de cada um) e regrava os arquivos."""
    import io
    from pathlib import Path
    if storage:
        s3, b = storage.s3, storage.bucket
        ler = lambda k: s3.get_object(Bucket=b, Key=k)["Body"].read()
        escrever = lambda k, corpo: s3.put_object(Bucket=b, Key=k, Body=corpo)
        listar = lambda pref: [o["Key"] for pg in s3.get_paginator("list_objects_v2").paginate(Bucket=b, Prefix=pref)
                               for o in pg.get("Contents", [])]
    else:
        raiz = Path(pasta_local)
        ler = lambda k: (raiz / k).read_bytes()
        escrever = lambda k, corpo: (raiz / k).write_bytes(corpo)
        listar = lambda pref: [str(p.relative_to(raiz)).replace("\\", "/") for p in (raiz / pref).rglob("*.parquet")]
    chaves = _arquivos_atuais(listar)
    if not chaves:
        print("[repetidos] nenhum arquivo de leiloeiros encontrado", flush=True)
        return 2
    partes = [pd.read_parquet(io.BytesIO(ler(k))).assign(_arquivo=k) for k in chaves]
    tudo = agrupar(pd.concat(partes, ignore_index=True))
    for k in chaves:
        df = tudo[tudo["_arquivo"] == k].drop(columns="_arquivo")
        buf = io.BytesIO()
        df.to_parquet(buf, index=False, engine="pyarrow")
        escrever(k, buf.getvalue())
    x = tudo[tudo["grupo_repetido"].notna()]
    base = int(tudo["catalogo_repetido_de"].isna().sum()) if "catalogo_repetido_de" in tudo else len(tudo)
    print(f"[repetidos] {len(chaves)} arquivos, {len(tudo)} lotes: {len(x)} em {x['grupo_repetido'].nunique()} grupos; "
          f"com um lote por grupo, {base - len(x) + x['grupo_repetido'].nunique()} imóveis diferentes", flush=True)
    return 0
