"""
Testes, sem rede, dos leitores de sites que usam a chave pública que mandam ao navegador: plataforma Ares (Supabase),
Batista Leilões (Firebase), Odarli Canezin (Supabase), LeilãoWeb (Fernanda Freire) e leiloeiro.lel.br (aplicativo, sem
chave). Lotes encurtados dos sites em 16/12/2026. Capital Leilões, Leilão Online e Leilo: trechos das páginas que ela salvou no navegador; Web Leilões: JSON do HAR
gravado por ela em 20/12/2026 (nomes das partes trocados); Sodré Santoro: busca e página do lote do HAR de
20/12/2026, encurtadas (nomes das partes trocados); MGL e Pestana: idem. Molgado e
Prosalém: lotes encerrados, os únicos que havia (as datas foram trocadas para o futuro).

    python -m tests.test_sites_com_chave
"""
import json
import sys

sys.path.insert(0, ".")
from scrapers.leiloeiros import ares, individuais
from scrapers.leiloeiros.comum import COLUNAS, lote_de_teste
from scrapers.leiloeiros import sites_individuais_5
from scrapers.leiloeiros.sites_individuais_5 import batista_ler, firestore, leilaoweb_ler, menegat_ler, odarli_ler

ARES_SITE = {"dominio": "picellileiloes.com.br", "origin": "https://www.picellileiloes.com.br",
             "leiloeiros": "JOEL AUGUSTO PICELLI FILHO", "estados": "MINAS GERAIS"}
ARES_LOTE = {
    "id": "a1", "slug": "apartamento-com-4428m", "lot_number": "12", "status": "aberto",
    "title": "Apartamento com 44,28m² | Vaga de Garagem | Residencial Arnaldo Mazon",
    "description": "<p>Apartamento nº 12, com área privativa de 44,28m², matrícula 12.345 do CRI de Uberlândia.</p>",
    "evaluation_value": 90000, "bid_increment": 500, "commission_percentage": 5, "bid_count": 0,
    "allows_installment": True, "max_installments": 30, "min_installment_percentage": 25,
    "judicial_process_number": "5001234-12.2023.8.13.0702", "judicial_court": "2ª Vara Cível de Uberlândia",
    "categories": {"name": "Imóveis"}, "subcategories": {"name": "Apartamento"},
    "cities": {"name": "Uberlândia"}, "states": {"code": "MG"},
    "lot_phases": [{"phase_order": 1, "start_date": "2026-12-01T13:00:00+00:00", "end_date": "2027-01-08T18:40:00+00:00",
                    "initial_value": 90000},
                   {"phase_order": 2, "start_date": "2027-01-08T18:40:00+00:00", "end_date": "2027-02-04T18:40:00+00:00",
                    "initial_value": 50384}],
    "lot_images": [{"image_url": "https://api.x/2.jpg", "display_order": 2}, {"image_url": "https://api.x/1.jpg", "display_order": 1}],
    "lot_documents": [{"title": "Edital", "document_type": "edital", "file_url": "https://api.x/edital.pdf"},
                      {"title": "Matrícula", "document_type": "matricula", "file_url": "https://api.x/mat.pdf"}],
    "auctions": {"id": "l1", "code": "000043", "slug": "leilao-judicial-tjmg", "title": "Leilão Judicial TJMG",
                 "status": "aberto", "auction_type": "Judicial", "sellers": {"name": "TJMG"}},
}


def test_ares():
    x = ares.linha_do_lote(ARES_LOTE, ARES_SITE)
    assert set(x) == set(COLUNAS)
    assert ares.e_imovel(ARES_LOTE)
    assert x["url_lote"] == "https://www.picellileiloes.com.br/lote/apartamento-com-4428m"
    assert x["url_leilao"] == "https://www.picellileiloes.com.br/leilao/leilao-judicial-tjmg"
    assert x["judicial"] is True and x["modalidade"] == "Judicial"
    assert x["data_1_praca"] == "2027-01-08T15:40:00" and x["data_encerramento"] == "2027-02-04T15:40:00"   # UTC -> Brasília
    assert (x["lance_inicial_1"], x["lance_inicial_2"]) == (90000, 50384)
    assert x["fotos"] == "https://api.x/1.jpg | https://api.x/2.jpg" and x["qtd_fotos"] == 2
    assert x["url_edital"].endswith("edital.pdf") and x["url_matricula"].endswith("mat.pdf")
    assert (x["cidade"], x["uf"], x["vara"], x["comitente"]) == ("Uberlândia", "MG", "2ª Vara Cível de Uberlândia", "TJMG")
    assert x["parcelas_max"] == 30 and x["entrada_min_pct"] == 25
    assert ares.lote_aberto(x, "2027-01-20") and not ares.lote_aberto(x, "2027-02-05")


def test_ares_categoria_e_simulacao():
    assert not ares.e_imovel({"title": "Trator", "categories": {"name": "Máquinas"}})
    assert ares.e_imovel({"title": "Casa com 3 quartos em Lins", "categories": {"name": "Outros"}})
    # o Big Leilão tem leilões ocultos de simulação, que não entram
    assert lote_de_teste("(SIMULADO) Sobrado, Limão, São Paulo/SP")
    assert lote_de_teste("OCULTO - (SIMULADO) 701ª HASTA PUBLICA UNIFICADA TRT 2ª REGIÃO")
    assert not lote_de_teste("Simulação de financiamento disponível")


def _fs(v):
    """Valor comum -> formato do Firestore (o inverso de `firestore`)."""
    if isinstance(v, dict):
        return {"mapValue": {"fields": {k: _fs(x) for k, x in v.items()}}}
    if isinstance(v, list):
        return {"arrayValue": {"values": [_fs(x) for x in v]}}
    if isinstance(v, int):
        return {"integerValue": str(v)}
    return {"nullValue": None} if v is None else {"stringValue": v}


BATISTA_SITE = {"dominio": "batistaleiloes.com.br", "origin": "https://www.batistaleiloes.com.br"}
BATISTA_LOTE = {"id": "ccrT4", "auctionId": "wl6Ry", "number": "1", "status": "scheduled", "category": "Imóveis",
                "title": "Leilão de Imóvel no Residencial Nova Bandeirante em Campinas/SP", "city": "Campinas", "state": "SP",
                "bidCount": 0, "currentBid": None,
                "phases": [{"label": "Segundo leilão", "startsAt": "2027-04-09T20:00:00Z", "endsAt": "2027-05-10T20:00:00Z", "value": 288000},
                           {"label": "Primeiro leilão", "startsAt": "2027-04-05T20:00:00Z", "endsAt": "2027-04-09T20:00:00Z", "value": 480000}]}
BATISTA_LEILAO = {"fields": {k: _fs(v) for k, v in {
    "id": "wl6Ry", "type": "judicial", "status": "scheduled", "title": "Leilão de Imóvel em Campinas",
    "processNumber": "0003092-88.2024.8.26.0084", "sellerOrCourt": "2ª Vara Cível do Foro Regional de Vila Mimosa",
    "commissionPercent": 5, "updatedByEmail": "alguem@exemplo.com",
    "description": "<p><strong>BEM</strong> – UM TERRENO designado por Lote 26 da Quadra F, com área de 275,00m², "
                   "Matrícula 150.557 do 3º CRI de Campinas/SP.</p>",
    "documents": [{"title": "Edital do leilão", "type": "edital", "fileUrl": "https://fb/edital.pdf"},
                  {"title": "Condições Gerais", "type": "condicoes_gerais", "fileUrl": "https://fb/cond.pdf"}],
}.items()}}


def test_batista():
    assert firestore(_fs({"a": [1, "b", None]})) == {"a": [1, "b", None]}
    item = {"titulo": BATISTA_LOTE["title"], "situacao": "scheduled", "_lote": dict(BATISTA_LOTE)}
    x = individuais.ler_lote(BATISTA_SITE, "https://www.batistaleiloes.com.br/lotes/ccrT4", json.dumps(BATISTA_LEILAO), item)
    assert set(x) == set(COLUNAS)
    assert x["url_leilao"] == "https://www.batistaleiloes.com.br/leiloes/wl6Ry"
    assert x["judicial"] is True and x["processo"] == "0003092-88.2024.8.26.0084"
    assert x["vara"] == "2ª Vara Cível do Foro Regional de Vila Mimosa"
    assert (x["data_1_praca"], x["data_2_praca"], x["data_encerramento"]) == \
        ("2027-04-05T17:00:00", "2027-04-09T17:00:00", "2027-05-10T17:00:00")
    assert (x["lance_inicial_1"], x["lance_inicial_2"]) == (480000, 288000)
    assert x["url_edital"] == "https://fb/edital.pdf" and x["outros_documentos"] == "https://fb/cond.pdf"
    assert x["matricula_texto"] == "150557"
    assert "alguem@exemplo.com" not in x["json_original"]          # quem editou a ficha não vai para a base
    assert batista_ler("{}", "u", {"_lote": dict(BATISTA_LOTE)}, "o") is None


ODARLI = {"id": 1, "title": "Apartamento residencial 301", "subtitle": "CONDOMÍNIO EDIFICIO SÃO LUIZ",
          "edital_number": "0000312-86.2022.8.16.0194", "status": "upcoming",
          "description": "Apartamento de número 301, com área útil de 79,00m², situado na Rua Desembargador Westphalen, 339, Centro.",
          "start_date": "2027-01-15T13:00:00+00:00", "end_date": "2027-01-15T17:00:00+00:00",
          "images": ["https://sb/foto.jpg"], "meet_url": "https://meet.google.com/abc",
          "attachments": [{"url": "https://sb/edital.pdf", "name": "EDITAL DE LEILÃO PÚBLICO.pdf"}]}


