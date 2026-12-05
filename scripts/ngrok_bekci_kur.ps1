# ngrok bekçisini Görev Zamanlayıcı'ya kaydeder: oturum açılınca gizli başlar,
# çökerse 1 dk sonra yeniden başlar. Hemen de çalıştırır.
#
#   Kur:      powershell -ExecutionPolicy Bypass -File scripts\ngrok_bekci_kur.ps1
#   Kaldır:   powershell -ExecutionPolicy Bypass -File scripts\ngrok_bekci_kur.ps1 -Kaldir
#   Log:      %LOCALAPPDATA%\ngrok-bekci\bekci.log

param([switch]$Kaldir)

$GOREV = "LezzetKapisi ngrok bekcisi"

if ($Kaldir) {
    Stop-ScheduledTask -TaskName $GOREV -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $GOREV -Confirm:$false -ErrorAction SilentlyContinue
    Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" |
        Where-Object { $_.CommandLine -like "*ngrok_bekci.ps1*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
    "Bekci kaldirildi (ngrok'un kendisi acik kaldiysa Gorev Yoneticisi'nden kapatabilirsin)."
    return
}

$betik = Join-Path $PSScriptRoot "ngrok_bekci.ps1"
$eylem = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$betik`""
$tetik = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$ayar  = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew
$kim   = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $GOREV -Action $eylem -Trigger $tetik -Settings $ayar `
    -Principal $kim -Force | Out-Null
Start-ScheduledTask -TaskName $GOREV
"Bekci kuruldu ve baslatildi: '$GOREV'"
