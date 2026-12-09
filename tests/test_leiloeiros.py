"""
Testes dos coletores de leiloeiros sem rede (extração do texto, lote da API -> linha, gravação).

    python -m tests.test_leiloeiros
"""
import sys
import tempfile

import pandas as pd

sys.path.insert(0, ".")
from scrapers.leiloeiros.comum import COLUNAS, Gravador, cidade_do_titulo, extrair_do_texto, lote_de_teste, num_br
from scrapers.leiloeiros.suporteleiloes import eh_imovel, linha_do_lote, lote_aberto

LOTE = {
    "id": 24810, "numero": 1, "numeroString": None, "slug": "apartamento-novo-sao-lucas",
    "status": 1, "statusLabel": "Aberto para Lances", "descricao": "APARTAMENTO | NOVO SÃO LUCAS",
    "valorInicial": 750000, "valorInicial2": 375000, "valorInicial3": 0, "valorInicialAtual": 750000,
    "valorAvaliacao": 750000, "valorIncremento": 10000, "valorLanceAtual": None, "lanceInicialVigente": 750000,
    "totalLances": None, "dataFechamento": None, "statsVisitas": 46, "permitirParcelamento": True,
    "parcelamentoQtdParcelas": 30, "parcelamentoMinimoEntrada": 25,
    "leilao": {"id": 607, "codigo": "5/2027", "slug": "imoveis-maquinario", "titulo": "IMÓVEIS | MAQUINÁRIO",
               "status": 3, "statusLabel": "Aberto para lances", "data1": "2027-02-03T09:00:00-03:00",
               "data2": "2027-03-03T09:00:00-03:00", "data3": None, "pracaVigente": 1, "judicial": True,
               "vendaDireta": False, "classificacao": {"id": 3, "nome": "Judicial"}},
    "bem": {"tipo": {"id": 102, "nome": "Apartamento"}, "tipoPai": "Imóveis", "isImovel": True,
            "siteTitulo": "APARTAMENTO COM VAGA DE GARAGEM",
            "siteDescricao": "Apartamento 501 com área privativa de 82,68 m² e área total de 96,83 m², 3 quartos, "
                             "uma vaga de garagem. MATRÍCULA: 19.643 no Cartório do 2º Ofício.",
            "fotos": [{"full": "https://x/1.jpg"}, {"url": "https://x/2.jpg", "full": None}],
            "documentos": [{"tipo": {"nome": "Edital"}, "url": "https://x/edital.pdf"},
                           {"tipo": {"nome": "RGI"}, "url": "https://x/matricula.pdf"},
                           {"tipo": {"nome": "Laudo"}, "url": "https://x/laudo.pdf"}],
            "localizacao": {"uf": "MG", "cidade": "Belo Horizonte", "bairro": "Novo São Lucas",
                            "endereco": "Rua Alberto Bressani, 416"},
            "imovel": {"areaTerreno": None, "areaEdificada": None, "condominio": {"valor": None}},
            "processo": {"numeroFormatado": "0024588-93.2016.4.01.3800", "exequente": "EMGEA"},
            "comitente": {"nome": "TRF6"}},
}
SITE = {"dominio": "saraivaleiloes.com.br", "origin": "https://www.saraivaleiloes.com.br",
        "modelo_url": "{site}/lote/{id}-{slug}", "leiloeiros": "ANGELA SARAIVA", "estados": "MINAS GERAIS"}


def test_num_br():
    assert num_br("1.234,56") == 1234.56
    assert num_br("82,68") == 82.68
    assert num_br("1.007") == 1007
    assert num_br("360") == 360
    assert num_br("") is None


def test_extrair_do_texto():
    e = extrair_do_texto(LOTE["bem"]["siteDescricao"])
    assert e["area_privativa_texto"] == 82.68
    assert e["area_total_texto"] == 96.83
    assert e["quartos_texto"] == 3
    assert e["vagas_texto"] == 1
    assert e["matricula_texto"] == "19643"
    e = extrair_do_texto("Um terreno com área de 20.000,00m², dois dormitórios, área construída de 120 m2")
    assert e["quartos_texto"] == 2 and e["area_construida_texto"] == 120
    assert extrair_do_texto(None)["quartos_texto"] is None
    e = extrair_do_texto("Lote 08 da quadra 23, com área de 499m², Matriculados sob o nº 6.237 no Cartório")
    assert e["area_texto"] == 499 and e["matricula_texto"] == "6237"
    assert extrair_do_texto(LOTE["bem"]["siteDescricao"])["area_texto"] is None   # já tem tipo (privativa/total)


def test_linha_do_lote():
    l = linha_do_lote(LOTE, SITE)
    assert set(l) == set(COLUNAS)
    assert l["url_lote"] == "https://www.saraivaleiloes.com.br/lote/24810-apartamento-novo-sao-lucas"
    assert l["modalidade"] == "Judicial" and l["lance_inicial_2"] == 375000
    assert l["lance_inicial_3"] is None                        # 0 na API = não informado
    assert l["url_edital"] == "https://x/edital.pdf" and l["url_matricula"] == "https://x/matricula.pdf"
    assert l["outros_documentos"] == "https://x/laudo.pdf"
    assert l["qtd_fotos"] == 2 and l["cidade"] == "Belo Horizonte"
    venda = dict(LOTE, leilao=dict(LOTE["leilao"], vendaDireta=True))
    assert linha_do_lote(venda, SITE)["modalidade"] == "Venda Direta"


