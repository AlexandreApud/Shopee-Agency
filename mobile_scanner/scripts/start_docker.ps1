<#
.SYNOPSIS
    Builds and starts the Shopee SPX Mobile Scanner Docker container on the local LAN.
.DESCRIPTION
    Auto-detects the host LAN IPv4 address so the container generates a valid HTTPS
    certificate for iOS Safari camera access, builds the image, and starts the container.
#>

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

# Detect primary LAN IPv4 address (excluding loopback and virtual/APIPA interfaces)
$DetectedIp = (
    Get-NetIPAddress -AddressFamily IPv4 |
    Where-Object {
        $_.IPAddress -notlike "127.*" -and
        $_.IPAddress -notlike "169.254.*" -and
        $_.InterfaceAlias -notlike "*vEthernet*" -and
        $_.InterfaceAlias -notlike "*WSL*" -and
        $_.InterfaceAlias -notlike "*Docker*" -and
        $_.PrefixOrigin -ne "WellKnown"
    } |
    Select-Object -First 1 -ExpandProperty IPAddress
)

if (-not $DetectedIp) {
    $DetectedIp = "127.0.0.1"
}

$EnvFile = Join-Path $ProjectRoot ".env"
if (-not (Test-Path $EnvFile)) {
    Copy-Item (Join-Path $ProjectRoot ".env.example") $EnvFile
    (Get-Content $EnvFile) -replace "^LAN_HOST_IP=.*$", "LAN_HOST_IP=$DetectedIp" | Set-Content $EnvFile
    Write-Host "[+] Created .env with detected LAN_HOST_IP=$DetectedIp" -ForegroundColor Green
} else {
    Write-Host "[i] Using existing .env configuration (Detected host LAN IP: $DetectedIp)" -ForegroundColor Cyan
}

# Ensure mount directories exist on host
New-Item -ItemType Directory -Force -Path (Join-Path $ProjectRoot "session") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $ProjectRoot "certs") | Out-Null

Write-Host "[1/3] Building Docker image 'spx-mobile-scanner'..." -ForegroundColor Yellow
docker build -t spx-mobile-scanner .

Write-Host "[2/3] Replacing previous container instance (if running)..." -ForegroundColor Yellow
$existing = docker ps -a --filter "name=^/spx-mobile-scanner$" --format "{{.ID}}"
if ($existing) {
    docker rm -f spx-mobile-scanner | Out-Null
}

Write-Host "[3/3] Starting container on port 8443 (HTTPS)..." -ForegroundColor Yellow
docker run -d `
    --name spx-mobile-scanner `
    --restart unless-stopped `
    --shm-size=1g `
    --env-file "$EnvFile" `
    -p 8443:8443 `
    -v "${ProjectRoot}\session:/app/session" `
    -v "${ProjectRoot}\certs:/app/certs" `
    spx-mobile-scanner

Write-Host ""
Write-Host "========================================================================" -ForegroundColor Green
Write-Host "  SPX MOBILE SCANNER RODANDO NO DOCKER!" -ForegroundColor Green
Write-Host "  Abra no Safari do iPhone:  https://${DetectedIp}:8443" -ForegroundColor White
Write-Host "  (Na 1a vez, toque em 'Mostrar Detalhes' -> 'visitar este site')" -ForegroundColor Gray
Write-Host "========================================================================" -ForegroundColor Green
