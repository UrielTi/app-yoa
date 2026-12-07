# Instala (o reinstala) Inventario en esta PC desde la última versión publicada en GitHub.
# Uso, en PowerShell:
#   irm https://raw.githubusercontent.com/UrielTi/app-yoa/main/instalar.ps1 | iex
# Los datos quedan en la carpeta "datos" junto al programa; reinstalar no los borra.

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$destino = Join-Path $env:LOCALAPPDATA "Programs\Inventario"
$exe = Join-Path $destino "Inventario.exe"

Write-Host "Buscando la última versión..."
$rel = Invoke-RestMethod "https://api.github.com/repos/UrielTi/app-yoa/releases/latest" -Headers @{ "User-Agent" = "Inventario-instalador" }
$asset = $rel.assets | Where-Object { $_.name -eq "Inventario.exe" } | Select-Object -First 1
if (-not $asset) { throw "La versión $($rel.tag_name) no tiene Inventario.exe" }

Get-Process Inventario -ErrorAction SilentlyContinue | Stop-Process -Force
New-Item -ItemType Directory -Force $destino | Out-Null
Write-Host "Descargando Inventario $($rel.tag_name)..."
Invoke-WebRequest $asset.browser_download_url -OutFile $exe -UseBasicParsing
Unblock-File $exe

# accesos directos: escritorio y menú Inicio
$shell = New-Object -ComObject WScript.Shell
foreach ($carpeta in @([Environment]::GetFolderPath("Desktop"), [Environment]::GetFolderPath("Programs"))) {
    $lnk = $shell.CreateShortcut((Join-Path $carpeta "Inventario.lnk"))
    $lnk.TargetPath = $exe
    $lnk.WorkingDirectory = $destino
    $lnk.Save()
}

Write-Host "Listo: Inventario $($rel.tag_name) instalado en $destino" -ForegroundColor Green
Start-Process $exe -WorkingDirectory $destino
