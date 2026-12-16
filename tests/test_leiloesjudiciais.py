"""
Testes do leitor dos sites Leilões Judiciais sem rede (lote real da Akimoto Leilões de 09/12/2026, encurtado:
resposta de /core/api/get-lotes e de /core/api/get-leiloes).

    python -m tests.test_leiloesjudiciais
"""
import sys

sys.path.insert(0, ".")
from scrapers.leiloeiros.comum import COLUNAS
from scrapers.leiloeiros.leiloesjudiciais import datas_do_leilao, linha_do_lote, lote_aberto

SITE = {"dominio": "akimotoleiloes.com.br", "origin": "https://www.akimotoleiloes.com.br",
        "leiloeiros": "ZULEIKA MATSUMURA AKIMOTO", "estados": "SÃO PAULO"}

LOTE = {'nm_statuslote': 'Aberto para Lance',
 'statuslote_id': 1,
 'nm_url_leiloeiro': 'www.akimotoleiloes.com.br',
 'nm_leiloeiro': 'Zuleika Matsumura Akimoto',
 'veiculo_id': None,
 'nm_cidade': 'São Paulo',
 'nm_estado': 'SP',
 'equipamento_id': None,
 'imovel_id': 31335,
 'iframe_streetview': '<iframe '
                      'src="https://www.google.com/maps/embed?pb=!4v1796218597965!6m8!1m7!1sYRpOAswKIZAyHHWynoLt5Q!2m2!1d-23.58265083713096!2d-46.62846726262823!3f92.36319949567267!4f1.1486328964269745!5f1.5365362823414679" '
                      'width="600" height="450" style="border:0;" allowfullscreen="" loading="lazy" '
                      'referrerpolicy="strict-origin-when-cross-origin"></iframe>',
 'nm_subcategoria': 'Casas',
 'id_subcategoria': 26,
 'nm_categoria': 'Imóveis',
 'id_categoria': 3,
 'nm_segmento': 'Imóveis',
 'id_segmento': 3,
 'nu_visitas': 69,
 'nm_usuario': None,
 'nu': '1',
 'lote_id': 230909,
 'leilao_id': 103632,
 'nm_titulo_lote': 'Casa - 65,00m² - Terreno - 387,00m² - São Paulo/SP',
 'nm_titulo_leilao': 'São Paulo/SP - Casa - 65,00m² - Terreno - 387,00m²',
 'nm_descricao': '<p style="text-align: justify;"><span style="font-size: 10pt;">Casa de 02 pavimentos c/ área '
                 'construída estimada de 65,00m² e terreno c/ 387,00m², localizada na Rua Álvaro Neto, n.º 398, '
                 'Vila Mariana, São Paulo/SP. Imóvel matriculado sob o n.º 35.925 no 1º Cartório de Registro de '
                 'Imóveis de São Paulo/SP. (Proc. 0425079-59.1990.8.26.0100)</span></p>\n'
                 '<p style="text-align: justify;">\xa0</p>\n'
                 '<p style="text-align: justify;"><span style="font-size: 10pt;"><strong>(O IMÓVEL PODE SER '
                 'PARCELADO COM 25% DE ENTRADA E O RESTANTE EM ATÉ 30 MESES)</strong></span></p>\n'
                 '<p style="text-align: justify;">\xa0</p>\n'
                 '<p s',
 'dt_fechamento_formatado': '13:00:00',
 'dt_fechamento': '2027-02-01 13:00:00-03',
 'vl_venda': None,
 'vl_lanceminimo': '1664928.91',
 'vl_lanceinicial': '1664928.91',
 'vl_incremento': '10000.00',
 'vl_lanceinicialsegundoleilao': '832464.45',
 'vl_lance': None,
 'nu_parcelas': 30,
 'vl_percentualentrada': 25,
 'indice_correcao': 'IPCA (IBGE)',
 'id_usuario': None,
 'id': 3,
 'nu_qtdelances': 0,
 'vl_ordenacao': '832464.45',
 'nu_ordem': 1,
 'statusmontagem_id': 3,
 'bn_exibebannercredito': False,
 'fotos': [{'nm_path': 'I_31335_218595_A.webp',
            'veiculo_id': None,
            'equipamento_id': None,
            'imovel_id': 31335,
            'nu_ordem': 1,
            'tamanho': {'thumb': '107x80',
                        'thumb_pequena': '196x146',
                        'thumb_media': '327x244',
                        'thumb_grande': '640x480'},
            'nm_path_completo': 'https://s3-sa-east-1.amazonaws.com/906de634c48fb7d34136160b4c353ae4/public/fotos/imoveis/196x146/I_31335_218595_A.webp',
            'nm_path_incompleto': 'https://s3-sa-east-1.amazonaws.com/906de634c48fb7d34136160b4c353ae4/public/fotos/imoveis/'},
           {'nm_path': 'I_31335_218597_B.webp',
            'veiculo_id': None,
            'equipamento_id': None,
            'imovel_id': 31335,
            'nu_ordem': 2,
            'tamanho': {'thumb': '107x80',
                        'thumb_pequena': '196x146',
                        'thumb_media': '327x244',
                        'thumb_grande': '640x480'},
            'nm_path_completo': 'https://s3-sa-east-1.amazonaws.com/906de634c48fb7d34136160b4c353ae4/public/fotos/imoveis/196x146/I_31335_218597_B.webp',
            'nm_path_incompleto': 'https://s3-sa-east-1.amazonaws.com/906de634c48fb7d34136160b4c353ae4/public/fotos/imoveis/'}],
 's3_path': '906de634c48fb7d34136160b4c353ae4.s3.sa-east-1.amazonaws.com/public/akimotoleiloes',
 'bn_exibeavaliacao': True,
 'anexos': [{'id': 471886,
             'nm_path': '4718861796062767.pdf',
             'nm': 'EDITAL',
             'nm_path_completo': 'https://www.akimotoleiloes.com.br/core/anexo/abrir?arquivo=4718861796062767.pdf'},
            {'id': 471887,
             'nm_path': '4718871796062769.pdf',
             'nm': 'MATRÍCULA',
             'nm_path_completo': 'https://www.akimotoleiloes.com.br/core/anexo/abrir?arquivo=4718871796062769.pdf'},
            {'id': 471888,
             'nm_path': '4718881796062771.pdf',
             'nm': 'AVALIAÇÃO',
             'nm_path_completo': 'https://www.akimotoleiloes.com.br/core/anexo/abrir?arquivo=4718881796062771.pdf'},
            {'id': 471889,
             'nm_path': '4718891796062774.pdf',
             'nm': 'AVALIAÇÃO',
             'nm_path_completo': 'https://www.akimotoleiloes.com.br/core/anexo/abrir?arquivo=4718891796062774.pdf'}]}

