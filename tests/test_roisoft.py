"""
Testes do leitor dos sites Roisoft sem rede (páginas reais de 12/12/2026, encurtadas).

    python -m tests.test_roisoft
"""
import sys

sys.path.insert(0, ".")
from scrapers.leiloeiros.comum import COLUNAS
from scrapers.leiloeiros.roisoft import (categorias, judiciais, linha_do_lote, lote_aberto, lotes_da_lista,
                                         tipo_categoria)

SITE = {"dominio": "teleselimaleiloes.com.br", "origin": "https://www.teleselimaleiloes.com.br",
        "leiloeiros": "GEOLIANO DE SOUZA LIMA", "estados": "GOIÁS"}

LISTA_CARTOES = """
<div id="lotes-content"> <div class="row"> <div class="col-6 col-md-4 col-lg-3 text-center js_leiloes-col js_lote"
 data-rowid="21591" data-grupo="" data-lei_id="3755"> <div class="leiloes-box rounded mb-4 shadow fadeIn cursor-p ">
 <div id="box-title" class="rounded-top py-2 text-white font-weight-bold statuslote LIBERADO_LEILAO" >
 <a href="javascript://" class="text-white hover-unstyled" target="_self"> Lote: 1 - <span>ID: 21591</span> <br />
 <u class='js_blinkEncerra'>ENCERRA:</u> TER, 15/DEZ/2026 - 10h00 </a> </div> <div id="box-content" class="mt-2 px-3">
 <div class="card-title row"> <div class="col-12 text-body text-uppercase font-weight-bold hover-unstyled overflow-h"
 style="height:55px;"> Lote 360m² c/ benfeitorias em Anápolis </div> </div></div></div></div>
"""

LISTA_TABELA = """
<tr rel="6322/onlinelb/leilao/14-12-2026/191870/lote/001" data-rowid="191870" data-grupo="" class="cursor-p js_lote">
 <td class="cbox semClick"> <input type="checkbox" class="semClick" /> </td>
 <td class="font-weight-bold h3 text-center align-middle colGroupLot"> 1 <div class="py-1 border-top border-bottom">ID Bem: 147960</div></td>
 <td class="text-justify"> <div class="container-veja-mais descricao-lote"> <h5>FONTE INVERSORA DE PLASMA VULCANO CUT 62</h5>
 <div class="valores"><strong>VALOR MÍNIMO: R$ 15.754,02</strong></div></div></td></tr>
"""

CATEGORIAS = """<option value='' selected="seletected">Categoria (Todos)</option><option  value='VTS_ID-4' >MOTOS - (25) lotes</option>
<option  value='NA' >Não Definido - (3) lotes</option><option  value='5' >CASA - (2) lotes</option>
<option  value='43' >Casa e Construção - (13) lotes</option><option  value='66' >Área rural - (3) lotes</option>
<option  value='28' >DIVERSOS - (18) lotes</option><option  value='10' >MÁQUINAS E EQUIPAMENTOS - (11) lotes</option>"""

