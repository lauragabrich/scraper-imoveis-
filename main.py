"""
Scraper de Anúncios Imobiliários - VivaReal, Lugar Certo e Imovelweb
Coleta dados de todas as cidades do Brasil. Salva em Parquet no Amazon S3.

Uso:
    python main.py --estado SP                          # VivaReal (padrão)
    python main.py --estado SP --parte 2/6              # VivaReal, 2ª de 6 partes
    python main.py --all-estados --reset                # nova coleta do zero
    python main.py --portal lugarcerto --all-estados
    python main.py --portal lugarcerto --estado MG --sem-detalhes
    python main.py --portal imovelweb --estado MG --workers 12 --passadas 2
    python main.py --portal caixa --lista Lista_imoveis_geral.csv   # CAIXA (neste computador)
    python main.py --portal leiloeiros --plataforma suporteleiloes --descobrir   # acha os sites
    python main.py --portal leiloeiros --plataforma suporteleiloes               # coleta (só abertos)
    python main.py --portal leiloeiros --plataforma suporteleiloes --incluir-encerrados   # + histórico
    python main.py --portal leiloeiros --cruzar-caixa   # depois de uma coleta CAIXA: marca os lotes que são da CAIXA
    python main.py --montar-interface [--gravar]        # depois das marcações: arquivo único para a interface
    python main.py --portal leiloeiros --marcar-repetidos   # depois da coleta: mesmo imóvel em sites diferentes
"""

import argparse
import sys

PORTAIS = ["vivareal", "lugarcerto", "imovelweb", "chavesnamao", "caixa", "leiloeiros"]


def parse_parte(texto: str) -> tuple[int, int]:
    """'2/4' -> (2, 4)."""
    try:
        n, m = (int(x) for x in texto.split("/"))
    except ValueError:
        raise argparse.ArgumentTypeError("use o formato N/M, ex.: 2/4")
    if not 1 <= n <= m:
        raise argparse.ArgumentTypeError("N precisa estar entre 1 e M")
    return n, m


def criar_scraper(args):
    parte, partes = args.parte
    detalhes = not args.sem_detalhes
    if args.portal == "vivareal":
        from scrapers.vivareal import VivaRealScraper
        return VivaRealScraper(detalhes=detalhes, workers=args.workers, parte=parte, partes=partes)
    if args.portal == "lugarcerto":
        from scrapers.lugarcerto import LugarCertoScraper
        return LugarCertoScraper(detalhes=detalhes, workers=args.workers)
    if args.portal == "chavesnamao":
        from scrapers.chavesnamao import ChavesNaMaoScraper
        return ChavesNaMaoScraper(workers=args.workers, detalhes=detalhes, parte=parte, partes=partes)
    from scrapers.imovelweb import ImovelwebScraper
    return ImovelwebScraper(workers=args.workers, passadas=args.passadas,
                            detalhes=detalhes, parte=parte, partes=partes, complementar=args.complementar)


