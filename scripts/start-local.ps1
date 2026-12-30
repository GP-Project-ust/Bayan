param(
    [switch]$Reset,
    [switch]$BackendOnly
)

$ErrorActionPreference = "Stop"

# 1. توليد ملف .env تلقائياً مع مفتاح تشفير BAYAN_MASTER_KEY آمن عند أول تشغيل
if (-not (Test-Path ".env")) {
    Write-Host "إنشاء ملف .env جديد مع مفتاح تشفير BAYAN_MASTER_KEY..." -ForegroundColor Cyan
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $masterKey = [Convert]::ToBase64String($bytes)
    @"
POSTGRES_USER=bayan
POSTGRES_PASSWORD=bayan
POSTGRES_DB=bayan
BAYAN_MASTER_KEY=$masterKey
ENABLE_PLAYGROUND=false
LLM_PROVIDER=gemini
LLM_MODEL=gemini-2.5-flash
OCR_PROVIDER=auto
CORS_ORIGINS=http://localhost:3000,http://127.0.0.1:3000
NEXT_PUBLIC_API_URL=http://localhost:8000
"@ | Set-Content -Path ".env" -Encoding UTF8
    Write-Host "تم إنشاء .env بنجاح. يمكنك إدخال مفتاح Gemini من واجهة /setup مباشرة." -ForegroundColor Green
}

$composeFile = if ($BackendOnly) { "docker-compose.backend.yml" } else { "docker-compose.yml" }

if ($Reset) {
    Write-Host "تصفير قاعدة البيانات المحلية وحاويات Docker..." -ForegroundColor Yellow
    docker compose -f $composeFile down -v
}

Write-Host "تشغيل بيان عبر $composeFile..." -ForegroundColor Cyan
docker compose -f $composeFile up -d --build

Write-Host ""
Write-Host "بيان جاهز للعمل:" -ForegroundColor Green
Write-Host "  الواجهة الخلفية + Swagger: http://localhost:8000/docs"
if (-not $BackendOnly) {
    Write-Host "  الواجهة الأمامية (التهيئة الأولية): http://localhost:3000/setup"
}