def test_odarli():
    x = individuais.ler_lote({"dominio": "odarlicanezinleiloes.com.br", "origin": "https://www.odarlicanezinleiloes.com.br"},
                             "https://www.odarlicanezinleiloes.com.br/leilao/1", json.dumps([ODARLI]), {"titulo": ODARLI["title"]})
    assert set(x) == set(COLUNAS)
    assert x["titulo"] == "Apartamento residencial 301 - CONDOMÍNIO EDIFICIO SÃO LUIZ"
    assert x["processo"] == "0000312-86.2022.8.16.0194" and x["judicial"] is True
    assert x["data_1_praca"] == "2027-01-15T10:00:00" and x["data_encerramento"] == "2027-01-15T14:00:00"
    assert x["url_edital"] == "https://sb/edital.pdf" and x["qtd_fotos"] == 1
    assert "meet.google" not in x["json_original"]
    assert odarli_ler("[]", "u", {}, "o") is None


FF_LEILAO = {"id": 125, "nome": "TRIBUNAL DE JUSTIÇA - RJ", "titulo": "Condomínio Residencial Rocha Sobrinho",
             "status": "Aberto", "tipo": "JUDICIAL", "comissao": 5.0, "lanceParcelado": True,
             "configuracaoParcela": {"minimoEntrada": 25, "maximoParcelas": 30},
             "pracas": [{"numeroPraca": 2, "lanceInicial": 87000.0, "dataExecucao": "2026-12-18T18:00:00Z"},
                        {"numeroPraca": 1, "lanceInicial": 174000.0, "dataExecucao": "2026-12-17T18:00:00Z"}]}
FF_LOTE = {"succeeded": True, "data": {
    "loteId": 3, "leilaoId": 125, "numeroLote": 1, "judicial": True,
    "descricao": "Condomínio Residencial Rocha Sobrinho - Casa nº 20, Cubango, Niterói/RJ",
    "descricaoDetalhada": "<p>DESCRIÇÃO DO IMÓVEL: Casa nº 20, com área privativa real de 58,26 m², dois quartos, "
                          "objeto da Matrícula nº 20.666.</p>",
    "status": {"descricao": "Aberto"}, "categoria": {"descricao": "Casas"},
    "valorAvaliacao": 174000.0, "valorIncremento": 1000.0,
    "pracasValorLanceInicial": [{"numeroPraca": 1, "valorLanceInicial": 174000.0}, {"numeroPraca": 2, "valorLanceInicial": 87000.0}],
    "loteJudicial": {"numProcesso": "0015353-79.2017.8.19.0002", "vara": None},
    "local": {"endereco": {"logradouro": "Rua Retiro Saudoso", "numero": "37", "bairro": "Cubango", "cidade": "Niterói",
                           "estado": "RJ", "cep": "24140-170"}},
    "tipoLote": {"descricao": "Desocupado"},
    "campos": [{"loteCampo": {"descricao": "UF"}, "valor": "R$ **********"}],
    "fotos": [{"arquivo": {"url": "https://do/fotos-lotes/a.jpg"}}],
    "anexos": [{"nome": "Edital", "arquivo": {"url": "https://do/docs-lotes/e.pdf"}},
               {"nome": "RGI", "arquivo": {"url": "https://do/docs-lotes/r.pdf"}}]}}


def test_leilaoweb():
    site = {"dominio": "fernandafreireleiloes.com.br", "origin": "https://fernandafreireleiloes.com.br"}
    x = individuais.ler_lote(site, "https://fernandafreireleiloes.com.br/lote/3", json.dumps(FF_LOTE),
                             {"titulo": "Casa", "situacao": "Aberto", "_leilao": dict(FF_LEILAO)})
    assert set(x) == set(COLUNAS)
    assert x["url_leilao"] == "https://fernandafreireleiloes.com.br/lotes/125" and x["judicial"] is True
    assert (x["data_1_praca"], x["data_2_praca"]) == ("2026-12-17T15:00:00", "2026-12-18T15:00:00")
    assert (x["lance_inicial_1"], x["lance_inicial_2"]) == (174000.0, 87000.0)
    assert (x["cidade"], x["uf"], x["bairro"], x["cep"]) == ("Niterói", "RJ", "Cubango", "24140-170")
    assert x["ocupado"] is False and x["comitente"] == "TRIBUNAL DE JUSTIÇA - RJ"
    assert (x["parcelas_max"], x["entrada_min_pct"], x["comissao_pct"]) == (30, 25, 5.0)
    assert x["url_edital"].endswith("e.pdf") and x["url_matricula"].endswith("r.pdf")   # "RGI" é a matrícula
    assert "**********" not in x["json_original"]                                      # campos mascarados ficam fora
    assert leilaoweb_ler("{}", "u", {}, "o") is None


MENEGAT = {"status": True, "item": {
    "id": "14163", "edital": "10219", "numeroProcesso": "5006032-61.2020.8.21.0005",
    "descricao": "BOX nº 42, com área privativa 11,64 m², localizado no EDIFÍCIO RESIDENCIAL STEFÂNIA, sito à "
                 "RUA STEFÂNIA PASQUALLI EDER nº 331, bairro Cidade Alta, Bento Gonçalves.",
    "observacao": "", "data": "2027-02-25", "hora": "16:00", "data2": "2027-03-11", "data3": "", "data4": "",
    "lanceSugerido": "26190.00", "avaliacao": "52380.00", "ultimoLance": None, "tipoEdital": "JUDICIAL ON-LINE",
    "tipoItem": "IMOVEIS", "exequente": "Município de Bento Gonçalves / RS", "executado": "Stefania Ltda",
    "vara": "1ª Vara Cível de Bento Gonçalves", "dhEncerramento": "2027-02-25 16:00",
    "dtExpEdital": "14 de dezembro de 2026.", "linkPdf": "Editais 2026 12 14.pdf", "fotos": ["10219_001.jpg"]}}


def test_menegat():
    site = {"dominio": "leiloeiro.lel.br", "origin": "https://leiloeiro.lel.br"}
    url = "https://leiloeiro.lel.br/app/v1/TLeilao.php?svc=GetItem&id=14163"
    x = individuais.ler_lote(site, url, json.dumps(MENEGAT), {"titulo": MENEGAT["item"]["descricao"]})
    assert set(x) == set(COLUNAS)
    assert x["judicial"] is True and x["processo"] == "5006032-61.2020.8.21.0005"
    assert (x["data_1_praca"], x["data_2_praca"], x["data_encerramento"]) == \
        ("2027-02-25T16:00:00", "2027-03-11T16:00:00", "2027-03-11T16:00:00")
    assert x["valor_avaliacao"] == 52380.0 and x["lance_inicial_atual"] == 26190.0 and x["lance_inicial_1"] is None
    assert x["url_edital"] == "https://leiloeiro.s3-sa-east-1.amazonaws.com/editais/Editais%202026%2012%2014.pdf"
    assert x["fotos"] == "https://leiloeiro.s3-sa-east-1.amazonaws.com/imgEditais/10219_001.jpg"
    assert x["data_publicacao"] == "2026-12-14T00:00:00"
    extra = dict(MENEGAT["item"], tipoEdital="EXTRAJUDICIAL ON-LINE", exequente="Comitente vendedora: Fulana")
    y = menegat_ler(json.dumps({"item": extra}), url, {}, site["origin"])
    assert y["judicial"] is False and y["comitente"] == "Fulana" and y["exequente"] is None
    assert menegat_ler('{"status": true}', url, {}, "o") is None


CAPITAL_INICIAL = """
<a href="/public/detalhe-leilao.xhtml?seq=1606" class="boxLeiloes"><h1>5ª VARA CÍVEL DE BRASÍLIA-DF</h1>
<h2>Online<br />ENCERRADO</h2><span class="descricao">APTO Nº 201</span></a>
<a href="/public/detalhe-leilao.xhtml?seq=1610" class="boxLeiloes"><h1>12ª VARA CÍVEL DE BRASÍLIA-DF</h1>
<h2>Online<br />ABERTO PARA LANCES</h2><span class="descricao">UMA GLEBA</span></a>
<a href="/public/detalhe-leilao.xhtml?seq=1521" class="boxLeiloes"><h1>LEILÃO TESTE PARA INICIANTES</h1>
<h2>Online<br />ABERTO PARA LANCES</h2><span class="descricao">LEILÃO TESTE PARA INICIANTES</span></a>"""
CAPITAL_LEILAO = """<li><img src="https://www.capitalleiloes.com.br/images/galeria/1610/F-1.jpg" alt="x" /></li>
<span class="descricaoDetalhes"><b>1º Data: </b>01/02/2027 <b>Horário: </b>14:00 <b>2º Data: </b>04/02/2027
<b>Horário: </b>14:00 <b>Local: </b>ELETRÔNICO</span>
<tbody id="formDetalheDadosLeilao:tableItemLeilao_data" class="x"><tr data-ri="0" class="x" role="row"><td>foto</td><td>1</td>
<td>UMA GLEBA DE TERRAS COM ÁREA DE 66 HECTARES EM CARMO DO PARANAÍBA-MG</td><td>1ª Hasta - Aberto para lances</td>
<td><button id="formDetalheDadosLeilao:tableItemLeilao:0:j_idt121" name="b"></button></td></tr></tbody>
<span class="ui-paginator-current">(1 - 1 de 1, Página: 1/1)</span>
<input type="hidden" name="javax.faces.ViewState" id="j_id1:javax.faces.ViewState:0" value="-65:82" />"""
CAPITAL_LOTE = """<partial-response><changes><update id="formDetalheDadosLeilao:dadosItemLeilao"><![CDATA[
<td role="gridcell" class="ui-panelgrid-cell colLabel15">Valor 1ª Hasta</td><td role="gridcell" class="x">R$ 2.329.000,00</td>
<td role="gridcell" class="ui-panelgrid-cell colLabel15">Valor 2ª Hasta</td><td role="gridcell" class="x">R$ 1.863.200,00</td>
<td role="gridcell" class="ui-panelgrid-cell colLabel15">Valor Incremento</td><td role="gridcell" class="x">R$ 20.000,00</td>
<td role="gridcell" class="ui-panelgrid-cell colLabel15">Lance atual</td><td role="gridcell" class="x">R$ 0,00</td>
<td role="gridcell" class="ui-panelgrid-cell colLabel15">Valor Avaliação</td><td role="gridcell" class="x">R$ 2.329.000,00</td>
]]></update><update id="formBase:divBotoesBase"><![CDATA[
<button class="botaoSlide" id="edital" onclick="window.open('https://www.capitalleiloes.com.br/docs-leilao/edital/1610/edital.pdf', '_blank');">Edital</button>
<button class="botaoSlide" id="laudo" onclick="window.open('https://www.capitalleiloes.com.br/docs-leilao/laudo/1610/laudo.pdf', '_blank');">Laudo de Avaliação</button>
]]></update></changes></partial-response>"""


