"""
Testes da ligação leiloeiros x coleta CAIXA (sem rede; dados inventados).

    python -m tests.test_cruza_caixa
"""
import sys
import tempfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, ".")
from scrapers.leiloeiros import cruza_caixa
from scrapers.leiloeiros.comum import COLUNAS, Gravador
from scrapers.leiloeiros.cruza_caixa import ReferenciaCaixa, marcar

CAIXA = pd.DataFrame({
    "numero_imovel": ["8444400000017", "8787700000029", "8555500000031", "8555500000048"],
    "uf": ["RS", "SP", "RJ", "RJ"],
    "cidade": ["PORTO ALEGRE", "SÃO PAULO", "NITEROI", "NITEROI"],
    "valor_avaliacao": [250000.0, 180000.0, 300000.0, 300000.0],   # os 2 de Niterói têm a mesma chave
})
REF = ReferenciaCaixa(CAIXA, "2026-12-18")


def lotes():
    return pd.DataFrame([
        # número no texto, com pontos e traço
        {"titulo": "Casa", "descricao": "Imóvel CAIXA nº 8444.4000.0001-7, venda online", "uf": "RS",
         "cidade": "Porto Alegre", "valor_avaliacao": 1.0, "numero_imovel_caixa": None},
        # sem número: cidade (com acento diferente) + avaliação única
        {"titulo": "Apartamento", "descricao": "", "uf": "SP", "cidade": "Sao Paulo",
         "valor_avaliacao": 180000.4, "numero_imovel_caixa": None},
        # cidade + avaliação repetida na CAIXA: não dá para saber qual
        {"titulo": "Apto", "descricao": "", "uf": "RJ", "cidade": "Niterói", "valor_avaliacao": 300000.0,
         "numero_imovel_caixa": None},
        # número de 13 dígitos que não está na coleta CAIXA (processo, telefone...)
        {"titulo": "Terreno", "descricao": "Processo 1234567890123", "uf": "MG", "cidade": "BH",
         "valor_avaliacao": 50000.0, "numero_imovel_caixa": None},
    ])


def test_marcar():
    d = marcar(lotes(), REF)
    assert d["caixa_cruzamento"].tolist()[:2] == ["numero", "cidade_valor"]
    assert d["caixa_cruzamento"].isna().tolist()[2:] == [True, True]
    assert d["numero_imovel_caixa"].tolist()[:2] == ["8444400000017", "8787700000029"]
    assert d["numero_imovel_caixa"].isna().tolist()[2:] == [True, True]


def test_marcar_de_novo():
    """Rodar outra vez (coleta CAIXA nova) não guarda o número posto por cidade+valor se ele não bate mais."""
    d = marcar(lotes(), REF)
    nova = ReferenciaCaixa(CAIXA[CAIXA.numero_imovel != "8787700000029"])   # o de SP saiu de venda
    d2 = marcar(d, nova)
    assert d2["caixa_cruzamento"].tolist()[0] == "numero"
    assert pd.isna(d2["caixa_cruzamento"].iloc[1]) and pd.isna(d2["numero_imovel_caixa"].iloc[1])
    assert marcar(d, REF)["caixa_cruzamento"].tolist()[:2] == ["numero", "cidade_valor"]


def test_numero_do_site_fica():
    """Número que o próprio site deu fica, mesmo fora da coleta CAIXA."""
    d = lotes().iloc[[3]].assign(numero_imovel_caixa="8000000000000")
    d = marcar(d, REF)
    assert d["numero_imovel_caixa"].iloc[0] == "8000000000000" and pd.isna(d["caixa_cruzamento"].iloc[0])


def test_sem_caixa():
    d = marcar(lotes(), None)
    assert d["caixa_cruzamento"].isna().all() and d["numero_imovel_caixa"].isna().all()


def test_gravador():
    assert "caixa_cruzamento" in COLUNAS
    with tempfile.TemporaryDirectory() as tmp:
        cruza_caixa.referencia.cache_clear()
        pasta = Path(tmp) / "caixa" / "coleta=2026-12-18"
        pasta.mkdir(parents=True)
        CAIXA.to_parquet(pasta / "lote_00001.parquet")
        g = Gravador("teste", pasta_local=tmp)
        original = cruza_caixa.referencia
        cruza_caixa.referencia = lambda storage=None: original(None, str(Path(tmp)))
        try:
            chave = g.gravar_site("2026-12-23", "x.com.br", lotes().to_dict("records"))
        finally:
            cruza_caixa.referencia = original
            original.cache_clear()
        d = pd.read_parquet(Path(tmp) / chave)
        assert d["caixa_cruzamento"].tolist()[:2] == ["numero", "cidade_valor"]
        assert list(d.columns) == list(COLUNAS)


if __name__ == "__main__":
    for nome, f in list(globals().items()):
        if nome.startswith("test_"):
            f()
            print("ok", nome)
