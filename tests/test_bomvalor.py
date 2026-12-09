"""
Testes do leitor do Mercado Bomvalor sem rede (lote judicial real de 09/12/2026, encurtado: o objeto
"lote" de sharedData na página do lote).

    python -m tests.test_bomvalor
"""
import json
import sys

sys.path.insert(0, ".")
from scrapers.leiloeiros.bomvalor import dados_do_lote, linha_do_lote, lote_aberto
from scrapers.leiloeiros.comum import COLUNAS

SITE = {"dominio": "mercado.bomvalor.com.br", "origin": "https://mercado.bomvalor.com.br",
        "leiloeiros": "", "estados": ""}
URL = "https://mercado.bomvalor.com.br/imoveis/casa/casa-em-santiago-com-113-2850m-imovellocalizado-na-av-141205"

LOTE = {'id': 141205,
 'leilao_id': 42259,
 'nu_lote': '1',
 'nm_titulo': 'Casa em Santiago\xa0 com 113,2850m². Imóvellocalizado na Av',
 'nm_descricao': 'Casa em Santiago\xa0 com 113,2850m². Imóvel\n'
                 'localizado na Av. Aparício Mariense nº 1616, Bairro Guabiroba, Santiago - RS, registrado na\n'
                 'MATRÍCULA Nº 40.121 <div>\xa0Um terreno consistente do Lote 01, situado nesta cidade, na '
                 'Avenida Aparício\n'
                 'Mariense, lado par, distante sessenta e nove metros (69,00m) da esquina com a rua José\n'
                 'Chequim, no quarteirão formado pela Avenida Aparício Mariense e ruas Luiz Durgante, Laurinda\n'
                 'da Costa e José Chequim, com as seguintes medidas e confrontações: Pela frente, a nordeste,\n'
                 'em treze metros (13,00m), com a Avenida Aparício Mariense; pelo lado direito, a noroeste,\n'
                 'partindo da frente segue em direção aos fundos a sudoeste, em quarenta metros (40,00m), aí faz\n'
                 'um leve ângulo e segue em direção oes-sudoeste em trinta metros (30,00m), aí faz um novo\n'
                 'ângulo e segue em direção oes-noroeste, em nove metros e noventa centímetros (9,90m), tudo\n'
                 'com Alfeu Ferreira de Souza',
 'bn_aceitelanceparceladolote': True,
 'nu_comissaoarrematantelote': '5.00',
 'nu_limiteparcelaslote': '30',
 'statuslote_id': 1,
 'vl_incremento': '1000.00',
 'vl_lanceinicial': '400000.00',
 'nu_visitas': 93,
 'nm_statuslote': 'Em Pregão',
 'maior_lance': None,
 'nu_total_lance': '0',
 'categoria': {'id_categoria': 26, 'nm_categoria': 'Casa', 'nm_slug_categoria': 'casa'},
 'anexos': [{'id': 713313,
             'nm': 'Edital',
             'nm_url': 'https://d3r4ngrkezrhn6.cloudfront.net/public/exclusivomartinsleiloes/anexo/1796667762.pdf',
             'nm_cartoriocomprovapayload': None,
             'url_entry_notary': None}],
 'rede': {'nm_redealias': 'Martins Leilões', 'nm_rededescricao': 'Martins Leilões'},
 'vistoria': {'localizacao': {'nm_estado': 'RS',
                              'nm_endereco': 'Av. Aparício Mariense',
                              'nm_cidade': 'Santiago',
                              'nm_bairro': None,
                              'pt_coordenadas': {'lat': '0', 'lon': '0'}},
              'imovel': {'imovel_id': 52872,
                         'nu_areatotal': '0',
                         'bn_ocupado': True,
                         'campos_adicionais': [{'id': 2,
                                                'nm': 'nu_area_total',
                                                'nm_label': 'Área Total',
                                                'nm_tipo': 'float',
                                                'nu_ordem': 10,
                                                'parent_id': None,
                                                'formularioxcamposadicionais_id': None,
                                                'nm_value': None},
                                               {'id': 3,
                                                'nm': 'nu_area_privativa',
                                                'nm_label': 'Área Privativa',
                                                'nm_tipo': 'float',
                                                'nu_ordem': 20,
                                                'parent_id': None,
                                                'formularioxcamposadicionais_id': None,
                                                'nm_value': None}]}},
 'leilao': {'id': 42259,
            'dt': '2027-02-03',
            'nu_leilao': '42061',
            'nm_titulo': 'Casa em Santiago',
            'nm_slug': 'casa-em-santiago',
            'nm_statusmontagem': 'Aberto para lances',
            'nm_statustipoleilao': 'Multiplas Praças',
            'nm_statusleilao': 'Leilão Tribunal de Justiça',
            'nm_segmento_rede': 'bomvalorjudicial',
            'dt_segundoleilao': '2027-02-10T11:00:00-03:00',
            'dt_encerramento': '2027-02-03',
            'bn_vendadireta': 0},
 'judicial': None,
 'fotos': ['https://d3r4ngrkezrhn6.cloudfront.net/public/exclusivomartinsleiloes/fotos/imoveis/640x480/casa_santiago-667515-1.jpg'],
 'pracas': [{'lote_id': 141205,
             'nu_praca': 1,
             'nm_praca': '1ª Praça',
             'dt': '2027-02-03',
             'dt_encerramento_display': 'qua., 03 de fev. de 2027, 11:00',
             'statusmontagem_id': 3,
             'statuslote_id': 1,
             'bn_vendadireta': False,
             'bn_envioproposta': False,
             'bn_aceitalanceprevio': False,
             'nm_slug': 'imoveis/casa/casa-em-santiago-com-113-2850m-imovellocalizado-na-av-141205',
             'vl_lanceinicial': '400000',
             'vl_entrada': '100000',
             'vl_parcelas': '10000',
             'vl_ultimolance': None,
             'statuspracaatual_id': 1,
             'em_pregao': True,
             'status': 'status-lote-aberto-lances'},
            {'lote_id': 141206,
             'nu_praca': 2,
             'nm_praca': '2ª Praça',
             'dt': '2027-02-10',
             'dt_encerramento_display': 'qua., 10 de fev. de 2027, 11:00',
             'statusmontagem_id': 3,
             'statuslote_id': 1,
             'bn_vendadireta': False,
             'bn_envioproposta': False,
             'bn_aceitalanceprevio': False,
             'nm_slug': 'imoveis/casa/casa-em-santiago-com-113-2850m-imovellocalizado-na-av-141206',
             'vl_lanceinicial': '200000',
             'vl_entrada': '50000',
             'vl_parcelas': '5000',
             'vl_ultimolance': None,
             'statuspracaatual_id': 1,
             'em_pregao': False,
             'status': 'aguardando-abertura'}]}

