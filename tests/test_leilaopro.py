"""
Testes do leitor dos sites Leilão Pro sem rede (páginas reais de 09/12/2026, encurtadas).

    python -m tests.test_leilaopro
"""
import json
import sys

sys.path.insert(0, ".")
from scrapers.leiloeiros.comum import COLUNAS, lote_de_teste, texto_de_imovel, titulo_de_nao_imovel
from scrapers.leiloeiros.leilaopro import eh_imovel, leilao, linha_do_lote, lote_aberto

SITE = {"dominio": "gabrielleiloes.com.br", "origin": "https://www.gabrielleiloes.com.br",
        "leiloeiros": "GABRIEL SILVA DA ROSA", "estados": "RIO GRANDE DO SUL"}
URL = "https://www.gabrielleiloes.com.br/leilao/leiloes-de-imoveis-2/lote_id/1269"

LEILAO = """
<script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"Event","name":"LEILÕES DE IMÓVEIS",
"eventStatus":"https://schema.org/EventScheduled","startDate":"2027-03-09T10:00:00-03:00","endDate":"2027-03-16T10:00:00-03:00"},
{"@type":"ItemList","numberOfItems":2,"itemListElement":[
{"@type":"ListItem","position":1,"item":{"@type":"Product","name":"Apartamento nº 602, da Torre 01","url":"https://www.gabrielleiloes.com.br/leilao/leiloes-de-imoveis-2/lote_id/1269","sku":"LOTE-002","offers":{"price":"300000.00"}}},
{"@type":"ListItem","position":2,"item":{"@type":"Product","name":"CHEVROLET/ONIX 1.4MT LTZ","url":"https://www.gabrielleiloes.com.br/leilao/leiloes-de-imoveis-2/lote_id/1270","sku":"LOTE-003","offers":{"price":"20000.00"}}}]}]}</script>
<h3 class="card-title text-center text-md-left mb-3">LEILÕES DE IMÓVEIS</h3>
<div class="info-box"><small class="text-muted d-block mb-1"><i class="fa fa-calendar"></i> 1ª DATA</small>
<strong class="text-dark">TER. - 09/03/2027 <i class="fa fa-clock ml-2"></i> 10:00</strong></div>
<div class="info-box"><small class="text-muted d-block mb-1"><i class="fa fa-calendar"></i> 2ª DATA</small>
<strong class="text-dark">TER. - 16/03/2027 <i class="fa fa-clock ml-2"></i> 10:00</strong></div>
"""