def test_capital():
    pedidos = []

    class Resposta:
        status_code = 200

        def __init__(self, texto, cp1252=False):
            self.content = texto.encode("cp1252" if cp1252 else "utf-8")

    class Rede:
        def request(self, metodo, url, data=None, headers=None, timeout=None):
            pedidos.append((metodo, url, data))
            if metodo == "POST":
                assert data["javax.faces.ViewState"] == "-65:82" and data["javax.faces.source"].endswith(":0:j_idt121")
                return Resposta(CAPITAL_LOTE)
            return Resposta(CAPITAL_LEILAO if "seq=1610" in url else CAPITAL_INICIAL, cp1252=True)   # o site manda Latin-1

    origem = "https://www.capitalleiloes.com.br"
    sessao = individuais.Sessao(origem)
    sessao.s = Rede()
    pausa, sites_individuais_5.time.sleep = sites_individuais_5.time.sleep, lambda s: None
    try:
        lista = sites_individuais_5.capital_listar(sessao)
    finally:
        sites_individuais_5.time.sleep = pausa
    url = origem + "/public/detalhe-leilao.xhtml?seq=1610#lote1"
    assert list(lista) == [url] and [p[0] for p in pedidos] == ["GET", "GET", "POST"]      # encerrado e teste ficam fora
    item = lista[url]
    item.pop("_pedir")
    x = individuais.ler_lote({"dominio": "capitalleiloes.com.br", "origin": origem}, url, CAPITAL_LEILAO, item)
    assert set(x) == set(COLUNAS)
    assert x["titulo"].startswith("UMA GLEBA") and (x["cidade"], x["uf"]) == ("Carmo do Paranaíba", "MG")
    assert x["vara"] == "12ª VARA CÍVEL DE BRASÍLIA-DF" and x["judicial"] is True and x["modalidade"] == "Judicial"
    assert (x["lance_inicial_1"], x["lance_inicial_2"], x["valor_avaliacao"], x["incremento"]) == (2329000.0, 1863200.0, 2329000.0, 20000.0)
    assert (x["data_1_praca"], x["data_2_praca"]) == ("2027-02-01T14:00:00", "2027-02-04T14:00:00")
    assert x["url_edital"] == "https://www.capitalleiloes.com.br/docs-leilao/edital/1610/edital.pdf"
    assert x["outros_documentos"].endswith("/laudo/1610/laudo.pdf") and x["qtd_fotos"] == 1


LEILAOONLINE_LOTE = """<title>Leilão Online - Imóvel Desocupado com área construída de 531,60m²</title>
<img class="bgbox-img" src="https://d28xqrwjppyqsb.cloudfront.net/img/leiloes/4741/lotes/336438/0.png"
 alt="Imóvel Desocupado com área construída de 531,60m² em Leme/SP" title="x">
<p>Lote 1 x Imóvel Desocupado com área construída de 531,60m² em Leme/SP</p><p>Anterior Próximo Aguardando Restando: dia(s)</p>
<p>Lance inicial R$ 500.000,00 Visitas 322 Último lance R$ - Lances 0 Usuário</p>
<a href="https://www.leilaoonline.com.br/leilao/detalhe/4741">Visualizar lotes</a>
<h3>Especificações</h3><p>Leme - SP. Bairro Cidade Jardim. Rua Professor Mario Zini nº 16. Imóvel com área construída de 531,60m².
Matrícula: 14022 - Registro de Imóveis da Comarca de Leme - SP. Imóvel desocupado. Lance mínimo: R$ 630.000,00
PROPOSTA CONDICIONADA A APROVAÇÃO DO VENDEDOR CONDIÇÃO DE PAGAMENTO: A vista.</p>
<h3>Últimos lances</h3><p>Nenhum lance foi dado para este lote.</p><p>Data: 22.12.2026 às 15:00 Local: Online</p>"""


def test_leilaoonline():
    lista = individuais.Sessao("https://www.leilaoonline.com.br")
    lista.get = lambda caminho, params=None, **k: (
        '<a href="LeilaoPorCategoria/2">x</a><a href="https://www.leilaoonline.com.br/lote/detalhe/336438/imovel-leme">a</a>'
        '<a href="https://www.leilaoonline.com.br/lote/detalhe/336438">b</a>')
    url = "https://www.leilaoonline.com.br/lote/detalhe/336438"
    assert sites_individuais_5.leilaoonline_listar(lista) == {url: {}}
    lista.get = lambda caminho, params=None, **k: "LeilaoPorCategoria No momento não existem lotes em andamento nessa categoria."
    assert sites_individuais_5.leilaoonline_listar(lista) is None
    x = individuais.ler_lote({"dominio": "leilaoonline.net", "origin": "https://www.leilaoonline.com.br"}, url, LEILAOONLINE_LOTE, {})
    assert set(x) == set(COLUNAS)
    assert x["titulo"] == "Imóvel Desocupado com área construída de 531,60m² em Leme/SP" and (x["cidade"], x["uf"]) == ("Leme", "SP")
    assert (x["lote_id"], x["leilao_id"], x["lance_inicial_1"], x["data_1_praca"]) == ("336438", "4741", 500000.0, "2026-12-22T15:00:00")
    assert x["lance_condicional"] is True and x["matricula_texto"] == "14022" and x["ocupado"] is False


WEB_BUSCA = {"total": 2, "pagina": 1, "paginas": 1, "situacao": "ativos", "lotes": [
    {"id": 637, "numero": 1, "status": 1, "titulo": "Imóvel residencial, 1.534m², Bairro do Lima Rico, Bragança Paulista/SP",
     "slug": "imovel-residencial-1-534m2-bairro-do-lima-rico-braganca-paulista-sp", "categoria": "imoveis", "leilaoId": 549},
    {"id": 617, "numero": 1, "status": 1, "titulo": "Moldes para extrusão de alumínio",
     "slug": "moldes-para-extrusao-de-aluminio", "categoria": "bens_industriais", "leilaoId": 500}]}
WEB_LOTE = {
    "id": 637, "numero": 1, "titulo": "Imóvel residencial, 1.534m², Bairro do Lima Rico, Bragança Paulista/SP", "tipo": "Terreno",
    "cidade": "Bragança Paulista", "uf": "SP", "valorInicial": 182659.14, "valorIncremento": 3000, "valorAvaliacao": 365318.28,
    "totalLances": 0, "maiorLance": None, "praca": 2, "ocupado": True, "codigo": "26136", "leilaoId": 549,
    "pracas": [{"numero": 1, "inicio": "2026-12-15T17:00:00.000Z", "termino": "2026-12-18T17:00:00.000Z", "valor": 365318.28},
               {"numero": 2, "inicio": "2026-12-18T17:00:00.000Z", "termino": "2027-01-21T17:00:00.000Z", "valor": 182659.14}],
    "bairro": "Bairro do Lima Rico - Tuiuti", "descricao": "UMA ÁREA DE TERRENO situada no Bairro do Lima Rico, Município de Tuiuti, com 1.534,00 m2.",
    "fotos": [{"full": "/api/core/publico/fotos/906"}, {"full": "/api/core/publico/fotos/907"}], "lances": [], "aceitaParcelado": False,
    "propostas": {"aberta": False, "vendido": False},
    "leilao": {"id": 549, "codigo": "L13559", "titulo": "Imóvel residencial, 1.534m², Bragança Paulista/SP", "judicial": True},
    "documentos": [{"url": "/api/core/publico/documentos/1026", "tipo": "Edital", "nome": "Edital - lote 26136.pdf"},
                   {"url": "/api/core/publico/documentos/1027", "tipo": "Matrícula", "nome": "Matrícula - lote 26136.pdf"}],
    "endereco": "Bairro do Lima Rico - Tuiuti · Bragança Paulista/SP", "latitude": -22.9520235, "longitude": -46.5418586,
    "processo": {"numero": "1005344-05.2018.8.26.0554", "vara": "9ª Vara Cível", "comarca": "Santo André", "comitente": "TJ/SP",
                 "partes": [{"papel": "autor", "nome": "Fundo Imobiliário X"}, {"papel": "reu", "nome": "Fulano de Tal"},
                            {"papel": "reu", "nome": "Fulana de Tal"}]},
    "parecidos": [{"id": 9}], "areaUtil": None, "areaTotal": 1534, "visitas": 12, "publicadoEm": "2026-11-19T14:56:03.883Z",
    "comissao": "5%", "habilitados": 0}