LEILAO = {'id': 103632,
 'nm': 'São Paulo/SP - Casa - 65,00m² - Terreno - 387,00m²',
 'dt': '2027-02-01 13:00:00-03',
 'dt_segundoleilao_data': '16/02/2027',
 'dt_segundoleilao_hora': '13:00',
 'tp_judicial_extrajudicial': 2,
 'nm_statusleilao': 'Judicial Online',
 'nm_statusmontagem': 'Aberto para Lances',
 'nu_qtdelotes': 1,
 'nm_descricao': '<p style=text-align:justify><span style=font-size:10pt><b>JUSTIÇA ESTADUAL DE SÃO PAULO/SP - 3ª '
                 'VARA DE FALÊNCIAS E RECUPERAÇÕES JUDICIAIS</b></span></p><p style=text-align:justify>\xa0</p><p '
                 'style=text-align:justify><span style=font-size:10pt><b>1º ENCERRAMENTO DIA 01/02/2027 ÀS 13:00 '
                 'HORAS<br>2º ENCERRAMENTO DIA 16/02/2027 ÀS 13:00 HORAS<br>3º ENCERRAMENTO DIA 03/03/2027 ÀS '
                 '13:00 HORAS</b></span></',
 'datas': [{'id': 1709286,
            'leilao_id': 103632,
            'dt': '2027-02-01 13:00:00-03',
            'leilao_id_referencia': None,
            'vl_depreciacao': '100',
            'vl_depreciacaoavaliacao': '100',
            'vl_depreciacaolanceminimo': '100',
            'usuario_id_logado': None,
            'nm_ip': None,
            'statusrotuloleilao_multiplas': 3,
            'dt_formatado': '01/02/2027 13:00',
            'nu_ordemrotulo': 1,
            'status_rotulo_nm': 'Encerramento'},
           {'id': 1709287,
            'leilao_id': 103632,
            'dt': '2027-02-16 13:00:00-03',
            'leilao_id_referencia': None,
            'vl_depreciacao': '100',
            'vl_depreciacaoavaliacao': '100',
            'vl_depreciacaolanceminimo': '100',
            'usuario_id_logado': None,
            'nm_ip': None,
            'statusrotuloleilao_multiplas': 3,
            'dt_formatado': '16/02/2027 13:00',
            'nu_ordemrotulo': 2,
            'status_rotulo_nm': 'Encerramento'},
           {'id': 1709288,
            'leilao_id': 103632,
            'dt': '2027-03-03 13:00:00-03',
            'leilao_id_referencia': None,
            'vl_depreciacao': '100',
            'vl_depreciacaoavaliacao': '100',
            'vl_depreciacaolanceminimo': '100',
            'usuario_id_logado': 135880,
            'nm_ip': '168.205.188.130/32',
            'statusrotuloleilao_multiplas': 3,
            'dt_formatado': '03/03/2027 13:00',
            'nu_ordemrotulo': 3,
            'status_rotulo_nm': 'Encerramento'},
           {'id': 1709289,
            'leilao_id': 103632,
            'dt': '2027-03-18 16:00:00-03',
            'leilao_id_referencia': None,
            'vl_depreciacao': '100',
            'vl_depreciacaoavaliacao': '100',
            'vl_depreciacaolanceminimo': '100',
            'usuario_id_logado': 135880,
            'nm_ip': '168.205.188.130/32',
            'statusrotuloleilao_multiplas': 2,
            'dt_formatado': '18/03/2027 16:00',
            'nu_ordemrotulo': 1,
            'status_rotulo_nm': 'Ciclo'},
           {'id': 1709290,
            'leilao_id': 103632,
            'dt': '2027-04-02 16:00:00-03',
            'leilao_id_referencia': None,
            'vl_depreciacao': '100',
            'vl_depreciacaoavaliacao': '100',
            'vl_depreciacaolanceminimo': '100',
            'usuario_id_logado': 135880,
            'nm_ip': '168.205.188.130/32',
            'statusrotuloleilao_multiplas': 2,
            'dt_formatado': '02/04/2027 16:00',
            'nu_ordemrotulo': 2,
            'status_rotulo_nm': 'Ciclo'},
           {'id': 1709291,
            'leilao_id': 103632,
            'dt': '2027-04-19 16:00:00-03',
            'leilao_id_referencia': None,
            'vl_depreciacao': '100',
            'vl_depreciacaoavaliacao': '100',
            'vl_depreciacaolanceminimo': '100',
            'usuario_id_logado': 135880,
            'nm_ip': '168.205.188.130/32',
            'statusrotuloleilao_multiplas': 2,
            'dt_formatado': '19/04/2027 16:00',
            'nu_ordemrotulo': 3,
            'status_rotulo_nm': 'Ciclo'},
           {'id': 1709292,
            'leilao_id': 103632,
            'dt': '2027-05-03 16:00:00-03',
            'leilao_id_referencia': None,
            'vl_depreciacao': '100',
            'vl_depreciacaoavaliacao': '100',
            'vl_depreciacaolanceminimo': '100',
            'usuario_id_logado': 135880,
            'nm_ip': '168.205.188.130/32',
            'statusrotuloleilao_multiplas': 2,
            'dt_formatado': '03/05/2027 16:00',
            'nu_ordemrotulo': 4,
            'status_rotulo_nm': 'Ciclo'}]}


