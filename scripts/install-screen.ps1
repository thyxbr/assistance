# Instala o Electron fora da pasta do projeto (que fica no OneDrive).
# Uso: powershell -ExecutionPolicy Bypass -File scripts\install-screen.ps1
# Pode ser rodado de novo: se a versão certa já estiver lá, não baixa nada.
param(
    [switch]$KeepCache
)
$ErrorActionPreference = 'Stop'

$ElectronVersion = '45.7.0'   # versão exata (npm view electron version em 14/12/2026)
$NeededMB = 1024              # download (~120 MB) + pasta instalada (~330 MB) + folga

$DataDir = if ($env:ASSISTENTE_DATA_DIR) { $env:ASSISTENTE_DATA_DIR } else { Join-Path $env:LOCALAPPDATA 'Assistente' }
$Prefix = Join-Path $DataDir 'electron'
$Exe = Join-Path $Prefix 'node_modules\electron\dist\electron.exe'
$PackageJson = Join-Path $Prefix 'node_modules\electron\package.json'

if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    Write-Host 'O npm não foi encontrado. Instale o Node.js e rode este script de novo.'
    exit 1
}

if ((Test-Path $Exe) -and (Test-Path $PackageJson)) {
    $installed = (Get-Content $PackageJson -Raw | ConvertFrom-Json).version
    if ($installed -eq $ElectronVersion) {
        Write-Host "O Electron $ElectronVersion já está instalado em $Prefix."
        exit 0
    }
    Write-Host "Encontrei o Electron $installed. Vou trocar pela versão $ElectronVersion."
}

$drive = (Get-Item $DataDir -ErrorAction SilentlyContinue)
if (-not $drive) { New-Item -ItemType Directory -Force $DataDir | Out-Null }
$root = [System.IO.Path]::GetPathRoot((Resolve-Path $DataDir).Path)
$freeMB = [math]::Floor((Get-PSDrive -Name $root.Substring(0, 1)).Free / 1MB)
if ($freeMB -lt $NeededMB) {
    Write-Host "Espaço livre insuficiente em ${root}: $freeMB MB. São precisos pelo menos $NeededMB MB."
    exit 1
}

New-Item -ItemType Directory -Force $Prefix | Out-Null
Write-Host "Instalando o Electron $ElectronVersion em $Prefix (cerca de 120 MB de download)..."
& npm install --prefix "$Prefix" --no-audit --no-fund --save-exact "electron@$ElectronVersion"
if ($LASTEXITCODE -ne 0) {
    Write-Host 'A instalação do Electron falhou. Veja as mensagens acima.'
    exit 1
}

# Desde o Electron 45 o npm não baixa o programa sozinho: o pacote traz um install.js
# que baixa o zip oficial do GitHub, confere o SHA-256 (checksums.json) e extrai em dist\.
$cache = Join-Path $DataDir 'tmp\electron-cache'
$env:electron_config_cache = $cache
Write-Host 'Baixando o programa do Electron...'
& node (Join-Path $Prefix 'node_modules\electron\install.js')
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $Exe)) {
    Write-Host "O download do Electron falhou ou não achei $Exe."
    exit 1
}

if (-not $KeepCache -and (Test-Path $cache)) {
    Remove-Item -Recurse -Force $cache
    Write-Host 'Apaguei o arquivo baixado para liberar espaço.'
}

$sizeMB = [math]::Round(((Get-ChildItem -Recurse -File $Prefix | Measure-Object Length -Sum).Sum) / 1MB)
Write-Host "Pronto. Electron $ElectronVersion instalado ($sizeMB MB)."
Write-Host "Para abrir a tela: `"$Exe`" `"<pasta do projeto>\screen`""