def test_webleiloes():
    sessao = individuais.Sessao("https://www.webleiloes.com.br")
    pedidos = []
    sessao.get = lambda caminho, params=None, **k: pedidos.append((caminho, params)) or json.dumps(WEB_BUSCA)
    pausa, sites_individuais_5.time.sleep = sites_individuais_5.time.sleep, lambda s: None
    try:
        lista = sites_individuais_5.webleiloes_listar(sessao)
    finally:
        sites_individuais_5.time.sleep = pausa
    url = "https://www.webleiloes.com.br/lote/imovel-residencial-1-534m2-bairro-do-lima-rico-braganca-paulista-sp-637/"
    assert pedidos == [("/api/core/publico/busca", {"categoria": "imoveis"})]
    assert list(lista) == [url] and lista[url]["_pedir"] == "/api/core/publico/lotes/637"     # os moldes ficam de fora
    item = dict(lista[url])
    item.pop("_pedir")
    x = individuais.ler_lote({"dominio": "webleiloes.com.br", "origin": "https://www.webleiloes.com.br"}, url, json.dumps(WEB_LOTE), item)
    assert set(x) == set(COLUNAS)
    assert (x["lote_id"], x["leilao_codigo"], x["numero_lote"], x["judicial"], x["modalidade"]) == ("637", "L13559", "1", True, "Judicial")
    assert (x["processo"], x["exequente"], x["executado"]) == ("1005344-05.2018.8.26.0554", "Fundo Imobiliário X", "Fulano de Tal; Fulana de Tal")
    assert (x["cidade"], x["uf"], x["latitude"], x["comarca"]) == ("Bragança Paulista", "SP", -22.9520235, "Santo André")
    assert (x["lance_inicial_1"], x["lance_inicial_2"], x["valor_avaliacao"], x["incremento"]) == (365318.28, 182659.14, 365318.28, 3000)
    assert (x["data_1_praca"], x["data_2_praca"], x["data_encerramento"]) == ("2026-12-15T14:00:00", "2026-12-18T14:00:00", "2027-01-21T14:00:00")
    assert (x["area_total"], x["visitas"], x["comissao_pct"], x["qtd_fotos"]) == (1534, 12, 5.0, 2)
    assert x["url_edital"] == "https://www.webleiloes.com.br/api/core/publico/documentos/1026"
    assert x["url_matricula"] == "https://www.webleiloes.com.br/api/core/publico/documentos/1027"
    assert "parecidos" not in json.loads(x["json_original"])["lote"]
    extra = dict(WEB_LOTE, judicial=False, processo={"numero": "0000000-00.0000.0.00.0002", "comitente": "TJ/SP", "partes": []})
    y = individuais.ler_lote({"dominio": "webleiloes.com.br", "origin": "https://www.webleiloes.com.br"}, url, json.dumps(extra), item)
    assert (y["processo"], y["comitente"], y["judicial"], y["modalidade"]) == (None, None, False, None)


SODRE_BUSCA = {"total": 1, "page": 1, "perPage": 48, "results": [{
    "lot_id": 2833955, "auction_id": 29390, "lot_number": "001", "lot_title": "parte ideal de 50% sobre lote de terreno - jardim adélia - santa barbara d´oeste - sp",
    "lot_status": "andamento", "lot_praca_label": "2ª Praça", "bid_initial": "295619.00", "bid_actual": "295619.00", "bid_has_bid": False,
    "tj_praca_value": "308482.00", "auction_date_init": "2027-01-21 11:30:00", "auction_date_2": "2026-12-02 11:30:00",
    "lot_date_end": "2027-01-21 11:30:00", "lot_is_judicial": True, "lot_is_property": True, "lot_test": False,
    "client_name": "4ª vara cível da comarca de americana/sp", "lot_category": "parte ideal de 50% sobre lote de terreno",
    "lot_location": "santa barbara d´oeste / sp", "lot_coordinates": "-22.7371, -47.3574", "lot_visits": 1188,
    "lot_rate_information": "Comissão: 5.00%", "lot_useful_area": "0.00", "lot_total_area": "0.00", "lot_dormitories": "0",
    "lot_occupied": "ocupado", "lot_pictures": ["https://photos.sodresantoro.com.br/1.jpg", "https://photos.sodresantoro.com.br/2.jpg"]}]}
SODRE_LOTE = """<div data-params-categoria="Parte ideal de 50% sobre lote de terreno" data-params-cidade="SANTA BARBARA D´OESTE"
 data-params-estado="SP" data-params-bairro="JARDIM ADÉLIA" data-params-ocupacao="Ocupado" data-params-mt-total="0.00"></div>
<div id="aditionalInfoLot_auction" class="ml-3"><strong>Leilão:</strong> 29390 - (TJ) - 4ª Vara Cível da Comarca de Americana/SP</div>
<div id="aditionalInfoLot_lot_address" class="ml-3"><strong>Local do lote:</strong> RUA JAGUARIÚNA,, 38</div>
<div id="aditionalInfoLot_internal_code" class="ml-3"><strong>Código Interno:</strong> 31623</div>
<div id="aditionalInfoLot_tj_number_process" class="ml-3"><strong>Processo:</strong> 0000195-74.2013.8.26.0019</div>
<div id="aditionalInfoLot_tj_vara" class="ml-3"><strong>Vara:</strong> 4ª Vara Cível da Comarca de Americana/SP</div>
<div id="aditionalInfoLot_tj_n_exequente" class="ml-3"><strong>Exequente:</strong> Fulano de Tal</div>
<div id="aditionalInfoLot_tj_n_executed" class="ml-3"><strong>Executada:</strong> Fulana de Tal</div>
<a href="https://arquivos.sodresantoro.com.br/anexos/29226_NULL_30175.pdf"><span>Matrícula</span></a>
<a href="https://arquivos.sodresantoro.com.br/anexos/29226_NULL_30182.pdf"><span>Edital</span></a>
<div id="detail_info_lot_description" class="has-text-justified">Parte ideal de 50% sobre lote de terreno, área de 251,00 m².
Avaliação: R$ 280.000,00 (setembro/2024). Avaliação atualizada: R$ 308.482,00 (outubro/2026).</div>"""


def test_sodresantoro():
    sessao = individuais.Sessao("https://www.sodresantoro.com.br")
    pedidos = []
    sessao.post = lambda caminho, dados, cab=None, **k: pedidos.append((caminho, dados)) or json.dumps(SODRE_BUSCA)
    pausa, sites_individuais_5.time.sleep = sites_individuais_5.time.sleep, lambda s: None
    try:
        lista = sites_individuais_5.sodre_listar(sessao)
    finally:
        sites_individuais_5.time.sleep = pausa
    url = "https://leilao.sodresantoro.com.br/leilao/29390/lote/2833955/"
    assert [c for c, _ in pedidos] == ["/api/search-lots"] and pedidos[0][1]["indices"] == ["imoveis", "judiciais-imoveis"]
    assert list(lista) == [url]
    x = individuais.ler_lote({"dominio": "sodresantoro.com.br", "origin": "https://www.sodresantoro.com.br"}, url, SODRE_LOTE, dict(lista[url]))
    assert set(x) == set(COLUNAS)
    assert (x["lote_id"], x["leilao_id"], x["numero_lote"], x["judicial"], x["codigo_imovel_vendedor"]) == ("2833955", "29390", "001", True, "31623")
    assert (x["processo"], x["exequente"], x["executado"]) == ("0000195-74.2013.8.26.0019", "Fulano de Tal", "Fulana de Tal")
    assert (x["cidade"], x["uf"], x["bairro"], x["latitude"], x["tipo_padronizado"]) == ("SANTA BARBARA D´OESTE", "SP", "JARDIM ADÉLIA", -22.7371, "terreno")
    assert (x["praca_atual"], x["lance_inicial_1"], x["lance_inicial_2"], x["lance_inicial_atual"], x["valor_avaliacao"]) == \
        (2, 308482, 295619, 295619, 308482)
    assert (x["data_1_praca"], x["data_2_praca"], x["maior_lance"], x["comissao_pct"], x["qtd_fotos"]) == \
        ("2026-12-02T11:30:00", "2027-01-21T11:30:00", None, 5.0, 2)
    assert x["url_edital"].endswith("30182.pdf") and x["url_matricula"].endswith("30175.pdf") and x["ocupado"] is True


MGL_LOTE_BUSCA = {
    "ID_Leilao": 7778, "Leilao": "IMÓVEIS | MG", "CodLeilao": "ID07778", "LabelModalidade": "Judicial", "URLleilao": "leilao/imoveis-mg/7778/",
    "URLlote": "lote/imoveis-mg/229319/", "ID_Leiloes_Lote": 229319, "Lote": "MIRAÍ/MG - Lote urbano com 2.000m² no Centro. ",
    "LoteNumero": "Lote 022", "ValorAvaliacao": 750000.0, "ValorVendaDireta": 0.0, "ValorInicialPrimeiraPraca": 487500.0,
    "ValorInicialSegundaPraca": 0.0, "ValorInicialTerceiraPraca": 0.0, "NumeroProcesso": "", "Vara": "", "Foro": "", "Reu": "", "Autor": "",
    "Visitas": 2258, "Habilitacoes": 17, "Lances": 0, "Comitente": "LEILÕES JUDICIAIS", "Comissao": 5.0, "Lote_CEP": "36790-000",
    "Lote_Endereco": "Avenida Santa Cecília", "Lote_Numero": "587", "Lote_Complemento": "", "Lote_Bairro": "Centro", "Coordenadas": "",
    "Cidade": "Miraí", "UF": "MG", "Fotos": [{"Foto": "11aaa609.jpg"}], "CFGForms": [{"Label": "Processo", "Value": "0071700-37.2001.503.0052"}],
    "GetLoteRealTime": [{"Lote_SubStatus_Label": "Aberto para lance", "StatusLote": "Aberto", "IsJudicial": True, "IsExtraJudicial": False,
                         "IsVendaDireta": False, "IsLanceParcelado": 1, "ValorIncremento": 1000.0, "ValorLanceAtual": 0,
                         "DataHoraAberturaPrimeiraPraca": "2027-01-26T10:15:00", "DataHoraEncerramentoPrimeiraPraca": "1900-01-01T00:00:00",
                         "DataHoraAberturaSegundaPraca": "1900-01-01T00:00:00", "DataHoraEncerramentoSegundaPraca": "1900-01-01T00:00:00"}]}
MGL_PAGINA = """<div class="dg-lote-descricao-info-item"><strong>Número do Processo: </strong><a href="">0071700-37.2001.503.0052</a></div>
<div class="dg-lote-descricao-info-item"><strong>Comarca: </strong>CATAGUASES </div>
<div class="dg-lote-descricao-info-item"><strong>Vara: </strong>VARA DO TRABALHO DE CATAGUASES/MG </div>
<div class="dg-lote-descricao-info-item"><strong>Autor: </strong>Fulano de Tal </div>
<div class="dg-lote-descricao-info-item"><strong>Réu: </strong>Empresa X LTDA </div>
<div class="dg-desc-block"><p>Lote urbano com 2.000m&sup2; no Centro, matr&iacute;cula n&ordm; 1201 CRI de Mira&iacute;/MG.</p></div>
<div class="dg-lote-onus-txt dg-desc-block"><h3 class="dg-lote-onus-title">Ônus</h3><p>Consta penhora.</p></div>
<div class="dg-lote-Condicoes-txt dg-desc-block"><h3>Condições</h3><p><strong>Condi&ccedil;&otilde;es de pagamento:</strong> 25% de entrada
e o restante em 15 parcelas mensais.</p><p><strong>Importante:</strong></p><p>Aviso padrão do site.</p></div>
<a href="https://www.mgl.com.br/preview/c78b16e2.pdf" target="_blank" class=""><span></span> Edital do Leil&#xE3;o</a>
<a href="https://www.mgl.com.br/preview/" target="_blank" class="dg-documento-alertlogin"><span></span> Matr&#xED;cula</a>"""