LOTE = """
<span class="h4 mb-0 pl-3 font-weight-bold cursor-p dataToggle" data-toggle="collapse" href="#info-leilao-conteudo" role="button"
 aria-expanded="false" aria-controls="info-leilao-conteudo"> 2ºL- Lote 360m² c/ benfeitorias em Anápolis </span> </div> </div> </div>
<div id="info-leilao-conteudo" class="text-center collapse show"> <div class="row"> <div class="col-12"> </div>
<div class="col-4 col-lg-2 border-right"> <div id="ll-i-leilao-number" class="pt-2"> <span class="font-weight-bold">Número</span><br /> 378/2026 </div>
<div id="ll-i-leilao-type" class="pt-1"> <span class="font-weight-bold">Categoria</span><br /> JUDICIAL </div>
<div id="ll-i-leilao-date" class="pt-1"> <span class="font-weight-bold">Ordem - Data - Horário</span><br /> 2º Leilão - 15/12/2026 - 10h00 </div> </div>
<div class="col-4 col-lg-2 border-right"> <div id="ll-i-leilao-status" class="pt-2"> <span class="font-weight-bold">Status</span><br />ELETRÔNICO </div>
<div id="ll-i-leilao-date-published" class="pt-1"> <span class="font-weight-bold">Publicado em</span><br /> Não informado </div> </div>
<div id="ll-i-leilao-edital-accept" class="pt-1"> <span class="font-weight-bold">Total Aceites Edital </span><br /> <i class="fas fa-user-check mr-1"></i> 4 </div> </div>
<div id="info-downloads" class="row text-left "> <div class="col-12"> <div class="border-bottom px-3"> <span class="font-weight-bold">Downloads: </span>
<a class="hover-unstyled" href="https://www.teleselimaleiloes.com.br/principal/3755.pdf?v=92108" target="_new" class="pl-3">
<i class="far fa-file-pdf text-danger pr-1"></i><u class="pr-2 text-body">Edital do Leilão</u> </a>
<div class="d-inline"> <a href="javascript://" class="pr-2 download-leilao-arquivo" rel="2791" title="Matrícula" style="color:black;">
<i class="far fa-file-pdf text-danger semClick"></i> <span>Matrícula</span> </a> </div></div></div></div>
<div id="ll-i-leilao-description" class="pl-4 py-1 text-left border-top overflow-y" style="max-height: 79px;">
<span class="font-weight-bold">Descrição:</span> <p>2º Leilão: Eletrônico<br /> De: 08/12/2026 às 10h00min<br />
Até: 15/12/2026 às 10h00min<br /> Lance Mínimo: R$ 226.800,00</p> </div>
<div id="ll-i-leilao-link" class="px-4 py-1 text-left border-top"> <span class="font-weight-bold">Link Leilão:</span>
<span id="linkLeilao">https://www.teleselimaleiloes.com.br/judiciais/#3755/site-teleselimaleiloes/leilao/15-12-2026</span></div>
<div class="col-lg-12"> <span class="badge badge-secondary align-text-bottom p-2">Lote</span> <span class="font-weight-bold h3 mb-0">
 ID 21591 - Lote: 1 - 202605000186 - IMÓVEL - Lote 360m² c/ benfeitorias em Anápolis</span> </div>
<div id="lot-pics" class="row py-4 text-center"> <div class="col-12"> <ul id="lot-pics-content" class="invisible pl-0"> <li>
<img src="https://www.teleselimaleiloes.com.br/tmp/arquivos/e59aee84970f7f7d1f5bd6ed4eaa128b_667_500.jpeg" class="d-block" /> </li></ul></div></div>
<span class="cursor-h" title="Total de visualizações deste lote"><i class="far fa-eye text-dark fa-lg mr-1"></i>1348</span>
<span class="cursor-h" title="Total de lances recebidos neste lote"><i class="far fa-hand-paper fa-lg text-dark mr-1"></i><span class="js_LEL_COUNT_LANCES">0</span>
<div class="js_horario">Encerramento: <span>15/12/2026 10:00:00</span> GMT -03:00</div>
<div>Incremento Mínimo: R$ <span id="incremento">2.000,00</span></div>
<div>Lance Mínimo: R$ <span class="lance-minimo">226.800,00</span></div>
<table><tbody>
<tr> <td class="text-right font-weight-bold text-secondary h4 mb-0">Situação Lote:</td> <td colspan="3"><b id="pregao-detalhe" class="h4 mb-0">Liberado Leilão</b></td>
<!--<td colspan="3"><div id="pregao-detalhe">Liberado Leilão</div></td>--> </tr>
<tr> <td class="text-right font-weight-bold text-secondary">Comitente:</td> <td colspan="3">6ª VARA CIVEL DA COMARCA DE ANAPOLIS</td> </tr>
<tr> <td class="text-right font-weight-bold text-secondary">Valor Avaliação:</td> <td colspan="3">R$ 378.000,00</td> </tr>
<tr> <td class="text-right font-weight-bold text-secondary">Valor Mínimo:</td> <td colspan="3">R$ 226.800,00</td> </tr>
<tr> <td class="text-right font-weight-bold text-secondary">Forma Pagamento:</td> <td colspan="3">À vista ou Parcelado</td> </tr>
<tr> <td class="text-right font-weight-bold text-secondary">Condições Pagamento:</td> <td colspan="3">Entrada de 25% e saldo em até 30 parcelas</td> </tr>
<tr> <td class="text-right font-weight-bold text-secondary">Descrição:</td> <td colspan="3">202605000186 - IMÓVEL - Lote 360m² c/ benfeitorias em Anápolis</td> </tr>
<tr> <td class="text-right font-weight-bold text-secondary">Informações Judiciais:</td> <td colspan="3"><b>Nº Processo:</b> 5007475-09.2022.8.09.0006<br />
<b>Link Processo:</b> Não informado<br /><b>Exequente:</b> JOAO ALVES DE SOUZA<br /><b>Executado:</b> ESPÓLIO DE ALBINO ALVES DE SOUZA<br />
<b>Fiel Depositário:</b> Não informado</td> </tr>
<tr> <td colspan="4"> Anexo(s): <a href="#" class="download-arquivo pr-2" rel="85" title="Certidão de matrícula 789.pdf">
<i class="far fa-file-pdf text-danger pr-1"></i><span class="text-secondary">MATRICULA</span> </a>
<a href="#" class="download-arquivo pr-2" rel="87" title="Laudo.pdf"> <i class="far fa-file-pdf"></i><span class="text-secondary">OUTROS</span> </a> </td> </tr>
<tr> <td colspan="4"> <b class="text-secondary">Descrição Detalhada:</b> <div class="d-inline conteudo-html">
<p><strong>Um lote de terreno de nº 03 da quadra 3-A, da Vila Santa Maria de Nazaré, Anápolis – GO., medindo 360,00 m²</strong>.
Casa residencial com sala, 03 quartos, banheiro, copa e cozinha. Endereço: Rua Joaquim Esperidião, 120, Vila Santa Maria de Nazaré, Anápolis - GO</p> </div> </td> </tr>
<tr> <td colspan="4"> <b class="text-secondary">Observação:</b> <div class="d-inline conteudo-html"> Sem informações no momento. </div> </td> </tr>
<tr> <td class="text-right font-weight-bold text-secondary">Situação Ocupação:</td> <td colspan="">Ocupado</td>
<td class="text-right font-weight-bold text-secondary">Aceita Visita:</td> <td colspan="">Não</td> </tr>
<tr> <td class="text-right font-weight-bold text-secondary">Área Total:</td> <td colspan="">0,00</td>
<td class="text-right font-weight-bold text-secondary">Área Terreno:</td> <td colspan="">360,00m²</td> </tr>
<tr> <td class="text-right font-weight-bold text-secondary">Quartos:</td> <td colspan="">3</td>
<td class="text-right font-weight-bold text-secondary">Vagas Garagem:</td> <td colspan="">Não informado</td> </tr>
<tr> <td class="text-right font-weight-bold text-secondary">Taxa IPTU:</td> <td colspan="">R$ 1.250,00</td> </tr>
</tbody></table>
"""


