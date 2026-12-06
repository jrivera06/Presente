<#
.SYNOPSIS
  Instala Presente en un equipo Windows (entorno virtual + dependencias + .env).
.NOTES
  Ejecutar desde la raíz del repositorio:  .\scripts\windows\instalar.ps1
  No modifica la base de datos; después ejecuta "presente migrar".
#>
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..\..")

$py = Get-Command py -ErrorAction SilentlyContinue
if (-not $py) { throw "No se encontró Python. Instala con: winget install Python.Python.3.12" }

$ver = & py -3 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
if ([version]$ver -lt [version]"3.12") { throw "Se requiere Python 3.12 o superior (tienes $ver)" }

if (-not (Test-Path ".venv")) {
    Write-Host "Creando entorno virtual..."
    & py -3 -m venv .venv
}
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -e .

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    $key = & .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
    (Get-Content ".env") -replace "^PRESENTE_SECRET_KEY=.*", "PRESENTE_SECRET_KEY=$key" | Set-Content ".env"
    # Solo el usuario actual y los administradores pueden leer .env
    icacls ".env" /inheritance:r /grant:r "$($env:USERNAME):(R,W)" "*S-1-5-32-544:(F)" 2>$null | Out-Null
    Write-Host "Se creó .env con una llave aleatoria. Edita PRESENTE_DATABASE_URL y los datos de Graph."
}

Write-Host "`nListo. Siguientes pasos:"
Write-Host "  .\.venv\Scripts\activate"
Write-Host "  presente migrar"
Write-Host "  presente --help"