def test_mgl():
    sessao = individuais.Sessao("https://www.mgl.com.br")
    pedidos = []
    def post(caminho, dados, cab=None, **k):
        pedidos.append((caminho, dados["Pagina"]))
        return json.dumps({"CountTotal": 1, "Lotes": [MGL_LOTE_BUSCA] if dados["Pagina"] < 2 else []})
    sessao.post = post
    pausa, sites_individuais_5.time.sleep = sites_individuais_5.time.sleep, lambda s: None
    try:
        lista = sites_individuais_5.mgl_listar(sessao)
    finally:
        sites_individuais_5.time.sleep = pausa
    url = "https://www.mgl.com.br/lote/imoveis-mg/229319/"
    assert pedidos == [("/apiplugin/GetBusca/0/1/0?", 0), ("/apiplugin/GetBusca/1/1/0?", 1)]   # a 1ª e a 2ª repetem: fica um
    assert list(lista) == [url] and lista[url]["situacao"] == "Aberto para lance"
    x = individuais.ler_lote({"dominio": "mgl.com.br", "origin": "https://www.mgl.com.br"}, url, MGL_PAGINA, dict(lista[url]))
    assert set(x) == set(COLUNAS)
    assert (x["lote_id"], x["leilao_id"], x["leilao_codigo"], x["judicial"], x["venda_direta"]) == ("229319", "7778", "ID07778", True, False)
    assert (x["processo"], x["exequente"], x["executado"], x["comarca"]) == ("0071700-37.2001.503.0052", "Fulano de Tal", "Empresa X LTDA", "CATAGUASES")
    assert (x["cidade"], x["uf"], x["cep"], x["tipo_padronizado"], x["url_leilao"]) == \
        ("Miraí", "MG", "36790-000", "terreno", "https://www.mgl.com.br/leilao/imoveis-mg/7778/")
    assert (x["data_1_praca"], x["data_2_praca"], x["lance_inicial_1"], x["lance_inicial_atual"], x["valor_avaliacao"]) == \
        ("2027-01-26T10:15:00", None, 487500, 487500, 750000)
    assert x["condicoes_pagamento"].endswith("15 parcelas mensais.") and "Aviso" not in x["condicoes_pagamento"]
    assert x["url_edital"] == "https://www.mgl.com.br/preview/c78b16e2.pdf" and x["url_matricula"] is None
    assert x["fotos"] == "https://www.mgl.com.br/imagens/1300x1300/11aaa609.jpg" and x["descricao"].startswith("Lote urbano")
    # leilão só com encerramento: a abertura vem como 1900 e a praça vale pelo encerramento
    item = json.loads(json.dumps(lista[url]))
    rt = item["_busca"]["GetLoteRealTime"][0]
    rt["DataHoraAberturaPrimeiraPraca"], rt["DataHoraEncerramentoPrimeiraPraca"] = "1900-01-01T00:00:00", "2027-02-03T14:00:00"
    x = individuais.ler_lote({"dominio": "mgl.com.br", "origin": "https://www.mgl.com.br"}, url, MGL_PAGINA, item)
    assert (x["data_1_praca"], x["data_encerramento"]) == ("2027-02-03T14:00:00", "2027-02-03T14:00:00")


PESTANA_LEILAO = {"id": 6448, "nome": "Leilão de Imóveis Bradesco - Lei 9.514", "data": "2026-12-22T09:00:00", "status": "Loteamento", "informacoesLei9514": {"dataLeilao2": "2026-12-29T09:00:00", "dataLeilao1": "2026-12-22T09:00:00", "pertenceLei": True, "classificacao": 1}, "documentos": [{"nome": "Edital", "link": "https://api.pestanaleiloes.com.br/sgl/v1/leiloes/6448/edital/21224209"}, {"nome": "Regulamento", "link": "https://api.pestanaleiloes.com.br/sgl/v1/leiloes/6448/regulamento/21224207"}], "subTipoBens": [{"nome": "Residencial", "id": 564, "tipoBem": 462}]}
PESTANA_LOTES = [{"id": 447750, "leilao": 6448, "numero": "1", "descricao": "Casa - Suzano - SP", "status": "Disponível", "lanceMinimo": 1027251.73, "valorInicial": 1027251.73, "valor": 0, "idValor": 0, "incrementoMinimo": 50000, "informacoesLei9514": {"pertenceLei": True, "valorLeilao2": 668998.48, "classificacao": 1, "valorLeilao1": 1027251.73}, "documentos": [{"nome": "Edital Lote", "link": "https://api.pestanaleiloes.com.br/sgl/v1/leiloes/6448/lotes/447750/EditalLote/21225935"}], "bens": [{"id": 338656, "descricao": "Casa Suzano SP 49.592", "observacao": "Regularizações e encargos perante os órgãos competentes, correrão por conta do(a) comprador(a). Ocupado. (AF).", "tipoBem": {"id": 462, "nome": "Imóveis"}, "subTipoBem": {"id": 564, "nome": "Residencial", "tipoBem": 462}, "caracteristicas": [{"tipo": 1794519800334, "valor": "Ocupado"}, {"tipo": 1794519805408, "valor": "Não informado"}, {"tipo": 1794519811581, "valor": "217,00m²"}, {"tipo": 1794519814624, "valor": "288,91m²"}, {"tipo": 1794519816660, "valor": "Não"}, {"tipo": 1794519820731, "valor": "Casa"}, {"tipo": 1794519821770, "valor": "49.592"}, {"tipo": 11111, "valor": "SP"}, {"tipo": 22222, "valor": "Suzano"}, {"tipo": 1794519828905, "valor": "Lot. Jardim dos Ipês"}, {"tipo": 1794519831942, "valor": "Alameda Tenente José Bernardino"}, {"tipo": 1794519834977, "valor": "1297"}, {"tipo": 1794519844201, "valor": "Suzano/SP. Loteamento Jardim dos Ipês. Alameda Tenente José Bernardino, 1297 (Lote 26 da Quadra 02). Casa. Áreas: construída 288,91m² e terreno 217,00m². Matrícula 49.592 do RI local."}], "documentos": [{"nome": "Matrícula do Imóvel", "link": "https://api.pestanaleiloes.com.br/sgl/v1/leiloes/6448/lotes/447750/Matricula/21224165"}], "imagens": [{"original": "21224097.jpg"}, {"original": "21224100.jpg"}]}], "valoresAdicionais": {"bens": [{"percentualComissao": 5, "avaliacaoLeiloeiro": 1100000}]}}, {"id": 1, "leilao": 6448, "descricao": "Automóvel", "status": "Disponível", "bens": [{"tipoBem": {"id": 421, "nome": "Veículos"}}]}]
PESTANA_TIPOS = [{"id": 1794519805408, "nome": "Valor 1º Leilão"}, {"id": 1794519800334, "nome": "Situação"}, {"id": 1794519811581, "nome": "Área de Terreno"}, {"id": 1794519816660, "nome": "Permite visitação"}, {"id": 1794519814624, "nome": "Área Construída"}, {"id": 1794519821770, "nome": "Matrícula"}, {"id": 1794519820731, "nome": "Tipo"}, {"id": 22222, "nome": "Cidade"}, {"id": 11111, "nome": "UF"}, {"id": 1794519844201, "nome": "Descrição completa"}, {"id": 1794519831942, "nome": "Logradouro"}, {"id": 1794519828905, "nome": "Bairro"}, {"id": 1794519834977, "nome": "Nº"}]


def test_pestana():
    sessao = individuais.Sessao("https://www.pestanaleiloes.com.br")
    pedidos = []
    def get(caminho, params=None, **k):
        pedidos.append(caminho)
        if caminho == "/api/v2/leilao":
            return json.dumps([PESTANA_LEILAO, {"id": 1816, "subTipoBens": [{"tipoBem": 421}], "lotes": [1]}])
        return json.dumps(PESTANA_TIPOS if caminho.endswith("caracteristica/tipo") else PESTANA_LOTES)
    sessao.get = get
    pausa, sites_individuais_5.time.sleep = sites_individuais_5.time.sleep, lambda s: None
    try:
        lista = sites_individuais_5.pestana_listar(sessao)
    finally:
        sites_individuais_5.time.sleep = pausa
    url = "https://www.pestanaleiloes.com.br/agenda-de-leiloes/6448/447750/casa-suzano-sp"
    assert pedidos == ["/api/v2/leilao", "/api/v2/lote/caracteristica/tipo", "/api/v2/lote/por-leilao"]   # só o leilão com imóveis
    assert list(lista) == [url]                                                                            # o automóvel fica de fora
    x = individuais.ler_lote({"dominio": "pestanaleiloes.com.br", "origin": "https://www.pestanaleiloes.com.br"}, url, "<html></html>", dict(lista[url]))
    assert set(x) == set(COLUNAS)
    assert (x["lote_id"], x["leilao_id"], x["judicial"], x["tipo_padronizado"], x["ocupado"]) == ("447750", "6448", False, "casa", True)
    assert (x["cidade"], x["uf"], x["bairro"], x["area_terreno"], x["area_construida"]) == ("Suzano", "SP", "Lot. Jardim dos Ipês", 217.0, 288.91)
    assert (x["data_1_praca"], x["data_2_praca"], x["lance_inicial_1"], x["lance_inicial_2"]) == \
        ("2026-12-22T09:00:00", "2026-12-29T09:00:00", 1027251.73, 668998.48)
    assert x["descricao"].startswith("Suzano/SP. Loteamento") and x["comissao_pct"] == 5 and x["qtd_fotos"] == 2
    assert x["valor_avaliacao"] == 1100000.0
    assert x["url_matricula"].endswith("/Matricula/21224165") and x["url_edital"].endswith("/EditalLote/21225935")
    assert x["fotos"].startswith("https://ged.pestanaleiloes.com.br/ged/")
    # "Loteamento" é a etapa interna do leilão no site, não venda sem pregão: depois da data o lote sai
    assert x["status_leilao"] is None and not individuais.lote_aberto(x, hoje="2027-01-01")