LOTE = """
<select id="lotes"><option>LOTE 001</option><option>LOTE 002</option></select>
<script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"Product","name":"Apartamento nº 602, da Torre 01, do Condomínio Porto Trinidad, Novo Hamburgo/RS",
"image":["https://www.gabrielleiloes.com.br/uploads/media/default/0001/05/foto1.jpg"],"sku":"LOTE-002",
"offers":{"@type":"Offer","price":"300000.00","availability":"https://schema.org/InStock"}}]}</script>
<h1 class="card-lote-title">
 LOTE 002 </h1>
<div class="lote-status-ribbon" data-status="" style="display: none;"></div>
<div class="valores-container mt-4 mt-md-0">
 <div class="valor-card">
 <div class="valor-titulo lance-inicial-titulo">LANCE INICIAL</div>
 <div class="valor-preco lance-inicial-valor lance-valor-1269">R$ 300.000,00</div>
 </div>
 <div class="valor-card valor-comissao">
 <div class="valor-titulo">COMISSÃO</div>
 <div class="valor-preco lance-comissao-valor">R$ 9.000,00</div>
 <div class="valor-subtitulo">3% SOBRE O VALOR DE AVALIAÇÃO</div>
 </div>
 <div class="card-body text-center"><h5 class="titulo">LANCE INICIAL 1ª DATA</h5>
 <h4><b>R$ 300.000,00</b ></h4></div>
 <div class="card-body text-center"><h5 class="titulo">LANCE INICIAL 2ª DATA</h5>
 <h4><b>R$ 150.000,00</b ></h4></div>
 <div class="card-body text-center"><h5 class="titulo">INCREMENTO MÍNIMO</h5>
 <h4><b>R$ 1.000,00</b ></h4></div>
</div>
<div class="card card-collapse"><div id="collapseDescricao" class="collapse"><div class="card-body">
<p>Apartamento nº 602, da Torre 01, do Condomínio Porto Trinidad, com área real privativa de 58,22 m², 2 dormitórios.
Matrícula nº 121.773 do Registro de Imóveis de Novo Hamburgo - RS.</p></div></div></div>
<div class="card card-collapse"><div id="collapseObservacoes" class="collapse show"><div class="card-body">
<p class="text-justify">O saldo devedor do contrato na presente data é de R$ 192.961,32</p></div></div></div>
<div class="card card-collapse"><div id="collapseJudiciais" class="collapse"><div class="card-body">
 <div class="info-judicial-content"><span class="info-judicial-label">Número do Processo</span>
 <span class="info-judicial-value">5018652-87.2025.8.21.0019</span></div>
 <div class="info-judicial-content"><span class="info-judicial-label">Vara Judicial</span>
 <span class="info-judicial-value">1º JUIZO DA 3ª VARA CÍVEL DA COMARCA DE NOVO HAMBURGO</span></div>
 <div class="partes-processo-container">
 <div class="parte-processo exequente">
 <div class="parte-header"><h6>Parte Exequente</h6></div>
 <div class="parte-content">
 <div class="parte-item"><span>CONDOMINIO PORTO TRINIDAD</span></div>
 </div>
 </div>
 <div class="parte-processo executada">
 <div class="parte-header"><h6>Parte Executada</h6></div>
 <div class="parte-content">
 <div class="parte-item"><span>DEBORAH EVELIN ENGELMANN</span></div>
 </div>
 </div>
 </div>
</div></div></div>
<div class="card card-collapse"><div id="collapseDocumentos" class="collapse"><div class="card-body">
 <div class="documento-item">
 <div class="documento-icon"><i class="fas fa-file-pdf"></i></div>
 <div class="documento-content">
 <h5 class="documento-titulo">Edital</h5>
 <div class="documento-acoes">
 <a href="/media/download/4799" class="btn-documento download">Download</a>
 <a target="_blank" href="/uploads/media/documentos_bem/0001/05/edital.pdf" class="btn-documento visualizar">Visualizar</a>
 </div>
 </div>
 </div>
 <div class="documento-item">
 <div class="documento-icon"><i class="fas fa-file-pdf"></i></div>
 <div class="documento-content">
 <h5 class="documento-titulo">Matrícula 121.773</h5>
 <div class="documento-acoes">
 <a href="/media/download/4800" class="btn-documento download">Download</a>
 <a target="_blank" href="/uploads/media/documentos_bem/0001/05/matricula.pdf" class="btn-documento visualizar">Visualizar</a>
 </div>
 </div>
 </div>
</div></div></div>
<div class="card card-collapse"><div id="collapseInformacoes" class="collapse"><div class="card-body">
 <h5 class="info-adicional-titulo">Data do Leilão</h5>
 <p class="info-adicional-valor">TER. - 09/03/2027</p>
 </div></div></div>
<footer>Rua do leiloeiro, Sala 1102</footer>
"""

VENDA_DIRETA = """
<ol class="breadcrumb">
 <li class="breadcrumb-item"><a href="/"><i class="fa fa-home fa-fw"></i> HOME</a></li>
 <li class="breadcrumb-item"><a href="/venda-direta">VENDA DIRETA</a></li>
 <li class="breadcrumb-item active">CASA</li>
</ol>
<h4 class="card-title">
 Casa
 </h4>
<span class="float-right"><b>Disponibilizado em:</b> 17/08/2026 17:27:15
<div class="card-body"><h4 class="titulo lance-inicial-titulo">VALOR</h4>
<p class="lance-inicial-valor">R$ 677.000,00</p></div>
<div class="card-body"><h4 class="titulo">COMISSÃO 5%</h4>
<p class="lance-comissao-valor">R$ 33.850,00</p></div>
<div class="card card-collapse"><div id="collapseDescricao" class="collapse"><div class="card-body">
<p>Imóvel situado em Uberlandia, no Bairro Tibery, com area construida de 194,25 m2.</p></div></div></div>
<div class="card card-collapse"><div id="collapseInfoImovel" class="collapse"><div class="card-body">
 <div class="imovel-info-container">
 <div class="info-imovel-item destaque">
 <div class="info-imovel-content">
 <h5 class="info-imovel-titulo">Localização</h5>
 <p class="info-imovel-valor">UBERLÂNDIA / MG</p>
 <p class="info-imovel-detalhe">TIBERY</p>
 </div>
 </div>
 <div class="info-imovel-item">
 <div class="info-imovel-content">
 <h5 class="info-imovel-titulo">Endereço</h5>
 <p class="info-imovel-valor">AVENIDA AUSTRÁLIA, 1263</p>
 </div>
 </div>
 <div class="info-imovel-item">
 <div class="info-imovel-content">
 <h5 class="info-imovel-titulo">Dimensões</h5>
 <p class="info-imovel-valor"><span class="dimensao-label">Terreno:</span>
 <span class="dimensao-valor">600,00m2m²</span></p>
 <p class="info-imovel-valor"><span class="dimensao-label">Área Construída:</span>
 <span class="dimensao-valor">194,25m2m²</span></p>
 </div>
 </div>
 </div>
</div></div></div>
<div class="card-footer">compartilhar</div>
"""


