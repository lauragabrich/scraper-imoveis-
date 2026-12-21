# Coleta dos imoveis da CAIXA neste computador.
#
# 1. Baixe a lista no site da CAIXA (venda-imoveis.caixa.gov.br > "Lista de imoveis",
#    todos os estados) pelo navegador. NAO abra o arquivo no Excel antes.
# 2. Rode, no PowerShell, dentro da pasta scraper-imoveis:
#        .\tools\rodar_caixa.ps1 "C:\caminho\Lista_imoveis_geral.csv"
#    Se o Windows bloquear o script, rode antes (so vale para esta janela):
#        Set-ExecutionPolicy -Scope Process Bypass
#
# O Chrome abre com a janela FORA da tela (voce nao ve nada; pode aparecer um icone
# na barra de tarefas). Nao feche esse Chrome. O site da CAIXA recusa o modo invisivel.
# Pode fechar esta janela ou apertar Ctrl+C: ao rodar de novo com a mesma lista,
# continua de onde parou (progresso no S3, em progress/caixa/). A primeira lista leva
# ~25 h; as seguintes, bem menos (Venda Direta sem mudanca nao e reaberta).
# Deixe o Windows sem suspender enquanto roda.

param([Parameter(Mandatory = $true)][string]$Lista)

$raiz = Split-Path -Parent $PSScriptRoot
Set-Location $raiz
$env:PYTHONIOENCODING = "utf-8"

if (-not (Test-Path ".env")) {
    Write-Host "Falta o arquivo .env com as credenciais da AWS nesta pasta: $raiz"
    exit 1
}
if (-not (Test-Path $Lista)) {
    Write-Host "Nao achei a lista: $Lista"
    exit 1
}
# Python com websockets e as dependencias do leitor: o do .env (PYTHON_CAIXA) ou o do projeto de avaliacao.
$python = $env:PYTHON_CAIXA
if (-not $python) { $python = Join-Path (Split-Path -Parent (Split-Path -Parent $raiz)) "projeto-imoveis-ia\.venv\Scripts\python.exe" }
if (-not (Test-Path $python)) { $python = "python" }

for ($rodada = 1; $rodada -le 30; $rodada++) {
    Write-Host ""
    Write-Host "=== CAIXA - rodada $rodada - $(Get-Date -Format 'dd/MM HH:mm') ==="
    & $python main.py --portal caixa --lista $Lista
    if ($LASTEXITCODE -eq 0) {
        Write-Host "CAIXA concluida: todos os imoveis da lista foram gravados."
        break
    }
    Write-Host "Ainda faltam imoveis; nova rodada em 10 minutos (Ctrl+C para parar)..."
    Start-Sleep -Seconds 600
}
