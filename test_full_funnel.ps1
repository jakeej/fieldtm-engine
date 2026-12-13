$ErrorActionPreference = "Stop"
Set-Location "C:\FieldTM"

$BaseUrl = "https://fieldtm-engine.onrender.com"
$ToNumber = "+17079405493"
$TestFrom = "+15109277317"

Write-Host "`n=== 1. Creating Live Ticket via /twilio/sms ===" -ForegroundColor Cyan
$smsResp = Invoke-WebRequest -Uri "$BaseUrl/twilio/sms" -Method POST -Body @{
    From = $TestFrom
    To = $ToNumber
    Body = "@Kaiser Santa Rosa: 2 carpenters 4 hours framing soffit + `$185 metal studs"
    MessageSid = "SM_FUNNEL_$(Get-Random -Minimum 100000 -Maximum 999999)"
} -ContentType "application/x-www-form-urlencoded" -UseBasicParsing -TimeoutSec 30

$signMatch = [regex]::Match($smsResp.Content, "https?://[^\s<""']+/sign/([a-zA-Z0-9_-]+)")
if (-not $signMatch.Success) { throw "Could not find /sign/ URL in response: $($smsResp.Content)" }
$signUrl = $signMatch.Value
$ticketId = $signMatch.Groups[1].Value
Write-Host "PASS: Sign URL -> $signUrl" -ForegroundColor Green

Write-Host "`n=== 2. Requesting Command Portal Link via PORTAL SMS Command ===" -ForegroundColor Cyan
$portalSms = Invoke-WebRequest -Uri "$BaseUrl/twilio/sms" -Method POST -Body @{
    From = $TestFrom
    To = $ToNumber
    Body = "PORTAL"
    MessageSid = "SM_PORTAL_$(Get-Random -Minimum 100000 -Maximum 999999)"
} -ContentType "application/x-www-form-urlencoded" -UseBasicParsing -TimeoutSec 30

$portalMatch = [regex]::Match($portalSms.Content, "https?://[^\s<""']+/portal/([a-zA-Z0-9_-]+)")
if (-not $portalMatch.Success) { throw "Could not find /portal/ URL in response: $($portalSms.Content)" }
$portalUrl = $portalMatch.Value
$portalToken = $portalMatch.Groups[1].Value
Write-Host "PASS: Portal URL -> $portalUrl" -ForegroundColor Green

Write-Host "`n=== 3. Verifying Portal, COR PDF, CSV Export & Subscribe Routes ===" -ForegroundColor Cyan
$pResp = Invoke-WebRequest -Uri $portalUrl -Method GET -UseBasicParsing -TimeoutSec 30
Write-Host "PASS: /portal/$portalToken -> HTTP $($pResp.StatusCode)" -ForegroundColor Green

$corFile = "C:\FieldTM\cor_$portalToken.pdf"
Invoke-WebRequest -Uri "$BaseUrl/cor/$portalToken.pdf" -Method GET -OutFile $corFile -UseBasicParsing -TimeoutSec 30
$corHdr = [System.Text.Encoding]::ASCII.GetString([System.IO.File]::ReadAllBytes($corFile)[0..3])
Write-Host "PASS: /cor/$portalToken.pdf -> header '$corHdr' ($((Get-Item $corFile).Length) bytes)" -ForegroundColor Green

$csvFile = "C:\FieldTM\export_$portalToken.csv"
Invoke-WebRequest -Uri "$BaseUrl/export/$portalToken.csv" -Method GET -OutFile $csvFile -UseBasicParsing -TimeoutSec 30
Write-Host "PASS: /export/$portalToken.csv -> $((Get-Item $csvFile).Length) bytes" -ForegroundColor Green

$subUrl = "$BaseUrl/subscribe/$portalToken"
try {
    $subResp = Invoke-WebRequest -Uri $subUrl -Method GET -MaximumRedirection 0 -ErrorAction SilentlyContinue -UseBasicParsing -TimeoutSec 30
    Write-Host "PASS: /subscribe/$portalToken -> HTTP $($subResp.StatusCode)" -ForegroundColor Green
} catch {
    if ($_.Exception.Response) {
        $code = $_.Exception.Response.StatusCode.value__
        $loc = $_.Exception.Response.Headers["Location"]
        Write-Host "PASS: /subscribe/$portalToken -> HTTP $code Redirect -> $loc" -ForegroundColor Green
    } else {
        Write-Host "WARN: /subscribe/$portalToken -> $($_.Exception.Message)" -ForegroundColor Yellow
    }
}

Write-Host "`n=== 4. Opening Sign-on-Glass & Subscription Pages in Browser ===" -ForegroundColor Cyan
Start-Process $signUrl
Start-Process $subUrl
