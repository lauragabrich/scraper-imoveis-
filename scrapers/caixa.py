"""
Imóveis à venda da CAIXA (venda-imoveis.caixa.gov.br): todos os da lista, todas as modalidades
(Venda Direta Online, Leilão SFI, Venda Online, Licitação Aberta).

Como funciona
-------------
1. A LISTA (CSV "Lista de Imóveis da Caixa") é baixada à mão no site, pelo navegador: o site
   tem anti-robô (Radware) e recusa download automático. O coletor lê esse arquivo.
   Não abra o CSV no Excel antes: ele troca o nº do imóvel por notação científica. (O nº é
   tirado do link, de qualquer forma.)
2. A PÁGINA de cada imóvel é aberta no Chrome de verdade (leiloeiros/navegador.py: Chrome
   instalado controlado pelo protocolo DevTools, sem --enable-automation), com a janela fora da
   tela. O modo invisível (headless) é barrado pelo anti-robô. Até 06/12/2026 era o Playwright,
   mas em 21/12/2026 a Radware passou a barrá-lo (3 de 3 bloqueados) e a deixar passar o
   navegador.py. Pausa de 2,5 a 4,5 s entre páginas.
3. A página é lida pelo MESMO leitor do projeto de avaliação
   (projeto-imoveis-ia/services/caixa_pagina.py). Melhorou lá, melhora aqui.
   O texto inteiro da página também é guardado (texto_pagina), para extrair de novo depois.
4. Venda Online: a data de encerramento sai do cronômetro (dias/horas/minutos que faltam,
   somados à hora da coleta, arredondada para 5 min). Imóvel "em disputa": os lances vêm de
   venda-online/carregaLances.asp (mesmo pedido que o botão do site faz). Os CPFs (mascarados)
   NÃO são guardados.
5. Grava no S3 em lotes de LOTE imóveis:
       caixa/coleta=<data de geração da lista>/lote_00001.parquet
   e o progresso em progress/caixa/<coleta>.json. Se parar, continua de onde parou.
6. Lista nova (semana seguinte): a página só é aberta de novo para imóvel novo, que mudou de
   preço, avaliação ou modalidade, que teve falha antes, ou que tem data (Leilão SFI, Licitação
   e Venda Online: as datas e os lances mudam). Venda Direta Online sem mudança reaproveita a
   página da coleta anterior (coluna pagina_coletada_em diz de quando é).
"""
from __future__ import annotations

import io
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

BASE = "https://venda-imoveis.caixa.gov.br"
LOTE = 200                       # imóveis por arquivo Parquet (e por gravação do progresso)
PAUSA = (2.5, 4.5)               # segundos entre páginas
REINICIAR_A_CADA = 500           # reabre o Chrome a cada N páginas (memória)
MODALIDADES_COM_DATA = {"Leilão SFI - Edital Único", "Licitação Aberta", "Venda Online"}

COLS_LISTA = ["numero_imovel", "uf", "cidade", "bairro", "endereco", "preco", "valor_avaliacao", "desconto",
              "financiamento", "descricao", "modalidade", "link"]


def _leitor():
    """ler_pagina_caixa do projeto de avaliação (pasta irmã, ou PROJETO_AVALIACAO_DIR)."""
    pasta = os.getenv("PROJETO_AVALIACAO_DIR") or str(Path(__file__).resolve().parents[3] / "projeto-imoveis-ia")
    if not (Path(pasta) / "services" / "caixa_pagina.py").exists():
        raise SystemExit(f"Não achei o leitor da página da CAIXA em {pasta}\\services\\caixa_pagina.py. "
                         "Defina PROJETO_AVALIACAO_DIR no .env com a pasta do projeto de avaliação.")
    sys.path.insert(0, pasta)
    from services.caixa_pagina import ler_pagina_caixa
    return ler_pagina_caixa


# Nome comum às duas bases (coluna modalidade_padronizada dos leiloeiros, ver leiloeiros/comum.py).
# Venda Online: ganha a maior proposta até o fim do cronômetro.
MODALIDADE_PADRONIZADA = {"Leilão SFI - Edital Único": "leilão extrajudicial", "Licitação Aberta": "licitação",
                          "Venda Online": "proposta", "Venda Direta Online": "venda direta"}


