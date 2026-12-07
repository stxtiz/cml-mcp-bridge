<#
.SYNOPSIS
    Controlador manual bajo demanda para Cisco Modeling Labs MCP (Windows PowerShell).
.DESCRIPTION
    Permite encender, apagar, consultar estado y revisar logs del servidor local cml-mcp.
    NO se inicia automaticamente al encender Windows.
.EXAMPLE
    .\scripts\cml-mcp.bat start
    .\scripts\cml-mcp.bat status
    .\scripts\cml-mcp.bat stop
#>

param(
    [Parameter(Position = 0)]
    [ValidateSet("start", "stop", "restart", "status", "logs", "help", "")]
    [string]$Command = "help"
)

$ErrorActionPreference = "Stop"

$BaseDir   = Split-Path -Parent $PSScriptRoot
$VenvBin   = Join-Path $BaseDir ".venv\Scripts\cml-mcp.exe"
$EnvFile   = Join-Path $BaseDir ".env"
$EnvSample = Join-Path $BaseDir ".env.example"
$PidFile   = Join-Path $BaseDir ".cml-mcp.pid"
$LogFile   = Join-Path $BaseDir "cml-mcp.log"
$ErrFile   = Join-Path $BaseDir "cml-mcp.err.log"
$StateFile = Join-Path $BaseDir ".server.state"

function Load-DotEnv {
    param([switch]$Required)

    if (-not (Test-Path -LiteralPath $EnvFile)) {
        if ($Required) {
            Write-Host "[ERROR] No se encontro el archivo .env en: $EnvFile" -ForegroundColor Red
            Write-Host "        Copia la plantilla primero:" -ForegroundColor Yellow
            Write-Host "          Copy-Item `"$EnvSample`" `"$EnvFile`""
            Write-Host "        Y luego edita .env con tu URL, usuario y contrasena de CML."
            exit 1
        }
        return @{}
    }

    $vars = @{}
    $lines = Get-Content -LiteralPath $EnvFile -Encoding UTF8
    foreach ($rawLine in $lines) {
        $line = $rawLine.Trim()
        if ($line.Length -eq 0 -or $line.StartsWith("#") -or -not $line.Contains("=")) {
            continue
        }
        $idx = $line.IndexOf("=")
        $key = $line.Substring(0, $idx).Trim()
        $val = $line.Substring($idx + 1).Trim()
        if ($val.Length -ge 2) {
            if (($val.StartsWith('"') -and $val.EndsWith('"')) -or ($val.StartsWith("'") -and $val.EndsWith("'"))) {
                $val = $val.Substring(1, $val.Length - 2)
            }
        }
        $vars[$key] = $val
        [System.Environment]::SetEnvironmentVariable($key, $val, "Process")
    }
    return $vars
}

function Get-RunningProcess {
    if (-not (Test-Path -LiteralPath $PidFile)) {
        return $null
    }
    $rawPid = (Get-Content -LiteralPath $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    if ([string]::IsNullOrWhiteSpace($rawPid)) {
        return $null
    }
    $parsedPid = 0
    if (-not [int]::TryParse($rawPid.Trim(), [ref]$parsedPid)) {
        return $null
    }
    try {
        return Get-Process -Id $parsedPid -ErrorAction Stop
    } catch {
        return $null
    }
}

function Test-TcpPort {
    param(
        [string]$HostName,
        [int]$Port
    )
    $client = $null
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $async = $client.BeginConnect($HostName, $Port, $null, $null)
        if ($async.AsyncWaitHandle.WaitOne(300, $false)) {
            $client.EndConnect($async)
            return $true
        }
        return $false
    } catch {
        return $false
    } finally {
        if ($null -ne $client) {
            $client.Close()
        }
    }
}

function Write-ServerState {
    param([string]$State)
    $epoch = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    $content = "state=$State`nupdated=$epoch`n"
    [System.IO.File]::WriteAllText($StateFile, $content, (New-Object System.Text.UTF8Encoding($false)))
}

