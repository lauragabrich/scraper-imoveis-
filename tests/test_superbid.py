"""
Testes do leitor das lojas Superbid sem rede (oferta real de 09/12/2026 da Adelane Pedrozo Leilões,
encurtada: um item de offer-query.superbid.net/offers).

    python -m tests.test_superbid
"""
import re
import sys

sys.path.insert(0, ".")
from scrapers.leiloeiros.comum import COLUNAS
from scrapers.leiloeiros.superbid import linha_da_oferta, oferta_aberta

SITE = {"dominio": "adelanepedrozoleiloes.com.br", "origin": "https://www.adelanepedrozoleiloes.com.br",
        "leiloeiros": "ADELANE PEDROZO FERREIRA", "estados": "SERGIPE"}

OFERTA = {'id': 5107464,
 'lotNumber': 6,
 'visits': 292,
 'totalBids': 0,
 'endDate': '2026-12-11 08:31:30',
 'statusId': 1,
 'price': 780000,
 'offerStatus': {'statusCode': 1,
                 'removed': False,
                 'stabbed': False,
                 'subjudice': False,
                 'closedToBids': False,
                 'wantToKnowThePrice': False,
                 'giveYourBid': True,
                 'makeYourProposal': False,
                 'sold': False,
                 'reserved': False,
                 'available': False,
                 'closed': False},
 'offerDetail': {'id': 5107464,
                 'initialBidValue': 780000,
                 'initialBidValueFormatted': 'R$ 780.000,00',
                 'currentMinBid': 780000,
                 'currentMinBidFormatted': 'R$ 780.000,00',
                 'currentMaxBid': 780000,
                 'currentMaxBidFormatted': 'R$ 780.000,00',
                 'releaseValue': 0,
                 'releaseValueFormatted': 'R$ 0,00',
                 'reservedPrice': 1300000,
                 'reservedPriceFormatted': 'R$ 1.300.000,00'},
 'currentBidIncrement': {'currentBidIncrement': 5000, 'currentBidIncrementFormatted': 'R$ 5.000,00'},
 'offerDescription': {'offerDescription': 'Imóvel com terreno de 1.300 m² <p>Imóvel com terreno de 1.300 m² e '
                                          'edificações, Rua Samuel Passos Cavalcante, 621, Rosa Elze, São '
                                          'Cristóvão/SE (Matrícula 6340). </p><p>OBS: Os lances serão '
                                          'avaliados.</p> TRIBUNAL REGIONAL DO TRABALHO DA 20ª REGIÃO '
                                          '0001540-89.2017.5.20.0007'},
 'seller': {'name': 'TRIBUNAL REGIONAL DO TRABALHO DA 20A.REGIAO'},
 'commercialCondition': {'auctioneerCommissionPercent': None,
                         'minAdvanceRate': None,
                         'maxInstallments': None,
                         'allowsCreditCard': False,
                         'scheduleType': None,
                         'allowCreditCardCommission': False,
                         'allowCreditCardTotalValue': False,
                         'transactionLimit': None},
 'product': {'productId': 3870782,
             'shortDesc': 'Imóvel com terreno de 1.300 m²',
             'galleryJson': [{'link': 'https://ms.sbwebservices.net/photos/bdf99525-cc41-42d2-a906-b384b5da65a7.jpg'}],
             'detailedDescription': '<p>Imóvel com terreno de 1.300 m² e edificações, Rua Samuel Passos '
                                    'Cavalcante, 621, Rosa Elze, São Cristóvão/SE (Matrícula 6340). </p><p>OBS: '
                                    'Os lances serão avaliados.</p>',
             'subCategory': {'description': 'Terrenos Urbanos', 'category': {'description': 'Terrenos e Lotes'}},
             'location': {'displayOnMap': False,
                          'city': 'São Cristóvão - SE',
                          'state': 'Sergipe',
                          'country': 'Brasil',
                          'locationGeo': {'lat': -11.012236, 'lon': -37.205934}},
             'productType': {'id': 13, 'description': 'Imóveis'},
             'judicial': {'processNumber': '0001540-89.2017.5.20.0007',
                          'processYear': '2017',
                          'foro': 'Tribunal Regional do Trabalho da 20ª Região',
                          'district': 'Aracaju/SE',
                          'vara': '54 Hasta Publica Unificada'}},
 'auction': {'id': 799068,
             'desc': 'TRIBUNAL REGIONAL DO TRABALHO DA 20ª REGIÃO',
             'modalityDesc': 'Leilão',
             'endDate': '2026-12-11 08:30:00',
             'subMarketplaces': [{'subMarketplaceId': 3, 'subMarketplaceDesc': 'Judicial'}],
             'judicialPraca': 0,
             'judicialPracaDescription': 'Praça Única'}}