# --- Lista -----------------------------------------------------------------------------

def _num_br(v):
    v = (v or "").strip()
    if not v:
        return None
    try:
        return float(v.replace(".", "").replace(",", ".")) if "," in v else float(v)
    except ValueError:
        return None


def _descricao_lista(d: str) -> dict:
    """'Casa, 85.71 de área total, 85.71 de área privativa, 120.33 de área do terreno, 3 qto(s), ...'"""
    out = {"tipo": d.split(",")[0].strip() or None}
    for chave, padrao in (("area_total", r"([\d.]+) de [aá]rea total"),
                          ("area_privativa", r"([\d.]+) de [aá]rea privativa"),
                          ("area_terreno", r"([\d.]+) de [aá]rea do terreno")):
        m = re.search(padrao, d, re.I)
        out[chave] = float(m.group(1)) if m else None
    for chave, padrao in (("quartos", r"(\d+) qto"), ("vagas", r"(\d+) vaga"), ("salas", r"(\d+) sala")):
        m = re.search(padrao, d, re.I)
        out[chave] = int(m.group(1)) if m else None
    return out


def ler_lista(caminho: str) -> tuple[str, list[dict]]:
    """(data da lista AAAA-MM-DD, imóveis). O nº do imóvel vem do link, nunca da 1ª coluna."""
    linhas = open(caminho, encoding="latin-1").read().splitlines()
    m = re.search(r"gera\S*:;(\d{2})/(\d{2})/(\d{4})", "\n".join(linhas[:4]))
    if not m:
        raise SystemExit("Não achei a 'Data de geração' no começo do arquivo: é a lista da CAIXA?")
    data = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    imoveis, vistos = [], set()
    for l in linhas:
        p = [x.strip() for x in l.split(";")]
        if len(p) < 12:
            continue
        mid = re.search(r"hdnimovel=(\d+)", p[11])
        if not mid or mid.group(1) in vistos:
            continue
        vistos.add(mid.group(1))
        r = dict(zip(COLS_LISTA, p[:12]))
        imoveis.append({
            "numero_imovel": mid.group(1), "uf": r["uf"], "cidade": r["cidade"], "bairro": r["bairro"],
            "endereco": r["endereco"], "preco": _num_br(r["preco"]), "valor_avaliacao": _num_br(r["valor_avaliacao"]),
            "desconto_pct": _num_br(r["desconto"]), "aceita_financiamento": r["financiamento"].lower().startswith("s"),
            "descricao_lista": r["descricao"], "modalidade": r["modalidade"],
            "modalidade_padronizada": MODALIDADE_PADRONIZADA.get(r["modalidade"]), "link": r["link"],
            "data_lista": data, **_descricao_lista(r["descricao"]),
        })
    return data, imoveis


# --- Página ----------------------------------------------------------------------------

JS_TEXTO = "document.body ? document.body.innerText : ''"
# O que o site mostra no lugar dos dados quando o imóvel saiu de venda (não adianta esperar mais).
SEM_IMOVEL = re.compile(r"Nenhum im[óo]vel encontrado|n[ãa]o est[áa] mais dispon[íi]vel|"
                        r"Ocorreu um erro ao tentar recuperar os dados do im[óo]vel", re.I)
JS_HTML = "document.documentElement.outerHTML"

JS_CRONOMETRO = """() => ['dias0','horas0','minutos0'].map(id => {
    const e = document.getElementById(id);
    return e && e.childNodes[0] ? e.childNodes[0].textContent.replace(/\\D/g, '') : '' })"""

JS_LANCES = """async (id) => {
    const r = await fetch('venda-online/carregaLances.asp', {method: 'POST',
        headers: {'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8'},
        body: 'p_hdnProposta=&p_hdnImovel=' + id});
    return await r.text() }"""


