"""Peças comuns aos leitores que leem HTML: sessão com novas tentativas, texto, datas, valores e documentos."""
from __future__ import annotations

import html as html_lib
import re
import tempfile
import time
from pathlib import Path
from urllib.parse import urljoin

import certifi
import requests

from .comum import RAIZ, limpar_html, num_br

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSA = 0.5


def com_intermediario(arquivo: str) -> str:
    """Autoridades confiáveis + um certificado intermediário público (dados/certificados) que o servidor do site esquece
    de enviar. O navegador completa essa corrente sozinho; aqui ela é completada sem desligar a verificação."""
    saida = Path(tempfile.gettempdir()) / f"corrente_{arquivo}"
    saida.write_text(Path(certifi.where()).read_text(encoding="utf-8") + "\n"
                     + (RAIZ / "dados" / "certificados" / arquivo).read_text(encoding="utf-8"), encoding="utf-8")
    return str(saida)


def decodificar(r) -> str:
    """UTF-8; se a página não for UTF-8 (alguns sites antigos mandam Latin-1), usa a codificação que o site declara."""
    try:
        return r.content.decode("utf-8")
    except UnicodeDecodeError:
        cod = (r.encoding or "").lower()
        return r.content.decode(cod if cod and "utf" not in cod else "cp1252", errors="replace")


class Sessao:
    def __init__(self, origin: str, navegador=None):
        """navegador: um navegador.Navegador (sites com proteção contra robôs): os pedidos passam a ser
        feitos de dentro do Chrome de verdade, com a mesma interface (get/post devolvem o texto)."""
        self.origin = origin.rstrip("/")
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA
        self.nav = navegador

    def url(self, caminho: str) -> str:
        return urljoin(self.origin + "/", html_lib.unescape(caminho))

    def get(self, caminho: str, params: dict | None = None, ajax: bool | str = False, tentativas: int = 4) -> str:
        """Texto da página; "" se não existe (404). Desiste depois de `tentativas`. ajax="json" pede a resposta em JSON."""
        cab = {"X-Requested-With": "XMLHttpRequest"} if ajax else None
        if ajax == "json":
            cab["Accept"] = "application/json"
        return self._pedir("GET", caminho, tentativas, params=params, headers=cab)

    def post(self, caminho: str, dados: dict | list, cabecalhos: dict | None = None, tentativas: int = 4,
             formulario: bool = False) -> str:
        """POST com JSON (ou como formulário), como a tela do site faz."""
        cab = {"X-Requested-With": "XMLHttpRequest", "Accept": "application/json", **(cabecalhos or {})}
        return self._pedir("POST", caminho, tentativas, headers=cab, **{"data" if formulario else "json": dados})

    def _pelo_navegador(self, metodo: str, url: str, params=None, headers=None, json=None, data=None) -> tuple[int, str]:
        """Mesmo pedido que requests faria, mas por fetch() de dentro do Chrome."""
        pronto = requests.Request(metodo, url, params=params, headers=headers, json=json, data=data).prepare()
        corpo = pronto.body.decode("utf-8") if isinstance(pronto.body, bytes) else pronto.body
        return self.nav.pedir(metodo, pronto.url, dict(pronto.headers), corpo)

    def _pedir(self, metodo: str, caminho: str, tentativas: int, **kw) -> str:
        url, erro = self.url(caminho), ""
        for t in range(tentativas):
            try:
                if self.nav:
                    codigo, texto = self._pelo_navegador(metodo, url, **kw)
                    if codigo == 200:
                        return texto
                    if codigo == 404:
                        return ""
                    erro = f"HTTP {codigo}"
                else:
                    r = self.s.request(metodo, url, timeout=90, **kw)
                    if r.status_code == 200:
                        return decodificar(r)
                    if r.status_code == 404:
                        return ""
                    erro = f"HTTP {r.status_code}"
            except requests.RequestException as e:
                erro = type(e).__name__
            except Exception as e:              # navegador: CDP, proteção que não passou
                if not self.nav:
                    raise
                erro = f"{type(e).__name__}: {e}"[:200]
            if t < tentativas - 1:
                espera = (5, 20, 60)[min(t, 2)]
                print(f"    {url}: {erro}; nova tentativa em {espera} s", flush=True)
                time.sleep(espera)
        raise RuntimeError(f"{url}: {erro}")


def sem_codigo(h: str | None) -> str:
    """HTML sem scripts, estilos e comentários."""
    return re.sub(r"(?s)<script.*?</script>|<style.*?</style>|<noscript.*?</noscript>|<!--.*?-->", "", h or "")


def txt(h: str | None) -> str:
    """Texto em uma linha só."""
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<!--.*?-->", " ", h or "")))).strip()


def linhas(h: str | None) -> str | None:
    """Texto com uma linha por parágrafo."""
    t = re.sub(r"[ \t\xa0]+", " ", limpar_html(h) or "")
    return re.sub(r"\s*\n\s*", "\n", t).strip() or None


def acha(rx: str, t: str | None) -> str | None:
    m = re.search(rx, t or "")
    return (m.group(1) or "").strip() or None if m else None


def reais(rotulo: str, t: str | None) -> float | None:
    """Valor em R$ logo depois do rótulo."""
    return num_br(acha(rotulo + r"[^$\d]{0,25}(?:R\$)?\s*(\d[\d.]*(?:,\d{1,2})?)", t)) or None


def data_br(t: str | None) -> str | None:
    """'19/11/2026 às 08h', '11/02/2027, 14:30', '16/11/26 11:00', '2026-12-14 09:45:00' -> '2026-11-19T08:00:00'."""
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2}))?", t or "")
    if m:
        a, me, d, h, mi = m.groups()
    else:
        m = re.search(r"(\d{2})/(\d{2})/(\d{4}|\d{2})\b(?:,|\s|às|as|-)*(?:(\d{1,2})\s*[h:]\s*(\d{2})?)?", t or "")
        if not m:
            return None
        d, me, a, h, mi = m.groups()
    if a in ("0000", "0001") or not 1 <= int(me) <= 12:
        return None
    return f"{a if len(a) == 4 else '20' + a}-{me}-{d}T{int(h or 0):02d}:{mi or '00'}:00"


def links_de_arquivo(h: str | None, base: str) -> list[tuple[str, str]]:
    """(nome, link) dos PDFs/DOCs da página, sem repetir."""
    out: dict[str, str] = {}
    for u, b in re.findall(r'(?is)<a\b[^>]*?href="([^"]+?\.(?:pdf|docx?|odt|zip)(?:\?[^"]*)?)"[^>]*>(.*?)</a>', h or ""):
        u = urljoin(base + "/", html_lib.unescape(u).strip()).replace(" ", "%20")
        out.setdefault(u, txt(b) or u.rsplit("/", 1)[-1])
    return [(n, u) for u, n in out.items()]


def colunas_documentos(docs: list[tuple[str, str]]) -> dict:
    mat = [u for n, u in docs if re.search(r"matr[íi]cula", n, re.I)]
    edi = [u for n, u in docs if re.search(r"edital", n, re.I) and u not in mat]
    return {"url_edital": edi[0] if edi else None, "url_matricula": mat[0] if mat else None,
            "outros_documentos": " | ".join(u for _, u in docs if u not in edi[:1] + mat[:1]) or None}


def colunas_fotos(fotos: list[str], base: str) -> dict:
    fotos = list(dict.fromkeys(urljoin(base + "/", html_lib.unescape(u)).replace(" ", "%20") for u in fotos))
    return {"fotos": " | ".join(fotos) or None, "qtd_fotos": len(fotos)}