def test_linha():
    r = linha_da_oferta(OFERTA, SITE)
    assert set(r) == set(COLUNAS)
    assert r["lote_id"] == str(OFERTA["id"]) and r["url_lote"].endswith(f"-{OFERTA['id']}")
    assert r["url_lote"].startswith("https://www.adelanepedrozoleiloes.com.br/oferta/")
    assert r["judicial"] is True and r["processo"] == "0001540-89.2017.5.20.0007"
    assert r["vara"] == "54 Hasta Publica Unificada" and r["comarca"] == "Aracaju/SE"
    assert r["data_encerramento"] == OFERTA["endDate"].replace(" ", "T") and r["praca_atual"] == 1
    assert r["lance_inicial_atual"] == 780000 and r["incremento"] > 0
    assert r["valor_avaliacao"] == 1300000          # offerDetail.reservedPrice (lance = 60%)
    assert r["uf"] == "SE" and r["latitude"] and r["qtd_fotos"] >= 1
    assert r["tipo_imovel"] and r["comitente"] is None


def test_aberta():
    assert oferta_aberta(OFERTA, hoje="2026-12-09T12:00:00")
    assert not oferta_aberta(OFERTA, hoje="2027-12-09T12:00:00")
    fechada = dict(OFERTA, offerStatus=dict(OFERTA["offerStatus"], sold=True))
    assert not oferta_aberta(fechada, hoje="2026-12-09T12:00:00")


def test_quadro_do_imovel():
    import copy
    o = copy.deepcopy(OFERTA)
    o["product"]["template"] = {"groups": [
        {"id": "caracteristicas", "properties": [
            {"id": "areatotal", "value": "208.78"}, {"id": "areadoterreno", "value": "548.04"},
            {"id": "situacao", "value": "ocupado"}, {"id": "quartos", "value": "3"},
            {"id": "numerodocontribuinte", "value": "Cadastrado sobre o contribuinte nº 1-0010-001-070"},
            {"id": "valortotaldosdebitos", "value": "267240.93"},
            {"id": "condicoesdepagamento", "value": "À vista ou 30 parcelas"}]}]}
    r = linha_da_oferta(o, SITE)
    assert r["area_total"] == 208.78 and r["area_terreno"] == 548.04 and r["quartos"] == 3
    assert r["ocupado"] is True and r["inscricao_iptu"] == "1-0010-001-070" and r["valor_debitos"] == 267240.93
    assert r["condicoes_pagamento"].endswith("30 parcelas") and r["aceita_parcelamento"] is True


def test_marketplace_e_sold():
    """superbid.net e sold.superbid.net: cada oferta fica com um site só (lojas como no HAR de 20/12/2026)."""
    import copy
    from scrapers.leiloeiros import superbid
    def oferta(i, *lojas):
        o = copy.deepcopy(OFERTA)
        o.update(id=i, endDate="2099-01-01 10:00:00", stores=[{"id": x} for x in lojas], store={"id": lojas[0]})
        return o
    ofertas = [oferta(1, 1161), oferta(2, 1161, 2141), oferta(3, 777), oferta(4, 2141), oferta(5, 888)]
    pedidos = []

    class Sessao:
        def json(self, url, params=None, tentativas=4):
            pedidos.append(params["filter"])
            loja = re.search(r"stores\.id:\[(\d+)\]", params["filter"])
            return {"total": 5, "offers": [o for o in ofertas if not loja or int(loja.group(1)) in [x["id"] for x in o["stores"]]]}
    velhos = superbid.Sessao, superbid.config_do_site, superbid.time.sleep, superbid.SITES_PLATAFORMA
    superbid.Sessao, superbid.time.sleep = Sessao, lambda s: None
    superbid.config_do_site = lambda origin, sessao=None: {"storeId": {"https://www.rmoyses.com.br": 2141}.get(origin, 999)}
    superbid.SITES_PLATAFORMA = type("P", (), {"__fspath__": lambda self: "x"})()
    import io
    lista = "dominio,origin,leiloeiros,estados,plataforma_pista\nrmoyses.com.br,https://www.rmoyses.com.br,,,\nsold.superbid.net,https://sold.superbid.net,,,\n"
    abrir, superbid.open = open, lambda *a, **k: io.StringIO(lista)
    try:
        c = superbid.SuperbidColetor.__new__(superbid.SuperbidColetor)
        c.incluir_encerrados, c.escopo, c._lojas = False, "abertos", None
        sold = [r["lote_id"] for r in c.coletar_site({"dominio": "sold.superbid.net", "origin": "https://sold.superbid.net"})]
        geral = [r["lote_id"] for r in c.coletar_site({"dominio": "superbid.net", "origin": "https://www.superbid.net"})]
    finally:
        superbid.Sessao, superbid.config_do_site, superbid.time.sleep, superbid.SITES_PLATAFORMA = velhos
        del superbid.open
    assert sold == ["1"]                      # a 2 é também do RMoysés: fica com ele
    assert geral == ["3", "5"]                # sem SOLD e sem lojas com site próprio
    assert pedidos[0] == "stores.id:[1161];product.productType.description:imoveis;"
    assert pedidos[1] == "product.productType.description:imoveis;"


if __name__ == "__main__":
    for nome, fn in list(globals().items()):
        if nome.startswith("test_"):
            fn()
            print("ok", nome)
