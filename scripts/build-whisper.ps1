# Builds whisper.cpp (tag v1.9.6) with Vulkan and copies whisper-server.exe and whisper-cli.exe
# to %LOCALAPPDATA%\Assistente\bin\whisper. Safe to run again: steps already done are skipped.
#
# Needs: Visual Studio Build Tools 2022 (CMake, Ninja and MSVC come with it), git, and the
# Vulkan SDK (installed by winget if missing). The build tree and the SDK go to D: when C: is
# short on space, so only the final executables land on C:.
[CmdletBinding()]
param(
    [string]$DataDir = $(if ($env:ASSISTENTE_DATA_DIR) { $env:ASSISTENTE_DATA_DIR } else { Join-Path $env:LOCALAPPDATA 'Assistente' }),
    [string]$Tag = 'v1.9.6',
    [string]$BuildRoot = '',
    [string]$VulkanRoot = '',
    [string]$VsDevCmd = 'C:\BuildTools2022\Common7\Tools\VsDevCmd.bat',
    [switch]$Clean
)

$ErrorActionPreference = 'Stop'
$VulkanVersion = '1.4.363.0'

function Step([string]$Text) { Write-Host "==> $Text" -ForegroundColor Cyan }

function Get-FreeGB([string]$Letter) {
    $d = Get-PSDrive -Name $Letter -ErrorAction SilentlyContinue
    if ($d) { return [math]::Round($d.Free / 1GB, 1) } else { return 0 }
}

# 1. Where to put the build tree and the Vulkan SDK.
$cFree = Get-FreeGB 'C'
$useD = ($cFree -lt 10) -and (Test-Path 'D:\')
if (-not $BuildRoot) { $BuildRoot = if ($useD) { 'D:\AssistenteBuild' } else { Join-Path $DataDir 'build' } }
if (-not $VulkanRoot) { $VulkanRoot = if ($useD) { "D:\VulkanSDK\$VulkanVersion" } else { "C:\VulkanSDK\$VulkanVersion" } }
Step "Espaço livre no C: $cFree GB. Pasta de compilação: $BuildRoot. SDK do Vulkan: $VulkanRoot"
if ($cFree -lt 3) { throw "O disco C: tem só $cFree GB livres. Libere espaço antes de compilar." }

# 2. Build tools.
if (-not (Test-Path $VsDevCmd)) { throw "Não achei as Ferramentas de Build do Visual Studio em $VsDevCmd." }
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw 'O git não está instalado.' }

