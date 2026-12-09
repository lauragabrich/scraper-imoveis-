"""
Partes comuns aos coletores de sites de leiloeiros (uma plataforma = um leitor).

- Lista de sites: dados/leiloeiros_sites.csv (tirada da planilha limpa
  Leiloeiros_limpo_12_2026.xlsx: domínio, URL, plataforma pela pista, leiloeiros, estados).
- Gravação: um Parquet por site em
      leiloeiros/coleta=<data>/plataforma=<plataforma>/<dominio>.parquet
  (S3 ou pasta local ./saida_leiloeiros). Progresso em progress/leiloeiros/<plataforma>.json:
  qual coleta está em andamento e quais sites já foram. Se parar, continua do próximo site.
- Extração do texto: área, quartos, vagas, matrícula... quando o site não dá o campo
  separado. Colunas com sufixo _texto = tiradas da descrição (podem errar).

Todas as plataformas gravam as MESMAS colunas (COLUNAS); o que a plataforma não tem fica vazio.
"""
from __future__ import annotations

import html
import io
import json
import re
import unicodedata
from datetime import date, datetime
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
SITES_CSV = RAIZ / "dados" / "leiloeiros_sites.csv"

# Colunas de saída, iguais para todas as plataformas (ordem do Parquet).
COLUNAS = {
    # origem
    "plataforma": "string", "site": "string", "leiloeiros_site": "string", "estados_site": "string",
    "lote_id": "string", "numero_lote": "string", "url_lote": "string",
    "url_leilao": "string",              # quando o site não deixa montar o link do lote
    # leilão
    "leilao_id": "string", "leilao_codigo": "string", "leilao_titulo": "string",
    "modalidade": "string",              # Judicial / Extrajudicial / Venda Direta ...
    "judicial": "boolean", "venda_direta": "boolean",
    "status_lote": "string", "status_lote_codigo": "Int64", "status_leilao": "string",
    "praca_atual": "Int64",
    "data_1_praca": "string", "data_2_praca": "string", "data_3_praca": "string",
    "data_encerramento": "string", "data_limite_propostas": "string",
    # valores
    "valor_avaliacao": "float64", "lance_inicial_1": "float64", "lance_inicial_2": "float64",
    "lance_inicial_3": "float64", "lance_inicial_atual": "float64", "incremento": "float64",
    "maior_lance": "float64", "qtd_lances": "Int64", "visitas": "Int64",
    "aceita_parcelamento": "boolean", "parcelas_max": "Int64", "entrada_min_pct": "float64",
    "comissao_pct": "float64",
    # imóvel
    "categoria": "string", "tipo_imovel": "string", "titulo": "string", "descricao": "string",
    "observacao": "string",
    "uf": "string", "cidade": "string", "bairro": "string", "cep": "string", "endereco": "string",
    "numero": "string", "complemento": "string", "latitude": "float64", "longitude": "float64",
    "cidade_titulo": "string", "uf_titulo": "string",   # "…BRUSQUE/SC" no título (o campo do site às vezes erra)
    "area_terreno": "float64", "area_construida": "float64",
    "area_privativa_texto": "float64", "area_total_texto": "float64", "area_terreno_texto": "float64",
    "area_construida_texto": "float64",
    "area_texto": "float64",             # 1ª área do texto sem dizer de quê ("com área de 499 m²")
    "quartos_texto": "Int64", "vagas_texto": "Int64",
    "matricula_texto": "string", "ocupado": "boolean", "condominio_valor": "float64", "iptu_valor": "float64",
    # processo e partes
    "processo": "string", "exequente": "string", "executado": "string", "vara": "string",
    "comarca": "string", "comitente": "string",
    # arquivos (só links)
    "fotos": "string", "qtd_fotos": "Int64", "url_edital": "string", "url_matricula": "string",
    "outros_documentos": "string",
    # controle
    "json_original": "string", "data_coleta": "string",
    "escopo_coleta": "string",           # "abertos" (padrão) ou "todos" (--incluir-encerrados)
}


def linha_vazia() -> dict:
    """Todas as colunas com None: cada plataforma preenche o que tem."""
    return dict.fromkeys(COLUNAS)


# Lote que já saiu (vendido, retirado...), mesmo com o leilão ainda aberto.
LOTE_SAIU_PALAVRAS = ("vendido", "arrematado", "retirado", "cancelado", "sem licitante", "suspenso",
                      "prejudicado", "encerrad", "finalizado")


