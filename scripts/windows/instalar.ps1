<#
.SYNOPSIS
  Instala o actualiza Presente en un equipo Windows.

.DESCRIPTION
  1. Verifica Python 3.12+ y crea/actualiza el entorno virtual .venv.
  2. Crea .env a partir de .env.example (con llave aleatoria) si no existe.
  3. Detecta los servidores PostgreSQL instalados y su puerto.
  4. Opcional: crea el usuario y la base "presente" con una contrasena aleatoria
     (solo letras y numeros) y la escribe en .env.
  5. Elige un puerto web libre (8090 en adelante).
  6. Ejecuta "presente migrar" y "presente diagnostico".

  Antes de modificar .env guarda una copia .env.vN.bak (para poder regresar).
  Compatible con Windows PowerShell 5.1 y PowerShell 7.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\scripts\windows\instalar.ps1
#>
# "Continue": los avisos que pip/psql escriben en stderr no deben detener el script.
# Los errores reales se detectan con $LASTEXITCODE y throw.
$ErrorActionPreference = "Continue"
Set-Location (Join-Path $PSScriptRoot "..\..")
$root = (Get-Location).Path

function Write-Paso($texto) { Write-Host "`n== $texto" -ForegroundColor Cyan }
function Write-Ok($texto)   { Write-Host "   [OK] $texto" -ForegroundColor Green }
function Write-Aviso($texto){ Write-Host "   [!]  $texto" -ForegroundColor Yellow }

function Backup-EnvFile {
    $n = 1
    while (Test-Path (Join-Path $root ".env.v$n.bak")) { $n++ }
    Copy-Item (Join-Path $root ".env") (Join-Path $root ".env.v$n.bak")
    Write-Ok "Respaldo de .env guardado como .env.v$n.bak"
}

function Set-EnvValue($clave, $valor) {
    $ruta = Join-Path $root ".env"
    $lineas = @(Get-Content $ruta)
    $encontrada = $false
    for ($i = 0; $i -lt $lineas.Count; $i++) {
        if ($lineas[$i] -match "^$clave=") { $lineas[$i] = "$clave=$valor"; $encontrada = $true }
    }
    if (-not $encontrada) { $lineas += "$clave=$valor" }
    Set-Content -Path $ruta -Value $lineas -Encoding ASCII
}

function Get-EnvValue($clave) {
    $linea = Get-Content (Join-Path $root ".env") | Where-Object { $_ -match "^$clave=" } | Select-Object -Last 1
    if ($linea) { return ($linea -split "=", 2)[1] } else { return $null }
}

function New-Password([int]$largo = 24) {
    $chars = [char[]]"ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"
    $bytes = New-Object byte[] $largo
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    -join ($bytes | ForEach-Object { $chars[$_ % $chars.Length] })
}

function Test-PortFree([int]$puerto) {
    $con = Get-NetTCPConnection -LocalPort $puerto -State Listen -ErrorAction SilentlyContinue
    return -not $con
}

# ---------------------------------------------------------------- 1. Python
Write-Paso "Python"
$py = Get-Command py -ErrorAction SilentlyContinue
if (-not $py) { throw "No se encontro Python. Instalalo con: winget install Python.Python.3.12" }
$ver = & py -3 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
if ([version]$ver -lt [version]"3.12") { throw "Se requiere Python 3.12 o superior (tienes $ver)" }
Write-Ok "Python $ver"

if (-not (Test-Path ".venv")) {
    & py -3 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "No se pudo crear el entorno virtual" }
    Write-Ok "Entorno virtual .venv creado"
}
$venvPy = Join-Path $root ".venv\Scripts\python.exe"
$presente = Join-Path $root ".venv\Scripts\presente.exe"
& $venvPy -m pip install --upgrade pip --quiet
& $venvPy -m pip install -e ".[dev]" --quiet
if ($LASTEXITCODE -ne 0) { throw "Fallo la instalacion de dependencias" }
Write-Ok "Dependencias instaladas"

# ---------------------------------------------------------------- 2. .env
Write-Paso "Configuracion (.env)"
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Set-EnvValue "PRESENTE_SECRET_KEY" (New-Password 48)
    icacls ".env" /inheritance:r /grant:r "$($env:USERNAME):(R,W)" "*S-1-5-32-544:(F)" 2>$null | Out-Null
    Write-Ok "Se creo .env con una llave aleatoria (solo tu usuario y administradores pueden leerlo)"
} else {
    Write-Ok ".env ya existe; se conserva"
}
$respaldado = $false

