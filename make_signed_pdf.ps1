$ErrorActionPreference = "Stop"
Set-Location "C:\FieldTM"

$BaseUrl = "https://fieldtm-engine.onrender.com"
$ToNumber = "+17079405493"
$TestFrom = "+15109277317"

$smsResp = Invoke-WebRequest -Uri "$BaseUrl/twilio/sms" -Method POST -Body @{
    From = $TestFrom
    To = $ToNumber
    Body = "@Kaiser Santa Rosa: 2 carpenters 4 hours framing soffit + `$185 metal studs"
    MessageSid = "SM_SIGNOFF_$(Get-Random -Minimum 100000 -Maximum 999999)"
} -ContentType "application/x-www-form-urlencoded" -UseBasicParsing -TimeoutSec 35

$signMatch = [regex]::Match($smsResp.Content, "https?://[^\s<""']+/sign/([a-zA-Z0-9_-]+)")
if (-not $signMatch.Success) { throw "No /sign/ URL found in response." }
$signUrl = $signMatch.Value
$ticketId = $signMatch.Groups[1].Value

$sigDataUrl = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
Invoke-WebRequest -Uri $signUrl -Method POST -Body @{
    signer_name   = "Jacob E. Johnson"
    signer_title  = "General Contractor Superintendent"
    signature_b64 = $sigDataUrl
} -ContentType "application/x-www-form-urlencoded" -UseBasicParsing -TimeoutSec 35 | Out-Null

$signedPdf = "C:\FieldTM\signed_$ticketId.pdf"
Invoke-WebRequest -Uri "$BaseUrl/pdf/$ticketId" -Method GET -OutFile $signedPdf -UseBasicParsing -TimeoutSec 35
Get-Item $signedPdf | Select-Object Name, Length, LastWriteTime | Format-Table -AutoSize
Start-Process $signedPdf
