$ErrorActionPreference = "Continue"
Set-Location "C:\FieldTM"

# 1. Load .env variables
$envMap = @{}
if (Test-Path "C:\FieldTM\.env") {
    Get-Content "C:\FieldTM\.env" | ForEach-Object {
        if ($_ -match '^\s*([^#=]+?)\s*=\s*(.*)\s*$') {
            $k = $matches[1].Trim()
            $v = $matches[2].Trim().Trim('"').Trim("'")
            $envMap[$k] = $v
        }
    }
}

$sid = $envMap["TWILIO_ACCOUNT_SID"]
$tok = $envMap["TWILIO_AUTH_TOKEN"]
$fromNum = $envMap["TWILIO_FROM_NUMBER"]
Write-Host "`n=== 1. Local .env Check ===" -ForegroundColor Cyan
Write-Host "TWILIO_ACCOUNT_SID : $sid"
Write-Host "TWILIO_FROM_NUMBER : $fromNum"
Write-Host "TWILIO_AUTH_TOKEN  : $(if ($tok) { 'SET (' + $tok.Length + ' chars)' } else { 'MISSING' })"

if ($sid -and $tok) {
    $pair = "${sid}:${tok}"
    $b64 = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes($pair))
    $headers = @{ Authorization = "Basic $b64" }

    Write-Host "`n=== 2. Live Twilio Incoming Phone Number Config ===" -ForegroundColor Cyan
    try {
        $nums = Invoke-RestMethod -Uri "https://api.twilio.com/2010-04-01/Accounts/$sid/IncomingPhoneNumbers.json" -Headers $headers -Method GET
        foreach ($n in $nums.incoming_phone_numbers) {
            Write-Host "SID        : $($n.sid)" -ForegroundColor Yellow
            Write-Host "Phone      : $($n.phone_number)"
            Write-Host "SMS URL    : $($n.sms_url)" -ForegroundColor Green
            Write-Host "SMS Method : $($n.sms_method)"
            Write-Host "Voice URL  : $($n.voice_url)"
        }
    } catch {
        Write-Host "ERROR querying IncomingPhoneNumbers: $($_.Exception.Message)" -ForegroundColor Red
    }

    Write-Host "`n=== 3. Last 10 Twilio Messages (Inbound & Outbound) ===" -ForegroundColor Cyan
    try {
        $msgs = Invoke-RestMethod -Uri "https://api.twilio.com/2010-04-01/Accounts/$sid/Messages.json?PageSize=10" -Headers $headers -Method GET
        if ($msgs.messages.Count -eq 0) {
            Write-Host "NO MESSAGES FOUND IN TWILIO LOGS!" -ForegroundColor Red
        }
        foreach ($m in $msgs.messages) {
            Write-Host ("[{0}] {1} | {2} -> {3} | Status: {4} | Err: {5} {6} | Body: {7}" -f $m.date_created, $m.direction, $m.from, $m.to, $m.status, $m.error_code, $m.error_message, ($m.body -replace "`r|`n"," "))
        }
    } catch {
        Write-Host "ERROR querying Messages: $($_.Exception.Message)" -ForegroundColor Red
    }
} else {
    Write-Host "Skipping Twilio API check because TWILIO_ACCOUNT_SID or TWILIO_AUTH_TOKEN was not in C:\FieldTM\.env" -ForegroundColor Yellow
}

Write-Host "`n=== 4. Inspecting /twilio/sms Route in tm_engine.py (lines 611-665) ===" -ForegroundColor Cyan
Get-Content "C:\FieldTM\tm_engine.py" | Select-Object -Index (610..664) | ForEach-Object -Begin { $n = 611 } -Process { "{0}: {1}" -f ($n++), $_ }
