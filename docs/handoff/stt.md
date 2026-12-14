# Handoff: trilha STT (whisper.cpp + Vulkan)

## O que foi instalado e onde

| O quê | Onde | Tamanho |
| --- | --- | --- |
| `whisper-server.exe` (v1.9.6, Vulkan, estático, sem DLLs) | `%LOCALAPPDATA%\Assistente\bin\whisper\` | 44,4 MB |
| `whisper-cli.exe` (mesma compilação) | `%LOCALAPPDATA%\Assistente\bin\whisper\` | 44,2 MB |
| `jfk.wav` (amostra do whisper.cpp, usada pelo benchmark) | `%LOCALAPPDATA%\Assistente\bin\whisper\` | 0,35 MB |
| Modelo `ggml-large-v3-turbo.bin` (SHA-256 conferido) | `%LOCALAPPDATA%\Assistente\models\whisper\` | 1.624.555.275 bytes |
| SDK do Vulkan 1.4.363.0 (winget `KhronosGroup.VulkanSDK`, `copy_only=1`) | `D:\VulkanSDK\1.4.363.0` | só para compilar |
| Código e compilação do whisper.cpp v1.9.6 | `D:\AssistenteBuild\whisper.cpp` (+ `D:\AssistenteBuild\build-whisper.cmd`) | só para compilar |

O winget também conferiu a dependência `Microsoft.VCRedist.2015+.x64` do SDK. O instalador do SDK
pediu permissão de administrador (o winget avisou "Expect a prompt") e terminou com sucesso.

**Para liberar espaço** (nada disso é usado em tempo de execução, porque os executáveis são estáticos):

```powershell
Remove-Item -Recurse -Force D:\AssistenteBuild
D:\VulkanSDK\1.4.363.0\maintenancetool.exe purge   # ou: winget uninstall --id KhronosGroup.VulkanSDK
```

Para recompilar depois disso, basta rodar `scripts\build-whisper.ps1` de novo (ele reinstala o SDK e
baixa o código).

## Comandos para reproduzir

```powershell
powershell -ExecutionPolicy Bypass -File scripts\get-whisper-model.ps1   # baixa e confere o modelo
powershell -ExecutionPolicy Bypass -File scripts\build-whisper.ps1       # SDK + clone + compilação + cópia
```

Os dois podem ser rodados de novo: o modelo correto não é baixado outra vez, e a compilação é incremental.
`build-whisper.ps1 -Clean` apaga a compilação anterior.

O script de compilação chama, dentro de um `.cmd` gerado (`VsDevCmd.bat -arch=amd64` mais o CMake e o
Ninja que vêm com as Build Tools, porque o `VsDevCmd` não os põe no PATH nesta máquina):

```
cmake -S D:\AssistenteBuild\whisper.cpp -B D:\AssistenteBuild\whisper.cpp\build-vulkan -G Ninja
      -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DGGML_VULKAN=ON -DWHISPER_BUILD_SERVER=ON
      -DWHISPER_BUILD_EXAMPLES=ON -DWHISPER_BUILD_TESTS=OFF -DGGML_NATIVE=ON
cmake --build ...\build-vulkan --config Release --target whisper-server whisper-cli
```

`GGML_NATIVE=ON` otimiza para este processador. Se o executável for copiado para outro PC, recompile lá.

## Prova de que roda na GPU

Trecho do log ao carregar o modelo (14/12/2026):

```
whisper_init_with_params_no_state: use gpu    = 1
ggml_vulkan: Found 1 Vulkan devices:
ggml_vulkan: 0 = AMD Radeon RX 9070 XT (AMD proprietary driver) | uma: 0 | rebar: 0 | fp16: 1 | bf16: 1 | fp4: 0 | warp size: 64 | shared memory: 32768 | int dot: 1 | matrix cores: KHR_coopmat
whisper_model_load:      Vulkan0 total size =  1623.92 MB
whisper_backend_init_gpu: using Vulkan0 backend
```

Primeira medida: `jfk.wav` (11 s, inglês) transcrito em 0,61 s, com o texto certo. O servidor ficou
pronto (modelo carregado + aquecimento) em 12,8 s.

## Opções do whisper-server

Conferidas no `whisper-server.exe --help` de verdade: `-m` (modelo), `--host`, `--port`, `-l` (idioma),
`-t` (threads), `-ng` (sem GPU), `-nt` (sem marcas de tempo), `-fa`/`-nfa` (flash attention, ligada por
padrão), `-sns` (suprimir tokens de não-fala), `-dev` (qual GPU). `GET /health` responde 503 enquanto o
modelo carrega e 200 quando está pronto. `POST /inference` aceita multipart com `file`, `language`,
`temperature`, `response_format`, `prompt` e outros.
