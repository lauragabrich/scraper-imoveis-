"""
Testes do leitor dos sites SOLEON sem rede (lote real da Moraes Leilões de 09/12/2026, encurtado).

    python -m tests.test_soleon
"""
import json
import sys

sys.path.insert(0, ".")
from scrapers.leiloeiros.comum import COLUNAS
from scrapers.leiloeiros.soleon import cartoes, data_passou, linha_do_lote, lote_aberto, situacao, subtipos

SITE = {"dominio": "moraesleiloes.com.br", "origin": "https://www.moraesleiloes.com.br",
        "leiloeiros": "TIAGO BRUNELLI DE MORAES", "estados": "RIO GRANDE DO SUL"}

PAGINA = """
  <div class="container detalhes-lote" id="lote_14150">
      <div class="px-1 text-center">
        <h1 class="float-lg-left">LOTE 007</h1>
        <h1>APARTAMENTO RUA DOS MAIAS</h1>
      </div>
      <div class="carousel-inner">
        <div class="carousel-item item active"><a href="https://d1s7n1w21nyk90.cloudfront.net/bens/0000012692/img-12692-6819195a5ead7.jpg" rel="prettyPhoto[carouselItem]"><div class="img-cover"></div></a></div>
      </div>
          <div id="status_lote" class="mb-3">
    <div class="label_lote aberto_lance">Aberto para Lances</div>
  </div>
      <div class="sem-lance">
                <h5 class="text-center">LANCE INICIAL</h5>
                <h3 class="text-center mb-3" id="lance_inicial">R$167.100,00</h3>
                <h6 class="text-center mb-1" id="obs_lance"><hr class="my-1"><div> + <em>Comissão: 7%</em></div></h6>
          </div>
      <div class="text-center mt-2"><span><i class="fa fa-gavel"></i> <em>Incremento Mínimo: R$500,00</em></span></div>
      <div class="text-center mb-1"><span><i class="far fa-eye"></i> visualizações: 10190 </span></div>
        <div class="my-2 p-2 border rounded text-center">
          <h5 class=text-center>LEILOEIRO OFICIAL</h5>
          TIAGO BRUNELLI DE MORAES<br>
          JUCISRS 205/04
        </div>
        <div class="my-2 p-2 border rounded text-center">
          <a href="https://www.moraesleiloes.com.br/leilao/970/lotes">
          <h5>1º Juízado da 1ª Vara Cível do Foro Regional do Zona Norte da Comarca de Porto Alegre</h5>
      </a>
<div>LEILÃO processo eletrônico nº 5003910-54.2022.8.21.5001-CONDOMÍNIO RESERVA DO SONHOS X VILSON AVILA DA SILVA</div>
      <h6 class="text-center">LEILÃO JUDICIAL</h6>
  <h6 class="text-center">Online (Ao Vivo)</h6>
                <h6 class="text-center border-top p-2 m-0">
          <strong>Data de abertura para lances:</strong><br> 09/10/2026 às 10:00
        </h6>
                          <h6 class="text-center border-top p-2 m-0"><strong>Data 1º Leilão:</strong> 10/12/2026 10:00</h6>
                          <h6 class="text-center border-top p-2 m-0"><strong>Lance Inicial:</strong> R$167.100,00</h6>
                  <h6 class="text-center border-top p-2 m-0"><strong>Data 2º Leilão:</strong> 17/12/2026 10:00</h6>
                          <h6 class="text-center border-top p-2 m-0"><strong>Lance Inicial:</strong> R$83.550,00</h6>
          </div>
<div class="border rounded mb-2 pt-2" id="ultimos-lances"></div>
    <div class="arquivos-lote border rounded mb-2 p-2">
      <h4 class="text-center">Documentos</h4>
          <p>
            <a class="btn btn-block btn-outline-secondary" href="https://d1s7n1w21nyk90.cloudfront.net/bens/0000012692/matricula-6abc1c1a3f282.pdf" download="bens/0000012692/matricula-6abc1c1a3f282.pdf" target="_blank">
            MATRÍCULA
            </a>
          </p>
          <p>
            <a class="btn btn-block btn-outline-secondary" href="https://d1s7n1w21nyk90.cloudfront.net/bens/0000012692/edital-6af5ba1cb8b54.pdf" download="bens/0000012692/edital-6af5ba1cb8b54.pdf" target="_blank">
            EDITAL
            </a>
          </p>
                  </div>
              <h5>Detalhes do Lote</h5>
          <div class="mb-3 p-2 border rounded text-justify">
              <p>
    <b>Comitente:</b> 1º Juízado da 1ª Vara Cível do Foro Regional do Zona Norte da Comarca de Porto Alegre
  </p>
              <div>
        <b>Cidade:</b> Porto Alegre/RS
        <br><b>Endereço:</b> Rua dos Maias, 1103- Apartamento nº 501 , Bloco 04
                  <br /><b>Matrícula:</b> 63.118 do RI da 6ª Zona da Comarca de Porto Alegre/RS
              </div>
  <div>
    <b>Descrição: </b>Apartamento nº 501 , Bloco 04 do CONDOMÍNIO RESERVA DO SONHOS, com área total de 81,21 m², sendo área  privativa de 41,19 m² e a área real de uso comum de divisão proporcional 40,02 m². Bairro Santa Rosa de Lima. Matrícula nº 63.118 do RI da 6ª Zona da Comarca de Porto Alegre/RS.  </div>
      <br /><b>Processo:</b> 5003910-54.2022.8.21.5001
      <br /><b>Vara:</b> 2ª Vara Cível do Foro Regional do Sarandi da Comarca de Porto Alegre
      <br /><b>Comarca:</b> PORTO ALEGRE
      <br /><b>Exequente:</b> CONDOMÍNIO RESERVA DO SONHOS
      <br /><b>Executado:</b> VILSON AVILA DA SILVA
                        </div>
            <h5>Localização do Imóvel</h5>
            <div class="mb-3 p-2 border rounded">
              <p>
                <b>Endereço:</b> Rua dos Maias, 1103- Apartamento nº 501 , Bloco 04
                 - Rubem Berta                 <br><b>Cidade:</b> Porto Alegre / RS
                 - <b>CEP:</b> 91170-200               </p>
            </div>
  <footer class="tema-white"></footer>
"""

