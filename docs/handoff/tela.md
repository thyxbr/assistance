# Entrega da trilha Tela

## Instalação

- `powershell -ExecutionPolicy Bypass -File scripts\install-screen.ps1`
- Instala o Electron **45.7.0** (versão exata) em `%LOCALAPPDATA%\Assistente\electron` (371 MB).
  Desde o Electron 45 o `npm install` não baixa mais o programa sozinho; o script roda o
  `node_modules\electron\install.js` do próprio pacote (zip oficial do GitHub, conferido pelo
  `checksums.json`) e apaga o zip baixado no fim (`-KeepCache` mantém).
- Nada de `node_modules` dentro do repositório.

## Como rodar

- Real: `"%LOCALAPPDATA%\Assistente\electron\node_modules\electron\dist\electron.exe" "<repo>\screen"`
- Autoteste: `ASSISTENTE_SCREEN_SELFTEST=C:\caminho\captura.png` (modo simulado, espera 3 s, salva e sai com 0).
