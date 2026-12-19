"""
Testes dos coletores de leiloeiros sem rede (extração do texto, lote da API -> linha, gravação).

    python -m tests.test_leiloeiros
"""
import sys
import tempfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, ".")
from scrapers.leiloeiros.comum import (COLUNAS, Gravador, cidade_do_texto, lote_de_veiculo, cidade_do_titulo, completar_pelo_texto, data_habilitacao,
                                       extrair_condicoes, linha_vazia, separar_endereco, tipo_padronizado,
                                       extrair_do_texto, lote_de_teste, num_br, texto_da_pagina)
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
    for escrita in ("150,34,80 ha", "150.34.80ha", "150.34,80 ha", "150-34-80 hectares", "150,34.80,00 ha", "150ha 34a 80ca",
                    "150 hectares, 34 ares e 80 centiares", "150,3480 ha"):
        assert extrair_do_texto(f"Fazenda com {escrita} de terras")["area_terreno_texto"] == 1503480, escrita
    assert extrair_do_texto("Fazenda com 1.250,34,80 ha")["area_terreno_texto"] == 12503480
    assert extrair_do_texto("Fazenda com 1.250,50 ha")["area_terreno_texto"] == 12505000
    assert extrair_do_texto("Fazenda com 12 ha a 30 km da cidade")["area_terreno_texto"] == 120000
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


def test_lote_de_veiculo():
    assert lote_de_veiculo("VEÍCULO RENAULT, MODELO CLIO EXP, PLACA HRY6630, 2003/2003")
    assert lote_de_veiculo("RENAULT, MODELO SANDERO, PLACA JID4485, VEÍCULO")
    assert lote_de_veiculo("Veículo VW/Gol CL, 1988/88")
    assert not lote_de_veiculo("Box de garagem para veículos nº 12")
    assert not lote_de_veiculo("Veículos e imóveis da massa falida")
    assert not lote_de_veiculo(None)


def test_cidade_do_texto():
    assert cidade_do_texto("Lote nº 14, Município, Abelardo Luz/SC, Registro") == ("Abelardo Luz", "SC")
    assert cidade_do_texto("BOX 58E - Mercado Municipal de Ourinhos/SP") == ("Ourinhos", "SP")
    assert cidade_do_texto("Nº DO BEM: 516233028 CAMPO GRANDE (MS) Descrição") == ("Campo Grande", "MS")
    assert cidade_do_texto("Sala na Av. Iguaçu - Batel - Curitiba-PR") == ("Curitiba", "PR")
    assert cidade_do_texto(None, "", "situado no Município de Monte do Carmo/TO") == ("Monte do Carmo", "TO")
    assert cidade_do_texto("Matrícula 123 do CRI/SP") == (None, None)
    linha = completar_pelo_texto({"titulo": "Terreno com 300m² - Bofete - SP", "descricao": "Terreno."})
    assert (linha["cidade"], linha["uf"]) == ("Bofete", "SP")
    linha = completar_pelo_texto({"titulo": "Casa - Bofete - SP", "cidade": "Itatinga", "uf": "SP"})
    assert linha["cidade"] == "Itatinga"            # campo do site não é trocado


def test_cidade_do_titulo_e_lote_de_teste():
    assert cidade_do_titulo("APARTAMENTO EM BRUSQUE/SC") == ("BRUSQUE", "SC")
    assert cidade_do_titulo("Apartamento em Jacarepaguá no Rio de Janeiro/RJ") == ("Rio de Janeiro", "RJ")
    assert cidade_do_titulo("Casa | CENTRO - IGUABA GRANDE/RJ") == ("IGUABA GRANDE", "RJ")
    assert cidade_do_titulo("Casa no \n MUNICÍPIO DE DOIS VIZINHOS/PR") == ("DOIS VIZINHOS", "PR")
    assert cidade_do_titulo("Lote do Registro de Imóveis de Panambi/RS") == ("Panambi", "RS")
    assert cidade_do_titulo("área no município e comarca de JAGUARIÚNA/SP") == ("JAGUARIÚNA", "SP")
    assert cidade_do_titulo("casa na cidade de Mafra/SC") == ("Mafra", "SC")
    assert cidade_do_titulo("Casa em Nova Cidade de Deus/RJ") == ("Nova Cidade de Deus", "RJ")
    assert cidade_do_titulo("Apto - CIDADE OCIDENTAL/GO") == ("CIDADE OCIDENTAL", "GO")
    assert cidade_do_titulo("VEÍCULO FIAT/UNO 1990") == (None, None)            # UNO não é UF
    assert cidade_do_titulo(None) == (None, None)
    assert lote_de_teste("Simulador de Leilão - Pratique!")
    for t in ("LEILÃO SIMULAÇÃO", "SIMULAÇÃO - TREINAMENTO", "TREINAMENTO", "teste", "teste teste teste", "comitente para teste",
              "Imóvel Teste - 0039", "Bem #1 (apenas para fins de treinamento)", "Lorem ipsum dolor sit amet"):
        assert lote_de_teste(t), t
    for t in ("Casa em Testa Branca/SP", "Centro de treinamento com 3.000 m²", "Haras: trato e treinamento de cavalos", None):
        assert not lote_de_teste(t), t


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