function Invoke-Start {
    $envVars = Load-DotEnv -Required

    if (-not (Test-Path -LiteralPath $VenvBin)) {
        Write-Host "[ERROR] No se encontro cml-mcp.exe en: $VenvBin" -ForegroundColor Red
        Write-Host "        Crea el entorno virtual e instala las dependencias primero:" -ForegroundColor Yellow
        Write-Host "          cd `"$BaseDir`""
        Write-Host "          python -m venv .venv"
        Write-Host "          .\.venv\Scripts\pip.exe install -r requirements.txt"
        exit 1
    }

    $bindHost = if ($envVars.ContainsKey("CML_MCP_BIND") -and $envVars["CML_MCP_BIND"]) { $envVars["CML_MCP_BIND"] } else { "127.0.0.1" }
    $port     = if ($envVars.ContainsKey("CML_MCP_PORT") -and $envVars["CML_MCP_PORT"]) { [int]$envVars["CML_MCP_PORT"] } else { 9100 }
    $cmlUrl   = if ($envVars.ContainsKey("CML_URL")) { $envVars["CML_URL"] } else { "no definido" }

    if (($envVars["CML_USERNAME"] -eq "TU_USUARIO_CML") -or ($envVars["CML_PASSWORD"] -eq "TU_CONTRASENA_CML")) {
        Write-Host "[AVISO] Parece que aun tienes los valores de ejemplo en .env." -ForegroundColor Yellow
        Write-Host "        Edita $EnvFile con tus credenciales reales de Cisco CML."
    }

    $existing = Get-RunningProcess
    if ($null -ne $existing) {
        Write-Host "[OK] Cisco CML MCP ya esta encendido (PID: $($existing.Id)) en http://${bindHost}:${port}/mcp" -ForegroundColor Green
        Write-ServerState "on"
        return
    }

    if (Test-TcpPort -HostName $bindHost -Port $port) {
        Write-Host "[ERROR] El puerto ${bindHost}:${port} ya esta ocupado por otro proceso." -ForegroundColor Red
        exit 1
    }

    if (-not $envVars.ContainsKey("CML_MCP_TRANSPORT") -or [string]::IsNullOrWhiteSpace($envVars["CML_MCP_TRANSPORT"])) {
        [System.Environment]::SetEnvironmentVariable("CML_MCP_TRANSPORT", "http", "Process")
    }
    [System.Environment]::SetEnvironmentVariable("CML_MCP_BIND", $bindHost, "Process")
    [System.Environment]::SetEnvironmentVariable("CML_MCP_PORT", "$port", "Process")

    Write-Host "[...] Iniciando servidor local Cisco CML MCP en http://${bindHost}:${port}/mcp ..."

    $proc = Start-Process `
        -FilePath $VenvBin `
        -WorkingDirectory $BaseDir `
        -WindowStyle Hidden `
        -RedirectStandardOutput $LogFile `
        -RedirectStandardError $ErrFile `
        -PassThru

    Set-Content -LiteralPath $PidFile -Value $proc.Id -Encoding ASCII

    $ready = $false
    for ($i = 0; $i -lt 40; $i++) {
        if ($proc.HasExited) {
            break
        }
        if (Test-TcpPort -HostName $bindHost -Port $port) {
            $ready = $true
            break
        }
        Start-Sleep -Milliseconds 250
    }

    if ($ready) {
        Write-ServerState "on"
        Write-Host "[OK] Cisco CML MCP ENCENDIDO (PID: $($proc.Id))" -ForegroundColor Green
        Write-Host "     Endpoint local : http://${bindHost}:${port}/mcp"
        Write-Host "     Servidor CML   : $cmlUrl"
        Write-Host "     Para apagar    : .\scripts\cml-mcp.bat stop"
    } else {
        Write-Host "[ERROR] El servidor no logro levantar en http://${bindHost}:${port}/mcp" -ForegroundColor Red
        Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
        Write-ServerState "off"
        if (Test-Path -LiteralPath $ErrFile) {
            Write-Host "--- Ultimas lineas de cml-mcp.err.log ---" -ForegroundColor Yellow
            Get-Content -LiteralPath $ErrFile -Tail 25
        }
        if (Test-Path -LiteralPath $LogFile) {
            Write-Host "--- Ultimas lineas de cml-mcp.log ---" -ForegroundColor Yellow
            Get-Content -LiteralPath $LogFile -Tail 25
        }
        exit 1
    }
}

function Invoke-Stop {
    $proc = Get-RunningProcess
    if ($null -eq $proc) {
        Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
        Write-ServerState "off"
        Write-Host "[OK] Cisco CML MCP ya estaba apagado." -ForegroundColor Green
        return
    }

    Write-Host "[...] Deteniendo Cisco CML MCP (PID: $($proc.Id)) ..."
    try {
        Stop-Process -Id $proc.Id -Force -ErrorAction Stop
    } catch {
        # Puede haberse cerrado justo antes
    }

    Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
    Write-ServerState "off"
    Write-Host "[OK] Cisco CML MCP APAGADO (0 MB RAM)." -ForegroundColor Green
}

function Invoke-Status {
    $envVars = Load-DotEnv
    $bindHost = if ($envVars.ContainsKey("CML_MCP_BIND") -and $envVars["CML_MCP_BIND"]) { $envVars["CML_MCP_BIND"] } else { "127.0.0.1" }
    $port     = if ($envVars.ContainsKey("CML_MCP_PORT") -and $envVars["CML_MCP_PORT"]) { [int]$envVars["CML_MCP_PORT"] } else { 9100 }
    $cmlUrl   = if ($envVars.ContainsKey("CML_URL")) { $envVars["CML_URL"] } else { "no definido" }

    $proc = Get-RunningProcess
    if ($null -ne $proc) {
        $ramMb = [math]::Round($proc.WorkingSet64 / 1MB, 1)
        Write-Host "Estado   : ENCENDIDO" -ForegroundColor Green
        Write-Host "PID      : $($proc.Id)"
        Write-Host "RAM      : ~${ramMb} MB"
        Write-Host "Endpoint : http://${bindHost}:${port}/mcp"
        Write-Host "CML URL  : $cmlUrl"
    } else {
        Write-Host "Estado   : APAGADO" -ForegroundColor Yellow
        Write-Host "RAM      : 0 MB"
        Write-Host "Endpoint : http://${bindHost}:${port}/mcp (inactivo)"
        Write-Host "Iniciar  : .\scripts\cml-mcp.bat start"
    }
}

function Invoke-Logs {
    $any = $false
    if (Test-Path -LiteralPath $LogFile) {
        $any = $true
        Write-Host "=== cml-mcp.log (ultimas 40 lineas) ===" -ForegroundColor Cyan
        Get-Content -LiteralPath $LogFile -Tail 40
    }
    if (Test-Path -LiteralPath $ErrFile) {
        $errLines = Get-Content -LiteralPath $ErrFile -Tail 40
        if ($errLines.Count -gt 0) {
            $any = $true
            Write-Host "=== cml-mcp.err.log (ultimas 40 lineas) ===" -ForegroundColor Yellow
            $errLines
        }
    }
    if (-not $any) {
        Write-Host "[INFO] Todavia no existen archivos de log."
    }
}

function Show-Usage {
    Write-Host @"
Uso: .\scripts\cml-mcp.bat <comando>

Comandos:
  start     Enciende el servidor local Cisco CML MCP bajo demanda
  stop      Apaga el servidor y libera toda la memoria RAM
  restart   Reinicia el servidor (util despues de editar .env)
  status    Muestra si esta ENCENDIDO o APAGADO y el uso de RAM
  logs      Muestra las ultimas lineas de los registros (cml-mcp.log / cml-mcp.err.log)
"@
}

switch ($Command) {
    "start"   { Invoke-Start }
    "stop"    { Invoke-Stop }
    "restart" { Invoke-Stop; Invoke-Start }
    "status"  { Invoke-Status }
    "logs"    { Invoke-Logs }
    default   { Show-Usage }
}
