"""
Testes do arquivo único de imóveis para a interface (sem rede; dados inventados).

    python -m tests.test_interface_imoveis
"""
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, ".")

from scrapers.interface_imoveis import (  # noqa: E402
    COLUNAS, _tipar, juntar, linhas_caixa, linhas_leiloeiros, montar, ocupacao_do_texto, tipo_caixa,
)

AGORA = datetime(2026, 12, 29, 12, 0)


def caixa(numero, **extra):
    base = {"numero_imovel": numero, "uf": "MG", "cidade": "UBERLANDIA", "bairro": "CENTRO", "endereco": "RUA A, 1",
            "preco": 100000.0, "valor_minimo_venda": 100000.0, "valor_avaliacao": 200000.0, "tipo": "Apartamento",
            "modalidade": "Venda Direta Online", "modalidade_padronizada": "venda direta", "link": f"https://cx/{numero}",
            "aceita_financiamento": True, "formas_pagamento_texto": "Permite utilização de FGTS.",
            "situacao_coleta": "ok", "fotos": "https://cx/f1.jpg | https://cx/f2.jpg", "data_coleta": "2026-12-18"}
    base.update(extra)
    return base


def lote(site, lote_id, **extra):
    base = {"site": site, "lote_id": lote_id, "url_lote": f"https://{site}/{lote_id}", "catalogo_repetido_de": None,
            "grupo_repetido": None, "numero_imovel_caixa": None, "tipo_padronizado": "casa", "titulo": "Casa",
            "uf": "SP", "cidade": "CAMPINAS", "valor_avaliacao": 500000.0, "lance_inicial_atual": 250000.0,
            "praca_atual": 2, "ocupado": None, "ocupacao_texto": "Imóvel ocupado", "fotos": None,
            "descricao": "casa", "data_coleta": "2026-12-19"}
    base.update(extra)
    return base


def test_tipo_e_ocupacao():
    assert tipo_caixa("Apartamento") == "apartamento" and tipo_caixa("Sobrado") == "casa"
    assert tipo_caixa("Gleba Urbana") == "terreno" and tipo_caixa("Galpão") == "comercial"
    assert tipo_caixa("Imóvel rural") == "rural" and tipo_caixa(None) is None
    assert ocupacao_do_texto("Imóvel DESOCUPADO") == "Desocupado"
    assert ocupacao_do_texto("imóvel ocupado") == "Ocupado" and ocupacao_do_texto("sem informação") is None


def test_caixa_sem_os_que_sairam_de_venda():
    df = linhas_caixa(pd.DataFrame([caixa("1"), caixa("2", situacao_coleta="pagina sem dados")]), AGORA)
    assert list(df["id"]) == ["caixa:1"]
    r = df.iloc[0]
    assert r["desconto_pct"] == 50.0 and bool(r["aceita_fgts"]) and r["tipo"] == "apartamento"
    assert r["fotos"] == "https://cx/f1.jpg | https://cx/f2.jpg" and r["qtd_fotos"] == 2


def test_caixa_tipo_da_lista_quando_a_pagina_nao_tem():
    # tipo_pagina vazio (NaN no DataFrame) nao pode esconder o tipo da lista
    df = linhas_caixa(pd.DataFrame([caixa("1", tipo="Casa", tipo_pagina=None),
                                    caixa("2", tipo="Casa", tipo_pagina="Apartamento")]), AGORA)
    assert list(df["tipo"]) == ["casa", "apartamento"]


def test_caixa_sfi_minimo_segue_a_etapa():
    # SFI: 1o leilao pede a divida (acima da avaliacao); passado o 1o, vale o lance do 2o
    sfi = dict(modalidade="Leilão SFI - Edital Único", preco=163916.23, valor_avaliacao=30000.0,
               lance_minimo_1=163916.23, lance_minimo_2=48983.69)
    df = linhas_caixa(pd.DataFrame([
        caixa("1", data_1_leilao="2027-01-10T10:00:00", data_2_leilao="2027-01-20T10:00:00", **sfi),
        caixa("2", data_1_leilao="2026-12-20T10:00:00", data_2_leilao="2027-01-05T10:00:00", **sfi)]), AGORA)
    um, dois = df.iloc[0], df.iloc[1]
    assert um["praca_atual"] == 1 and um["valor_minimo_atual"] == 163916.23
    assert dois["praca_atual"] == 2 and dois["valor_minimo_atual"] == 48983.69 and dois["desconto_pct"] < 0
    assert linhas_caixa(pd.DataFrame([caixa("3", **sfi, data_2_leilao="2027-01-05T10:00:00-03:00",
                                            data_1_leilao="2026-12-20T10:00:00-03:00")]), AGORA).iloc[0]["praca_atual"] == 2


