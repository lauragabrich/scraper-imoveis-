"""
Testes do agrupamento do mesmo imóvel em sites diferentes (sem rede; dados inventados).

    python -m tests.test_repetidos_lotes
"""
import sys
import tempfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, ".")
from scrapers.leiloeiros.repetidos_lotes import agrupar, marcar_tudo


def lote(site, lote_id, **kw):
    base = {"site": site, "lote_id": lote_id, "uf": "SP", "cidade": "São Paulo", "matricula_texto": None,
            "processo": None, "rua": None, "numero": None, "complemento": None, "valor_avaliacao": None,
            "lance_inicial_atual": None, "area_total": None, "numero_imovel_caixa": None, "catalogo_repetido_de": None}
    return {**base, **kw}


def grupos(linhas):
    d = agrupar(pd.DataFrame(linhas))
    return d["grupo_repetido"].tolist(), d["grupo_regra"].tolist()


def test_mesma_matricula_e_valor():
    g, r = grupos([lote("a.com", "1", matricula_texto="Matrícula 48.699", lance_inicial_atual=92000.0),
                   lote("b.com", "7", cidade="SAO PAULO", matricula_texto="48699", lance_inicial_atual=92500.0),
                   lote("c.com", "3", matricula_texto="48699", lance_inicial_atual=300000.0)])   # outro valor
    assert g[0] == g[1] == "a.com|1" and pd.isna(g[2]) and r[0] == "matricula"


def test_mesmo_site_nao_agrupa():
    g, _ = grupos([lote("a.com", "1", matricula_texto="100", valor_avaliacao=1e5),
                   lote("a.com", "2", matricula_texto="100", valor_avaliacao=1e5)])
    assert all(pd.isna(x) for x in g)


def test_predio_mesmo_endereco_matriculas_diferentes():
    """Apartamentos do mesmo prédio: mesma rua e número, valor e área parecidos, matrículas diferentes."""
    comum = dict(rua="Rua das Flores", numero="10", valor_avaliacao=210000.0, area_total=43.9)
    g, _ = grupos([lote("a.com", "1", matricula_texto="48723", **comum),
                   lote("b.com", "2", matricula_texto="48787", **comum)])
    assert all(pd.isna(x) for x in g)


def test_endereco_e_processo():
    g, r = grupos([lote("a.com", "1", rua="R. das Flores", numero="10", lance_inicial_atual=1042400.0, area_total=400.0),
                   lote("b.com", "2", rua="Rua das Flores", numero="10", lance_inicial_atual=1042400.0, area_total=400.0),
                   lote("c.com", "5", processo="0012380-93.2014.5.15.0043", valor_avaliacao=15e6),
                   lote("d.com", "6", cidade="Campinas", processo="00123809320145150043", valor_avaliacao=15e6)])
    assert g[0] == g[1] and r[0] == "endereco" and g[2] == g[3] == "c.com|5" and r[2] == "processo"


def test_cadeia_nao_junta_dois_do_mesmo_site():
    """a1~b1 e b1~a2 não podem pôr a1 e a2 (mesmo site) no mesmo grupo."""
    g, _ = grupos([lote("a.com", "1", matricula_texto="500", valor_avaliacao=1e5),
                   lote("b.com", "1", matricula_texto="500", valor_avaliacao=1e5),
                   lote("a.com", "2", matricula_texto="500", valor_avaliacao=1e5)])
    assert g[0] == g[1] and pd.isna(g[2])


def test_espelho_fica_fora():
    g, _ = grupos([lote("a.com", "1", numero_imovel_caixa="8444400000017"),
                   lote("b.com", "1", numero_imovel_caixa="8444400000017", catalogo_repetido_de="a.com")])
    assert all(pd.isna(x) for x in g)


def test_marcar_tudo_usa_o_arquivo_mais_recente_de_cada_site():
    with tempfile.TemporaryDirectory() as tmp:
        def grava(coleta, plat, site, linhas):
            p = Path(tmp) / f"leiloeiros/coleta={coleta}/plataforma={plat}/{site}.parquet"
            p.parent.mkdir(parents=True, exist_ok=True)
            pd.DataFrame(linhas).to_parquet(p)
            return p
        velho = grava("2026-12-19", "x", "a.com", [lote("a.com", "1", matricula_texto="9123", valor_avaliacao=5e5)])
        grava("2026-12-20", "x", "a.com", [lote("a.com", "2", matricula_texto="9123", valor_avaliacao=5e5)])
        grava("2026-12-19", "y", "b.com", [lote("b.com", "1", matricula_texto="9123", valor_avaliacao=5e5)])
        assert marcar_tudo(pasta_local=tmp) == 0
        novo = pd.read_parquet(Path(tmp) / "leiloeiros/coleta=2026-12-20/plataforma=x/a.com.parquet")
        b = pd.read_parquet(Path(tmp) / "leiloeiros/coleta=2026-12-19/plataforma=y/b.com.parquet")
        assert novo["grupo_repetido"].iloc[0] == b["grupo_repetido"].iloc[0] == "a.com|2"
        assert "grupo_repetido" not in pd.read_parquet(velho).columns          # coleta antiga não é mexida


if __name__ == "__main__":
    for nome, f in list(globals().items()):
        if nome.startswith("test_"):
            f()
            print("ok", nome)
