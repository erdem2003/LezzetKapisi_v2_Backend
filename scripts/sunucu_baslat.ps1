# Masaüstü başlatıcısı: Docker'ı açar, servisleri kaldırır, sonra ngrok bekçisini BU
# pencerede çalıştırır. Pencere açık kaldıkça tünel düşerse ~20 sn'de geri açılır.
# Masaüstündeki "Lezzet Kapisi Sunucu.cmd" bunu çağırır.

$Host.UI.RawUI.WindowTitle = "Lezzet Kapisi Sunucu (kapatma: tunel durur)"
$BACKEND = Split-Path $PSScriptRoot -Parent
Set-Location $BACKEND

function Docker-Hazir { docker info --format "{{.ServerVersion}}" 2>$null | Out-Null; return $LASTEXITCODE -eq 0 }

Write-Host "1/3 Docker kontrol ediliyor..."
if (-not (Docker-Hazir)) {
    Start-Process "C:\Program Files\Docker\Docker\Docker Desktop.exe"
    $t = 0
    while (-not (Docker-Hazir) -and $t -lt 240) { Start-Sleep 5; $t += 5; Write-Host "   Docker bekleniyor... $t sn" }
    if (-not (Docker-Hazir)) { Write-Host "Docker 4 dakikada acilmadi. Docker Desktop'i elle acip tekrar dene."; Read-Host "Enter ile kapat"; exit 1 }
}
Write-Host "   Docker hazir."

Write-Host "2/3 Servisler baslatiliyor (docker compose up -d)..."
docker compose --profile ai --profile chatbot up -d 2>&1 | Select-Object -Last 3
$t = 0
do {
    $kod = & curl.exe -s -o NUL -w "%{http_code}" --max-time 5 "http://localhost:8080/geo/cities" 2>$null
    if ($kod -in "200", "401") { break }
    Start-Sleep 5; $t += 5; Write-Host "   Gateway bekleniyor... $t sn"
} while ($t -lt 180)
Write-Host "   Gateway: $kod"

Write-Host "3/3 ngrok bekcisi bu pencerede basliyor. Pencereyi KAPATMA (kucultebilirsin)."
# Gizli çalışan eski bekçi kopyası varsa kapat; tek kopya bu pencerede olsun.
Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" |
    Where-Object { $_.CommandLine -like "*ngrok_bekci.ps1*" -and $_.ProcessId -ne $PID } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
& (Join-Path $PSScriptRoot "ngrok_bekci.ps1")
