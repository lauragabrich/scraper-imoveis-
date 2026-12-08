"""
Testes do leitor da "Sua Plataforma de Leilão" sem rede (lote real de 08/12/2026, encurtado).

    python -m tests.test_suaplataforma
"""
import json
import sys

sys.path.insert(0, ".")
from scrapers.leiloeiros.comum import COLUNAS
from scrapers.leiloeiros.suaplataforma import documentos, eh_imovel, linha_do_lote, lote_aberto

LOTE = json.loads("""{"ID_Leilao": 5334, "ID_Leiloes_Lote": 8185, "Leilao": "Apartamento em Jacarepaguá no Rio de Janeiro/RJ",
"CodLeilao": "04241", "Lote": "Apartamento em Jacarepaguá no Rio de Janeiro/RJ", "LoteNumero": "001",
"URLlote": "lote/apartamento-em-jacarepagua-no-rio-de-janeiro-rj/8185/",
"URLleilao": "leilao/apartamento-em-jacarepagua-no-rio-de-janeiro-rj/5334/", "LabelModalidade": "Judicial",
"ID_Leiloes_Status": 1, "ValorAvaliacao": 337768.75, "IconeCategoria": "Apartamentos", "Categoria": "Residenciais",
"Visitas": 6013, "Comitente": "TRIBUNAL DE JUSTIÇA DE SÃO PAULO", "Comissao": 5.0, "Lote_CEP": "21320-040",
"Lote_Endereco": "Rua Capitão Menezes", "Lote_Numero": "330", "Lote_Bairro": "Praça Seca", "PracaAtual": 2,
"Coordenadas": "-22.89379367012682, -43.34447488650697", "Cidade": "Rio de Janeiro", "UF": "RJ",
"Fotos": [{"ID_Leiloes_Foto": 48071, "LabelFoto": "", "Foto": "294a8be0.jpg"}],
"CFGForms": [{"ID_CFGForm": 1, "Label": "Processo", "Value": "0026727-37.2018.8.19.0203"}],
"Lances": 0, "IsEncerrado": false,
"GetLoteRealTime": [{"ValorAvaliacao": 340604.3493128951, "ValorIncremento": 2000.0, "PracaAtual": 2,
  "StatusLeilao": "Online", "Lote_SubStatus_Label": "Aberto para lance", "ID_Leiloes_Lotes_SubStatus": 1,
  "StatusLote": "Online Segunda Praça", "DataTermino": "2026-12-09T15:00:00",
  "Vencedor": {"Valor": 0, "DataHora": "0001-01-01T00:00:00"},
  "DataHoraEncerramentoPrimeiraPraca": "2026-11-16T15:00:00", "DataHoraEncerramentoSegundaPraca": "2026-12-09T15:00:00",
  "DataHoraEncerramentoTerceiraPraca": "1900-01-01T00:00:00", "ValorMinimoLancePrimeiraPraca": 340604.35,
  "ValorMinimoLanceSegundaPraca": 170302.17, "ValorMinimoLanceTerceiraPraca": 34060.43, "IsLanceParcelado": 0}]}""")
SITE = {"dominio": "destakleiloes.com.br", "origin": "https://www.destakleiloes.com.br", "leiloeiros": "X", "estados": "SP"}
DESCRICAO = ("<p>Apartamento na Rua Capit&atilde;o Menezes, n&ordm; 330.</p><p>Unidade 301 com &aacute;rea total "
             "de 105m&sup2;, 2 quartos e 1 vaga.</p>")
PAGINA = ('<h3>Documentos</h3> Matr&#xED;cula <svg><path d="x"/></svg> Visualizar '
          '<a href="https://www.destakleiloes.com.br/previewlote/5334/8185/a.pdf">ver</a>'
          '<a href="https://www.destakleiloes.com.br/downloadlote/5334/8185/a.pdf">baixar</a>'
          ' Edital do Leil&atilde;o <svg></svg> Visualizar '
          '<a href="https://www.destakleiloes.com.br/downloadlote/5334/8185/b.pdf">baixar</a>'
          ' Laudo de avalia&ccedil;&atilde;o Visualizar <a href="downloadlote/5334/8185/c.pdf">baixar</a>')


