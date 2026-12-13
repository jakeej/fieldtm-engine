$ErrorActionPreference = "Stop"
Set-Location "C:\FieldTM"

Write-Host "`n=== 1. Inspecting C:\FieldTM for stale +17372324091 references ===" -ForegroundColor Cyan
Get-ChildItem "C:\FieldTM" -File -Include *.py,*.env,*.ps1,*.json,*.yaml,*.yml -ErrorAction SilentlyContinue |
    Select-String -Pattern "17372324091" |
    ForEach-Object { Write-Host "FOUND in $($_.Filename):$($_.LineNumber) -> $($_.Line.Trim())" -ForegroundColor Yellow }

Write-Host "`n=== 2. Patching C:\FieldTM\.env to enforce +17079405493 ===" -ForegroundColor Cyan
$envPath = "C:\FieldTM\.env"
if (Test-Path $envPath) {
    Copy-Item $envPath "$envPath.bak_repair" -Force
    $envLines = Get-Content $envPath
    $hasFrom = $false
    $newLines = foreach ($line in $envLines) {
        $updated = $line -replace "\+?17372324091", "+17079405493"
        if ($updated -match '^\s*(TWILIO_FROM_NUMBER|TWILIO_PHONE_NUMBER|TWILIO_NUMBER)\s*=') {
            $key = $matches[1]
            $hasFrom = $true
            "$key=+17079405493"
        } else {
            $updated
        }
    }
    if (-not $hasFrom) {
        $newLines += "TWILIO_FROM_NUMBER=+17079405493"
    }
    [System.IO.File]::WriteAllLines($envPath, $newLines, [System.Text.UTF8Encoding]::new($false))
    Write-Host "PASS: .env updated with +17079405493" -ForegroundColor Green
}

Write-Host "`n=== 3. Patching tm_engine.py to eliminate +17372324091 & harden sender resolution ===" -ForegroundColor Cyan
$pyPatch = @"
from pathlib import Path
import shutil

path = Path(r"C:\FieldTM\tm_engine.py")
shutil.copy2(path, Path(r"C:\FieldTM\tm_engine.py.bak_repair"))
text = path.read_text(encoding="utf-8")

# Replace any hardcoded stale sender number
text = text.replace("+17372324091", "+17079405493").replace("17372324091", "17079405493")

# Ensure fallback sender defaults to +17079405493 if env var is empty
old_fallback = 'os.getenv("TWILIO_FROM_NUMBER", "")'
if old_fallback in text:
    text = text.replace(old_fallback, 'os.getenv("TWILIO_FROM_NUMBER", "+17079405493")')

path.write_text(text, encoding="utf-8")
print("PATCHED_TM_ENGINE_OK")
"@
[System.IO.File]::WriteAllText("C:\FieldTM\patch_sender.py", $pyPatch, [System.Text.UTF8Encoding]::new($false))
python "C:\FieldTM\patch_sender.py"
python -m py_compile "C:\FieldTM\tm_engine.py"

Write-Host "`n=== 4. Pushing Clean Sender Fix to GitHub (Render Auto-Deploy) ===" -ForegroundColor Cyan
git add tm_engine.py
$diffStatus = git status --porcelain tm_engine.py
if ($diffStatus) {
    git commit -m "Enforce +17079405493 sender and remove stale +17372324091 reference"
    git push
    Write-Host "PASS: Pushed tm_engine.py update to Render." -ForegroundColor Green
} else {
    Write-Host "INFO: tm_engine.py already clean on git." -ForegroundColor Gray
}

Write-Host "`n=== 5. Configuring Twilio Phone Number & Messaging Service via API ===" -ForegroundColor Cyan
$envMap = @{}
Get-Content $envPath | ForEach-Object {
    if ($_ -match '^\s*([^#=]+?)\s*=\s*(.*)\s*$') {
        $envMap[$matches[1].Trim()] = $matches[2].Trim().Trim('"').Trim("'")
    }
}
$sid = $envMap["TWILIO_ACCOUNT_SID"]
$tok = $envMap["TWILIO_AUTH_TOKEN"]
$b64 = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("${sid}:${tok}"))
$hdr = @{ Authorization = "Basic $b64" }

$numSid = "PNdc16c373a3a970697093c2de1f5906d6"
$webhookUrl = "https://fieldtm-engine.onrender.com/twilio/sms"
$voiceUrl   = "https://fieldtm-engine.onrender.com/twilio/voice"