def test_extrair_condicoes():
    e = extrair_condicoes("Em leilão judicial não é aceito carta de crédito nem financiamento bancário.")
    assert e["aceita_financiamento"] is False and e["aceita_fgts"] is None
    e = extrair_condicoes("Condições comerciais: • imóvel desocupado; • livre de ônus; • aceita financiamento e FGTS.")
    assert e["aceita_financiamento"] is True and e["aceita_fgts"] is True and e["ocupado"] is False
    e = extrair_condicoes("Somente à vista, vedada a utilização de FGTS. IPTU: 12345678 Matrícula: 5432 Ofício: 1. "
                          "Número do bem: 8787707889972 .")
    assert e["aceita_fgts"] is False and e["aceita_parcelamento"] is False
    assert e["numero_imovel_caixa"] == "8787707889972" and e["inscricao_iptu"] == "12345678"
    e = extrair_condicoes("Imóvel Ocupado. Desocupação por conta do adquirente. IPTU (exceto área maior) e Condomínio, "
                          "serão quitados pelo Vendedor até a data do leilão. Valor do IPTU: R$ 1.234,56 "
                          "VENDA CONDICIONAL (valor de venda sob aprovação do vendedor)")
    assert e["ocupado"] is True and e["desocupacao_responsabilidade"] == "arrematante"
    assert e["debitos_responsabilidade"] == "vendedor" and e["iptu_valor"] == 1234.56
    assert e["lance_condicional"] is True and "quitados pelo Vendedor" in e["debitos_texto"]
    e = extrair_condicoes("Sinal de 25% e o saldo em 24 parcelas mensais com juros de 10% a.a. (Tabela Price) + IPCA.")
    assert e["aceita_parcelamento"] is True and e["parcelas_max"] == 24 and e["entrada_min_pct"] == 25
    assert "Tabela Price" in e["condicoes_pagamento"]
    e = extrair_condicoes("Casa com terreno ocupado pela construção, 3 quartos sendo uma suíte, 2 banheiros. "
                          "Matrícula 42.706 do 1º Ofício de Registro de Imóveis de Rio Claro/SP, esquina.")
    assert e["ocupado"] is None and e["suites_texto"] == 1 and e["banheiros_texto"] == 2
    assert e["cartorio"] == "1º Ofício de Registro de Imóveis de Rio Claro/SP"
    assert extrair_condicoes("Para verificar se o imóvel está ocupado, entre em contato.")["ocupado"] is None
    e = extrair_condicoes("O débito de IPTU anterior à arrematação será sub-rogado no respectivo preço.")
    assert e["debitos_responsabilidade"] == "pagos com o valor do lance"


def test_habilitacao_e_texto_da_pagina():
    assert data_habilitacao("habilitando-se previamente no site www.megaleiloes.com.br, até as 10:00hs do dia "
                            "14/12/2026. O VENDEDOR") == "2026-12-14T10:00:00"
    assert data_habilitacao("A habilitação deverá ser feita até o dia 20/01/2027 às 18h") == "2027-01-20T18:00:00"
    t = texto_da_pagina("<html><script>x=1</script><div>LOTE 001</div><div>Lote 2</div><p>Casa &amp; quintal</p></html>")
    assert t == "Casa & quintal"