def test_lista():
    a = lotes_da_lista(LISTA_CARTOES)
    assert a == [{"id": "21591", "titulo": "Lote 360m² c/ benfeitorias em Anápolis", "leilao_id": "3755"}], a
    b = lotes_da_lista(LISTA_TABELA)
    assert b[0]["id"] == "191870" and b[0]["leilao_id"] == "6322" and b[0]["titulo"].startswith("FONTE INVERSORA"), b


def test_categorias():
    c = categorias(CATEGORIAS)
    assert c["5"] == "CASA" and c["VTS_ID-4"] == "MOTOS" and c["NA"] == "Não Definido", c
    tipos = {v: tipo_categoria(v, n) for v, n in c.items()}
    assert tipos == {"VTS_ID-4": "outra", "NA": "generica", "5": "imovel", "43": "outra", "66": "imovel",
                     "28": "generica", "10": "outra"}, tipos


def test_judiciais():
    j = judiciais("<b>Nº Processo:</b> 123<br /><b>Link Processo:</b> Não informado<br /><b>Exequente:</b> FULANO<br />"
                  "<b>Executado:</b> BELTRANO")
    assert j["processo"] == "123" and j["link_processo"] is None and j["exequente"] == "FULANO" \
        and j["executado"] == "BELTRANO", j


