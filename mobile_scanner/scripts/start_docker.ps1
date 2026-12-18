<#
.SYNOPSIS
    Builds and starts the Shopee SPX Mobile Scanner Docker container on the local LAN.
.DESCRIPTION
    Auto-detects ALL active host LAN IPv4 addresses (prioritizing Wi-Fi/Ethernet with a
    default gateway) plus the computer's .local mDNS hostname so iOS Safari connects reliably
    without guessing IPs and accepts the TLS certificate cleanly.
#>

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

# Detect active LAN IPv4 addresses, prioritizing interfaces that have a real default route (Wi-Fi/Ethernet)
$ActiveRoutes = Get-NetRoute -AddressFamily IPv4 -DestinationPrefix "0.0.0.0/0" -ErrorAction SilentlyContinue |
    Sort-Object RouteMetric |
    Select-Object -ExpandProperty InterfaceIndex -Unique

$LanEntries = Get-NetIPAddress -AddressFamily IPv4 |
    Where-Object {
        $_.IPAddress -notlike "127.*" -and
        $_.IPAddress -notlike "169.254.*" -and
        $_.InterfaceAlias -notlike "*vEthernet*" -and
        $_.InterfaceAlias -notlike "*WSL*" -and
        $_.InterfaceAlias -notlike "*Docker*" -and
        $_.PrefixOrigin -ne "WellKnown"
    } |
    Sort-Object @{ Expression = { if ($ActiveRoutes -contains $_.InterfaceIndex) { 0 } else { 1 } } }, InterfaceMetric

$AllIps = @($LanEntries | Select-Object -ExpandProperty IPAddress -Unique)
if ($AllIps.Count -eq 0) {
    $AllIps = @("127.0.0.1")
}

$PrimaryIp = $AllIps[0]
$JoinedIps = ($AllIps -join ",")
$HostComputerName = ($env:COMPUTERNAME).ToLower()
$MdnsHost = "${HostComputerName}.local"

$EnvFile = Join-Path $ProjectRoot ".env"
if (-not (Test-Path $EnvFile)) {
    Copy-Item (Join-Path $ProjectRoot ".env.example") $EnvFile
}

# Always keep LAN_HOST_IP and LAN_HOSTNAME synchronized with current PC adapters
$envContent = Get-Content $EnvFile
if ($envContent -match "^LAN_HOST_IP=") {
    $envContent = $envContent -replace "^LAN_HOST_IP=.*$", "LAN_HOST_IP=$JoinedIps"
} else {
    $envContent += "LAN_HOST_IP=$JoinedIps"
}
if ($envContent -match "^LAN_HOSTNAME=") {
    $envContent = $envContent -replace "^LAN_HOSTNAME=.*$", "LAN_HOSTNAME=$HostComputerName"
} else {
    $envContent += "LAN_HOSTNAME=$HostComputerName"
}
$envContent | Set-Content $EnvFile

# Ensure mount directories exist on host
New-Item -ItemType Directory -Force -Path (Join-Path $ProjectRoot "session") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $ProjectRoot "certs") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $ProjectRoot "logs") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $ProjectRoot "print_queue") | Out-Null

Write-Host "[1/3] Building Docker image 'spx-mobile-scanner'..." -ForegroundColor Yellow
docker build -t spx-mobile-scanner .

Write-Host "[2/3] Replacing previous container instance (if running)..." -ForegroundColor Yellow
$existing = docker ps -a --filter "name=^/spx-mobile-scanner$" --format "{{.ID}}"
if ($existing) {
    docker rm -f spx-mobile-scanner | Out-Null
}

Write-Host "[3/3] Starting container on port 8443 (HTTPS iOS-compliant)..." -ForegroundColor Yellow
docker run -d `
    --name spx-mobile-scanner `
    --restart unless-stopped `
    --log-driver json-file `
    --log-opt max-size=10m `
    --log-opt max-file=5 `
    --shm-size=1g `
    --env-file "$EnvFile" `
    -p 8443:8443 `
    -v "${ProjectRoot}\session:/app/session" `
    -v "${ProjectRoot}\certs:/app/certs" `
    -v "${ProjectRoot}\logs:/app/logs" `
    -v "${ProjectRoot}\print_queue:/app/print_queue" `
    spx-mobile-scanner

Write-Host ""
Write-Host "========================================================================" -ForegroundColor Green
Write-Host "  SPX MOBILE SCANNER RODANDO NO DOCKER!" -ForegroundColor Green
Write-Host "  Link principal (sem precisar decorar IP):  https://${MdnsHost}:8443" -ForegroundColor Cyan
Write-Host "  IP principal (Wi-Fi/Internet):             https://${PrimaryIp}:8443" -ForegroundColor White
foreach ($entry in $LanEntries) {
    Write-Host ("  - Placa [{0}]: https://{1}:8443" -f $entry.InterfaceAlias, $entry.IPAddress) -ForegroundColor Gray
}
Write-Host "  (Na 1a vez no Safari: 'Mostrar Detalhes' -> 'visitar este site')" -ForegroundColor Yellow
Write-Host "========================================================================" -ForegroundColor Green
