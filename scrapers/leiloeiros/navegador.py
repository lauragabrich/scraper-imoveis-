"""
Navegador de verdade (Chrome ou Edge) controlado pelo protocolo DevTools (CDP), para sites com proteção contra
robôs que recusa requests e curl_cffi: Cloudflare ("Just a moment..."), Azion, Radware (validate.perfdrive.com).
Usado pela SOLEON, por Sodré Santoro, MGL e Pestana (individuais) e pela CAIXA (scrapers/caixa.py).

Como funciona
-------------
- Abre o Chrome instalado com --remote-debugging-port e um perfil temporário (sem chromedriver e sem
  --enable-automation, então navigator.webdriver fica falso) e conversa com ele por websocket.
- Uma aba por site (origem). Na primeira vez a aba abre a página inicial do site e espera a proteção
  terminar: o próprio Chrome resolve o desafio em JavaScript (2 a 10 s).
- Depois disso cada pedido (GET ou POST) é um fetch() feito de dentro da aba, com os cookies e a identidade
  do próprio navegador: rápido (não desenha a página) e devolve (código HTTP, texto). Se a proteção voltar
  a pedir o desafio, a aba abre a página inicial de novo e o pedido é repetido.
- Como na coleta da CAIXA, a janela fica FORA da tela (aparece só um ícone na barra de tarefas). Se o desafio
  não passar sozinho em 30 s (ex.: um captcha), a janela é trazida para a tela para você resolver à mão;
  depois ela volta para fora da tela.

Variáveis de ambiente:
  NAVEGADOR_CAMINHO=<exe>   escolhe o executável
  NAVEGADOR_VISIVEL=1       janela na tela o tempo todo (para acompanhar)
  NAVEGADOR_SEM_JANELA=1    --headless=new: o desafio dos sites SOLEON NÃO passou assim (20/12/2026);
                            num servidor Linux sem tela, prefira xvfb-run com a janela normal
"""
from __future__ import annotations

import atexit
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request
from itertools import count
from urllib.parse import urlsplit

from websockets.sync.client import connect

CAMINHOS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]
NOMES = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "msedge"]
FORA_DA_TELA = (-32000, -32000)
MAX_ABAS = 6

# A página ainda é a da proteção (e não a do site)? A Radware leva a validate.perfdrive.com (vale o endereço, não o
# texto: páginas normais da Sodré citam perfdrive.com nos scripts).
_JS_DESAFIO = """(() => {
  const t = document.title || "", h = document.documentElement ? document.documentElement.innerHTML : "";
  return document.readyState === "loading" || /perfdrive|captcha/i.test(location.hostname)
         || /just a moment|um momento|attention required|access denied/i.test(t)
         || (h.includes("challenge-platform") && h.includes("cf-chl"));
})()"""

# Redirecionamento para outro site (ex.: lotes "Comprei" da MGL -> site do governo): o fetch() que o segue é recusado
# pelo navegador ("Failed to fetch"); aí o pedido é repetido sem seguir, e se for mesmo um redirecionamento volta -302.
_JS_FETCH = """(async (url, metodo, cab, corpo, ms) => {
  const c = new AbortController(); const t = setTimeout(() => c.abort(), ms);
  const op = (redirect) => ({method: metodo, headers: cab, body: corpo, credentials: "include", redirect, signal: c.signal});
  try {
    let r;
    try { r = await fetch(url, op("follow")); }
    catch (e) {
      if (c.signal.aborted) throw e;
      const m = await fetch(url, op("manual"));
      if (m.type === "opaqueredirect") return [-302, "", url];
      throw e;
    }
    // Como html_util.decodificar: UTF-8; se não for UTF-8 válido, a codificação que o site declara (ou cp1252).
    // (r.text() sempre lê como UTF-8 e trocaria os acentos da Sodré, que é Latin-1, por "�".)
    const bytes = await r.arrayBuffer();
    let texto;
    try { texto = new TextDecoder("utf-8", {fatal: true}).decode(bytes); }
    catch (e) {
      const m = /charset=["']?([\\w-]+)/i.exec(r.headers.get("content-type") || "");
      const cod = m && !/utf/i.test(m[1]) ? m[1] : "windows-1252";
      try { texto = new TextDecoder(cod).decode(bytes); } catch (e2) { texto = new TextDecoder("windows-1252").decode(bytes); }
    }
    return [r.status, texto, r.url];
  } finally { clearTimeout(t); }
})"""
EXTERNO = "(outros sites)"                      # aba das páginas para onde os sites redirecionam