def test_eh_imovel():
    assert eh_imovel(LOTE)
    assert eh_imovel({"bem": {"tipoPai": None, "isImovel": True}})
    assert not eh_imovel({"bem": {"tipoPai": "Veículos", "isImovel": False}})
    assert not eh_imovel({"bem": {"tipoPai": None, "isImovel": True, "siteTitulo": "Veículo Ford Fiesta | 1998"}})
    assert extrair_do_texto("LOTE VAGO | 360 M² | PARQUE BRASILÉIA")["area_texto"] == 360
    assert extrair_do_texto("Sítio de aproximadamente 15 hectares")["area_terreno_texto"] == 150000
    assert extrair_do_texto("Casa c/ aprox. 180 m² de área construída, em terreno c/ aprox. 275 m²") == \
        dict(extrair_do_texto(""), area_construida_texto=180, area_terreno_texto=275)
    assert extrair_do_texto("Casa com área construída estimada de 65 m²")["area_construida_texto"] == 65
    assert extrair_do_texto("terreno com área aproximada de 150 m²")["area_terreno_texto"] == 150
    assert extrair_do_texto("área total aproximada de 1.200,50 m2")["area_total_texto"] == 1200.5


def test_lote_aberto():
    assert lote_aberto(LOTE)                                               # 1 Aberto para Lances
    assert not lote_aberto(dict(LOTE, status=100, statusLabel="Vendido"))
    assert not lote_aberto(dict(LOTE, status=8, statusLabel="Sem Licitantes"))
    assert not lote_aberto(dict(LOTE, status=55, statusLabel="Retirado"))  # código novo, nome conhecido


class _ApiFalsa:
    """Troca a internet: devolve 1 página com um lote aberto, um vendido e um veículo."""
    def __init__(self):
        self.params = []

    def __call__(self, origin, pagina, so_abertos=True, tentativas=4):
        self.params.append(so_abertos)
        vendido = dict(LOTE, id=2, status=100, statusLabel="Vendido")
        carro = dict(LOTE, id=3, bem={"tipoPai": "Veículos", "isImovel": False})
        return {"pages": 1, "result": [LOTE, vendido, carro]}


def test_coletar_abertos_e_todos():
    import scrapers.leiloeiros.suporteleiloes as sl
    original, falsa = sl._get, _ApiFalsa()
    sl._get = falsa
    try:
        with tempfile.TemporaryDirectory() as d:
            abertos = sl.SuporteLeiloesColetor(pasta_local=d).coletar_site(SITE)
            todos = sl.SuporteLeiloesColetor(pasta_local=d, incluir_encerrados=True).coletar_site(SITE)
    finally:
        sl._get = original
    assert [l["lote_id"] for l in abertos] == [24810] and abertos[0]["escopo_coleta"] == "abertos"
    assert [l["lote_id"] for l in todos] == [24810, 2] and todos[1]["escopo_coleta"] == "todos"
    assert falsa.params == [True, False]                  # filtro leilaoStatus só na coleta de abertos


def test_cidade_do_titulo_e_lote_de_teste():
    assert cidade_do_titulo("APARTAMENTO EM BRUSQUE/SC") == ("BRUSQUE", "SC")
    assert cidade_do_titulo("Apartamento em Jacarepaguá no Rio de Janeiro/RJ") == ("Rio de Janeiro", "RJ")
    assert cidade_do_titulo("Casa | CENTRO - IGUABA GRANDE/RJ") == ("IGUABA GRANDE", "RJ")
    assert cidade_do_titulo("VEÍCULO FIAT/UNO 1990") == (None, None)            # UNO não é UF
    assert cidade_do_titulo(None) == (None, None)
    assert lote_de_teste("Simulador de Leilão - Pratique!")
    assert not lote_de_teste("Casa em Testa Branca/SP")


def test_gravar_e_progresso():
    with tempfile.TemporaryDirectory() as d:
        g = Gravador("suporteleiloes", pasta_local=d)
        p = g.progresso()
        chave = g.gravar_site(p["coleta"], "saraivaleiloes.com.br", [linha_do_lote(LOTE, SITE)])
        df = pd.read_parquet(f"{d}/{chave}")
        assert len(df) == 1 and list(df.columns) == list(COLUNAS)
        assert str(df["valor_avaliacao"].dtype) == "float64" and str(df["qtd_fotos"].dtype) == "Int64"
        p["feitos"]["saraivaleiloes.com.br"] = 1
        g.salvar_progresso(p)
        assert g.progresso()["feitos"] == {"saraivaleiloes.com.br": 1}       # continua a mesma coleta
        assert g.progresso(nova=True)["feitos"] == {}


if __name__ == "__main__":
    for nome, f in list(globals().items()):
        if nome.startswith("test_"):
            f()
            print("ok", nome)
