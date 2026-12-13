"""
Testes do leitor da Mega Leilões sem rede (lote judicial real J131598 de 09/12/2026, só os trechos usados).

    python -m tests.test_megaleiloes
"""
import sys

sys.path.insert(0, ".")
from scrapers.leiloeiros.comum import COLUNAS
from scrapers.leiloeiros.megaleiloes import fim_do_relogio, fotos_do_lote, linha_do_lote, lote_aberto, pracas

SITE = {"dominio": "megaleiloes.com.br", "origin": "https://www.megaleiloes.com.br", "leiloeiros": "", "estados": ""}
URL = ("https://www.megaleiloes.com.br/imoveis/terrenos-e-lotes/sp/aguas-de-santa-barbara/"
       "direitos-sobre-terreno-450-m2-santa-barbara-resort-residence-aguas-de-santa-barbara-sp-j131598")

PAGINA = """
<ol class="breadcrumb hidden-xs" itemscope="" itemtype="https://schema.org/Product" itemprop="item"><li itemscope itemprop="itemListElement" itemtype="http://schema.org/ListItem"><a href="https://www.megaleiloes.com.br/" itemprop="item" itemtype="https://schema.org/Product"><span itemprop="name">Mega Leilões</span></a><meta itemprop="position" content="1"></li>
<li itemscope itemprop="itemListElement" itemtype="http://schema.org/ListItem"><a href="https://www.megaleiloes.com.br/imoveis" itemprop="item" itemtype="https://schema.org/Product"><span itemprop="name">Imóveis</span></a><meta itemprop="position" content="2"></li>
<li itemscope itemprop="itemListElement" itemtype="http://schema.org/ListItem"><a href="https://www.megaleiloes.com.br/imoveis/terrenos-e-lotes" itemprop="item" itemtype="https://schema.org/Product"><span itemprop="name">Terrenos e Lotes</span></a><meta itemprop="position" content="3"></li>
<li itemscope itemprop="itemListElement" itemtype="http://schema.org/ListItem"><a href="https://www.megaleiloes.com.br/imoveis/terrenos-e-lotes/sp" itemprop="item" itemtype="https://schema.org/Product"><span itemprop="name">São Paulo</span></a><meta itemprop="position" content="4"></li>
<li itemscope itemprop="itemListElement" itemtype="http://schema.org/ListItem"><a href="https://www.megaleiloes.com.br/imoveis/terrenos-e-lotes/sp/aguas-de-santa-barbara" itemprop="item" itemtype="https://schema.org/Product"><span itemprop="name">Águas de Santa Bárbara</span></a><meta itemprop="position" content="5"></li>
</ol>
<h1 class="section-header">
                    Direitos sobre Terreno 450 m² - Santa Bárbara Resort Residence - Águas de Santa Bárbara - SP                </h1>
<div class="batch-type">Judicial</div>
<div class="header">
                                            Valor inicial
                                    </div>
                <div class="value">
                                            R$ 63.760,79                                    </div>
<div class="header">Leilão</div>
        <div class="value">
                            ML35193                    </div>
<div class="header">Código Lote</div>
        <div class="value">
            J131598        </div>
<div class="header">Visitas</div>
        <div class="value">6.728</div>
<div class="header">Habilitados</div>
        <div class="value">0</div>
<div class="header">Lances</div>
        <div class="value">0</div>
<div class="header">Localização</div>
                            <div class="value">
                                Rua 240, Thermas de Santa Bárbara, Águas de Santa Bárbara, SP                            </div>
<div class="header">Vara</div>
                                <div class="value">
                                    9ª Vara Cível do Foro Regional de Santo Amaro/SP                                </div>
<div class="header">Forum</div>
                                <div class="value">
                                    9ª Vara Cível do Foro Regional de Santo Amaro/SP                                </div>
<div class="header">Leiloeiro</div>
                            <div class="value">
                                                                    Fernando José Cerello G. Pereira <br>
                                    JUCESP Nº 844 - Leiloeiro oficial do Estado de São Paulo<br>
                                    JUCEMG Nº 1192 - Leiloeiro oficial do Estado de Minas Gerais<br>
                                    JUCEMAT Nº 73 - Leiloeiro oficial do Estado de Mato Grosso<br>
                                                            </div>
<div class="header">Processo</div>
                                <div class="value">
                                    





            <a href="https://esaj.tjsp.jus.br/" title="Consultar situação no TJ/SP" rel="nofollow, noindex" target="_blank" data-toggle="tooltip" data-placement="top">0040989-81.2019.8.26.0002 (1003876-76.2019.8.26.0002)</a>                                    </div>
<div class="header">Controle</div>
                                <div class="value">
                                    Não aplicável                                </div>
<div class="header">Autor</div>
                                <div class="value">
                                    MOMENTUM EMPREENDIMENTOS IMOBILIÁRIOS LTDA                                </div>
<div class="header">Réu</div>
                                <div class="value">
                                    MARLI APARECIDA DA CUNHA SILVA                                </div>
<div class="header">Valor de Avaliação</div>
                            <div class="value">
                                R$ 63.760,79                                 (
                                    Sessenta e três mil, setecentos e sessenta reais e setenta e nove centavos)
                                     em
                                        12/2026                                        , que será atualizado até a data da alienação
                                            conforme
                                            tabela de atualização monetária do TJ/
                                            SP                                                                            .
                                                            </div>
<div class="header">Último Lance</div>
                    <div class="value">
                                                    Faça sua oferta!
                                            </div>
<div class="header">Incremento</div>
                    <div class="value">
                        R$ 1.000,00                    </div>
<div class="row-2" style="padding-right: 20px;">
                <div class="instance-text">
                    Aberto para lances                </div>
                                    <div class="instance first active">
                        <span class="card-first-instance-date">
                            <b>1ª Praça:</b> 10/12/2026 às 11:00                        </span>
                        <span style="font-size: 10px; text-transform: uppercase; display: block;">Horário de Brasília</span>
                        <span class="card-instance-value">
                            R$ 63.760,79                        </span>
                    </div>
                    <div class="instance active">
                        <span class="card-second-instance-date">
                            <b>2ª Praça:</b> 01/02/2027 às 11:00                        </span>
                        <span style="font-size: 10px; text-transform: uppercase; display: block;">Horário de Brasília</span>
                        <span class="card-instance-value">
                            R$ 38.256,47                        </span>
                    </div>
                                                                    </div>
                            <div class="timer"
<div id="tab-description" class="tab-pane active"><div class="content">
        DIREITOS SOBRE O LOTE N° 02 DA QUADRA "JP", COM ÁREA DE 450M², DO LOTEAMENTO THERMAS DE STA. BÁRBARA - I (ATUALMENTE DENOMINADO STA. BÁRBARA RESORT RESIDENCE), loteamento esse Matriculado sob o nº 6.600 do CRI de Cerqueira Cesar/SP (R.3): O Lote n° 02, quadra "JP", forma regular com área de 450,00m2, confrontando pela frente com a Rua 240, medindo 15m de fundos e confrontando com o lote 22, do esquerdo lado 30m, confrontando com o lote 01, do lado direito 30m, confrontando com o lote 03, do loteamento Thermas de Santa Bárbara – I, atualmente denominado Santa Bárbara Resort Residence.<br />

<br />

CONSTA NO LAUDO DE AVALIAÇÃO (fls. 355/362) que se trata de um lote de terreno urbano, sem edificações. Localização: Rua 240, Lote 02, da quadra "JP", Gleba I, Bairro Santa Bárbara Resort Residence, Cidade de Águas de Santa Bárbara/SP.<br />

<br />

OBSERVAÇÃO: (cortado)</div>
<a class="btn-download" href="https://cdn1.megaleiloes.com.br/batches/131598/megaleiloes_edital_J131598_261117-133213.pdf" rel="nofollow" target="_blank"><span>Edital</span>
<a class="btn-download" href="https://cdn1.megaleiloes.com.br/batches/131598/megaleiloes_laudo_J131598_261117-133213.pdf" rel="nofollow" target="_blank"><span>Laudo de Avaliação</span>
<a class="btn-download" href="https://www.megaleiloes.com.br/megaleiloes-modelo-de-proposta-pf-ou-pj.pdf" rel="nofollow" target="_blank"><span>Modelo de Proposta Parcelada</span>
"https://cdn1.megaleiloes.com.br/batches/131598/c8cce860bac303bf190fd31c826f0abd_1024x768.jpg"
"""

