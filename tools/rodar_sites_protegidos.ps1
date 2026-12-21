# Coleta, neste computador, dos leiloeiros protegidos contra robos (o GitHub nao consegue):
#   - SOLEON (119 sites, Cloudflare)
#   - Sodre Santoro, MGL e Pestana (plataforma "individuais")
# Grava no S3, como as outras plataformas (leiloeiros/coleta=<data>/plataforma=<p>/).
#
# Rode, no PowerShell, dentro da pasta scraper-imoveis:
#     .\tools\rodar_sites_protegidos.ps1
# Se o Windows bloquear o script, rode antes (so vale para esta janela):
#     Set-ExecutionPolicy -Scope Process Bypass
# So uma parte:  .\tools\rodar_sites_protegidos.ps1 -Somente soleon
#                .\tools\rodar_sites_protegidos.ps1 -Somente individuais
#
# Precisa do Google Chrome instalado. Ele abre com a janela FORA da tela (aparece so um
# icone na barra de tarefas): nao feche esse Chrome. Se um site pedir captcha, a janela
# vem para a tela e o terminal avisa "RESOLVA NA JANELA DO CHROME".
# Pode fechar esta janela ou apertar Ctrl+C: rodando de novo, continua de onde parou
# (progresso no S3, em progress/leiloeiros/). Nao rode a plataforma "individuais" no
# GitHub ao mesmo tempo (as duas gravariam o mesmo progresso).
# Tempo estimado: SOLEON algumas horas; os 3 sites individuais ~10 min.
# Deixe o Windows sem suspender enquanto roda.

param([ValidateSet("todos", "soleon", "individuais")][string]$Somente = "todos")

$raiz = Split-Path -Parent $PSScriptRoot
Set-Location $raiz
$env:PYTHONIOENCODING = "utf-8"

if (-not (Test-Path ".env")) {
    Write-Host "Falta o arquivo .env com as credenciais da AWS nesta pasta: $raiz"
    exit 1
}
$chrome = @("C:\Program Files\Google\Chrome\Application\chrome.exe",
            "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe") | Where-Object { Test-Path $_ }
if (-not $chrome -and -not $env:NAVEGADOR_CAMINHO) {
    Write-Host "Nao achei o Google Chrome. Instale-o ou defina NAVEGADOR_CAMINHO com o caminho do chrome.exe."
    exit 1
}
$python = $env:PYTHON_LEILOEIROS
if (-not $python) { $python = "python" }

$tarefas = @()
if ($Somente -in @("todos", "soleon")) {
    $tarefas += @{ Nome = "SOLEON"; Args = @("--plataforma", "soleon") }
}
if ($Somente -in @("todos", "individuais")) {
    $tarefas += @{ Nome = "Sodre Santoro, MGL e Pestana"
                   Args = @("--plataforma", "individuais", "--sites", "sodresantoro.com.br,mgl.com.br,pestanaleiloes.com.br") }
}

$pendentes = @()
foreach ($t in $tarefas) {
    $ok = $false
    for ($rodada = 1; $rodada -le 3; $rodada++) {
        Write-Host ""
        Write-Host "=== $($t.Nome) - rodada $rodada - $(Get-Date -Format 'dd/MM HH:mm') ==="
        & $python -u main.py --portal leiloeiros @($t.Args)
        if ($LASTEXITCODE -eq 0) { $ok = $true; break }
        if ($rodada -lt 3) {
            Write-Host "Algum site falhou; nova rodada (so os que faltam) em 10 minutos (Ctrl+C para parar)..."
            Start-Sleep -Seconds 600
        }
    }
    if ($ok) { Write-Host "$($t.Nome): concluido e gravado no S3." }
    else { Write-Host "$($t.Nome): ainda ha sites com falha (veja as linhas FALHOU acima)."; $pendentes += $t.Nome }
}

Write-Host ""
if ($pendentes) { Write-Host "Terminou com pendencias: $($pendentes -join '; '). Rode o script de novo para tentar so o que faltou."; exit 2 }
Write-Host "Tudo concluido e gravado no S3."