class DesafioNaoPassou(RuntimeError):
    pass


def achar_navegador() -> str:
    exe = os.environ.get("NAVEGADOR_CAMINHO")
    if exe:
        return exe
    for c in CAMINHOS:
        if os.path.isfile(c):
            return c
    for n in NOMES:
        c = shutil.which(n)
        if c:
            return c
    raise RuntimeError("Chrome/Edge não encontrado: instale o Google Chrome ou defina NAVEGADOR_CAMINHO")


def _porta_livre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def origem(url: str) -> str:
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}"


def eh_desafio(codigo: int, texto: str, url_final: str = "") -> bool:
    """A resposta é a página da proteção contra robôs (e não a do site)?"""
    if "perfdrive.com" in url_final:
        return True
    return codigo in (403, 429, 503) and any(x in texto[:20000] for x in (
        "Just a moment", "challenge-platform", "cf-chl", "Attention Required", "perfdrive", "captcha"))


def _env(nome: str) -> bool:
    return os.environ.get(nome, "") not in ("", "0")


class Navegador:
    def __init__(self, sem_janela: bool | None = None, visivel: bool | None = None, espera_desafio: float = 30,
                 espera_manual: float = 300):
        self.sem_janela = _env("NAVEGADOR_SEM_JANELA") if sem_janela is None else sem_janela
        self.visivel = _env("NAVEGADOR_VISIVEL") if visivel is None else visivel
        self.espera_desafio = espera_desafio    # depois disso, traz a janela para a tela (resolver à mão)
        self.espera_manual = espera_manual
        self.proc = None
        self.ws = None
        self.perfil = None
        self.abas: dict[str, dict] = {}         # origem -> {"sessao", "alvo", "pronta"}
        self._ids = count(1)

    # --- ciclo de vida ---------------------------------------------------------------------

    def vivo(self) -> bool:
        return bool(self.ws and self.proc and self.proc.poll() is None)

    def iniciar(self) -> "Navegador":
        if self.vivo():
            return self
        if self.ws or self.proc:                # caiu: fecha o que sobrou e abre outro
            self.fechar()
        exe = achar_navegador()
        porta = _porta_livre()
        self.perfil = tempfile.mkdtemp(prefix="navegador_cdp_")
        args = [exe, f"--remote-debugging-port={porta}", f"--user-data-dir={self.perfil}",
                "--no-first-run", "--no-default-browser-check", "--disable-popup-blocking",
                "--disable-features=Translate,OptimizationHints,MediaRouter", "--disable-session-crashed-bubble",
                "--window-size=1366,900", "--lang=pt-BR"]
        if self.sem_janela:
            args.append("--headless=new")
        elif not self.visivel:
            args.append("--window-position=%d,%d" % FORA_DA_TELA)
        if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0:
            args.append("--no-sandbox")
        args.append("about:blank")
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ws_url = None
        for _ in range(100):                    # até 20 s para o navegador abrir
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{porta}/json/version", timeout=2) as r:
                    ws_url = json.loads(r.read()).get("webSocketDebuggerUrl")
                if ws_url:
                    break
            except OSError:
                pass
            time.sleep(0.2)
        if not ws_url:
            self.fechar()
            raise RuntimeError("o navegador não abriu a porta de depuração")
        self.ws = connect(ws_url, max_size=None, open_timeout=20, ping_interval=None)
        atexit.register(self.fechar)            # Ctrl+C ou erro: não deixa o Chrome aberto
        return self

    def fechar(self):
        try:
            if self.ws:
                try:
                    self._cmd("Browser.close", timeout=5)
                except Exception:
                    pass
                self.ws.close()
        finally:
            self.ws = None
            self.abas = {}
            if self.proc:
                try:
                    self.proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                self.proc = None
            if self.perfil:
                shutil.rmtree(self.perfil, ignore_errors=True)
                self.perfil = None

    def __enter__(self):
        return self.iniciar()

    def __exit__(self, *_):
        self.fechar()

    # --- CDP ---------------------------------------------------------------------------------

    def _cmd(self, metodo: str, params: dict | None = None, sessao: str | None = None, timeout: float = 90) -> dict:
        i = next(self._ids)
        msg = {"id": i, "method": metodo, "params": params or {}}
        if sessao:
            msg["sessionId"] = sessao
        self.ws.send(json.dumps(msg))
        fim = time.time() + timeout
        while True:
            resto = fim - time.time()
            if resto <= 0:
                raise TimeoutError(f"CDP {metodo}: sem resposta em {timeout:.0f} s")
            r = json.loads(self.ws.recv(timeout=resto))
            if r.get("id") == i:                # eventos (sem id) são ignorados
                if "error" in r:
                    raise RuntimeError(f"CDP {metodo}: {r['error'].get('message')}")
                return r.get("result", {})

    def _avaliar(self, sessao: str, js: str, timeout: float = 90):
        r = self._cmd("Runtime.evaluate", {"expression": js, "awaitPromise": True, "returnByValue": True},
                      sessao, timeout=timeout)
        if "exceptionDetails" in r:
            d = r["exceptionDetails"]
            raise RuntimeError(f"JS: {d.get('exception', {}).get('description') or d.get('text')}")
        return r.get("result", {}).get("value")

    def _aba(self, orig: str) -> dict:
        """Aba do site (cria na primeira vez; fecha a mais antiga se passar de MAX_ABAS)."""
        self.iniciar()
        if orig in self.abas:
            aba = self.abas.pop(orig)           # reinsere no fim: a ordem do dicionário é a do último uso
            self.abas[orig] = aba
            return aba
        if len(self.abas) >= MAX_ABAS:
            velha = next(iter(self.abas))
            try:
                self._cmd("Target.closeTarget", {"targetId": self.abas.pop(velha)["alvo"]})
            except Exception:
                pass
        alvo = self._cmd("Target.createTarget", {"url": "about:blank"})["targetId"]
        sessao = self._cmd("Target.attachToTarget", {"targetId": alvo, "flatten": True})["sessionId"]
        self._cmd("Page.enable", sessao=sessao)
        self._cmd("Runtime.enable", sessao=sessao)
        if self.sem_janela:                     # sem janela a identidade diz "HeadlessChrome": corrige
            ua = self._avaliar(sessao, "navigator.userAgent").replace("HeadlessChrome", "Chrome")
            self._cmd("Network.setUserAgentOverride", {"userAgent": ua, "acceptLanguage": "pt-BR,pt;q=0.9"}, sessao)
        aba = {"sessao": sessao, "alvo": alvo, "pronta": False}
        self.abas[orig] = aba
        return aba

    def _janela(self, alvo: str, na_tela: bool):
        if self.sem_janela or self.visivel:
            return
        try:
            jan = self._cmd("Browser.getWindowForTarget", {"targetId": alvo})["windowId"]
            x, y = (80, 40) if na_tela else FORA_DA_TELA
            self._cmd("Browser.setWindowBounds", {"windowId": jan, "bounds": {"windowState": "normal"}})
            self._cmd("Browser.setWindowBounds", {"windowId": jan, "bounds": {"left": x, "top": y}})
            if na_tela:
                self._cmd("Target.activateTarget", {"targetId": alvo})
        except Exception:
            pass

    # --- uso -----------------------------------------------------------------------------------

    def abrir(self, url: str, aba_de: str | None = None) -> tuple[int, str, str]:
        """Navega até url na aba do site (ou na aba `aba_de`), espera a proteção passar e devolve
        (código, HTML, endereço final)."""
        orig = origem(url)
        aba = self._aba(aba_de or orig)
        s = aba["sessao"]
        r = self._cmd("Page.navigate", {"url": url}, s)
        if r.get("errorText"):
            raise RuntimeError(f"{url}: {r['errorText']}")
        time.sleep(1)
        inicio, na_tela = time.time(), False
        while self._avaliar(s, _JS_DESAFIO):
            passou = time.time() - inicio
            if not na_tela and passou > self.espera_desafio and not self.sem_janela:
                print(f"    {orig}: a proteção contra robôs não passou sozinha; RESOLVA NA JANELA DO CHROME "
                      f"(espero até {self.espera_manual / 60:.0f} min)", flush=True)
                self._janela(aba["alvo"], True)
                na_tela = True
            if passou > self.espera_desafio + (self.espera_manual if not self.sem_janela else 0):
                raise DesafioNaoPassou(f"{url}: a proteção contra robôs não passou em {passou:.0f} s")
            time.sleep(1)
        if na_tela:
            self._janela(aba["alvo"], False)
            print(f"    {orig}: passou; a janela volta para fora da tela", flush=True)
        codigo = self._avaliar(s, "(performance.getEntriesByType('navigation')[0] || {}).responseStatus || 200")
        html = self._avaliar(s, "document.documentElement.outerHTML")
        final = self._avaliar(s, "location.href")
        if not aba_de:
            aba["pronta"] = origem(final) == orig
        return int(codigo), html, final

    def pedir(self, metodo: str, url: str, cabecalhos: dict | None = None, corpo: str | None = None,
              timeout: float = 90) -> tuple[int, str]:
        """GET/POST por fetch() de dentro da aba do site (mesmos cookies e identidade): (código, texto).
        Na primeira vez abre a página inicial do site para passar pela proteção."""
        orig = origem(url)
        for tentativa in range(2):
            aba = self._aba(orig)
            if not aba["pronta"]:
                self.abrir(orig + "/")
            if not aba["pronta"]:
                # a página inicial levou a outro site (ex.: leilao.sodresantoro.com.br -> www), e um fetch() de lá
                # para cá é recusado pelo navegador: abre a própria página pedida; os pedidos seguintes já saem
                # de dentro deste endereço
                if metodo.upper() != "GET":
                    raise RuntimeError(f"{orig}: a página inicial leva a outro site; só dá para abrir páginas (GET)")
                codigo, html, final = self.abrir(url)
                if eh_desafio(codigo, html, final) and tentativa == 0:
                    continue
                return codigo, html
            cab = {k: v for k, v in (cabecalhos or {}).items()
                   if k.lower() not in ("user-agent", "origin", "referer", "cookie", "host", "content-length")}
            js = "%s(%s, %s, %s, %s, %d)" % (_JS_FETCH, json.dumps(url), json.dumps(metodo.upper()), json.dumps(cab),
                                             json.dumps(corpo), int(timeout * 1000))
            codigo, texto, final = self._avaliar(aba["sessao"], js, timeout=timeout + 15)
            if codigo == -302 and metodo.upper() == "GET":
                codigo, texto, _ = self.abrir(url, aba_de=EXTERNO)  # segue o redirecionamento navegando
                return codigo, texto
            if eh_desafio(int(codigo), texto, final) and tentativa == 0:
                aba["pronta"] = False           # a liberação venceu: passa pela proteção de novo
                continue
            return int(codigo), texto
        return int(codigo), texto

    def get(self, url: str, timeout: float = 90) -> tuple[int, str]:
        return self.pedir("GET", url, timeout=timeout)

    def avaliar(self, url: str, js: str, timeout: float = 90):
        """Roda a expressão JavaScript `js` na aba do site de `url` (a página aberta por último com abrir())."""
        return self._avaliar(self._aba(origem(url))["sessao"], js, timeout=timeout)
