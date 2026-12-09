"""
Testes do leitor dos sites Asta sem rede (lote real da Krobel Leilões de 09/12/2026, encurtado:
respostas de /app/lotes, /app/pregao/lote e /app/pregao/init).

    python -m tests.test_asta
"""
import sys

sys.path.insert(0, ".")
from scrapers.leiloeiros.asta import _data, anexos, linha_do_lote, lote_aberto
from scrapers.leiloeiros.comum import COLUNAS

SITE = {"dominio": "krobelleiloes.com.br", "origin": "https://www.krobelleiloes.com.br",
        "leiloeiros": "ANA LUCIA KROBEL", "estados": "SANTA CATARINA"}

ITEM = {'valor': 2126924,
 'avaliacao': 2100000,
 'nome': 'Casa de alvenaria em Barra Velha/SC',
 'local': 'Barra Velha - SC',
 'leilao': '6aee4ced81d703fc02090c54',
 'id': '6aee4d7f980d1f3d14c6f3dc',
 'lote': '01',
 'status': 'Aberto',
 'praca': 1,
 'data': '2026-12-11T17:30:00.000Z',
 'vara': '3ª VARA CÍVEL DA COMARCA DE BALNEÁRIO CAMBORIÚ SC',
 'origem': 'Estadual',
 'image': '',
 'inicial': '2026-12-01T11:00:00.000Z',
 'url': 'https://krobelleiloes.com.br/pregao/6aee4ced81d703fc02090c54/6aee4d7f980d1f3d14c6f3dc'}

LOTE = {'datas': {'entrada': '2026-11-06T21:57:49.819Z',
           'avaliacao': '2026-05-18T03:00:00.000Z',
           'destake': '2026-12-08T19:56:42.869Z',
           'correcao': None,
           'leilao': '2026-12-11T17:30:00.000Z',
           'pregao': None,
           'encerrado': None,
           'start': None,
           'inicial': '2026-12-01T11:00:00.000Z',
           'saida': None},
 'v': {'avaliacao': 2100000,
       'corrigido': 2126924,
       'incremento': 10000,
       'comissao': 5,
       'calculo': 50,
       'primeira': 2126924,
       'segunda': 1063462,
       'terceira': 0,
       'quarta': 0,
       'vendadir': 0,
       'inicio': 0,
       'diaria': 0,
       'custas': 0,
       'qtdade': 1,
       'reserva': 0,
       'aprazo': True},
 'p': {'processo': '5000069-98.2014.8.24.0005',
       'vara_id': '68952ec7c681a247344457ed',
       'vara': '3ª VARA CÍVEL DA COMARCA DE BALNEÁRIO CAMBORIÚ SC',
       'svara': '',
       'tipo': 'Cumprimento de Sentença',
       'juiz': 'LUIZ CARLOS CITTADIN DA SILVA',
       'titulo': 'Juiz de Direito',
       'falencia': False,
       'vdireta': 0,
       'titcre': 'Exequente',
       'credor': 'OSMAR NUNES JÚNIOR',
       'titdev': 'Executado',
       'devedor': 'ELIANAI ALVES CORDEIRO &amp; CIA LTDA'},
 'q': {'msg': ''},
 'd': {'nome': '',
       'snome': '',
       'cep': '',
       'uf': 'SC',
       'cidade': 'Barra Velha',
       'bairro': '',
       'endereco': 'Rua Ernesto Krause, nº 29, Centro, Barra Velha/SC, CEP 88390-000',
       'contato': '',
       'visita': '',
       'retirada': '',
       'lat': 0,
       'lng': 0,
       'gmap': ''},
 'w': {'id': '',
       'nome': '',
       'snome': '',
       'devedor': '',
       'cep': '',
       'uf': '',
       'cidade': '',
       'bairro': '',
       'endereco': '',
       'contato': '',
       'rf': ''},
 '_id': '6aee4d7f980d1f3d14c6f3dc',
 'visitas': 3765,
 'status': 'Aberto',
 'lote': '01',
 'nome': 'Casa de alvenaria em Barra Velha/SC',
 'detalhada': '<p style="text-align: justify;">Imóvel: Um terreno situado na zona urbana da cidade e comarca de '
              'Barra Velha/SC, do desmembramento de área maior, medindo 15,00m ao Norte, no prolongamento da Rua '
              'Ernesto Krause (antigo prolongamento da Rua Paraná); 15,00m ao Sul, estremando com terras de Egon '
              'Ravache ou sucessores (atualmente Edifício Clariça); 25,00m ao Leste, estremando com terras de '
              'Jeferson Eliomar Dagnoni; e 25,00m ao Oeste, estremando com o Edifício Lagoa; contendo a área '
              'total de 375,00 m². Inscrição Imobiliária Municipal nº 01.01.060.0073.001 '
              '(AV.12-1.269).<br>BENFEITORIA: Sobre o referido terreno encontra-se construída uma casa de '
              'alvenaria, tipo sobrado, com área construída aproxima</p>',
 'motivo': '',
 'sucata': False,
 'countdown': 180,
 'anexos': [{'arquivo': 'chrome_s2uf2yzi4k-1794508913000.png',
             'private': False,
             'ilustra': False,
             'path': 'anexos/krobel/6aee4ced81d703fc02090c54/6aee4d7f980d1f3d14c6f3dc/',
             'url': 'https://objectstorage.sa-saopaulo-1.oraclecloud.com/n/grlkbn1ggqso/b/astavero/o/anexos/krobel/6aee4ced81d703fc02090c54/6aee4d7f980d1f3d14c6f3dc/chrome_s2uf2yzi4k-1794508913000.png',
             'type': 'image/jpeg',
             'size': 0.0764303207397461,
             '_id': '6af6087239951350f3ae4ccb'}],
 'l': []}