# 3. Vulkan SDK.
$sdk = $null
foreach ($candidate in @($env:VULKAN_SDK, $VulkanRoot)) {
    if ($candidate -and (Test-Path (Join-Path $candidate 'Bin\glslc.exe'))) { $sdk = $candidate; break }
}
if (-not $sdk) {
    Step "Instalando o SDK do Vulkan $VulkanVersion pelo winget em $VulkanRoot (pode pedir permissão de administrador)..."
    $override = "--root $VulkanRoot --accept-licenses --default-answer --confirm-command install copy_only=1"
    winget install --id KhronosGroup.VulkanSDK -e --version $VulkanVersion --accept-package-agreements --accept-source-agreements --disable-interactivity --override $override
    if (-not (Test-Path (Join-Path $VulkanRoot 'Bin\glslc.exe'))) {
        throw "O SDK do Vulkan não foi instalado. Rode você mesmo: winget install --id KhronosGroup.VulkanSDK -e --override `"$override`""
    }
    $sdk = $VulkanRoot
} else {
    Step "SDK do Vulkan encontrado em $sdk"
}

# 4. Source code.
$src = Join-Path $BuildRoot 'whisper.cpp'
New-Item -ItemType Directory -Force -Path $BuildRoot | Out-Null
if (-not (Test-Path (Join-Path $src '.git'))) {
    Step "Baixando o whisper.cpp $Tag..."
    git clone --depth 1 --branch $Tag https://github.com/ggml-org/whisper.cpp $src
    if ($LASTEXITCODE -ne 0) { throw 'O git clone falhou.' }
} else {
    $current = (git -C $src describe --tags 2>$null)
    if ($current -ne $Tag) {
        Step "Trocando o código para $Tag (estava em $current)..."
        git -C $src fetch --depth 1 origin tag $Tag
        git -C $src checkout --force $Tag
        if ($LASTEXITCODE -ne 0) { throw "Não consegui mudar para $Tag." }
    } else {
        Step "Código do whisper.cpp $Tag já baixado."
    }
}

# 5. Build (static libs, Release, Vulkan, server).
$build = Join-Path $src 'build-vulkan'
if ($Clean -and (Test-Path $build)) { Step 'Apagando a compilação anterior...'; Remove-Item -Recurse -Force $build }
Step 'Compilando com Vulkan (a primeira vez leva alguns minutos)...'
$configure = "cmake -S `"$src`" -B `"$build`" -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF " +
    "-DGGML_VULKAN=ON -DWHISPER_BUILD_SERVER=ON -DWHISPER_BUILD_EXAMPLES=ON -DWHISPER_BUILD_TESTS=OFF -DGGML_NATIVE=ON"
$compile = "cmake --build `"$build`" --config Release --target whisper-server whisper-cli"
# VsDevCmd does not always put the bundled CMake and Ninja on PATH, so add them explicitly.
$vsRoot = Split-Path (Split-Path (Split-Path $VsDevCmd))
$cmakeDir = Join-Path $vsRoot 'Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin'
$ninjaDir = Join-Path $vsRoot 'Common7\IDE\CommonExtensions\Microsoft\CMake\Ninja'
$vswhereDir = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer"
$batch = @(
    '@echo off',
    "set `"PATH=$vswhereDir;%PATH%`"",
    "call `"$VsDevCmd`" -arch=amd64 -host_arch=amd64 >nul || exit /b 1",
    "set `"VULKAN_SDK=$sdk`"",
    "set `"PATH=$cmakeDir;$ninjaDir;$sdk\Bin;%PATH%`"",
    "$configure || exit /b 1",
    "$compile || exit /b 1"
) -join "`r`n"
$batchFile = Join-Path $BuildRoot 'build-whisper.cmd'
[IO.File]::WriteAllText($batchFile, $batch, [Text.Encoding]::ASCII)
& cmd.exe /d /c $batchFile
if ($LASTEXITCODE -ne 0) { throw "A compilação falhou (código $LASTEXITCODE). Veja as mensagens acima." }

# 6. Copy the result.
$bin = Join-Path $DataDir 'bin\whisper'
New-Item -ItemType Directory -Force -Path $bin | Out-Null
$outDir = Join-Path $build 'bin'
foreach ($exe in @('whisper-server.exe', 'whisper-cli.exe')) {
    $file = Get-ChildItem -Path $outDir -Recurse -Filter $exe | Select-Object -First 1
    if (-not $file) { throw "Não achei $exe em $outDir." }
    Copy-Item -Force $file.FullName $bin
}
Get-ChildItem -Path $outDir -Recurse -Filter '*.dll' | ForEach-Object { Copy-Item -Force $_.FullName $bin }
$sample = Join-Path $src 'samples\jfk.wav'
if (Test-Path $sample) { Copy-Item -Force $sample $bin }

Step 'Conferindo o executável...'
# Run through cmd so Windows PowerShell 5.1 does not treat the help text on stderr as an error.
& cmd.exe /d /c "`"$(Join-Path $bin 'whisper-server.exe')`" --help >nul 2>&1"
if ($LASTEXITCODE -ne 0) { throw "whisper-server.exe --help falhou (código $LASTEXITCODE)." }
Write-Host "Pronto: $bin" -ForegroundColor Green
Write-Host "Para liberar espaço depois, pode apagar $BuildRoot (e desinstalar o SDK do Vulkan com $sdk\maintenancetool.exe)."