def test_uf_fora_da_lista_fica_vazia():
    df = linhas_leiloeiros(pd.DataFrame([lote("a.com", "1", uf="ES/ES"), lote("a.com", "2", uf="  "),
                                         lote("a.com", "3", uf=" sp")]), AGORA)
    assert list(_tipar(df.reindex(columns=COLUNAS))["uf"].fillna("-")) == ["ES", "-", "SP"]


def test_um_imovel_por_linha():
    cx = linhas_caixa(pd.DataFrame([caixa("8444")]), AGORA)
    lei = linhas_leiloeiros(pd.DataFrame([
        lote("a.com", "1", numero_imovel_caixa="8444"),                       # é o imóvel da CAIXA
        lote("b.com", "1", grupo_repetido="b.com|1", fotos="x | y | z"),      # grupo: fica o com mais fotos
        lote("c.com", "9", grupo_repetido="b.com|1"),
        lote("d.com", "5", catalogo_repetido_de="b.com"),                     # espelho: sai
        lote("e.com", "7"),                                                   # sozinho
    ]), AGORA)
    df = juntar(cx, lei)
    assert list(df.columns) == COLUNAS
    assert sorted(df["id"]) == ["caixa:8444", "lei:b.com|1|https://b.com/1", "lei:e.com|7|https://e.com/7"]
    por_id = df.set_index("id")
    assert json.loads(por_id.loc["caixa:8444", "tambem_em"]) == [{"site": "a.com", "url": "https://a.com/1"}]
    assert por_id.loc["caixa:8444", "qtd_anuncios"] == 2
    assert json.loads(por_id.loc["lei:b.com|1|https://b.com/1", "tambem_em"]) == [
        {"site": "c.com", "url": "https://c.com/9"}]
    assert por_id.loc["lei:e.com|7|https://e.com/7", "qtd_anuncios"] == 1
    assert por_id.loc["lei:e.com|7|https://e.com/7", "ocupacao"] == "Ocupado"


def test_grupo_com_lote_da_caixa_vai_todo_para_a_caixa():
    cx = linhas_caixa(pd.DataFrame([caixa("8444")]), AGORA)
    lei = linhas_leiloeiros(pd.DataFrame([
        lote("a.com", "1", numero_imovel_caixa="8444", grupo_repetido="a.com|1"),
        lote("b.com", "2", grupo_repetido="a.com|1"),
    ]), AGORA)
    df = juntar(cx, lei)
    assert list(df["id"]) == ["caixa:8444"] and df.iloc[0]["qtd_anuncios"] == 3


def test_montar_grava_local_com_tipos_fixos():
    with tempfile.TemporaryDirectory() as tmp:
        raiz = Path(tmp)
        (raiz / "saida_caixa/caixa/coleta=2026-12-18").mkdir(parents=True)
        pd.DataFrame([caixa("1"), caixa("2")]).to_parquet(raiz / "saida_caixa/caixa/coleta=2026-12-18/lote_00001.parquet")
        pasta = raiz / "saida_leiloeiros/leiloeiros/coleta=2026-12-19/plataforma=x"
        pasta.mkdir(parents=True)
        pd.DataFrame([lote("a.com", "1"), lote("a.com", "2", numero_imovel_caixa="1")]).to_parquet(pasta / "a.com.parquet")
        saida = raiz / "saida_interface/imoveis.parquet"
        assert montar(None, pasta_local_caixa=str(raiz / "saida_caixa"),
                      pasta_local_leiloeiros=str(raiz / "saida_leiloeiros"), saida_local=str(saida), agora=AGORA) == 0
        df = pd.read_parquet(saida)
        assert len(df) == 3 and str(df["valor_minimo_atual"].dtype) == "float64"
        assert str(df["latitude"].dtype) == "float64" and str(df["tambem_em"].dtype) in ("string", "object")


if __name__ == "__main__":
    for nome, f in list(globals().items()):
        if nome.startswith("test_"):
            f()
            print("ok", nome)