def test_tipo_endereco_e_execucao():
    assert tipo_padronizado("Fazendas, sítios e chácaras") == "rural"
    assert tipo_padronizado("Imóveis Rurais / Terrenos") == "rural"
    assert tipo_padronizado("Imóveis", "Casa 201m² – Rio Claro/SP") == "casa"
    # "respectivo terreno" é o chão de um imóvel construído, não um terreno à venda
    assert tipo_padronizado(None, "Imóvel Desocupado com área construída de 531,60m² em Leme/SP",
                            "Imóvel com área construída de 531,60m², com seu respectivo terreno que é constituido pelo lote "
                            "n. 115 da quadra 05, do loteamento CIDADE JARDIM.") is None
    assert tipo_padronizado("PRÉDIO localizado na PRAÇA CRUZ VERMELHA, nºs 10 e 12, e respectivo terreno, Rio de Janeiro/RJ.") == "comercial"
    assert tipo_padronizado("Terreno próprio com 200m²") == "terreno" and tipo_padronizado("Casa em terreno de 360 m²") == "casa"
    assert tipo_padronizado(None, "APARTAMENTO 45 m² com vaga de garagem") == "apartamento"
    assert separar_endereco("Rua Doutor Luiz Migliano, 1986, Jardim Caboré, São Paulo, SP", "São Paulo") == \
        {"rua": "Rua Doutor Luiz Migliano", "numero": "1986", "bairro": "Jardim Caboré"}
    assert separar_endereco("RUA DA FE N. 265 Apto. 307")["numero"] == "265"
    assert separar_endereco("Avenida 7 de Setembro nº 969, na Cidade de Sabino") == \
        {"rua": "Avenida 7 de Setembro", "numero": "969", "bairro": None}
    assert separar_endereco("Rua Itapema, nº 235, Bairro São Francisco, Catanduva/SP")["bairro"] == "São Francisco"
    l = dict(linha_vazia(), titulo="Casa com 2 pavimentos", judicial=True, vara="1ª Vara do Trabalho de Xanxerê",
             descricao="Endereço: Rua Cel. Pedro Alves, nº 120, Centro. Imóvel com penhora averbada. "
                       "Padrão de acabamento médio, bom estado de conservação. Casa em condomínio fechado, 2º pavimento.")
    completar_pelo_texto(l, l["titulo"], l["descricao"])
    assert l["tipo_padronizado"] == "casa" and l["tipo_execucao"] == "trabalhista"
    assert l["rua"] == "Rua Cel Pedro Alves" and l["numero"] == "120" and l["onus"] is True
    assert l["padrao_acabamento"] == "médio" and l["estado_conservacao"] == "bom" and l["em_condominio"] is True
    assert l["andar"] is None                                   # casa: pavimento não é andar
    e = extrair_condicoes("Nos casos em que houver locação com direito de preferência, o comprador assume.")
    assert e["direito_preferencia"] is None
    assert extrair_condicoes("Aceita Visitação: nao. Imóvel livre e desembaraçado de ônus.")["permite_visita"] is False


def test_descricao_em_ficha():
    e = extrair_do_texto("Área útil: 48,00 m² Área comum: 24,9373 m² Área total construída: 72,9373 m²")
    assert e["area_privativa_texto"] == 48 and e["area_construida_texto"] == 72.9373 and e["area_total_texto"] is None
    assert extrair_do_texto("Área comum: 24,93 m² Área total: 72,93 m²")["area_total_texto"] == 72.93
    e = extrair_do_texto("área útil de 35,45 m², área real privativa de 40,50 m²")       # privativa manda
    assert e["area_privativa_texto"] == 40.5
    assert extrair_do_texto("50 m² de área total: ótimo lote")["area_total_texto"] == 50
    assert extrair_do_texto("Matrícula: nº 76.047 – 1º Cartório")["matricula_texto"] == "76047"


def test_divida_nao_e_conta_do_mes():
    e = extrair_condicoes("Condomínio: R$ 450,00 mensais. IPTU: R$ 90,00")
    assert e["condominio_valor"] == 450 and e["iptu_valor"] == 90
    for t in ("Débitos de condomínio: R$ 64.692,51. Dívida de IPTU R$ 900,00",
              "Débitos informados IPTU: R$ 2.775,08 (em 11/2026) Condomínio: R$ 64.692,51"):
        e = extrair_condicoes(t)
        assert e["condominio_valor"] is None and e["iptu_valor"] is None