def test_linha():
    r = linha_do_lote(LOTE, SITE, LEILAO, hoje="2026-12-09T12:00:00")
    assert set(r) == set(COLUNAS)
    assert r["url_lote"] == "https://www.akimotoleiloes.com.br/leilao/index/leilao_id/103632/lote/230909"
    assert r["titulo"].startswith("Casa - 65,00m²") and r["tipo_imovel"] == "Casas"
    assert (r["cidade"], r["uf"]) == ("São Paulo", "SP")
    assert r["valor_avaliacao"] == 1664928.91                 # "Avaliação" no site = vl_lanceminimo
    assert (r["lance_inicial_1"], r["lance_inicial_2"]) == (1664928.91, 832464.45)
    assert r["praca_atual"] == 1 and r["lance_inicial_atual"] == 1664928.91
    assert r["data_1_praca"] == "2027-02-01T13:00:00" and r["data_2_praca"] == "2027-02-16T13:00:00"
    assert r["judicial"] is True and r["venda_direta"] is False and r["modalidade"] == "Judicial Online"
    assert r["processo"] == "0425079-59.1990.8.26.0100"
    assert r["vara"] == "3ª VARA DE FALÊNCIAS E RECUPERAÇÕES JUDICIAIS"
    assert r["aceita_parcelamento"] is True and r["parcelas_max"] == 30 and r["entrada_min_pct"] == 25
    assert r["qtd_fotos"] == 2 and r["fotos"].split(" | ")[0].endswith("/640x480/I_31335_218595_A.webp")
    assert r["url_edital"] and r["url_edital"].startswith("https://www.akimotoleiloes.com.br/core/anexo/abrir")
    assert abs(r["latitude"] + 23.58265) < 1e-3 and abs(r["longitude"] + 46.62847) < 1e-3
    assert r["area_terreno_texto"] == 387.0 and r["matricula_texto"] == "35925"