def rotulo_saiu(*rotulos: str | None) -> bool:
    texto = " ".join(r for r in rotulos if r).lower()
    return any(p in texto for p in LOTE_SAIU_PALAVRAS)


def lote_de_teste(titulo: str | None) -> bool:
    """Lotes de demonstração dos sites ("Simulador de Leilão - Pratique!", "LEILÃO TESTE PARA DEMONSTRAÇÃO")."""
    return bool(re.search(r"\bsimulador\b|\bpratique\b|\blote (de )?teste\b|\bteste\b.*\bleil[aã]o\b|"
                          r"\bleil[aã]o (de )?teste\b|\bpara demonstra[çc][ãa]o\b", titulo or "", re.I))


# Imóvel pelo texto, para as plataformas sem categoria no lote.
_TEXTO_IMOVEL = re.compile(
    r"\b(apartamento|apto|casa|sobrado|resid[êe]ncia|terreno|im[óo]ve(l|is)|sala comercial|salas? n?[º°.]*\s*\d+|loja|"
    r"galp[ãa]o|pavilh[ãa]o|fazenda|s[íi]tio|ch[áa]cara|pr[ée]dio|gleba|edif[íi]cio|kitnet|cobertura|flat|"
    r"lote urbano|lote de terreno|lote n?[º°o.]*\s*\d+\s*,?\s*(da )?quadra|quadra \d+|[áa]rea de terras?|"
    r"fra[çc][ãa]o (ideal|de terras?)|hectares?|matr[íi]cula|box de garagem|vaga de garagem|unidade aut[ôo]noma|"
    r"[áa]rea (privativa|constru[íi]da|[úu]til|total)|\d+\s*(dormit[óo]rios?|quartos?|su[íi]tes?))\b",
    re.I)
_TEXTO_NAO_IMOVEL = re.compile(
    r"^\s*(ve[íi]culos?|carro|moto(cicleta)?|caminh[ãa]o|[ôo]nibus|trator|sucata|reboque|semirreboque|"
    r"m[áa]quina|equipamento|lote de (bens|materiais|sucatas?|ve[íi]culos))\b|\b(placa|chassi|renavam)\b"
    r"|\b(fiat|volkswagen|vw|chevrolet|ford|honda|yamaha|toyota|renault|hyundai|nissan|mercedes|scania|volvo|"
    r"citro[ëe]n|peugeot|jeep|kia|mitsubishi|iveco|husqvarna|xcmg|caterpillar|john deere)\b", re.I)


def texto_de_imovel(titulo: str | None, descricao: str | None = None) -> bool:
    """O título (ou, se ele for vago, a descrição) fala de imóvel e não de veículo/máquina."""
    titulo = titulo or ""
    if _TEXTO_NAO_IMOVEL.search(titulo):
        return False
    if _TEXTO_IMOVEL.search(titulo):
        return True
    d = descricao or ""
    m = re.search(r"\bBEM\s*:", d)               # "PROCESSO ... EXECUTADA: ... BEM: Uma bomba a vácuo..."
    d = d[m.end():] if m else d
    d = re.split(r"\bdeposit[áa]ri[oa]\b", d, maxsplit=1, flags=re.I)[0][:600]   # endereço do depositário não conta
    return bool(_TEXTO_IMOVEL.search(d)) and not _TEXTO_NAO_IMOVEL.search(d)


def titulo_de_nao_imovel(titulo: str | None) -> bool:
    """Título que já diz veículo/máquina: não precisa abrir a página do lote."""
    return bool(_TEXTO_NAO_IMOVEL.search(titulo or "")) and not _TEXTO_IMOVEL.search(titulo or "")


UFS = {"AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI",
       "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO"}


def cidade_do_titulo(titulo: str | None) -> tuple[str | None, str | None]:
    """'APTO | NOVO SÃO LUCAS | BELO HORIZONTE/MG' -> ('BELO HORIZONTE', 'MG');
    'Apartamento em Jacarepaguá no Rio de Janeiro/RJ' -> ('Rio de Janeiro', 'RJ')."""
    achados = [m for m in re.finditer(r"([^|/,;()\[\]]+?)\s*/\s*([A-Za-z]{2})\b", titulo or "")
               if m.group(2).upper() in UFS]
    if not achados:
        return None, None
    m = achados[-1]
    cidade = re.split(r"\s+[-–]\s+", m.group(1).strip())[-1]
    cidade = re.split(r"\s(?:em|no|na|nos|nas)\s", cidade, flags=re.I)[-1].strip(" -–:.")
    if not cidade or len(cidade) > 40 or re.search(r"\d", cidade):
        return None, m.group(2).upper()
    return cidade, m.group(2).upper()