def _lances(html: str) -> dict:
    """Tabela de lances -> quantidade, maior lance e quando; lista sem CPF."""
    itens = []
    for valor, quando in re.findall(r"R\$\s*([\d.,]+)\s*<br\s*/?>\s*(\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2})", html, re.I):
        itens.append({"valor": _num_br(valor), "data": datetime.strptime(quando, "%d/%m/%Y %H:%M:%S").isoformat()})
    if not itens:
        return {"lances_qtd": 0}
    maior = max(itens, key=lambda x: x["valor"] or 0)
    return {"lances_qtd": len(itens), "maior_lance": maior["valor"], "maior_lance_em": maior["data"],
            "lances": json.dumps(itens, ensure_ascii=False)}


def _extras(texto: str, html: str, cidade: str | None = None) -> dict:
    """O que a página mostra e o leitor do projeto de avaliação não devolve."""
    linhas = [re.sub(r"\s+", " ", x).strip() for x in texto.splitlines()]
    linhas = [x for x in linhas if x]
    i = next((n for n, x in enumerate(linhas) if x.startswith("Valor de avalia")), 0)
    nome = re.sub(r"\s*Im[óo]vel em disputa.*$", "", linhas[i - 1], flags=re.I) if i else None
    if nome and cidade and nome.upper().startswith(f"{cidade.upper()} - "):
        nome = None                                      # sem nome, a página mostra "CIDADE - BAIRRO"
    m = re.search(r"Edital publicado em:\s*(\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2})", texto)
    site = re.search(r"SiteLeiloeiro\((?:&quot;|[\"'])([^\"'&)]+)", html)
    campanha = re.search(r"Im[óo]vel participante da (Campanha [^\n.]{3,60}?)(?: - |\.|\n|$)", texto, re.I)
    return {"nome_empreendimento": nome or None,
            "edital_publicado_em": datetime.strptime(m.group(1), "%d/%m/%Y %H:%M:%S").isoformat() if m else None,
            "site_leiloeiro": site.group(1).strip() if site else None,
            "campanha": campanha.group(1).strip() if campanha else None}


def _texto(v):
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, (list, tuple)):
        return " | ".join(str(x) for x in v)
    return v


