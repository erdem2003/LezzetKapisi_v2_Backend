# ngrok bekçisi — tünel kapanırsa (süreç ölürse ya da ajan bağlantıyı kaybederse)
# otomatik yeniden açar. Windows'ta oturum açılınca Görev Zamanlayıcı ile gizli başlar
# (kurulum: scripts/ngrok_bekci_kur.ps1).
#
# Kontrol her KONTROL_SN saniyede bir YEREL ajan API'sine (127.0.0.1:4040) yapılır;
# genel adrese istek atılmaz — ücretsiz ngrok hesabının aylık istek kotası harcanmasın.
# ngrok ajanı kısa ağ kopmalarında kendisi yeniden bağlanır; bekçi yalnız süreç
# öldüğünde ya da uzun süre tünelsiz kaldığında devreye girer.

$ErrorActionPreference = "Continue"

$PORT         = 8080
$KONTROL_SN   = 20     # iki kontrol arası
$TUNELSIZ_MAX = 3      # süreç var ama tünel yok: bu kadar ardışık kontrolden sonra yeniden başlat
$LOG          = Join-Path $env:LOCALAPPDATA "ngrok-bekci\bekci.log"
$NGROK_LOG    = Join-Path $env:LOCALAPPDATA "ngrok-bekci\ngrok.log"
$NGROK_EXE    = Join-Path $env:LOCALAPPDATA "Microsoft\WindowsApps\ngrok.exe"

New-Item -ItemType Directory -Force (Split-Path $LOG) | Out-Null

# Tek kopya: ikinci bekçi açılırsa sessizce çıkar.
$mutex = New-Object System.Threading.Mutex($false, "Global\LezzetKapisiNgrokBekci")
if (-not $mutex.WaitOne(0)) { exit 0 }

function Yaz-Log([string]$mesaj) {
    $satir = "{0}  {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $mesaj
    Add-Content -Path $LOG -Value $satir -Encoding utf8
    Write-Host $satir   # masaüstü başlatıcısıyla açılınca pencerede de görünsün
    # Log 1 MB'ı geçerse son 500 satır kalsın.
    if ((Get-Item $LOG).Length -gt 1MB) {
        Get-Content $LOG -Tail 500 | Set-Content $LOG -Encoding utf8
    }
}

function Tunel-Adresi {
    # curl.exe (Windows yerleşik): PowerShell 5.1'in Invoke-WebRequest'i gizli görevde takılabiliyor.
    $json = & curl.exe -s --max-time 5 "http://127.0.0.1:4040/api/tunnels" 2>$null
    if (-not $json) { return $null }
    try {
        $t = ($json -join "") | ConvertFrom-Json
        return ($t.tunnels | Where-Object { $_.public_url -like "https*" } | Select-Object -First 1).public_url
    } catch { return $null }
}

function Gateway-Ayakta {
    $kod = & curl.exe -s -o NUL -w "%{http_code}" --max-time 5 "http://localhost:$PORT/geo/cities" 2>$null
    return $kod -in "200", "401"
}

function Ngrok-Baslat {
    Get-Process ngrok -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 2
    try {
        Start-Process -FilePath $NGROK_EXE `
            -ArgumentList "http", "$PORT", "--log=`"$NGROK_LOG`"", "--log-level=warn" `
            -WindowStyle Hidden -ErrorAction Stop
    } catch {
        Yaz-Log "ngrok baslatilamadi: $($_.Exception.Message)"
        return
    }
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Seconds 1
        $adres = Tunel-Adresi
        if ($adres) { Yaz-Log "Tunel acildi: $adres"; return }
    }
    Yaz-Log "ngrok baslatildi ama 20 sn icinde tunel gelmedi (log: $NGROK_LOG)"
}

Yaz-Log "Bekci basladi (PID $PID)"
$tunelsiz = 0
$gatewayUyarildi = $false

while ($true) {
    if (-not (Gateway-Ayakta)) {
        # Docker kapalıyken tünel açmanın anlamı yok; Docker gelince devam.
        if (-not $gatewayUyarildi) { Yaz-Log "Gateway localhost:$PORT yanit vermiyor; Docker bekleniyor"; $gatewayUyarildi = $true }
        Start-Sleep -Seconds $KONTROL_SN
        continue
    }
    if ($gatewayUyarildi) { Yaz-Log "Gateway geri geldi"; $gatewayUyarildi = $false }

    $surec = Get-Process ngrok -ErrorAction SilentlyContinue
    if (-not $surec) {
        Yaz-Log "ngrok calismiyor -> yeniden baslatiliyor"
        Ngrok-Baslat
        $tunelsiz = 0
    } elseif (-not (Tunel-Adresi)) {
        $tunelsiz++
        if ($tunelsiz -ge $TUNELSIZ_MAX) {
            Yaz-Log "ngrok calisiyor ama $tunelsiz kontroldur tunel yok -> yeniden baslatiliyor"
            Ngrok-Baslat
            $tunelsiz = 0
        }
    } else {
        $tunelsiz = 0
    }
    Start-Sleep -Seconds $KONTROL_SN
}