LEILO_BUSCA = {
    "id": "b5bd7e0b", "situacao": "LiberadoLeilao", "nome": "Montividiu/GO - Casa com 228,50 m² ", "numero": 1, "tipo": "Imoveis",
    "fotosUrls": ["https://leilo.cdndp.com.br/v1/arquivo/1.jpg"], "dataFim": "2026-12-21T12:00:00.000Z",
    "leilao": {"id": "32948710", "nome": "Leilão de Imóveis Credseguro - Montividiu/GO", "data": "2026-12-21T12:00:00.000Z",
               "dataPrimeiraPraca": None, "dataSegundaPraca": "2026-12-22T12:00:00.000Z", "tipoUrl": "judicial"},
    "veiculo": {"id": "v1"}, "arquivos": [{"url": "https://leilo.cdndp.com.br/v1/arquivo/mat.pdf", "descricao": "Matrícula"}],
    "valor": {"minimo": 779000, "incremento": 300, "segundaPraca": 706836.31, "comissaoPorcentagem": 5, "lance": {"valor": None}},
    "comitente": {"nome": "SICOOB CREDSEGURO COOPERATIVA DE CREDITO S/A"}, "permiteFinanciamento": False}
LEILO_DETALHE = dict(LEILO_BUSCA, descricao="  Casa com 228,50 m² construídos. Matrícula nº 1.986. Imóvel:Ocupado.",
                     leilao=dict(LEILO_BUSCA["leilao"], editalUrl="https://leilo.cdndp.com.br/v1/arquivo/edital.pdf"))


def test_leilo():
    enviados = []

    class Conexao:                                      # a conexão ao vivo do site, como ela aparece no HAR
        def __init__(self, *a, **k):
            self.fila = ['0{"sid":"a"}', '40{"sid":"b"}']

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def recv(self, timeout=None):
            return self.fila.pop(0)

        def send(self, m):
            enviados.append(m)
            if m.startswith("420["):
                self.fila += ["2", '42["on-elastic-response",{"lelId":1}]', "430" + json.dumps([LEILO_DETALHE])]

    import websockets.sync.client as cliente
    sessao = individuais.Sessao("https://leilo.com.br")
    sessao.post = lambda caminho, dados, cab=None, **k: json.dumps([LEILO_BUSCA, dict(LEILO_BUSCA, id="x", situacao="AgPagamento")]
                                                                   if dados["from"] == 0 else [])
    guardados = cliente.connect, sites_individuais_5.time.sleep
    cliente.connect, sites_individuais_5.time.sleep = Conexao, (lambda s: None)
    try:
        lista = sites_individuais_5.leilo_listar(sessao)
    finally:
        cliente.connect, sites_individuais_5.time.sleep = guardados
    url = "https://leilo.com.br/lote/b5bd7e0b/"
    assert list(lista) == [url] and enviados[:2] == ["40{}", '420["get-elastic-response",{"veiUid": "v1"}]'] and "3" in enviados
    x = individuais.ler_lote({"dominio": "leilo.com.br", "origin": "https://leilo.com.br"}, url, "<p>x</p>", lista[url])
    assert set(x) == set(COLUNAS)
    assert (x["titulo"], x["cidade"], x["uf"]) == ("Montividiu/GO - Casa com 228,50 m²", "Montividiu", "GO")
    assert (x["data_1_praca"], x["data_2_praca"], x["lance_inicial_1"], x["lance_inicial_2"]) == \
        ("2026-12-21T09:00:00", "2026-12-22T09:00:00", 779000, 706836.31)
    assert x["descricao"].startswith("Casa com 228,50") and x["ocupado"] is True and x["matricula_texto"] == "1986"
    assert x["url_edital"].endswith("/edital.pdf") and x["url_matricula"].endswith("/mat.pdf") and x["qtd_fotos"] == 1
    sem = individuais.ler_lote({"dominio": "leilo.com.br", "origin": "https://leilo.com.br"}, url, "<p>x</p>", {"lote": LEILO_BUSCA})
    assert sem["descricao"] == "Montividiu/GO - Casa com 228,50 m²" and sem["url_edital"] is None     # sem a conexão ao vivo


MOLGADO_INICIAL = '<div class="card leilao-card h-100">Leilões Ativos <a href="leilao.php?id=4" class="btn">Ver Lotes</a></div>'
MOLGADO_LEILAO = """<h5>Documentos do Leilão</h5><div class="card-body"><h6 class="mb-1 text-truncate">EDITAL_LEILAO</h6>
<p>Edital de Leilão</p><a href="uploads/leiloes_documentos/doc_4.pdf" target="_blank">Baixar</a></div>
<h4>Lotes deste Leilão</h4>
<div class="card leilao-card h-100"><span class="badge-leilao-status bg-success">Aberto</span>
<p class="categoria-tag">Imóveis</p><h6 class="card-title">Lote de terreno com área de 162,62m²</h6>
<p class="card-text small text-muted"><i class="bi bi-geo-alt"></i> Pilar do Sul - SP</p><a href="lote.php?id=6">Ver Lote</a></div>
<div class="card leilao-card h-100"><span class="badge-leilao-status bg-success">Aberto</span>
<p class="categoria-tag">Janelas</p><h6 class="card-title">JANELA</h6><a href="lote.php?id=7">Ver Lote</a></div>"""
MOLGADO_LOTE = """<img src="uploads/lotes/lote_6_a.png" alt="x" class="img-fluid">
<span class="badge bg-secondary position-absolute" style="top:10px;right:10px;font-size:14px;">Aberto</span>
<p class="categoria-tag mb-1">Imóveis</p><h3 class="mb-1">Lote de terreno com área de 162,62m²</h3>
<p class="text-muted small mb-0"><i class="bi bi-geo-alt"></i> Pilar do Sul - SP<br><i class="bi bi-signpost"></i> Rua José Carlos e Toledo</p>
<hr><h6>Descrição</h6><p>Lote de terreno nº 01, da quadra K, com área de 162,62m², onde se encontra edificada uma casa com área construída
de 49,80m², o imóvel está matriculado sob o nº 6360, no CRI da Comarca de Pilar do Sul.</p></div>
<div><small class="text-muted d-block">Incremento</small><strong>R$ 500,00</strong></div>
<div><small class="text-muted d-block">Visitas</small><strong>618</strong></div>
<strong><i class="bi bi-1-circle"></i> 1ª Praça</strong>
<div class="col-6"><small class="text-muted d-block"><i class="bi bi-calendar-check"></i> Início</small><strong>28/12/2026 13:00</strong></div>
<div class="col-6"><small class="text-muted d-block"><i class="bi bi-calendar-x"></i> Término</small><strong>05/01/2027 13:00</strong></div>
<div><small class="text-muted d-block">Valor de Avaliação</small><strong class="text-primary fs-5">R$ 74.650,50</strong></div>
<strong><i class="bi bi-2-circle"></i> 2ª Praça</strong>
<div class="col-6"><small class="text-muted d-block"><i class="bi bi-calendar-check"></i> Início</small><strong>05/01/2027 13:01</strong></div>
<div class="col-6"><small class="text-muted d-block"><i class="bi bi-calendar-x"></i> Término</small><strong>26/01/2027 13:00</strong></div>
<div><small class="text-muted d-block">Valor Mínimo da 2ª Praça</small><strong>R$ 44.790,30</strong></div>
Como funcionam as Praças
<p class="small text-muted mb-1">Código: <strong>JM-2026-001</strong></p><p class="small text-muted mb-1">Processo: <strong>1500670-87.2023.8.26.0444</strong></p>
<p class="small text-muted mb-1">Tipo: <strong>Judicial</strong></p><p class="small text-muted mb-1">Comissão: <strong>5,00%</strong></p>"""


def test_molgado():
    origem = "https://molgado.com.br"
    sessao = individuais.Sessao(origem)
    paginas = {"/": MOLGADO_INICIAL, "/leilao.php?id=4": MOLGADO_LEILAO}
    sessao.get = lambda caminho, *a, **k: paginas[caminho]
    guardado, sites_individuais_5.time.sleep = sites_individuais_5.time.sleep, (lambda s: None)
    try:
        lista = sites_individuais_5.molgado_listar(sessao)
    finally:
        sites_individuais_5.time.sleep = guardado
    url = "https://molgado.com.br/lote.php?id=6"
    assert list(lista) == [url]                                          # a janela fica de fora
    x = individuais.ler_lote({"dominio": "molgado.com.br", "origin": origem}, url, MOLGADO_LOTE, lista[url])
    assert set(x) == set(COLUNAS)
    assert (x["cidade"], x["uf"], x["endereco"], x["tipo_padronizado"]) == ("Pilar do Sul", "SP", "Rua José Carlos e Toledo", "terreno")
    assert (x["modalidade"], x["judicial"], x["processo"], x["leilao_codigo"]) == ("Judicial", True, "1500670-87.2023.8.26.0444", "JM-2026-001")
    assert (x["data_1_praca"], x["data_2_praca"], x["data_encerramento"]) == ("2026-12-28T13:00:00", "2027-01-05T13:01:00", "2027-01-26T13:00:00")
    assert (x["valor_avaliacao"], x["lance_inicial_1"], x["lance_inicial_2"]) == (74650.5, 74650.5, 44790.3)
    assert (x["incremento"], x["comissao_pct"], x["visitas"], x["matricula_texto"]) == (500, 5, 618, "6360")
    assert (x["area_terreno_texto"], x["area_construida_texto"]) == (162.62, 49.8)
    assert x["url_edital"] == "https://molgado.com.br/uploads/leiloes_documentos/doc_4.pdf"
    assert x["fotos"] == "https://molgado.com.br/uploads/lotes/lote_6_a.png"