# --- lista de sites ----------------------------------------------------------------------

def ler_sites() -> pd.DataFrame:
    return pd.read_csv(SITES_CSV, dtype=str).fillna("")


def descobrir_por_marca(marca, destino: Path, plataforma: str, dominios: list[str] | None = None,
                        confirmar=None) -> pd.DataFrame:
    """Abre a página inicial de cada domínio de dados/leiloeiros_sites.csv e guarda os que têm a marca
    da plataforma (endereço final, depois de redirecionamentos; o mesmo site com dois domínios entra uma vez).
    confirmar(origin) -> bool: teste extra quando a página inicial não basta (ex.: chamar a API)."""
    import requests
    from urllib.parse import urlsplit
    UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
          "Chrome/131.0 Safari/537.36")
    sites = ler_sites()
    if dominios:
        sites = sites[sites["dominio"].isin(dominios)]
    achados, origens = [], set()
    for i, s in enumerate(sites.itertuples(), 1):
        d = s.dominio.strip().lower()
        if not d or "/" in d:
            continue
        base = d[4:] if d.startswith("www.") else d
        for url in (f"https://www.{base}/", f"https://{base}/"):
            try:
                r = requests.get(url, headers={"User-Agent": UA}, timeout=30)
            except requests.RequestException:
                continue
            p = urlsplit(r.url)
            origin = f"{p.scheme}://{p.netloc}"
            if marca.search(r.text) and (confirmar is None or confirmar(origin)):
                if origin not in origens:
                    origens.add(origin)
                    achados.append({"dominio": d, "origin": origin, "leiloeiros": s.leiloeiros, "estados": s.estados,
                                    "plataforma_pista": s.plataforma_pista})
                    print(f"  [{i}/{len(sites)}] {d}: {origin}", flush=True)
                else:
                    print(f"  [{i}/{len(sites)}] {d}: mesmo site que {origin} (fica de fora)", flush=True)
                break
            if r.ok and r.text:                    # 404/erro no www.: tenta o domínio sem www
                break
        if i % 100 == 0:
            print(f"  ... {i}/{len(sites)} domínios testados, {len(achados)} da plataforma", flush=True)
    df = pd.DataFrame(achados)
    df.to_csv(destino, index=False, encoding="utf-8")
    print(f"[{plataforma}] {len(df)} sites da plataforma -> {destino}", flush=True)
    return df


# --- extração do texto -------------------------------------------------------------------

_NUM_EXTENSO = {"um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "três": 3, "quatro": 4, "cinco": 5,
                "seis": 6, "sete": 7, "oito": 8, "nove": 9, "dez": 10}


def num_br(v) -> float | None:
    """'1.234,56' / '1234.56' / '82,68' -> float."""
    if v is None:
        return None
    s = str(v).strip().rstrip(".,")
    if not s:
        return None
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif s.count(".") > 1 or re.fullmatch(r"\d{1,3}\.\d{3}", s):
        s = s.replace(".", "")              # 1.007 = mil e sete (milhar), não 1,007
    try:
        return float(s)
    except ValueError:
        return None


def _inteiro(t: str) -> int | None:
    t = t.lower()
    if t.isdigit():
        return int(t)
    return _NUM_EXTENSO.get(t)


_NUM = r"(\d[\d.]*(?:,\d+)?)"
_M2 = _NUM + r"\s*(?:m²|m2\b|metros quadrados)"
_LIGA = r"(?:\s+(?:estimad|aproximad)[ao])?\s*(?:de|com|c/|medindo|:)?\s*(?:(?:a )?[áa]rea (?:(?:estimad|aproximad)[ao] )?de\s*)?(?:(?:aproximadamente|aprox\.?|cerca de)\s*)?"
# (rótulo antes do número, rótulo depois do número: "180 m² de área construída")
_AREAS = {
    "area_privativa_texto": (r"[áa]rea (?:interna |real )*privativa(?: real)?(?: total)?",
                             r"(?:de )?[áa]rea (?:interna |real )*privativa"),
    "area_total_texto": (r"[áa]rea (?:real )?total", r"(?:de )?[áa]rea (?:real )?total"),
    "area_construida_texto": (r"[áa]rea (?:constru[íi]da|edificada)", r"(?:de )?[áa]rea (?:constru[íi]da|edificada)"),
    "area_terreno_texto": (r"(?:[áa]rea do terreno|terreno)", r"(?:de )?(?:[áa]rea de )?terreno"),
}


