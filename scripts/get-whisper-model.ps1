# Downloads the Whisper model ggml-large-v3-turbo.bin to %LOCALAPPDATA%\Assistente\models\whisper.
# The file is downloaded to a .part file, checked (size and SHA-256), and only then renamed.
# Safe to run again: if the model is already there and correct, nothing is downloaded.
[CmdletBinding()]
param(
    [string]$DataDir = $(if ($env:ASSISTENTE_DATA_DIR) { $env:ASSISTENTE_DATA_DIR } else { Join-Path $env:LOCALAPPDATA 'Assistente' })
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$Url = 'https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin'
$ExpectedSize = 1624555275
$ExpectedSha = '1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69'
$MinFreeAfterGB = 3

$ModelDir = Join-Path $DataDir 'models\whisper'
$Target = Join-Path $ModelDir 'ggml-large-v3-turbo.bin'
$Part = "$Target.part"

function Test-Model([string]$Path) {
    $item = Get-Item -LiteralPath $Path
    if ($item.Length -ne $ExpectedSize) {
        Write-Host "Tamanho errado: $($item.Length) bytes (esperado $ExpectedSize)."
        return $false
    }
    Write-Host 'Conferindo o SHA-256 (leva alguns segundos)...'
    $hash = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($hash -ne $ExpectedSha) {
        Write-Host "SHA-256 errado: $hash"
        return $false
    }
    return $true
}

New-Item -ItemType Directory -Force -Path $ModelDir | Out-Null

if (Test-Path -LiteralPath $Target) {
    Write-Host "Modelo já existe em $Target. Conferindo..."
    if (Test-Model $Target) {
        Write-Host 'Modelo pronto. Nada a fazer.'
        exit 0
    }
    Write-Host 'O arquivo existente está errado; vou baixar de novo.'
    Remove-Item -LiteralPath $Target -Force
}

$drive = (Get-Item -LiteralPath $ModelDir).PSDrive
$freeGB = [math]::Round($drive.Free / 1GB, 2)
$needGB = [math]::Round($ExpectedSize / 1GB, 2)
if (($drive.Free - $ExpectedSize) -lt ($MinFreeAfterGB * 1GB)) {
    Write-Host "Espaço insuficiente no disco $($drive.Name): livre $freeGB GB, o modelo precisa de $needGB GB e devem sobrar $MinFreeAfterGB GB." -ForegroundColor Red
    exit 2
}

if (Test-Path -LiteralPath $Part) { Remove-Item -LiteralPath $Part -Force }

Write-Host "Baixando o modelo ($needGB GB) de $Url ..."
$curl = Get-Command curl.exe -ErrorAction SilentlyContinue
if ($curl) {
    & $curl.Source -L --fail --silent --show-error --retry 3 -o $Part $Url
    if ($LASTEXITCODE -ne 0) { throw "O download falhou (curl código $LASTEXITCODE)." }
} else {
    Invoke-WebRequest -Uri $Url -OutFile $Part -UseBasicParsing
}

if (-not (Test-Model $Part)) {
    Remove-Item -LiteralPath $Part -Force
    Write-Host 'O arquivo baixado não confere. Apaguei e parei. Rode o script de novo.' -ForegroundColor Red
    exit 1
}

Move-Item -LiteralPath $Part -Destination $Target -Force
Write-Host "Modelo pronto em $Target" -ForegroundColor Green
