"""
Testes do coletor da CAIXA sem rede (lista, lances, regra de reabrir a página).

    python -m tests.test_caixa
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, ".")
from scrapers.caixa import CaixaColetor, _descricao_lista, _extras, _lances, ler_lista

LANCES_HTML = (
    "<h6>Lances registrados nesta disputa:</h6><table><tbody>"
    "<tr><td align='center'>1&deg;</td><td>054.***.***-63</td><td align='right'>R$395.000,00<BR />05/12/2026 15:09:14</td></tr>"
    "<tr><td align='center'>2&deg;</td><td>017.***.***-06</td><td align='right'>R$390.000,00<BR />05/12/2026 12:10:12</td></tr>"
    "</tbody></table>"
)

LISTA = (
    "\n Lista de Imóveis da Caixa;;Data de geração:;04/12/2026;;;;;;;\n"
    " N° do imóvel;UF;Cidade;Bairro;Endereço;Preço;Valor de avaliação;Desconto;Financiamento;Descrição;"
    "Modalidade de venda;Link de acesso\n"
    ";;;;;;;;;;;\n"
    "8,44443E+12;GO ;VALPARAISO DE GOIAS ;SETOR X ;QUADRA 22, N. SN ;176.561,98;166.000,00;0.00;Não;"
    "Casa, 85.71 de área total, 85.71 de área privativa, 120.33 de área do terreno,  3 qto(s), a.serv, WC, "
    "1 sala(s), cozinha, 1 vaga(s) de garagem.;Leilão SFI - Edital Único;"
    "https://venda-imoveis.caixa.gov.br/sistema/detalhe-imovel.asp?hdnimovel=8444426808690\n"
    "10005120;AC ;CRUZEIRO DO SUL ;COHAB ;RUA DO PURUS ;46.497,53;150.000,00;69.01;Sim;"
    "Terreno, 0.00 de área total, 0.00 de área privativa, 600.00 de área do terreno.;Venda Direta Online;"
    "https://venda-imoveis.caixa.gov.br/sistema/detalhe-imovel.asp?hdnimovel=10005120\n"
)


def test_lances_sem_cpf():
    r = _lances(LANCES_HTML)
    assert r["lances_qtd"] == 2 and r["maior_lance"] == 395000.0, r
    assert r["maior_lance_em"] == "2026-12-05T15:09:14"
    assert "054" not in r["lances"] and "***" not in r["lances"]          # CPF nunca é guardado
    assert _lances("Não há dados.") == {"lances_qtd": 0}


def test_lista_numero_pelo_link_e_descricao():
    with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="latin-1") as f:
        f.write(LISTA)
    data, imoveis = ler_lista(f.name)
    Path(f.name).unlink()
    assert data == "2026-12-04" and len(imoveis) == 2
    casa, terreno = imoveis
    assert casa["numero_imovel"] == "8444426808690"                          # não o "8,44443E+12" do Excel
    assert casa["preco"] == 176561.98 and casa["valor_avaliacao"] == 166000.0 and casa["aceita_financiamento"] is False
    assert (casa["tipo"], casa["area_terreno"], casa["quartos"], casa["vagas"], casa["salas"]) == ("Casa", 120.33, 3, 1, 1)
    assert casa["modalidade_padronizada"] == "leilão extrajudicial" and terreno["modalidade_padronizada"] == "venda direta"
    assert terreno["aceita_financiamento"] is True and terreno["quartos"] is None and terreno["desconto_pct"] == 69.01


def test_extras_da_pagina():
    e = _extras("Buscar\nCONDOMINIO LE VERT JARDIN Imóvel em disputa\nValor de avaliação: R$ 1,00\n(Edital publicado em: 25/11/2026 14:59:16)\n"
                "Imóvel participante da Campanha Blue Friday Imóveis CAIXA - Condomínio: ...", "javascript:SiteLeiloeiro(&quot;www.mgl.com.br&quot;)")
    assert e == {"nome_empreendimento": "CONDOMINIO LE VERT JARDIN", "edital_publicado_em": "2026-11-25T14:59:16",
                 "site_leiloeiro": "www.mgl.com.br", "campanha": "Campanha Blue Friday Imóveis CAIXA"}, e
    assert _extras("PICUI - JK\nValor de avaliação: R$ 1,00", "", "PICUI")["nome_empreendimento"] is None


def test_descricao_sem_campos():
    assert _descricao_lista("Sala")["area_total"] is None


def test_quando_reabrir_a_pagina():
    p = CaixaColetor._precisa_abrir
    vd = {"modalidade": "Venda Direta Online", "preco": 100.0, "valor_avaliacao": 200.0}
    ant = dict(vd, situacao_coleta="ok")
    assert p(vd, ant) is False                                               # nada mudou: reaproveita
    assert p(dict(vd, preco=90.0), ant) is True                              # preço mudou
    assert p(dict(vd, valor_avaliacao=210.0), ant) is True
    assert p(vd, None) is True                                               # imóvel novo
    assert p(vd, dict(ant, situacao_coleta="bloqueado")) is True             # falhou antes
    assert p(vd, dict(ant, modalidade="Leilão SFI - Edital Único")) is True  # mudou de modalidade
    for m in ("Leilão SFI - Edital Único", "Licitação Aberta", "Venda Online"):   # tem data: sempre reabre
        assert p(dict(vd, modalidade=m), dict(ant, modalidade=m)) is True


def test_coluna_de_texto_vazia_fica_texto():
    """Lote em que nenhum imóvel tem edital: a coluna não pode sair como número (o Athena não lê)."""
    import pandas as pd
    import pyarrow.parquet as pq
    with tempfile.TemporaryDirectory() as tmp:
        c = CaixaColetor(pasta_local=tmp)
        c._gravar_lote("2026-12-18", 1, [{"numero_imovel": "1", "preco": 10.0, "edital": None, "gravame": None},
                                         {"numero_imovel": "2", "preco": float("nan")}])
        sc = pq.read_schema(Path(tmp) / "caixa" / "coleta=2026-12-18" / "lote_00001.parquet")
        assert str(sc.field("edital").type) in ("string", "large_string")
        assert str(sc.field("preco").type) == "double" and str(sc.field("gravame").type) == "bool"
        assert pd.read_parquet(Path(tmp) / "caixa" / "coleta=2026-12-18").edital.isna().all()


if __name__ == "__main__":
    testes = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    falhas = 0
    for nome, fn in testes:
        try:
            fn()
            print(f"OK    {nome}")
        except Exception as e:
            falhas += 1
            print(f"FALHA {nome}: {type(e).__name__}: {e}")
    print(f"\n{len(testes) - falhas}/{len(testes)} testes passaram")
    sys.exit(1 if falhas else 0)