def test_datas_e_aberto():
    assert datas_do_leilao(None) == []
    assert datas_do_leilao({"dt": "2027-01-04 16:00:00-03", "datas": [],
                            "dt_segundoleilao_data": "19/01/2027", "dt_segundoleilao_hora": "16:00"}) ==         ["2027-01-04T16:00:00", "2027-01-19T16:00:00"]
    r = linha_do_lote(LOTE, SITE, LEILAO, hoje="2027-02-10T00:00:00")     # 1ª passou: vale a 2ª
    assert r["praca_atual"] == 2 and r["lance_inicial_atual"] == 832464.45
    assert lote_aberto(LOTE, LEILAO)
    assert not lote_aberto(LOTE, dict(LEILAO, nm_statusmontagem="Cancelado"))


def test_mapa_do_google():
    from scrapers.leiloeiros.leiloesjudiciais import _streetview
    mapa = '<iframe src="https://www.google.com/maps/embed?pb=!1m14!1m12!1m3!1d4563.310378654428!2d-45.98447638383671!3d-21.64069590469185!2m3"'
    rua = '<iframe src="https://www.google.com/maps/embed?pb=!4v1795034281689!6m8!1m7!1srnNY!2m2!1d-23.53587400121507!2d-46.67413919325384!3f138"'
    assert _streetview(mapa) == (-21.64069590469185, -45.98447638383671)      # 1d do mapa comum é o zoom, não a latitude
    assert _streetview(rua) == (-23.53587400121507, -46.67413919325384)
    assert _streetview("!1d40.71!2d-74.00") == (None, None)                    # fora do Brasil


if __name__ == "__main__":
    for nome, f in list(globals().items()):
        if nome.startswith("test_"):
            f()
            print("ok", nome)