def test_modalidade_padronizada():
    from scrapers.leiloeiros.comum import modalidade_padronizada
    for esperado, campos in (
            ("leilão judicial", {"modalidade": "ON-LINE", "judicial": True}),
            ("leilão judicial", {"descricao": "2ª VARA DA COMARCA DE BOA VIAGEM/CE"}),
            ("leilão extrajudicial", {"modalidade": "LEILÃO EXTRAJUDICIAL", "judicial": False}),
            ("leilão extrajudicial", {"judicial": True, "leilao_titulo": "Leilão Extrajudicial de Imóveis"}),
            ("leilão judicial", {"judicial": True, "titulo": "Casa", "processo": "0386966-64.2007.8.13.0694"}),
            ("venda direta", {"modalidade": "LEILÃO JUDICIAL", "judicial": True, "venda_direta": True}),
            ("venda direta", {"status_lote": "VENDA DIRETA TRT/RJ"}),
            ("iniciativa particular", {"modalidade": "Alienação P. Eletrônica", "judicial": True}),
            ("iniciativa particular", {"modalidade": "Extrajudicial Online", "leilao_titulo": "Comprei - PGFN - Terreno"}),
            ("proposta", {"modalidade": "Tomada de preço"}),
            ("proposta", {"modalidade": "LEILÃO JUDICIAL", "status_lote": "Proposta"}),
            ("licitação", {"titulo": "Concorrência Pública 03/2026 - Terreno"}),
            ("leilão (tipo não informado)", {"modalidade": "ONLINE", "titulo": "Apartamento"})):
        assert modalidade_padronizada({**linha_vazia(), **campos}) == esperado, campos


def test_catalogo_repetido():
    """Site que repete o catálogo de outro sai marcado; os outros ficam com a coluna vazia."""
    with tempfile.TemporaryDirectory() as pasta:
        g = Gravador("individuais", pasta_local=pasta)
        for dominio, esperado in (("nordesteleiloes.com", "nordesteleiloes.com.br"), ("nordesteleiloes.com.br", None)):
            chave = g.gravar_site("2026-12-14", dominio, [dict(linha_vazia(), titulo="Casa")])
            v = pd.read_parquet(Path(pasta) / chave)["catalogo_repetido_de"][0]
            assert (None if pd.isna(v) else v) == esperado


def test_sites_individuais_sem_imovel_e_datas_escritas():
    from scrapers.leiloeiros import sites_individuais_5 as p5

    class Falsa:
        def __init__(self, pagina):
            self.pagina = pagina

        def get(self, *a, **k):
            return self.pagina

        def url(self, u):
            return "https://x" + u

    card = '<a class="lot-card" href="/lote/a1"><span class="lot-card__eyebrow">Imóvel · Camaquã - RS/RS</span><h3 x>Casa</h3></a>'
    assert p5.barros_listar(Falsa("<p>0<!-- --> <!-- -->lotes encontrados</p>")) is None      # o site diz que não há
    assert p5.barros_listar(Falsa(f"<p>1 lote encontrado</p>{card}")) == {"https://x/lote/a1": {"titulo": "Casa", "local": "Camaquã - RS/RS"}}
    for pagina in ("<p>outra página</p>", f"<p>30 lotes encontrados</p>{card}"):              # mudou, ou veio só uma parte
        try:
            p5.barros_listar(Falsa(pagina))
        except RuntimeError:
            continue
        raise AssertionError("devia falhar em vez de dizer que não há imóvel")
    assert p5.data_escrita("15 de outubro de 2026, às 13h") == "2026-10-15T13:00:00"
    assert p5.datas_das_pracas("1º LEILÃO: 24-05-2026 10:00 2º LEILÃO: 07-06-2026 15:00") == \
        {1: "2026-05-24T10:00:00", 2: "2026-06-07T15:00:00"}