PAGINA = ('<script> sharedData = { userId: null, loteId: 141205,\n lote: ' + json.dumps(LOTE, ensure_ascii=False)
          + ',\n now: "2026-12-09" }</script>')


def test_pagina():
    assert dados_do_lote(PAGINA)["id"] == 141205
    assert dados_do_lote("<html>sem dados</html>") == {}


def test_linha():
    r = linha_do_lote(dados_do_lote(PAGINA), SITE, URL, hoje="2026-12-09T12:00:00")
    assert set(r) == set(COLUNAS)
    assert r["lote_id"] == "141205" and r["leilao_id"] == "42259" and r["url_lote"] == URL
    assert r["tipo_imovel"] == "Casa" and (r["cidade"], r["uf"]) == ("Santiago", "RS")
    assert r["judicial"] is True and r["venda_direta"] is False
    assert r["data_1_praca"] == "2027-02-03T11:00:00" and r["data_2_praca"] == "2027-02-10T11:00:00"
    assert (r["lance_inicial_1"], r["lance_inicial_2"], r["lance_inicial_atual"]) == (400000, 200000, 400000)
    assert r["comissao_pct"] == 5 and r["parcelas_max"] == 30 and r["aceita_parcelamento"] is True
    assert r["latitude"] is None                       # coordenada "0" = sem coordenada
    assert r["ocupado"] is True and r["matricula_texto"] == "40121"
    assert r["url_edital"] and r["url_edital"].endswith(".pdf")


def test_aberto():
    r = linha_do_lote(dados_do_lote(PAGINA), SITE, URL, hoje="2026-12-09T12:00:00")
    assert lote_aberto(r, hoje="2026-12-09")
    assert not lote_aberto(r, hoje="2027-03-01")
    assert not lote_aberto(dict(r, status_lote="Vendido"), hoje="2026-12-09")


if __name__ == "__main__":
    for nome, fn in list(globals().items()):
        if nome.startswith("test_"):
            fn()
            print("ok", nome)