PROSALEM_LEILAO = {"vazio": 0, "linha_01": "Alienação Fiduciária", "id": 347, "praca_id": 2, "edital_url": "e03.pdf",
                   "linha_04": "TERRENO RURAL 37.226,88 m² – Santa Luzia – Santa Maria de Jetiba/ES <br>1º Leilão R$ 2.600.000,00",
                   "fim_p1": "03/02/27-10:00", "fim_p2": "04/02/27-10:00"}
PROSALEM_LOTES = """<span class="no-gutters my-auto font-weight-bold">O IMÓVEL ENCONTRA-SE “OCUPADO”
<br>** Valor para o 1º Leilão:<br>R$ 2.600.000,00 <br>** Valor para o 2º Leilão:<br>R$ R$ 3.275.413,30 </span>
<div> Evento Alienação Fiduciária nº 000347 (On Line)</div>
<div class="col-md-4 no-gutters font-weight-bold btn2 my-auto"><small class="font-weight-bold text-center">SICOOB COOPERMAIS</small></div>
<div class="card no-gutters m-2"><small>Lote:</small><small> 000001-0 </small><small>Aberto</small>
<img src="https://static-agata.nyc3.digitaloceanspaces.com/606.jpg"> TERRENO RURAL COM 37.226,88 m² R$ 3.275.413,30 + 5,00%
incr. mínimo: R$ 1.000,00 Lance Inicial (0) Lance(s) (275) visitas</div>
<div class="card no-gutters m-2"><small>Lote:</small><small> 000001-0 </small><small>Aberto</small></div>
<input type="hidden" id="bem_id0" name="bem_id" value="4954" />
<input type="hidden" id="descricao0" name="descricao" value="(Imóveis: Terrenos) - TERRENO RURAL COM 37.226,88 m². " />
<input type="hidden" id="bem_id1" name="bem_id" value="4955" />
<input type="hidden" id="descricao1" name="descricao" value="(Veículos: Carros) - GOL 2010" />"""


def test_prosalem():
    origem = "https://www.prosalemleiloes.com.br"
    sessao = individuais.Sessao(origem)
    sessao.get = lambda caminho, *a, **k: ""
    sessao.post = lambda caminho, dados, *a, **k: (json.dumps({"abertos": [PROSALEM_LEILAO, {"vazio": 1}]})
                                                   if "selectsdestaque" in caminho else PROSALEM_LOTES)
    guardado, sites_individuais_5.time.sleep = sites_individuais_5.time.sleep, (lambda s: None)
    try:
        lista = sites_individuais_5.prosalem_listar(sessao)
    finally:
        sites_individuais_5.time.sleep = guardado
    url = "https://www.prosalemleiloes.com.br/?idLeilao=347&praca=2#lote000001-0"
    assert list(lista) == [url]                                          # o carro fica de fora
    x = individuais.ler_lote({"dominio": "prosalemleiloes.com.br", "origin": origem}, url, "", lista[url])
    assert set(x) == set(COLUNAS)
    assert (x["titulo"], x["cidade"], x["uf"], x["tipo_padronizado"]) == ("TERRENO RURAL COM 37.226,88 m²", "Santa Maria de Jetiba", "ES", "rural")
    assert (x["modalidade"], x["judicial"], x["comitente"], x["status_lote"]) == \
        ("Alienação Fiduciária", None, "SICOOB COOPERMAIS", "Aberto")
    assert "ENCONTRA-SE OCUPADO" in x["descricao"] and x["ocupado"] is True
    assert (x["data_1_praca"], x["data_2_praca"], x["lance_inicial_1"], x["lance_inicial_2"]) == \
        ("2027-02-03T10:00:00", "2027-02-04T10:00:00", 2600000, 3275413.3)
    assert (x["incremento"], x["visitas"], x["area_terreno_texto"]) == (1000, 275, 37226.88)
    assert x["url_edital"] == "https://static-agata.nyc3.digitaloceanspaces.com/e03.pdf" and x["qtd_fotos"] == 1