def main():
    parser = argparse.ArgumentParser(description="Scraper de imóveis - Brasil")
    parser.add_argument("--portal", choices=PORTAIS, default="vivareal", help="Portal a coletar")
    parser.add_argument("--estado", type=str, help="Estado (ex: SP, RJ, MG). Aceita lista: SP,RJ")
    parser.add_argument("--cidade", type=str, default="", help="Cidade específica")
    parser.add_argument("--all-estados", action="store_true", help="Todos os estados")
    parser.add_argument("--limit", type=int, help="Limite de anúncios")
    parser.add_argument("--reset", action="store_true",
                        help="Nova coleta do zero: zera o progresso dos estados/parte pedidos e grava "
                             "numa pasta coleta=<data> nova")
    parser.add_argument("--sem-detalhes", action="store_true",
                        help="Não busca o detalhe de cada anúncio (mais rápido, mas sem título/descrição no "
                             "VivaReal, sem lat/lng, fotos, CEP... no Lugar Certo e sem características "
                             "completas e data de publicação no Imovelweb)")
    parser.add_argument("--workers", type=int, default=4,
                        help="Requisições em paralelo (VivaReal: cuidado, o Cloudflare bloqueia o IP "
                             "por >1h a ~10 req/s)")
    parser.add_argument("--parte", type=parse_parte, default=(1, 1), metavar="N/M",
                        help="VivaReal/Imovelweb: divide o estado em M jobs e roda a parte N (ex.: 2/4)")
    parser.add_argument("--complementar", action="store_true",
                        help="Imovelweb: recoleta os estados pedidos e grava só os anúncios que ainda não "
                             "estão no S3 (nada é apagado nem sobrescrito)")
    parser.add_argument("--passadas", type=int, default=1,
                        help="Imovelweb: 2 = segunda passada com outra ordenação (+~3%% de cobertura, 2x requisições)")

    parser.add_argument("--lista", type=str,
                        help="CAIXA: caminho do CSV 'Lista de Imóveis da Caixa' baixado no site (todos os estados)")
    parser.add_argument("--sem-s3", action="store_true",
                        help="CAIXA/leiloeiros: grava em ./saida_caixa ou ./saida_leiloeiros em vez do S3 (teste)")

    parser.add_argument("--plataforma", choices=["suporteleiloes", "suaplataforma", "soleon", "leilaopro",
                                                 "leiloesjudiciais", "asta", "bomvalor", "megaleiloes", "superbid",
                                                 "roisoft", "leiloar", "baston", "softgt", "sishp", "leilovia", "msis", "hastapublica", "eleiloes", "leiloariasmart",
                                                 "portalzuk", "globoleiloes", "d1lance", "leje", "grupolance", "leilaovip",
                                                 "leiloesrn", "boss", "blueintra", "ares", "individuais"],
                        help="Leiloeiros: plataforma a coletar (um leitor por plataforma)")
    parser.add_argument("--sites", type=str,
                        help="Leiloeiros: só estes domínios, separados por vírgula (teste)")
    parser.add_argument("--descobrir", action="store_true",
                        help="Leiloeiros: testa os sites de dados/leiloeiros_sites.csv e grava a lista da plataforma")
    parser.add_argument("--incluir-encerrados", action="store_true",
                        help="Leiloeiros: coleta também os leilões/lotes encerrados (histórico). "
                             "Sem esta opção, só os abertos")
    parser.add_argument("--cruzar-caixa", action="store_true",
                        help="Leiloeiros: marca os lotes que também estão na coleta CAIXA mais recente "
                             "(colunas numero_imovel_caixa e caixa_cruzamento). Rodar depois de cada coleta CAIXA")
    parser.add_argument("--marcar-repetidos", action="store_true",
                        help="Leiloeiros: marca o mesmo imóvel anunciado por sites diferentes (colunas grupo_repetido "
                             "e grupo_regra). Rodar depois de cada coleta de leiloeiros")

    parser.add_argument("--montar-interface", action="store_true",
                        help="Junta a CAIXA e os leiloeiros num arquivo só para a interface (um imóvel por linha). "
                             "Rodar depois de --marcar-repetidos e --cruzar-caixa")
    parser.add_argument("--gravar", action="store_true",
                        help="Com --montar-interface: grava também no S3 (interface/imoveis.parquet)")

    args = parser.parse_args()

    if args.montar_interface:
        from scrapers.interface_imoveis import montar
        storage = None
        if not args.sem_s3:
            from storage.s3_storage import S3Storage
            storage = S3Storage()
        sys.exit(montar(storage, gravar=args.gravar))

    if args.portal == "leiloeiros" and args.marcar_repetidos:
        from scrapers.leiloeiros.repetidos_lotes import marcar_tudo
        storage = None
        if not args.sem_s3:
            from storage.s3_storage import S3Storage
            storage = S3Storage()
        sys.exit(marcar_tudo(storage))

    if args.portal == "leiloeiros" and args.cruzar_caixa:
        from scrapers.leiloeiros.cruza_caixa import cruzar_tudo
        storage = None
        if not args.sem_s3:
            from storage.s3_storage import S3Storage
            storage = S3Storage()
        sys.exit(cruzar_tudo(storage))

    if args.portal == "leiloeiros":
        if not args.plataforma:
            parser.error("--portal leiloeiros precisa de --plataforma")
        import importlib
        modulo = importlib.import_module(f"scrapers.leiloeiros.{args.plataforma}")
        Coletor = {"suporteleiloes": "SuporteLeiloesColetor", "suaplataforma": "SuaPlataformaColetor",
                   "soleon": "SoleonColetor", "leilaopro": "LeilaoProColetor",
                   "leiloesjudiciais": "LeiloesJudiciaisColetor", "asta": "AstaColetor",
                   "bomvalor": "BomvalorColetor", "megaleiloes": "MegaLeiloesColetor",
                   "superbid": "SuperbidColetor", "roisoft": "RoisoftColetor",
                   "leiloar": "LeiloarColetor", "baston": "BastonColetor",
                   "softgt": "SoftGTColetor", "sishp": "SishpColetor", "leilovia": "LeiloviaColetor", "msis": "MsisColetor", "hastapublica": "HastaPublicaColetor", "eleiloes": "ELeiloesColetor", "leiloariasmart": "LeiloariaSmartColetor",
                   "portalzuk": "PortalZukColetor", "globoleiloes": "GloboLeiloesColetor",
                   "d1lance": "D1LanceColetor", "leje": "LejeColetor",
                   "grupolance": "GrupoLanceColetor", "leilaovip": "LeilaoVipColetor",
                   "leiloesrn": "LeiloesRNColetor", "boss": "BossColetor",
                   "blueintra": "BlueintraColetor", "ares": "AresColetor",
                   "individuais": "IndividuaisColetor"}[args.plataforma]
        dominios = [d.strip() for d in args.sites.split(",") if d.strip()] if args.sites else None
        if args.descobrir:
            modulo.descobrir(dominios)
            return
        storage = None
        if not args.sem_s3:
            from storage.s3_storage import S3Storage
            storage = S3Storage()
        coletor = getattr(modulo, Coletor)(storage=storage, incluir_encerrados=args.incluir_encerrados)
        sys.exit(coletor.run(dominios, limite=args.limit, refazer=args.reset))

    if args.portal == "caixa":
        if not args.lista:
            parser.error("--portal caixa precisa de --lista <arquivo.csv>")
        from scrapers.caixa import CaixaColetor
        storage = None
        if not args.sem_s3:
            from storage.s3_storage import S3Storage
            storage = S3Storage()
        sys.exit(CaixaColetor(storage=storage).run(args.lista, limite=args.limit, refazer=args.reset))

    if not args.estado and not args.all_estados:
        parser.print_help()
        return

    scraper = criar_scraper(args)
    estados = list(scraper.ESTADOS) if args.all_estados else \
        [e.strip().upper() for e in args.estado.split(",") if e.strip()]

    # Progresso em progress/{portal}/{UF}[_parteNdeM].json. O progress/{UF}.json antigo
    # do VivaReal (coleta por bairro) não é mais lido nem alterado.
    if args.reset:
        scraper.storage.coleta_atual(args.portal, nova=True)

    total_saved = 0
    incompletos = []
    for estado in estados:
        saved, fim = scraper.run(estado=estado, cidade=args.cidade, limit=args.limit, reset=args.reset)
        total_saved += saved
        if fim != -1:
            incompletos.append(estado)

    print(f"\n{'='*60}", flush=True)
    print(f"TOTAL GERAL ({args.portal}): {total_saved} anúncios salvos no S3", flush=True)
    if incompletos:
        print(f"Pendentes (rodar de novo para continuar): {', '.join(incompletos)}", flush=True)
    print(f"{'='*60}", flush=True)
    # Código 2 = ainda há estados pendentes (quem chama, ex. tools/rodar_imovelweb.ps1, repete)
    sys.exit(2 if incompletos else 0)


if __name__ == "__main__":
    main()
