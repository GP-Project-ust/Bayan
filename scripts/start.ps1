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

    $envContent = @"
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
"@
    [System.IO.File]::WriteAllText((Join-Path (Get-Location).Path ".env"), $envContent, (New-Object System.Text.UTF8Encoding $false))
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
    if ($LASTEXITCODE -ne 0) {
        Write-Host "فشل تصفير الحاويات (رمز الخروج: $LASTEXITCODE)." -ForegroundColor Red
        exit $LASTEXITCODE
    }
}

Write-Host "بناء وتشغيل نظام بيان..." -ForegroundColor Cyan
docker compose @composeArgs up -d --build
if ($LASTEXITCODE -ne 0) {
    Write-Host "فشل بناء أو تشغيل خدمات بيان (رمز الخروج: $LASTEXITCODE)." -ForegroundColor Red
    exit $LASTEXITCODE
}

Write-Host "انتظار جاهزية النظام..." -ForegroundColor Cyan
$ready = $false
for ($i = 0; $i -lt 30; $i++) {
    docker compose @composeArgs exec -T backend python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)" 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) {
        $ready = $true
        break
    }
    Start-Sleep -Seconds 2
}

Write-Host ""
if ($ready) {
    Write-Host "بيان جاهز للعمل!" -ForegroundColor Green
} else {
    Write-Host "تنبيه: استغرق التشغيل وقتاً أطول من المعتاد. راجع السجلات عبر:" -ForegroundColor Yellow
    Write-Host "  docker compose $($composeArgs -join ' ') logs -f backend caddy"
}

if ($BackendOnly) {
    Write-Host "  الواجهة الخلفية + Swagger: http://localhost:8000/docs"
} else {
    $baseUrl = if ($Domain) { "https://$Domain" } elseif ($Port -eq 80) { "http://localhost" } else { "http://localhost:$Port" }
    Write-Host "  التهيئة الأولية (/setup): $baseUrl/setup"
    Write-Host "  وثائق API (Swagger):      $baseUrl/docs"
    if ($WithOdooRaw) {
        Write-Host ""
        Write-Host "بيانات ربط قاعدة Odoo 17 الخام (من واجهة /setup ← قاعدة البيانات):" -ForegroundColor Cyan
        Write-Host "  Host:     university-db"
        Write-Host "  Port:     5432"
        Write-Host "  Database: university"
        Write-Host "  Username: bayan_reader"
        Write-Host "  Password: bayan_dev_reader"
    }
}