def test_leilao():
    lei = leilao(LEILAO)
    assert lei["nome"] == "LEILÕES DE IMÓVEIS" and lei["qtd_lotes"] == 2 and len(lei["lotes"]) == 2
    assert lei["datas"] == {1: "2027-03-09T10:00:00", 2: "2027-03-16T10:00:00"}
    assert lei["lotes"][0]["preco"] == 300000.0
    assert titulo_de_nao_imovel(lei["lotes"][1]["nome"]) and not titulo_de_nao_imovel(lei["lotes"][0]["nome"])


def test_linha_do_lote():
    lei = leilao(LEILAO)
    assert eh_imovel(LOTE, lei["lotes"][0]["nome"])
    l = linha_do_lote(LOTE, SITE, URL, lei)
    assert set(l) == set(COLUNAS)
    assert l["lote_id"] == "1269" and l["numero_lote"] == "002"
    assert l["url_leilao"].endswith("/leilao/leiloes-de-imoveis-2/lotes/lista")
    assert l["data_1_praca"] == "2027-03-09T10:00:00" and l["data_2_praca"] == "2027-03-16T10:00:00"
    assert l["lance_inicial_1"] == 300000.0 and l["lance_inicial_2"] == 150000.0
    assert l["lance_inicial_atual"] == 300000.0 and l["incremento"] == 1000.0 and l["comissao_pct"] == 3.0
    assert l["processo"] == "5018652-87.2025.8.21.0019" and l["judicial"] is True
    assert l["exequente"] == "CONDOMINIO PORTO TRINIDAD" and l["executado"] == "DEBORAH EVELIN ENGELMANN"
    assert l["url_edital"].endswith("/edital.pdf") and l["url_matricula"].endswith("/matricula.pdf")
    assert l["descricao"].startswith("Apartamento nº 602") and "Sala 1102" not in l["descricao"]
    assert l["observacao"].startswith("O saldo devedor")
    assert l["qtd_fotos"] == 1 and l["area_privativa_texto"] == 58.22 and l["quartos_texto"] == 2
    assert l["matricula_texto"] == "121773"
    assert lote_aberto(l, hoje="2026-12-09") and not lote_aberto(l, hoje="2027-04-01")
    assert not lote_aberto(dict(l, status_lote="VENDIDO"), hoje="2026-12-09")


def test_venda_direta():
    url = "https://www.pessoaleiloes.com.br/venda-direta/bem_id/147"
    assert eh_imovel(VENDA_DIRETA, "Casa")
    l = linha_do_lote(VENDA_DIRETA, {"dominio": "pessoaleiloes.com.br", "origin": "https://www.pessoaleiloes.com.br"}, url)
    assert l["lote_id"] == "vd-147" and l["venda_direta"] is True and l["modalidade"] == "Venda Direta"
    assert l["lance_inicial_atual"] == 677000.0 and l["comissao_pct"] == 5.0
    assert l["cidade"] == "UBERLÂNDIA" and l["uf"] == "MG" and l["bairro"] == "TIBERY"
    assert l["endereco"] == "AVENIDA AUSTRÁLIA, 1263"
    assert l["area_terreno"] == 600.0 and l["area_construida"] == 194.25
    assert l["tipo_imovel"] == "CASA" and l["categoria"] == "Imóveis"
    assert json.loads(l["json_original"])["disponibilizado_em"] == "2026-08-17T17:27:00"
    assert lote_aberto(l)


def test_texto_de_imovel():
    assert texto_de_imovel("SALA 502, COM 38,45m², LOCALIZADA NO CENTRO EMPRESARIAL GV")
    assert texto_de_imovel("Lote nº 33, Quadra 37, Bairro Centro")
    assert texto_de_imovel("Matricula Nº 84.800")
    assert not texto_de_imovel("Veículo Mercedes Benz/LA mod. 1113")
    assert not texto_de_imovel("Bomba a vácuo", "PROCESSO Nº 1 – EXECUTADA: X LTDA. BEM: Uma bomba a vácuo, marca "
                                                "Mastervac. Depositário: Rua 2900, Sala 1102")
    assert texto_de_imovel("Lote 05", "BEM: Um terreno urbano com 300 m²")
    assert lote_de_teste("LEILÃO TESTE PARA DEMONSTRAÇÃO")


if __name__ == "__main__":
    for nome, f in list(globals().items()):
        if nome.startswith("test_"):
            f()
            print("ok", nome)