def test_linha_do_lote():
    l = linha_do_lote(LOTE, SITE, "21591", "IMÓVEL", "Lote 360m² c/ benfeitorias em Anápolis", "3755")
    assert set(l) == set(COLUNAS), set(l) ^ set(COLUNAS)
    esperado = {
        "lote_id": "21591", "numero_lote": "1", "leilao_id": "3755",
        "url_lote": "https://www.teleselimaleiloes.com.br/lote/21591/unico",
        "url_leilao": "https://www.teleselimaleiloes.com.br/judiciais/#3755/site-teleselimaleiloes/leilao/15-12-2026",
        "leilao_titulo": "2ºL- Lote 360m² c/ benfeitorias em Anápolis",
        "modalidade": "JUDICIAL", "judicial": True, "status_lote": "Liberado Leilão", "status_leilao": "ELETRÔNICO",
        "praca_atual": 2, "data_2_praca": "2026-12-15T10:00:00", "data_1_praca": None,
        "data_encerramento": "2026-12-15T10:00:00", "data_abertura_lances": "2026-12-08T10:00:00",
        "data_publicacao": None,
        "valor_avaliacao": 378000.0, "lance_inicial_2": 226800.0, "lance_inicial_1": None,
        "lance_inicial_atual": 226800.0, "incremento": 2000.0, "visitas": 1348, "qtd_lances": 0, "habilitados": 4,
        "aceita_parcelamento": True, "parcelas_max": 30, "entrada_min_pct": 25.0,
        "condicoes_pagamento": "À vista ou Parcelado | Entrada de 25% e saldo em até 30 parcelas",
        "comitente": "6ª VARA CIVEL DA COMARCA DE ANAPOLIS", "vara": "6ª VARA CIVEL DA COMARCA DE ANAPOLIS",
        "processo": "5007475-09.2022.8.09.0006", "exequente": "JOAO ALVES DE SOUZA",
        "executado": "ESPÓLIO DE ALBINO ALVES DE SOUZA",
        "titulo": "202605000186 - IMÓVEL - Lote 360m² c/ benfeitorias em Anápolis",
        "observacao": None, "area_total": None, "area_terreno": 360.0, "quartos": 3.0, "vagas": None,
        "iptu_valor": 1250.0, "ocupado": True, "permite_visita": False,
        "fotos": "https://www.teleselimaleiloes.com.br/tmp/arquivos/e59aee84970f7f7d1f5bd6ed4eaa128b_667_500.jpeg",
        "qtd_fotos": 1,
        "url_edital": "https://www.teleselimaleiloes.com.br/principal/3755.pdf?v=92108",
        "url_matricula": "https://www.teleselimaleiloes.com.br/lotes/download-leilao-arquivo/cod/2791 | "
                         "https://www.teleselimaleiloes.com.br/lotes/download-veiculo-arquivo/cod/85",
        "outros_documentos": "https://www.teleselimaleiloes.com.br/lotes/download-veiculo-arquivo/cod/87",
        "rua": "Rua Joaquim Esperidião", "numero": "120",
        "tipo_execucao": "judicial",
    }
    erros = {k: (l[k], v) for k, v in esperado.items() if l[k] != v}
    assert not erros, erros
    assert "Casa residencial" in l["descricao"] and "Liberado Leilão" in l["texto_pagina"]
    assert lote_aberto(l, "2026-12-12") and not lote_aberto(l, "2026-12-16")
    assert not lote_aberto(dict(l, status_lote="Vendido"), "2026-12-12")


if __name__ == "__main__":
    for nome, f in list(globals().items()):
        if nome.startswith("test_"):
            f()
            print("ok", nome)