# ---------------------------------------------------------------- 3. PostgreSQL
Write-Paso "PostgreSQL"
$servidores = @()
foreach ($svc in Get-CimInstance Win32_Service -Filter "Name like 'postgresql%'") {
    if ($svc.PathName -match '"([^"]+)\\bin\\pg_ctl\.exe".*-D "([^"]+)"') {
        $base = $Matches[1]; $data = $Matches[2]
        $puerto = 5432
        $conf = Join-Path $data "postgresql.conf"
        if (Test-Path $conf) {
            $l = Select-String -Path $conf -Pattern '^\s*port\s*=\s*(\d+)' | Select-Object -First 1
            if ($l) { $puerto = [int]$l.Matches[0].Groups[1].Value }
        }
        $servidores += [pscustomobject]@{
            Servicio = $svc.Name; Estado = $svc.State; Puerto = $puerto
            Psql = Join-Path $base "bin\psql.exe"
        }
    }
}
if ($servidores.Count -eq 0) {
    Write-Aviso "No se encontro PostgreSQL. Instalalo con: winget install PostgreSQL.PostgreSQL.16"
    Write-Aviso "Despues vuelve a ejecutar este script."
    exit 1
}
$i = 0
foreach ($s in $servidores) { $i++; Write-Host ("   {0}) {1}  puerto {2}  ({3})" -f $i, $s.Servicio, $s.Puerto, $s.Estado) }
$elegido = $servidores[0]
if ($servidores.Count -gt 1) {
    Write-Aviso "Hay varios PostgreSQL. Usa el que instalaste para Presente."
    $op = Read-Host "   Cual usar? (1-$($servidores.Count))"
    $elegido = $servidores[[int]$op - 1]
}
Write-Ok "Se usara $($elegido.Servicio) en el puerto $($elegido.Puerto)"

$urlActual = Get-EnvValue "PRESENTE_DATABASE_URL"
$sinConfigurar = (-not $urlActual) -or ($urlActual -match ":CAMBIAR@")
if ($sinConfigurar) { $defecto = "S" } else { $defecto = "N" }
$resp = Read-Host "   Crear o reparar el usuario y la base 'presente' en ese servidor? (S/N) [$defecto]"
if (-not $resp) { $resp = $defecto }

if ($resp -match '^[Ss]') {
    $seguro = Read-Host "   Contrasena del usuario administrador 'postgres'" -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($seguro)
    $env:PGPASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    try {
        $psqlArgs = @("-U", "postgres", "-h", "localhost", "-p", "$($elegido.Puerto)", "-d", "postgres", "-tAc")
        $prueba = & $elegido.Psql @psqlArgs "select 1" 2>&1
        if ($LASTEXITCODE -ne 0) { throw "No se pudo entrar como 'postgres' (revisa la contrasena y el puerto): $prueba" }
        $clave = New-Password 24
        $existe = "$(& $elegido.Psql @psqlArgs "select 1 from pg_roles where rolname='presente'")".Trim()
        if ($existe -eq "1") {
            & $elegido.Psql @psqlArgs "ALTER ROLE presente WITH LOGIN PASSWORD '$clave'" | Out-Null
            Write-Ok "El usuario 'presente' ya existia: se le asigno una contrasena nueva"
        } else {
            & $elegido.Psql @psqlArgs "CREATE ROLE presente WITH LOGIN PASSWORD '$clave'" | Out-Null
            Write-Ok "Usuario 'presente' creado"
        }
        $db = "$(& $elegido.Psql @psqlArgs "select 1 from pg_database where datname='presente'")".Trim()
        if ($db -ne "1") {
            & $elegido.Psql @psqlArgs "CREATE DATABASE presente OWNER presente" | Out-Null
            Write-Ok "Base 'presente' creada"
        } else {
            Write-Ok "La base 'presente' ya existia; se conserva con sus datos"
        }
        if (-not $respaldado) { Backup-EnvFile; $respaldado = $true }
        Set-EnvValue "PRESENTE_DATABASE_URL" "postgresql+psycopg://presente:$clave@localhost:$($elegido.Puerto)/presente"
        Write-Ok "PRESENTE_DATABASE_URL actualizado en .env (la contrasena solo queda en .env)"
    } finally {
        Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    }
}

# ---------------------------------------------------------------- 4. Puerto web
Write-Paso "Puerto del portal"
$puertoWeb = 8090
$valor = Get-EnvValue "PRESENTE_PORT"
if ($valor) { $puertoWeb = [int]$valor }
if (Test-PortFree $puertoWeb) {
    Write-Ok "Puerto $puertoWeb libre"
} else {
    $nuevo = $puertoWeb
    do { $nuevo++ } until ((Test-PortFree $nuevo) -or ($nuevo -gt $puertoWeb + 50))
    Write-Aviso "El puerto $puertoWeb esta ocupado por otra aplicacion; se usara $nuevo"
    if (-not $respaldado) { Backup-EnvFile; $respaldado = $true }
    Set-EnvValue "PRESENTE_PORT" "$nuevo"
    Set-EnvValue "PRESENTE_BASE_URL" "http://localhost:$nuevo"
    $puertoWeb = $nuevo
}

# ---------------------------------------------------------------- 5. Migrar y diagnosticar
Write-Paso "Base de datos"
& $presente migrar
if ($LASTEXITCODE -ne 0) { Write-Aviso "No se pudo migrar; revisa el diagnostico de abajo." }

Write-Paso "Diagnostico"
& $presente diagnostico

Write-Host "`nListo. Para usar Presente en una ventana nueva:" -ForegroundColor Cyan
Write-Host "   cd $root"
Write-Host "   .\.venv\Scripts\activate"
Write-Host "   presente cambiar-contrasena RH    # Recursos Humanos"
Write-Host "   presente cambiar-contrasena SIS   # Sistemas (respaldos y contrasenas)"
Write-Host "   presente --help"
Write-Host "   presente servir      # http://localhost:$puertoWeb"