LEILAO = {'datas': {'d': '2026-12-11T17:30:00.000Z',
           'inicio': '2026-12-01T11:00:00.000Z',
           'd1': '2026-12-11T17:30:00.000Z',
           'd2': '2026-12-15T17:30:00.000Z',
           'd3': None,
           'd4': None,
           'd5': None},
 '_id': '6aee4ced81d703fc02090c54',
 'praca': 1,
 'origem': 'Estadual',
 'pregao': 'Online',
 'status': 'Aberto',
 'privado': False,
 'vara': '3ª VARA CÍVEL DA COMARCA DE BALNEÁRIO CAMBORIÚ SC',
 'linklive': '',
 'local': 'Leilão online pela plataforma da Leiloeira: www.krobelleiloes.com.br',
 'gmap': '',
 'pix': '',
 'pagto': '',
 'anexos': [{'arquivo': 'edital_leilao_50000699820148240005-1794459780000.pdf',
             'private': False,
             'path': 'anexos/krobel/6aee4ced81d703fc02090c54/6aee4ced81d703fc02090c54/',
             'url': 'https://objectstorage.sa-saopaulo-1.oraclecloud.com/n/grlkbn1ggqso/b/astavero/o/anexos/krobel/6aee4ced81d703fc02090c54/6aee4ced81d703fc02090c54/edital_leilao_50000699820148240005-1794459780000.pdf',
             'type': 'application/pdf',
             'size': 0.12421703338623047,
             '_id': '6af548a827fba23ee0b32dfc'}]}


def test_linha():
    r = linha_do_lote(ITEM, LOTE, LEILAO, SITE, tipo="Casa", hoje="2026-12-09T12:00:00")
    assert set(r) == set(COLUNAS)
    assert r["url_lote"] == ITEM["url"] and r["leilao_id"] == "6aee4ced81d703fc02090c54"
    assert r["titulo"] == "Casa de alvenaria em Barra Velha/SC" and r["tipo_imovel"] == "Casa"
    assert (r["cidade"], r["uf"]) == ("Barra Velha", "SC") and "Rua Ernesto Krause" in r["endereco"]
    assert r["valor_avaliacao"] == 2100000 and r["lance_inicial_1"] == 2126924 and r["lance_inicial_2"] == 1063462
    assert r["data_1_praca"] == "2026-12-11T14:30:00" and r["data_2_praca"] == "2026-12-15T14:30:00"   # UTC-3
    assert r["praca_atual"] == 1 and r["lance_inicial_atual"] == 2126924
    assert r["comissao_pct"] == 5 and r["incremento"] == 10000
    assert r["processo"] == "5000069-98.2014.8.24.0005"
    assert r["vara"] == "3ª VARA CÍVEL DA COMARCA DE BALNEÁRIO CAMBORIÚ SC" and r["comitente"] is None
    assert r["exequente"] == "OSMAR NUNES JÚNIOR" and r["executado"] == "ELIANAI ALVES CORDEIRO & CIA LTDA"
    assert r["judicial"] is True and r["venda_direta"] is False and r["modalidade"] == "Judicial"
    assert r["qtd_fotos"] == 1 and r["url_edital"].endswith(".pdf")
    assert r["area_total_texto"] == 375.0


def test_datas_anexos_aberto():
    assert _data("2026-12-11T17:30:00.000Z") == "2026-12-11T14:30:00" and _data(None) is None
    a = anexos([{"arquivo": "matricula_123.pdf", "url": "m", "type": "application/pdf"},
               {"arquivo": "foto.jpg", "url": "f", "type": "image/jpeg"},
               {"arquivo": "laudo.pdf", "url": "x", "private": True}])
    assert a["url_matricula"] == ["m"] and a["fotos"] == ["f"] and a["outros_documentos"] == []
    r = linha_do_lote(ITEM, LOTE, LEILAO, SITE, hoje="2026-12-09T12:00:00")
    assert lote_aberto(r, hoje="2026-12-09T12:00:00")
    assert not lote_aberto(r, hoje="2026-12-20T00:00:00")                      # 2ª praça já passou
    assert not lote_aberto(dict(r, status_lote="Retirado"), hoje="2026-12-09T12:00:00")
    assert lote_aberto(dict(r, venda_direta=True), hoje="2027-06-01T00:00:00")


if __name__ == "__main__":
    for nome, fn in list(globals().items()):
        if nome.startswith("test_"):
            fn()
            print("ok", nome)