# lote extrajudicial: "Início" (abertura) + "Data" (encerramento) num bloco só, com um valor
PRACA_UNICA = """<div class="row-2" style="padding-right: 20px;">
  <div class="instance-text"> Aberto para lances </div>
  <div
      class="instance active">
      <span class="card-first-instance-date"><b>Início:</b> 27/11/2026 às 10:00 </span>
      <span class="card-first-instance-date"><b>Data:</b> 14/12/2026 às 10:56</span>
      <span class="card-instance-value"> R$ 255.800,00 </span>
  </div>
</div>
<div class="timer"></div>
<script>$('.countdown_end').countdown({until: new Date(2026, 11, 14, 10, 56), serverSync: serverTime});</script>"""


def test_linha():
    r = linha_do_lote(PAGINA, SITE, URL, hoje="2026-12-09T12:00:00")
    assert set(r) == set(COLUNAS)
    assert r["lote_id"] == "J131598" and r["leilao_codigo"] == "ML35193"
    assert r["judicial"] is True and r["modalidade"] == "Judicial"
    assert r["tipo_imovel"] == "Terrenos e Lotes" and (r["cidade"], r["uf"]) == ("Águas de Santa Bárbara", "SP")
    assert r["data_1_praca"] == "2026-12-10T11:00:00" and r["data_2_praca"] == "2027-02-01T11:00:00"
    assert (r["lance_inicial_1"], r["lance_inicial_2"]) == (63760.79, 38256.47)
    assert r["valor_avaliacao"] == 63760.79 and r["incremento"] == 1000 and r["visitas"] == 6728
    assert r["processo"] == "0040989-81.2019.8.26.0002"
    assert r["exequente"].startswith("MOMENTUM") and r["executado"] == "MARLI APARECIDA DA CUNHA SILVA"
    assert r["vara"] == "9ª Vara Cível do Foro Regional de Santo Amaro/SP"
    assert r["url_edital"].endswith(".pdf") and r["qtd_fotos"] == 1
    assert r["area_terreno_texto"] == 450.0 and lote_aberto(r, "2026-12-09T12:00:00")


def test_praca_unica():
    assert pracas(PRACA_UNICA) == [("Data", "2026-12-14T10:56:00", 255800.0)]
    assert fim_do_relogio(PRACA_UNICA) == "2026-12-14T10:56:00"
    assert not lote_aberto({"status_lote": "Vendido", "data_encerramento": "2027-01-01T00:00:00"}, "2026-12-09")


def test_fotos_do_lote():
    h = ('"https://cdn1.megaleiloes.com.br/batches/132169/aa11_670x380.jpg" '
         '"https://cdn1.megaleiloes.com.br/batches/132169/bb22_320x240.jpg" '
         '"https://cdn1.megaleiloes.com.br/batches/132169/bb22_1024x768.jpg" '
         '"https://cdn1.megaleiloes.com.br/batches/999999/cc33_1024x768.jpg"')     # outro lote: fica de fora
    assert fotos_do_lote(h, "X132169") == ["https://cdn1.megaleiloes.com.br/batches/132169/aa11_670x380.jpg",
                                           "https://cdn1.megaleiloes.com.br/batches/132169/bb22_1024x768.jpg"]


if __name__ == "__main__":
    for nome, fn in list(globals().items()):
        if nome.startswith("test_"):
            fn()
            print("ok", nome)