ARREMATE_LISTA = r"""<div class="meu-card mb-p">
<div class="row g-0 flex-column flex-md-row">
<div class="col-12 col-md-3">
<img src="https://www.arremate.lel.br/fotos/semfoto.jpg" alt="Lote de Gado Bovino Uruguaiana"
class="img-card">
</div>
<div class="col-12 col-md-9 p-3">
<div class="d-flex justify-content-between align-items-center mb-2">
<span
class="status-aguardando mb-2">Aguardando início do leilão</span>
</div>
<div class="row mb-2">
<div class="col-md-4">
<span class="card-label">Ordem do Leilão: </span>
<span class="titulo-item mb-2">12</span>
</div>
</div>
<div class=" mb-2">
<span class="card-label">ITEM: </span>
<span class="titulo-item mb-2">Lote de Gado Bovino Uruguaiana</span>
</div>
<div class="row mb-2">
<div class="col-6 col-md-4">
<div class="card-label">Início</div>
<div class="card-value">21/01/2027 - 06:00:00</div>
</div>
<div class="col-6 col-md-4">
<div class="card-label">Final</div>
<div class="card-value">28/01/2027 - 10:10:00</div>
</div>
<div class="col-12 col-md-4">
<div class="card-label">Encerramento</div>
<div class="card-value">No horário final previsto</div>
</div>
</div>
<div class="row align-items-center">
<div class="col-6 col-md-4">
<div class="card-label">Valor Atual</div>
<div class="valor">R$ 64.598,90</div>
</div>
<div class="col-6 col-md-4">
<div class="card-label">Lance Mínimo</div>
<div class="card-value">R$ 100,00</div>
</div>
<div class="col-12  text-end mt-2 mt-md-0">
<a href="detalhes/674" rel="noreferrer" target="_blank"
class="btn btn-detalhes">Ver detalhes</a>
</div></div></div></div>
<div class="meu-card mb-p">
<div class="row g-0 flex-column flex-md-row">
<div class="col-12 col-md-3">
<img src="https://www.arremate.lel.br/fotos/1794863657_fachada.jpg" alt="Apartamento 4 D em Uruguaiana"
class="img-card">
</div>
<div class="col-12 col-md-9 p-3">
<div class="d-flex justify-content-between align-items-center mb-2">
<span
class="status-aguardando mb-2">Aguardando início do leilão</span>
</div>
<div class=" mb-2">
<span class="card-label">ITEM: </span>
<span class="titulo-item mb-2">Apartamento 4 D em Uruguaiana</span>
</div>
<div class="row mb-2">
<div class="col-6 col-md-4">
<div class="card-label">Início</div>
<div class="card-value">11/02/2027 - 06:00:00</div>
</div>
<div class="col-6 col-md-4">
<div class="card-label">Final</div>
<div class="card-value">08/03/2027 - 11:15:00</div>
</div>
<div class="col-12 col-md-4">
<div class="card-label">Encerramento</div>
<div class="card-value">No horário final previsto</div>
</div>
</div>
<div class="row align-items-center">
<div class="col-6 col-md-4">
<div class="card-label">Cidade</div>
<div class="card-value">Uruguaiana</div>
</div>
<div class="col-6 col-md-4">
<div class="card-label">Valor Atual</div>
<div class="valor">R$ 249.000,00</div>
</div>
<div class="col-6 col-md-4">
<div class="card-label">Lance Mínimo</div>
<div class="card-value">R$ 1.000,00</div>
</div>
<div class="col-12  text-end mt-2 mt-md-0">
<a href="detalhes/694" rel="noreferrer" target="_blank"
class="btn btn-detalhes">Ver detalhes</a>
</div></div></div></div>"""
ARREMATE_DETALHE = r"""<div class="col-md-12 col-lg-9 item-conteudo">
<div class="row border border-item">
<div class="col-md-6">
<p class="text-start">
<span class="font-lable">Tipo de Leilão:</span> leiloes-judiciais <br>
<span class="font-lable">Item:</span> Apartamento 4 D em Uruguaiana                            </p>
</div>
<div class="col-md-6">
<p class="aguardando text-md-end">Início em 11/02/2027 às 06:00:00<br>
</p>
</div>
<div class="col-md-6 text-left fs-obs-8">
<p class="text-start fw-7 fs-8"><p class="MsoNormal" align="center"><strong><u><span>FORMA DE PAGAMENTO</span></u></strong></p>
<p class="MsoNormal"><span>Em 24h.</span></p>
<ol start="1" type="1">
<li class="MsoNormal"><span>A vista.</span></li>
<li class="MsoNormal"><span>Parcelado, com entrada m&iacute;nima de 25% da arremata&ccedil;&atilde;o e saldo em at&eacute; 30 vezes mensais corrigidos. (art 895 CPC). Deve o interessado remeter email para <a href="mailto:marcos.quadros@arremate.lel.br">marcos.quadros@arremate.lel.br</a> informando, antes do leil&atilde;o, a proposta de pagamento parcelado. A proposta n&atilde;o cancelar&aacute; o leil&atilde;o e ser&aacute; juntada no processo somente no caso de n&atilde;o haver lance a vista. </span></li>
</ol>
<p class="MsoNormal" align="center"><strong><u><span>TAXA DE LEIL&Atilde;O</span></u></strong></p>
<p class="MsoNormal"><span>5% pelo arrematante.</span></p>
<p class="MsoNormal" align="center"><strong><u><span>VALOR DO INCREMENTO (lances)</span></u></strong></p>
<p class="MsoNormal"><span>Fixo. R$1.000,00.</span></p></p>
</div>
<div class="col-md-6 ">
<div class="col-12 d-flex ">
<div class="col-6">
<p class="text-md-end andamento fw-7"><span class="font-lable">Valor Atual:</span> </p>
</div>
<div class="col-6">
<p class="text-md-end andamento fw-7">R$ <span
id="valor_694"></span></p>
</div>
</div>
<div class="col-12 d-flex ">
<div class="col-6">
<p class="text-md-end andamento fw-7"><span class="font-lable">Lance Atual:</span></p>
</div>
<div class="col-6">
<p class="text-md-end andamento fw-7"><span
id="ultimolance_694"></span></p>
</div>
</div>
<div class="col-md-12 d-flex  justify-content-center justify-content-md-end"
>
</div>
</div>
<div class="col-md-12 mt-3">
<p class="text-start"><span class="font-lable">Descrição:</span>
<p class="MsoNormal"><strong><span>EXECU&Ccedil;&Atilde;O DE T&Iacute;TULO EXTRAJUDICIAL N&ordm; 5001074-38.2017.8.21.0037/RS&nbsp; 2&ordf; vara civel de uruguaiana. </span></strong><strong><span>EXEQUENTE</span></strong><span>: CONDOMINIO RESIDENCIAL X </span><strong><span>EXECUTADO</span></strong><span>: FULANO DE TAL&nbsp;</span></p>
<p class="MsoNormal"><span>dia 08 de mar&ccedil;o de 2027 a partir das 11h o encerramento dos lances relativos ao primeiro leil&atilde;o pelo valor da avalia&ccedil;&atilde;o. (abrem para lances no site em 11/02/27) </span></p>
<p class="MsoNormal"><span>dia 15 de mar&ccedil;o de 2027 a partir das 11h o encerramento dos lances relativos ao segundo leil&atilde;o pelo valo m&iacute;nimo de 50% da avalia&ccedil;&atilde;o. (abrem para lances no site em 08/03/27)</span></p>
<p class="MsoNormal"><span>Apartamento n&uacute;mero 305 do bloco II, n&uacute;mero 1669 da Rua A, com 4 quartos e demais depend&ecirc;ncias informadas na matr&iacute;cula 218 libro 2 RGI de Uruguaiana-RS. Avaliado em R$250.000,00.&nbsp;</span></p>                            </p>
</div>
<div class="col-md-12 mt-3">
<p class="text-start"><span class="font-color-vermelho">Observação:</span>
<p class="MsoNormal" align="center"><strong><u><span>VALOR MINIMO PARA HOMOLOGA&Ccedil;&Atilde;O</span></u></strong></p>
<p class="MsoNormal"><span>Primeiro leil&atilde;o o valor da avalia&ccedil;&atilde;o.</span></p>
<p class="MsoNormal"><span>Segundo leil&atilde;o a metade do valor da avalia&ccedil;&atilde;o.</span></p>                                </p>
</div>
<div class="col-md-6 mt-3">
<p class="text-start mt-0">
<a href="https://www.arremate.lel.br/arquivos/1794863657_edital.pdf" rel="noreferrer"
target="_blank">
<img src="assets/img/edital.png" width="20" alt="">
<span class="font-lable fw-7">
1794863657_edital.pdf</span>
</a>
</p>
</div>
<div class="row g-2 galeria">
<div class="col-12 text-left text-md-left alert alert-success">
<p><i class="ri-alert-fill mr-2"></i><b>ATENÇÃO</b> - Todas as
imagens são meramente ilustrativas e não indicam exatamente o local, forma, quantidade,
qualidade ou funcionamento do bem.</p>
</div>
<div class="col-12 col-sm-6 col-md-4 col-lg-3 mt-5">
<div class="galeria-item">
<a class="glightbox" data-gallery="galeria" data-pswp-width="1326"
data-pswp-height="641"
href="https://www.arremate.lel.br/fotos/1794863657_fachada.jpg">
<img src="https://www.arremate.lel.br/fotos/1794863657_fachada.jpg">
</a>
</div>
</div>
</div>
</div>
</div>
<div class="col-md-12 col-lg-3 item-conteudo">
<div id="lista-lances" class="lista-lances">A"""
ARREMATE_VENDA = r"""<div class="col-12 mt-10 galeria">
<div class="card card-custom p-4">
<div class="mb-1">
<span class="text-muted">Venda Direta</span>
<h4 class="fw-bold mb-0">20 hectares BR290 ALEGRETE RS</h4>
</div>
<div class="descricao">
<p><span class="fontstyle0">Venda direta de im&oacute;vel pela Justi&ccedil;a do Trabalho &ndash; RS. TRT4</span></p><br />
<p>&nbsp;</p><br />
<p><span class="fontstyle0">Uma fra&ccedil;&atilde;o de campo, situada em Alegrete &ndash; RS, margem direita do Arroio Caver&aacute;, correspondente a uma faixa de terra que tem seu in&iacute;cio na estrada federal BR 290 e corre no sentido paralelo &agrave; estrada municipal que demanda ao Caver&aacute;, at&eacute; alcan&ccedil;ar o arroio do mesmo nome, fra&ccedil;&atilde;o essa com &aacute;rea de 200.000m2, com matos e aramados correspondentes e confrontando ao norte com BR 290, sul com Arroio Caver&aacute;, leste com restante da propriedade dos propriet&aacute;rios e oeste com a estrada municipal que vai ao Arroio Caver&aacute; e demais caracter&iacute;sticas e confronta&ccedil;&otilde;es de acordo com a matri&iacute;cula 6379 RGI de Alegrete &ndash; RS, avaliada em R$3.600.000,00.</span></p><br />
<p>&nbsp;</p><br />
<p><span class="fontstyle0">Desconto de 40% para proposta, entrada de 25% e saldo em at&eacute; 30 vezes mais SELIC, taxa de 5% ao leiloeiro.</span>&nbsp;</p><br />
<p>Prazo de envio das propostas ate dia 10/03/2027</p>                        </div>
<div class="mb-3">
<div class="col-4 d-flex">
<div class="col-1">
</div>
<div class="col-11">
<a href="https://www.arremate.lel.br/arquivos/1797523899_Edital_de_Alienacao_por_Iniciativa_Particular_ID_a8ad352_Processo_0020537-17_2016_5_04_0811.pdf" target="_blank" rel="noreferrer">
<span class="">1797523899_Edital_de_Alienacao_por_Iniciativa_Particular_ID_a8ad352_Processo_0020537-17_2016_5_04_0811.pdf</span>
</a>
</div>
</div>
</div>
<div class="row g-3 ">
<div class="col-6 col-md-3">
<a href="https://www.arremate.lel.br/fotos/1797523896_3.jpg" class="glightbox" data-gallery="galeria-707">
<img src="https://www.arremate.lel.br/fotos/thumb_1797523896_3.jpg" class="thumb-img">
</a>
</div>
<div class="col-6 col-md-3">
<a href="https://www.arremate.lel.br/fotos/1797523895_2.jpg" class="glightbox" data-gallery="galeria-707">
<img src="https://www.arremate.lel.br/fotos/thumb_1797523895_2.jpg" class="thumb-img">
</a>
</div>
</div>
<div class="card-footer">
Interessado, neste item? Entre em contato.<br>
E-Mail: <a href="mailto:marcos.quadros@arremate.lel.br" rel="noreferrer" target="_blank">
marcos.quadros@arremate.lel.br                            </a><br>
WhatsApp: <a href="https://api.whatsapp.com/send?phone=5555999477515&text=Contato via Site" target="_blank" rel="noreferrer"> (55) 99947.7515</a><br>
</div>
</div>
</div>
</div>"""


def test_arremate():
    origem = "https://www.arremate.lel.br"
    paginas = {"leiloes-judiciais": ARREMATE_LISTA, "venda-direta": ARREMATE_VENDA, "detalhes/694": ARREMATE_DETALHE}
    sessao = individuais.Sessao(origem)
    sessao.get = lambda caminho, *a, **k: paginas.get(caminho.lstrip("/"), "<p>No momento não há itens em leilão na categoria X.</p>")
    guardado, sites_individuais_5.time.sleep = sites_individuais_5.time.sleep, (lambda s: None)
    try:
        lista = sites_individuais_5.arremate_listar(sessao)
    finally:
        sites_individuais_5.time.sleep = guardado
    ap, campo = f"{origem}/detalhes/694", f"{origem}/venda-direta#707"
    assert list(lista) == [ap, campo]                                   # o gado fica de fora
    site = {"dominio": "arremate.lel.br", "origin": origem}
    x = individuais.ler_lote(site, ap, ARREMATE_DETALHE, dict(lista[ap]))
    assert set(x) == set(COLUNAS)
    assert (x["titulo"], x["cidade"], x["uf"], x["tipo_padronizado"], x["judicial"]) == ("Apartamento 4 D em Uruguaiana", "Uruguaiana", "RS", "apartamento", True)
    assert (x["processo"], x["exequente"], x["executado"]) == ("5001074-38.2017.8.21.0037", "CONDOMINIO RESIDENCIAL X", "FULANO DE TAL")
    assert (x["data_1_praca"], x["data_2_praca"], x["lance_inicial_1"], x["lance_inicial_2"], x["valor_avaliacao"]) == \
        ("2027-03-08T11:00:00", "2027-03-15T11:00:00", 250000, 125000, 250000)
    assert (x["incremento"], x["comissao_pct"], x["parcelas_max"], x["matricula_texto"]) == (1000, 5, 30, "218")
    assert x["url_edital"].endswith("/arquivos/1794863657_edital.pdf") and x["qtd_fotos"] == 1
    y = individuais.ler_lote(site, campo, ARREMATE_VENDA, {k: v for k, v in lista[campo].items() if k != "_pedir"})   # como o coletor
    assert set(y) == set(COLUNAS)
    assert (y["lote_id"], y["venda_direta"], y["judicial"], y["tipo_padronizado"], y["cidade"], y["uf"]) == ("vd-707", True, True, "rural", "Alegrete", "RS")
    assert (y["valor_avaliacao"], y["area_terreno_texto"], y["data_limite_propostas"], y["comissao_pct"]) == (3600000, 200000, "2027-03-10T00:00:00", 5)
    assert y["processo"] == "0020537-17.2016.5.04.0811" and y["qtd_fotos"] == 2 and "Iniciativa_Particular" in y["url_edital"]
    assert individuais.lote_aberto(x, hoje="2026-12-21") and individuais.lote_aberto(y, hoje="2026-12-21")


if __name__ == "__main__":
    for nome, f in list(globals().items()):
        if nome.startswith("test_"):
            f()
            print("ok", nome)