def limpar_html(texto: str | None) -> str | None:
    """Tira tags (<p>, <strong>...) e entidades (&nbsp;) das descrições."""
    if not texto:
        return texto
    t = html.unescape(re.sub(r"<br\s*/?>|</p>", "\n", texto, flags=re.I))
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"[ \t\xa0]+", " ", t).strip()


def extrair_do_texto(texto: str | None) -> dict:
    """Campos que muitos sites só têm na descrição. Pega a 1ª ocorrência de cada um.
    area_texto = área sem dizer de quê ("Casa c/ 95 m²"); só é preenchida se nenhuma outra foi."""
    out = {k: None for k in ("area_privativa_texto", "area_total_texto", "area_terreno_texto",
                             "area_construida_texto", "area_texto", "quartos_texto", "vagas_texto",
                             "matricula_texto")}
    if not texto:
        return out
    t = re.sub(r"\s+", " ", limpar_html(texto))
    for campo, (antes, depois) in _AREAS.items():
        m = re.search(antes + _LIGA + _M2, t, re.I) or re.search(_M2 + r"\s*" + depois, t, re.I)
        if m:
            out[campo] = num_br(m.group(1))
    if not out["area_terreno_texto"]:
        m = re.search(_NUM + r"\s*(?:ha\b|hectares?)", t, re.I)
        if m and num_br(m.group(1)):
            out["area_terreno_texto"] = round(num_br(m.group(1)) * 10000, 2)     # hectare -> m²
    if not any(out[c] for c in _AREAS):
        m = re.search(r"(?:[áa]rea|c/|com|medindo|mede|perfaz(?:em)?|\|)" + _LIGA + _M2, t, re.I)
        if m:
            out["area_texto"] = num_br(m.group(1))
    m = re.search(r"\b(\d{1,2}|uma?|dois|duas|tr[eê]s|quatro|cinco|seis)\s*(?:\(\w+\)\s*)?"
                  r"(?:quartos?|dormit[oó]rios?|qtos?\b|qts?\b)", t, re.I)
    if m:
        out["quartos_texto"] = _inteiro(m.group(1))
    m = re.search(r"\b(\d{1,2}|uma|duas|tr[eê]s|quatro|cinco)\s*(?:\(\w+\)\s*)?vagas?\b", t, re.I)
    if m:
        out["vagas_texto"] = _inteiro(m.group(1))
    elif re.search(r"\b(?:uma|com) vaga\b|vaga de garagem", t, re.I):
        out["vagas_texto"] = 1
    m = re.search(r"matr[íi]cula(?:d[oa]s?)?(?: sob)?(?: o)?(?: n[º°o.]*| número)?\s*:?\s*(\d[\d.\-/]*\d|\d)", t, re.I)
    if m:
        out["matricula_texto"] = m.group(1).replace(".", "")
    return out


def sem_acento(s: str) -> str:
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()


# --- gravação e progresso ----------------------------------------------------------------