LISTA = """
<select name="categoria_id" class="form-control"><option value="">Todas</option><option value="1">IM&Oacute;VEIS</option>
<option value="69">-- Apartamento</option><option value="2">-- Casa</option></select>
<div class="lote ">
  <a href="https://www.moraesleiloes.com.br/item/14150/detalhes?page=1" class="rounded"></a>
  <div class="bd-highlight mb-2 label_lote aberto_lance">Aberto para Lances</div>
</div>
<div class="lote ">
  <a href="https://www.moraesleiloes.com.br/item/17001/detalhes?page=1" class="rounded"></a>
  <div class="bd-highlight mb-2 label_lote cancelado">Cancelado</div>
</div>
"""


def test_linha_do_lote():
    l = linha_do_lote(PAGINA, SITE, "14150", tipo="Apartamento")
    assert set(l) == set(COLUNAS)
    assert l["numero_lote"] == "007" and l["titulo"] == "APARTAMENTO RUA DOS MAIAS"
    assert l["url_lote"] == "https://www.moraesleiloes.com.br/item/14150/detalhes"
    assert l["leilao_id"] == "970" and l["url_leilao"].endswith("/leilao/970/lotes")
    assert l["modalidade"] == "LEILÃO JUDICIAL" and l["judicial"] is True and l["venda_direta"] is False
    assert l["status_lote"] == "Aberto para Lances"
    assert l["data_1_praca"] == "2026-12-10T10:00:00" and l["data_2_praca"] == "2026-12-17T10:00:00"
    assert l["lance_inicial_1"] == 167100.0 and l["lance_inicial_2"] == 83550.0
    assert l["comissao_pct"] == 7.0 and l["incremento"] == 500.0 and l["visitas"] == 10190
    assert l["cidade"] == "Porto Alegre" and l["uf"] == "RS" and l["bairro"] == "Rubem Berta"
    assert l["cep"] == "91170-200" and l["endereco"].startswith("Rua dos Maias, 1103")
    assert l["processo"] == "5003910-54.2022.8.21.5001" and l["executado"] == "VILSON AVILA DA SILVA"
    assert l["comarca"] == "PORTO ALEGRE" and l["comitente"].startswith("1º Juízado")
    assert l["url_matricula"].endswith("matricula-6abc1c1a3f282.pdf") and l["url_edital"].endswith(".pdf")
    assert l["qtd_fotos"] == 1 and l["tipo_imovel"] == "Apartamento"
    assert l["area_privativa_texto"] == 41.19 and l["area_total_texto"] == 81.21
    assert l["matricula_texto"] == "63118"
    assert json.loads(l["json_original"])["status_classe"] == "aberto_lance"


def test_lista_e_subtipos():
    c = cartoes(LISTA)
    assert [x["id"] for x in c] == ["14150", "17001"]
    assert [lote_aberto(x["status_classe"], x["status"]) for x in c] == [True, False]
    assert subtipos(LISTA) == [("1", "IMÓVEIS"), ("69", "Apartamento"), ("2", "Casa")]


def test_situacao():
    assert situacao(PAGINA) == ("aberto_lance", "Aberto para Lances")
    assert not lote_aberto("sustado", "Suspenso")
    assert not lote_aberto("sem_licitante", "Sem Licitante")
    assert lote_aberto("venda_direta", "Venda Direta") and lote_aberto("em_breve", "Em Breve")


def test_data_passou():
    # "Divulgação" com praças de 2024 (Leilões Gold em 21/12/2026): sai; venda direta e lote sem data ficam
    assert data_passou({"status_lote": "Divulgação", "data_encerramento": "2024-09-09T10:00:00"}, hoje="2026-12-21")
    assert not data_passou({"status_lote": "Aberto para Lances", "data_encerramento": "2026-12-21T10:00:00"}, hoje="2026-12-21")
    assert not data_passou({"status_lote": "Venda Direta", "data_encerramento": "2024-09-09T10:00:00"}, hoje="2026-12-21")
    assert not data_passou({"status_lote": "Em Breve", "data_encerramento": None}, hoje="2026-12-21")


if __name__ == "__main__":
    for nome, f in list(globals().items()):
        if nome.startswith("test_"):
            f()
            print("ok", nome)