def test_numero_milhar_iptu_anual_e_prefeitura():
    from scrapers.leiloeiros.comum import _conta_do_mes, modalidade_padronizada
    assert separar_endereco("Rua das Flores, nº1.145, Centro") == {"rua": "Rua das Flores", "numero": "1145", "bairro": "Centro"}
    assert separar_endereco("Rua Olegário Maciel, 2.390 Ap: 101")["bairro"] is None                 # complemento não é bairro
    assert separar_endereco("Rua da Reserva, nº 29 (antigo n.º 320)")["bairro"] is None
    assert separar_endereco("Rua Apiacás, 570 - Perdizes - Edifício Solar das Perdizes")["bairro"] == "Perdizes"
    assert separar_endereco("Rua A, 10, Conjunto Vera Cruz")["bairro"] == "Conjunto Vera Cruz"          # conjunto habitacional é bairro
    iptu = r"(?:valor do )?iptu"
    assert _conta_do_mes("IPTU anual R$ 938,11.", iptu) == 78.18                                       # a coluna é por mês
    assert _conta_do_mes("IPTU aproximado: R$ 2.700,00 ao ano", iptu) == 225
    assert _conta_do_mes("Valor do IPTU: R$ 221,49", iptu) == 221.49
    assert _conta_do_mes("IPTU 2021/2026: R$ 23.115,25, atualizados até 14/05/2026", iptu) is None     # dívida de vários anos
    lote = {**linha_vazia(), "titulo": "Lote com 378 m2", "leilao_titulo": "5 Imóveis | Pref Hidrolândia-GO",
            "comitente": "PREFEITURA MUNICIPAL DE HIDROLÂNDIA"}
    assert modalidade_padronizada(lote) == "leilão extrajudicial"
    assert modalidade_padronizada({**lote, "processo": "0001234-56.2020.8.09.0001"}) != "leilão extrajudicial"   # execução fiscal
    assert modalidade_padronizada({**linha_vazia(), "titulo": "Sítio no município de Caiçara/RS"}) == "leilão (tipo não informado)"
    assert modalidade_padronizada({**linha_vazia(), "modalidade": "Extrajudicial Online",
                                   "leilao_titulo": "Comprei - PGFN - Terreno"}) == "iniciativa particular"


def test_tabela_do_athena():
    """athena/leiloeiros.sql acompanha COLUNAS (nome e tipo)."""
    import re
    from scrapers.leiloeiros.comum import COLUNAS, RAIZ
    sql = (RAIZ / "athena" / "leiloeiros.sql").read_text(encoding="utf-8")
    tabela = sql.split("imoveis.leiloeiros (")[1].split("PARTITIONED BY")[0]
    tipos = {"float64": "double", "Int64": "bigint", "boolean": "boolean", "string": "string"}
    assert dict(re.findall(r"`(\w+)` (\w+)", tabela)) == {c: tipos[t] for c, t in COLUNAS.items() if c != "plataforma"}


def test_leilaovip_quadro_do_texto():
    from scrapers.leiloeiros.leilaovip import pracas, quadro_do_texto
    pagina = "LOTE 1:\nArquivos Importantes\nEdital\nDescrição\n{}\nLote\n1\nCategoria\nCasa\nDescrição\nEndereço: RUA A"
    def ler(t):
        return pracas(quadro_do_texto(pagina.format(t)))
    assert ler("Data\n22/12/2026 11:00\nR$ 1.213.856,95") == [{"n": 1, "data": "2026-12-22T11:00:00", "valor": 1213856.95}]
    assert ler("1º Leilão\n07/12/2026 15:00\nR$ 305.590,97\n2º Leilão\n21/12/2026 15:00\nR$ 291.548,68") == [
        {"n": 1, "data": "2026-12-07T15:00:00", "valor": 305590.97}, {"n": 2, "data": "2026-12-21T15:00:00", "valor": 291548.68}]
    assert ler("Venda Direta\nR$ 2.700.000,00") == [{"n": 1, "data": None, "valor": 2700000.0}]
    assert ler("Venda Direta\nFaça sua proposta\nAvaliação\nR$ 1.455.000,00") == []
    assert "Categoria" in quadro_do_texto(pagina.format("Data"))


def test_baston_bem_movel():
    from scrapers.leiloeiros.baston import bem_movel
    maquina = "Um guincho. O valor total do bem móvel a ser leiloado é de R$ 24.800,00. Localização: Fazenda Pântano"
    assert bem_movel("Guincho Hidráulico BAS 2.0 Sollus ano 2022", maquina)
    assert not bem_movel("Fazenda Pântano, 10 hectares", maquina)              # o título é de imóvel
    assert not bem_movel("Bens imóveis em São Paulo/SP", "Os bens imóveis penhorados")
    assert not bem_movel("Lote 1", "O bem imóvel a ser leiloado")


if __name__ == "__main__":
    for nome, f in list(globals().items()):
        if nome.startswith("test_"):
            f()
            print("ok", nome)
