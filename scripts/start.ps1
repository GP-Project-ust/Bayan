param(
    [string]$Domain = "",
    [int]$Port = 80,
    [switch]$WithOdooRaw,
    [switch]$BackendOnly,
    [switch]$Reset
)

$ErrorActionPreference = "Stop"

# إنشاء ملف .env بمفاتيح عشوائية قوية عند أول تشغيل
if (-not (Test-Path ".env")) {
    Write-Host "إنشاء ملف .env جديد مع كلمة مرور ومفتاح تشفير عشوائيين..." -ForegroundColor Cyan
    $keyBytes = New-Object byte[] 32
    $pwBytes = New-Object byte[] 24
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($keyBytes)
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($pwBytes)
    $masterKey = [Convert]::ToBase64String($keyBytes)
    $pgPass = ($pwBytes | ForEach-Object { $_.ToString("x2") }) -join ""

    $siteAddress = if ($Domain) { $Domain } else { ":80" }
    $corsOrigins = if ($Domain) {
        "https://$Domain,http://$Domain"
    } elseif ($Port -eq 80) {
        "http://localhost,http://127.0.0.1"
    } else {
        "http://localhost:$Port,http://127.0.0.1:$Port"
    }

    @"
POSTGRES_USER=bayan
POSTGRES_PASSWORD=$pgPass
POSTGRES_DB=bayan
BAYAN_MASTER_KEY=$masterKey
SITE_ADDRESS=$siteAddress
HTTP_PORT=$Port
HTTPS_PORT=443
NEXT_PUBLIC_API_URL=/
CORS_ORIGINS=$corsOrigins
ENABLE_PLAYGROUND=false
LLM_PROVIDER=gemini
LLM_MODEL=gemini-2.5-flash
OCR_PROVIDER=auto
"@ | Set-Content -Encoding UTF8 ".env"
    Write-Host "تم إنشاء .env بنجاح. يمكنك إكمال كل التخصيص من واجهة /setup." -ForegroundColor Green
}

$composeArgs = @()
if ($BackendOnly) {
    $composeArgs = @("-f", "docker-compose.backend.yml")
} else {
    $composeArgs = @("-f", "docker-compose.yml")
    if ($WithOdooRaw) {
        $composeArgs += @("-f", "docker-compose.odoo-raw.yml")
    }
}

if ($Reset) {
    Write-Host "تصفير الحاويات وقواعد البيانات المحلية..." -ForegroundColor Yellow
    docker compose @composeArgs down -v
}

Write-Host "بناء وتشغيل نظام بيان..." -ForegroundColor Cyan
docker compose @composeArgs up -d --build

Write-Host ""
Write-Host "بيان جاهز للعمل:" -ForegroundColor Green
if ($BackendOnly) {
    Write-Host "  الواجهة الخلفية + Swagger: http://localhost:8000/docs"
} else {
    $baseUrl = if ($Domain) { "https://$Domain" } elseif ($Port -eq 80) { "http://localhost" } else { "http://localhost:$Port" }
    Write-Host "  التهيئة الأولية (/setup): $baseUrl/setup"
    Write-Host "  وثائق API (Swagger):      $baseUrl/docs"
}