$pn = Invoke-RestMethod -Uri "https://api.twilio.com/2010-04-01/Accounts/$sid/IncomingPhoneNumbers/$numSid.json" `
    -Headers $hdr -Method POST -Body @{
        SmsUrl      = $webhookUrl
        SmsMethod   = "POST"
        VoiceUrl    = $voiceUrl
        VoiceMethod = "POST"
    }
Write-Host "PASS: Phone $($pn.phone_number) SmsUrl -> $($pn.sms_url)" -ForegroundColor Green

# Find or create Messaging Service for A2P 10DLC readiness
$svcs = (Invoke-RestMethod -Uri "https://messaging.twilio.com/v1/Services?PageSize=20" -Headers $hdr).services
$targetSvc = $svcs | Where-Object { $_.friendly_name -like "*Revision to Revenue*" } | Select-Object -First 1
if (-not $targetSvc) {
    $targetSvc = Invoke-RestMethod -Uri "https://messaging.twilio.com/v1/Services" -Headers $hdr -Method POST -Body @{
        FriendlyName      = "Revision to Revenue Field T&M"
        InboundRequestUrl = $webhookUrl
        InboundMethod     = "POST"
        UseInboundWebhookOnNumber = "true"
    }
    Write-Host "PASS: Created Messaging Service $($targetSvc.sid) ($($targetSvc.friendly_name))" -ForegroundColor Green
} else {
    $targetSvc = Invoke-RestMethod -Uri "https://messaging.twilio.com/v1/Services/$($targetSvc.sid)" -Headers $hdr -Method POST -Body @{
        InboundRequestUrl = $webhookUrl
        InboundMethod     = "POST"
        UseInboundWebhookOnNumber = "true"
    }
    Write-Host "PASS: Updated Messaging Service $($targetSvc.sid)" -ForegroundColor Green
}

# Attach +17079405493 to the Messaging Service sender pool if not already attached
$pool = (Invoke-RestMethod -Uri "https://messaging.twilio.com/v1/Services/$($targetSvc.sid)/PhoneNumbers" -Headers $hdr).phone_numbers
if (-not ($pool | Where-Object { $_.sid -eq $numSid })) {
    Invoke-RestMethod -Uri "https://messaging.twilio.com/v1/Services/$($targetSvc.sid)/PhoneNumbers" -Headers $hdr -Method POST -Body @{
        PhoneNumberSid = $numSid
    } | Out-Null
    Write-Host "PASS: Attached +17079405493 ($numSid) to Messaging Service $($targetSvc.sid)" -ForegroundColor Green
} else {
    Write-Host "PASS: +17079405493 already attached to Messaging Service $($targetSvc.sid)" -ForegroundColor Green
}

Write-Host "`n=== 6. Writing Ready-to-Paste A2P 10DLC Packet & Opening Twilio Console ===" -ForegroundColor Cyan
$a2pText = @"
TWILIO A2P 10DLC SUBMISSION PACKET — SAFE CAST GLOBAL INCORPORATED / REVISION TO REVENUE
=======================================================================================
1. Legal Business Name : SafeCast Global Incorporated (DBA Revision to Revenue)
2. Website             : https://revisiontorevenue.com
3. Business Address    : 1709 Mission Blvd, Santa Rosa, CA 95409
4. Primary Contact     : Jacob Earl Johnson | Jacob@revisiontorevenue.com | +15109277317
5. Messaging Service   : $($targetSvc.sid) (Revision to Revenue Field T&M)
6. Sender Number       : +17079405493 ($numSid)
7. Use Case            : Account Notification / Customer Care
8. Campaign Description:
   Field foremen and specialty construction contractors initiate inbound SMS messages to log Time & Materials (T&M) extra work tickets and receive automated transactional replies containing jobsite Sign-on-Glass verification links, Change Order Request (COR) portal links, and account status alerts.
9. Sample Message 1:
   Revision to Revenue: T&M #1001 (`$1,292.75) logged for Kaiser Santa Rosa (2 crew x 4.0h @ `$135/hr). GC Sign-on-Glass link: https://fieldtm-engine.onrender.com/sign/8c2f6e0381. Reply STOP to opt out, HELP for help.
10. Sample Message 2:
   Revision to Revenue Command Portal: View and export your signed T&M tickets and CA Civil Code 8850 COR packets at https://fieldtm-engine.onrender.com/portal/sampletoken. Reply STOP to opt out.
11. Opt-In Flow:
   Messages are strictly conversational and user-initiated: field personnel text their jobsite T&M revision directly to +1 (707) 940-5493 or authorize their phone number inside their company Command Portal (https://revisiontorevenue.com), consenting to receive transactional ticket confirmation and Sign-on-Glass SMS replies.
12. Opt-Out Message:
   You have been opted out of Revision to Revenue SMS alerts and will receive no further messages. Reply START to re-subscribe.
13. Help Message:
   Revision to Revenue Field T&M Support: Text crew, hours & scope to log a ticket, or PORTAL for your dashboard. Support: Jacob@revisiontorevenue.com. Reply STOP to opt out.
"@
[System.IO.File]::WriteAllText("C:\FieldTM\A2P_10DLC_Submission_Packet.txt", $a2pText, [System.Text.UTF8Encoding]::new($false))
Write-Host "PASS: Saved C:\FieldTM\A2P_10DLC_Submission_Packet.txt" -ForegroundColor Green

Start-Process "notepad.exe" "C:\FieldTM\A2P_10DLC_Submission_Packet.txt"
Start-Process "https://console.twilio.com/us1/develop/sms/regulatory-compliance/a2p-onboarding"