class Gravador:
    """Grava os imóveis de um site e guarda o progresso da coleta da plataforma."""

    def __init__(self, plataforma: str, storage=None, pasta_local: str = "saida_leiloeiros"):
        self.plataforma = plataforma
        self.storage = storage
        self.pasta_local = Path(pasta_local)

    def _ler(self, chave: str) -> str | None:
        try:
            if self.storage:
                return self.storage.s3.get_object(Bucket=self.storage.bucket, Key=chave)["Body"].read().decode()
            return (self.pasta_local / chave).read_text(encoding="utf-8")
        except Exception:
            return None

    def _escrever(self, chave: str, corpo: bytes, tipo: str = "application/octet-stream"):
        if self.storage:
            self.storage.s3.put_object(Bucket=self.storage.bucket, Key=chave, Body=corpo, ContentType=tipo)
        else:
            destino = self.pasta_local / chave
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(corpo)

    # progresso: {"coleta": "AAAA-MM-DD", "feitos": {dominio: qtd}, "falhas": {dominio: erro}}
    @property
    def _chave_prog(self) -> str:
        return f"progress/leiloeiros/{self.plataforma}.json"

    def progresso(self, nova: bool = False) -> dict:
        p = json.loads(self._ler(self._chave_prog) or "{}")
        if nova or not p.get("coleta") or p.get("terminada"):
            p = {"coleta": date.today().isoformat(), "feitos": {}, "falhas": {}}
            self.salvar_progresso(p)
        return p

    def salvar_progresso(self, p: dict):
        p = dict(p, atualizado_em=datetime.now().isoformat(timespec="seconds"))
        self._escrever(self._chave_prog, json.dumps(p, ensure_ascii=False, indent=1).encode(), "application/json")

    def rodar(self, sites_csv: Path, escopo: str, coletar_site, dominios: list[str] | None = None,
              limite: int | None = None, refazer: bool = False, rotulo_site=None) -> int:
        """Laço comum das plataformas: site por site, grava o Parquet e o progresso.
        coletar_site(site) -> linhas; rotulo_site(site) -> texto extra no log (opcional).
        Devolve 0 se todos os sites pedidos foram, 2 se algum falhou (rodar de novo tenta outra vez)."""
        import time
        p = self.plataforma
        if not sites_csv.exists():
            raise SystemExit(f"Falta {sites_csv}: rode antes com --descobrir.")
        sites = pd.read_csv(sites_csv, dtype=str).fillna("")
        if dominios:
            sites = sites[sites["dominio"].isin(dominios)]
        prog = self.progresso(nova=refazer)
        if prog.get("escopo", escopo) != escopo:            # trocou abertos <-> todos: coleta nova
            print(f"[{p}] a coleta em andamento era '{prog['escopo']}'; começando outra '{escopo}'", flush=True)
            prog = self.progresso(nova=True)
        prog["escopo"] = escopo
        coleta = prog["coleta"]
        pendentes = [s for s in sites.to_dict("records") if s["dominio"] not in prog["feitos"]]
        if limite:
            pendentes = pendentes[:limite]
        print(f"[{p}] coleta {coleta} ({escopo}): {len(sites)} sites, já feitos "
              f"{sum(d in prog['feitos'] for d in sites['dominio'])}, agora {len(pendentes)}", flush=True)
        for i, site in enumerate(pendentes, 1):
            t0 = time.time()
            extra = f" ({rotulo_site(site)})" if rotulo_site else ""
            print(f"[{p}] {i}/{len(pendentes)} {site['dominio']}{extra}", flush=True)
            try:
                linhas = coletar_site(site)
            except Exception as e:
                prog["falhas"][site["dominio"]] = f"{type(e).__name__}: {e}"[:300]
                self.salvar_progresso(prog)
                print(f"  FALHOU: {prog['falhas'][site['dominio']]}", flush=True)
                continue
            chave = self.gravar_site(coleta, site["dominio"], linhas) if linhas else "(nenhum imóvel)"
            prog["feitos"][site["dominio"]] = len(linhas)
            prog["falhas"].pop(site["dominio"], None)
            self.salvar_progresso(prog)
            print(f"  {len(linhas)} imóveis em {time.time() - t0:.0f} s -> {chave}", flush=True)
        feitos = [d for d in sites["dominio"] if d in prog["feitos"]]
        faltam = [d for d in sites["dominio"] if d not in prog["feitos"]]
        if not faltam and not dominios:        # só a coleta completa fecha; a próxima começa outra
            prog["terminada"] = True
            self.salvar_progresso(prog)
        total = sum(prog["feitos"][d] for d in feitos)
        print(f"[{p}] coleta {coleta}: {len(feitos)} de {len(sites)} sites{' pedidos' if dominios else ''}, "
              f"{total} imóveis" + (f"; faltam {len(faltam)}" if faltam else
                                    ("; sites pedidos concluídos" if dominios else "; terminada")), flush=True)
        return 0 if not faltam else 2

    def gravar_site(self, coleta: str, dominio: str, linhas: list[dict]) -> str:
        df = pd.DataFrame(linhas, columns=list(COLUNAS))
        for col, tipo in COLUNAS.items():
            if tipo == "float64":
                df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
            elif tipo == "Int64":
                df[col] = pd.to_numeric(df[col], errors="coerce").round().astype("Int64")
            elif tipo == "boolean":
                df[col] = df[col].map(lambda v: None if v is None or (isinstance(v, float) and v != v) else bool(v)) \
                    .astype("boolean")
            else:
                df[col] = df[col].map(lambda v: None if v is None or (isinstance(v, float) and v != v) else str(v)) \
                    .astype("string")
        buf = io.BytesIO()
        df.to_parquet(buf, index=False, engine="pyarrow")
        chave = f"leiloeiros/coleta={coleta}/plataforma={self.plataforma}/{dominio}.parquet"
        self._escrever(chave, buf.getvalue())
        return chave