def test_eh_imovel():
    assert eh_imovel(LOTE)
    assert eh_imovel({"Categoria": "IMÓVEIS", "IconeCategoria": "svg-residenciais", "Lote": "Casa"})
    assert eh_imovel({"Categoria": "Diversos", "IconeCategoria": "Outros", "Lote": "APARTAMENTO EM BRUSQUE/SC"})
    assert not eh_imovel({"Categoria": "Diversos", "IconeCategoria": "Outros", "Lote": "FIAT/UNO CS 1990"})
    assert not eh_imovel({"Categoria": "Industriais", "IconeCategoria": "Equipamentos", "Lote": "Galpão de máquinas"})
    assert not eh_imovel({"Categoria": "Órgãos Públicos/Entidades", "IconeCategoria": "svg-veiculos",
                          "Lote": "VEÍCULO - CASA DE MÁQUINAS"})
    assert not eh_imovel({"Categoria": "DIVERSOS", "IconeCategoria": "diversos", "Lote": "50 cadeiras"})


def test_documentos():
    d = documentos(PAGINA, "https://www.destakleiloes.com.br")
    assert d["url_matricula"] == "https://www.destakleiloes.com.br/downloadlote/5334/8185/a.pdf"
    assert d["url_edital"] == "https://www.destakleiloes.com.br/downloadlote/5334/8185/b.pdf"
    assert d["outros_documentos"] == "https://www.destakleiloes.com.br/downloadlote/5334/8185/c.pdf"
    assert documentos("", "https://x") == {"url_edital": None, "url_matricula": None, "outros_documentos": None}


def test_linha_do_lote():
    l = linha_do_lote(LOTE, SITE, DESCRICAO, documentos(PAGINA, SITE["origin"]))
    assert set(l) == set(COLUNAS)
    assert l["url_lote"] == "https://www.destakleiloes.com.br/lote/apartamento-em-jacarepagua-no-rio-de-janeiro-rj/8185/"
    assert l["modalidade"] == "Judicial" and l["judicial"] is True and l["venda_direta"] is False
    assert l["lance_inicial_1"] == 340604.35 and l["lance_inicial_2"] == 170302.17
    assert l["lance_inicial_3"] is None                           # 3ª praça sem data (1900) não existe
    assert l["lance_inicial_atual"] == 170302.17 and l["praca_atual"] == 2
    assert l["data_3_praca"] is None and l["data_encerramento"] == "2026-12-09T15:00:00"
    assert l["maior_lance"] is None                                # vencedor com valor 0 = sem lance
    assert abs(l["latitude"] + 22.8938) < 0.001 and abs(l["longitude"] + 43.3445) < 0.001
    assert l["processo"] == "0026727-37.2018.8.19.0203"
    assert l["fotos"] == "https://www.destakleiloes.com.br/imagens/1300x1300/294a8be0.jpg"
    assert "Capitão" in l["descricao"] and "<p>" not in l["descricao"]
    assert l["area_total_texto"] == 105 and l["quartos_texto"] == 2 and l["vagas_texto"] == 1
    assert l["url_matricula"].endswith("a.pdf")


def test_lote_aberto():
    assert lote_aberto(LOTE)
    rt = dict(LOTE["GetLoteRealTime"][0], Lote_SubStatus_Label="Arrematado", StatusLote="Arrematado")
    assert not lote_aberto(dict(LOTE, GetLoteRealTime=[rt]))
    assert not lote_aberto(dict(LOTE, IsEncerrado=True))
    assert not lote_aberto(dict(LOTE, ID_Leiloes_Status=7))


if __name__ == "__main__":
    for nome, f in list(globals().items()):
        if nome.startswith("test_"):
            f()
            print("ok", nome)