class CaixaColetor:
    """Coleta a lista da CAIXA inteira. storage=None grava em pasta local (teste)."""

    def __init__(self, storage=None, pasta_local: str = "saida_caixa"):
        self.storage = storage
        self.pasta_local = Path(pasta_local)
        self.ler_pagina = _leitor()
        self._nav = None
        self._abertas = 0

    # -- navegador --
    def _abrir(self):
        from scrapers.leiloeiros.navegador import Navegador
        self._fechar()
        self._nav = Navegador().iniciar()
        self._abertas = 0

    def _fechar(self):
        try:
            if self._nav:
                self._nav.fechar()
        except Exception:
            pass
        self._nav = None

    def _js(self, js: str):
        return self._nav.avaliar(BASE, js)

    def coletar_pagina(self, im: dict) -> dict:
        """Abre a página e devolve os campos dela (prefixos sem 'pg_'; ver README)."""
        from scrapers.leiloeiros.navegador import DesafioNaoPassou
        if self._nav is None or not self._nav.vivo() or self._abertas >= REINICIAR_A_CADA:
            self._abrir()
        self._abertas += 1
        try:
            _, html, final = self._nav.abrir(im["link"])
        except DesafioNaoPassou:
            return {"situacao_coleta": "bloqueado"}
        texto = ""
        for _ in range(15):
            texto = self._js(JS_TEXTO) or ""
            if "Valor de avalia" in texto or SEM_IMOVEL.search(texto):
                break                             # imóvel que saiu de venda: a resposta já é final
            time.sleep(1)
        if "Valor de avalia" not in texto:
            html = self._js(JS_HTML) or ""
            bloqueado = "radware" in html.lower() or "perfdrive" in final
            return {"situacao_coleta": "bloqueado" if bloqueado else "pagina sem dados"}

        agora = datetime.now()
        lido = self.ler_pagina(texto, agora=agora)
        c = lido["campos"]
        html = self._js(JS_HTML) or ""
        out = {
            "valor_minimo_venda": c.get("valor_minimo"),
            "lance_minimo_1": c.get("valor_minimo_1"), "data_1_leilao": _texto(c.get("data_1_leilao")),
            "lance_minimo_2": c.get("valor_minimo_2"), "data_2_leilao": _texto(c.get("data_2_leilao")),
            "data_encerramento": _texto(c.get("data_encerramento")),
            "edital": c.get("edital"), "numero_item": c.get("numero_item"), "leiloeiro": c.get("leiloeiro"),
            "tipo_pagina": c.get("tipo_caixa") or c.get("tipo"),
            "quartos_pagina": c.get("quartos"), "banheiros": c.get("banheiros"), "vagas_pagina": c.get("vagas"),
            "area_total_pagina": c.get("area_total"), "area_privativa_pagina": c.get("area_privativa"),
            "area_terreno_pagina": c.get("area_terreno"),
            "rua": c.get("rua"), "numero": c.get("numero"), "complemento": c.get("complemento"),
            "bairro_pagina": c.get("bairro"), "cep": c.get("cep"), "cidade_pagina": c.get("cidade"),
            "uf_pagina": c.get("uf"), "indica_condominio": bool(c.get("condominio")),
            "matricula": c.get("matricula"), "comarca": c.get("comarca"), "oficio": c.get("oficio"),
            "inscricao_imobiliaria": c.get("inscricao_imobiliaria"),
            "averbacao_leiloes_negativos": c.get("averbacao_leiloes_negativos"),
            "gravame": c.get("gravame"), "gravame_texto": c.get("gravame_texto"),
            "formas_pagamento": _texto(c.get("formas_pagamento")),
            "formas_pagamento_texto": _texto(c.get("formas_pagamento_texto")),
            "regras_despesas": c.get("regras_despesas"), "descricao_pagina": c.get("descricao"),
            "campos_nao_achados": ", ".join(x for x in lido["nao_encontrados"] if x != "Modalidade") or None,
            "avisos_leitor": " | ".join(lido["avisos"]) or None,
            "texto_pagina": texto, **_extras(texto, html, im["cidade"]),
        }
        fotos = list(dict.fromkeys(BASE + f for f in re.findall(r"/fotos/F\d+\.jpg", html, re.I)))
        out["fotos"] = " | ".join(fotos) or None
        out["qtd_fotos"] = len(fotos)
        docs = list(dict.fromkeys(re.findall(r"ExibeDoc\(\s*['\"]([^'\"]+\.pdf)", html, re.I)))
        out["pdf_matricula_url"] = next((BASE + d for d in docs if "matricula" in d.lower()), None)
        out["pdf_edital_url"] = " | ".join(BASE + d for d in docs if "matricula" not in d.lower()) or None

        if im["modalidade"] == "Venda Online" or "Tempo restante" in texto:
            crono = None
            for _ in range(6):
                crono = self._js(f"({JS_CRONOMETRO})()")
                if crono and all(crono):
                    break
                time.sleep(0.5)
            if crono and all(crono):
                d, h, m = (int(x) for x in crono)
                fim = (agora + timedelta(days=d, hours=h, minutes=m)).replace(second=0, microsecond=0)
                fim += timedelta(minutes=(5 - fim.minute % 5) % 5)
                out["data_encerramento"] = fim.isoformat()
                out["tempo_restante"] = f"{d}d {h}h {m}min"

        out["em_disputa"] = "em disputa" in texto.lower()
        if out["em_disputa"]:
            try:
                out.update(_lances(self._js(f"({JS_LANCES})({json.dumps(im['numero_imovel'])})")))
            except Exception as e:
                out["avisos_leitor"] = ((out["avisos_leitor"] or "") + f" | lances: {type(e).__name__}").strip(" |")
        out["situacao_coleta"] = "ok"
        out["pagina_coletada_em"] = agora.isoformat(timespec="seconds")
        return out

    # -- gravação e progresso --
    def _gravar_lote(self, coleta: str, n: int, linhas: list[dict]):
        def vazio(v):
            try:
                return v is None or bool(pd.isna(v))
            except (TypeError, ValueError):       # listas e afins
                return False

        # Linhas reaproveitadas da coleta anterior trazem pd.NA/NaN: tudo vira None aqui.
        df = pd.DataFrame([{k: (None if vazio(v) else v) for k, v in l.items()} for l in linhas])
        booleanas = ("indica_condominio", "gravame", "em_disputa", "aceita_financiamento")

        def booleano(v):                          # numpy.bool_ e "True"/"False" também (pandas 3 recusa string)
            if vazio(v):                          # inclui NaN da linha que não tem a coluna
                return None
            if isinstance(v, str):
                return v.strip().lower() in ("true", "1", "sim", "s")
            return bool(v)

        for col in df.columns:
            if col in booleanas:
                df[col] = pd.array([booleano(v) for v in df[col]], dtype="boolean")
            elif df[col].dtype == object:
                df[col] = df[col].map(lambda v: None if v is None else (v if isinstance(v, bool) else str(v)))
        inteiras = ("quartos", "vagas", "salas", "quartos_pagina", "banheiros", "vagas_pagina", "qtd_fotos",
                    "lances_qtd")
        decimais = ("preco", "valor_avaliacao", "desconto_pct", "area_total", "area_privativa", "area_terreno",
                    "valor_minimo_venda", "lance_minimo_1", "lance_minimo_2", "area_total_pagina",
                    "area_privativa_pagina", "area_terreno_pagina", "maior_lance")
        for col in inteiras:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce").astype("Int64")
        for col in decimais:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
        for col in df.columns:
            # coluna de texto toda vazia no lote vem como número (NaN): sem isto o Athena não lê o arquivo
            vazia = col not in booleanas + inteiras + decimais and df[col].isna().all()
            if df[col].dtype == object or vazia:
                df[col] = df[col].astype("string")
        buf = io.BytesIO()
        df.to_parquet(buf, index=False, engine="pyarrow")
        chave = f"caixa/coleta={coleta}/lote_{n:05d}.parquet"
        if self.storage:
            self.storage.s3.put_object(Bucket=self.storage.bucket, Key=chave, Body=buf.getvalue())
        else:
            destino = self.pasta_local / chave
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(buf.getvalue())
        print(f"  [{'S3' if self.storage else 'local'}] {len(linhas)} imóveis em {chave}", flush=True)

    def _progresso(self, coleta: str, dados: dict | None = None) -> dict:
        chave = f"progress/caixa/{coleta}.json"
        if dados is None:
            try:
                if self.storage:
                    return json.loads(self.storage.s3.get_object(Bucket=self.storage.bucket, Key=chave)["Body"].read())
                return json.loads((self.pasta_local / chave).read_text(encoding="utf-8"))
            except Exception:
                return {}
        dados = dict(dados, atualizado_em=datetime.utcnow().isoformat())
        corpo = json.dumps(dados, ensure_ascii=False)
        if self.storage:
            self.storage.s3.put_object(Bucket=self.storage.bucket, Key=chave, Body=corpo,
                                       ContentType="application/json")
        else:
            (self.pasta_local / chave).parent.mkdir(parents=True, exist_ok=True)
            (self.pasta_local / chave).write_text(corpo, encoding="utf-8")
        return dados

    def _coleta_anterior(self, coleta: str) -> dict:
        """{nº do imóvel: linha} da coleta mais recente ANTERIOR a esta (para reaproveitar)."""
        if self.storage:
            s3, b = self.storage.s3, self.storage.bucket
            pastas = s3.list_objects_v2(Bucket=b, Prefix="caixa/coleta=", Delimiter="/").get("CommonPrefixes", [])
            datas = sorted(p["Prefix"].split("=")[1].strip("/") for p in pastas)
        else:
            datas = sorted(p.name.split("=")[1] for p in (self.pasta_local / "caixa").glob("coleta=*"))
        anteriores = [d for d in datas if d < coleta]
        if not anteriores:
            return {}
        ant = anteriores[-1]
        if self.storage:
            objs = s3.list_objects_v2(Bucket=b, Prefix=f"caixa/coleta={ant}/").get("Contents", [])
            dfs = [pd.read_parquet(io.BytesIO(s3.get_object(Bucket=b, Key=o["Key"])["Body"].read())) for o in objs]
        else:
            dfs = [pd.read_parquet(f) for f in (self.pasta_local / "caixa" / f"coleta={ant}").glob("*.parquet")]
        if not dfs:
            return {}
        df = pd.concat(dfs, ignore_index=True)
        print(f"[CAIXA] coleta anterior {ant}: {len(df)} imóveis (para reaproveitar páginas sem mudança)", flush=True)
        return {r["numero_imovel"]: r for r in df.to_dict("records")}

    @staticmethod
    def _precisa_abrir(im: dict, ant: dict | None) -> bool:
        if not ant or ant.get("situacao_coleta") != "ok":
            return True
        if im["modalidade"] in MODALIDADES_COM_DATA or im["modalidade"] != ant.get("modalidade"):
            return True
        return any(im.get(k) != ant.get(k) for k in ("preco", "valor_avaliacao"))

    # -- execução --
    def run(self, lista: str, limite: int | None = None, refazer: bool = False) -> int:
        """Devolve 0 se terminou a lista, 2 se ainda falta (rodar de novo continua)."""
        coleta, imoveis = ler_lista(lista)
        print(f"[CAIXA] lista de {coleta}: {len(imoveis)} imóveis", flush=True)
        prog = {} if refazer else self._progresso(coleta)
        feitos = set(prog.get("feitos", []))
        lote_n = prog.get("lotes", 0)
        anteriores = self._coleta_anterior(coleta)
        pendentes = [im for im in imoveis if im["numero_imovel"] not in feitos]
        if limite:
            pendentes = pendentes[:limite]
        print(f"[CAIXA] já feitos: {len(feitos)} | faltam: {len(pendentes)}", flush=True)

        buffer, bloqueios, abertas, reaproveitadas, t0 = [], 0, 0, 0, time.time()
        try:
            for i, im in enumerate(pendentes, 1):
                ant = anteriores.get(im["numero_imovel"])
                linha = dict(im)
                if not refazer and not self._precisa_abrir(im, ant):
                    campos_pg = {k: v for k, v in ant.items() if k not in im and k != "data_coleta"}
                    linha.update(campos_pg)
                    reaproveitadas += 1
                else:
                    try:
                        linha.update(self.coletar_pagina(im))
                    except Exception as e:
                        linha["situacao_coleta"] = f"erro: {type(e).__name__}"
                        self._fechar()
                    abertas += 1
                    if linha.get("situacao_coleta") == "bloqueado":
                        bloqueios += 1
                        print(f"  [CAIXA] bloqueado pelo anti-robô ({bloqueios} seguidos); espera 10 min", flush=True)
                        if bloqueios >= 3:
                            print("[CAIXA] 3 bloqueios seguidos: parando. Rode de novo mais tarde.", flush=True)
                            break
                        self._fechar()
                        time.sleep(600)
                        continue          # não marca como feito: tenta de novo na próxima rodada
                    bloqueios = 0
                    time.sleep(random.uniform(*PAUSA))
                linha["data_coleta"] = datetime.utcnow().isoformat(timespec="seconds")
                buffer.append(linha)
                if len(buffer) >= LOTE or i == len(pendentes):
                    lote_n += 1
                    self._gravar_lote(coleta, lote_n, buffer)
                    feitos.update(x["numero_imovel"] for x in buffer)
                    self._progresso(coleta, {"coleta": coleta, "feitos": sorted(feitos), "lotes": lote_n,
                                             "total_lista": len(imoveis)})
                    buffer = []
                if i % 50 == 0 or i == len(pendentes):
                    ritmo = (time.time() - t0) / max(abertas, 1)
                    falta = sum(1 for x in pendentes[i:] if self._precisa_abrir(x, anteriores.get(x["numero_imovel"])))
                    print(f"[CAIXA] {i}/{len(pendentes)} | páginas abertas {abertas} | reaproveitadas {reaproveitadas}"
                          f" | ~{falta * ritmo / 3600:.1f} h restantes", flush=True)
        finally:
            if buffer:           # interrompido no meio de um lote: grava o que já tem
                lote_n += 1
                self._gravar_lote(coleta, lote_n, buffer)
                feitos.update(x["numero_imovel"] for x in buffer)
                self._progresso(coleta, {"coleta": coleta, "feitos": sorted(feitos), "lotes": lote_n,
                                         "total_lista": len(imoveis)})
            self._fechar()
        faltam = len(imoveis) - len(feitos)
        print(f"[CAIXA] coleta {coleta}: {len(feitos)} de {len(imoveis)} imóveis gravados", flush=True)
        return 0 if faltam == 0 else 2
