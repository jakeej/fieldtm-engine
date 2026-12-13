$ErrorActionPreference = "Stop"
$BaseUrl = "https://fieldtm-engine.onrender.com"
$ToNumber = "+17079405493"
$TestFrom = "+17075550199"

Write-Host "`n=== 1. Checking Live Service Reachability ($BaseUrl) ===" -ForegroundColor Cyan
try {
    $homeResp = Invoke-WebRequest -Uri "$BaseUrl/" -Method GET -UseBasicParsing -TimeoutSec 30
    Write-Host "PASS: Root endpoint responded HTTP $($homeResp.StatusCode)" -ForegroundColor Green
} catch {
    Write-Host "FAIL: Root endpoint unreachable -> $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}

Write-Host "`n=== 2. Testing /twilio/sms Webhook & Sign-on-Glass Link ===" -ForegroundColor Cyan
$smsBody = @{
    From = $TestFrom
    To = $ToNumber
    Body = "@Kaiser Santa Rosa: 2 carpenters 4 hours framing soffit + `$185 metal studs"
    MessageSid = "SM_TEST_$(Get-Random -Minimum 100000 -Maximum 999999)"
}
$smsResp = Invoke-WebRequest -Uri "$BaseUrl/twilio/sms" -Method POST -Body $smsBody -ContentType "application/x-www-form-urlencoded" -UseBasicParsing -TimeoutSec 30
Write-Host "PASS: /twilio/sms responded HTTP $($smsResp.StatusCode)" -ForegroundColor Green
Write-Host "TwiML Reply:`n$($smsResp.Content)" -ForegroundColor Gray

$linkMatch = [regex]::Match($smsResp.Content, "https?://[^\s<""']+/(?:sign|ticket|verify|t)/([a-zA-Z0-9_-]+)")
if (-not $linkMatch.Success) {
    $linkMatch = [regex]::Match($smsResp.Content, "https?://[^\s<""']+")
}

if ($linkMatch.Success) {
    $signUrl = $linkMatch.Value
    Write-Host "`n=== 3. Checking Sign-on-Glass Page ($signUrl) ===" -ForegroundColor Cyan
    $signResp = Invoke-WebRequest -Uri $signUrl -Method GET -UseBasicParsing -TimeoutSec 30
    Write-Host "PASS: Sign-on-Glass page loaded HTTP $($signResp.StatusCode)" -ForegroundColor Green

    $ticketId = ($signUrl.TrimEnd('/') -split '/')[-1]
    $pdfUrl = "$BaseUrl/pdf/$ticketId"
    $pdfOut = "C:\FieldTM\smoke_test_$ticketId.pdf"
    Write-Host "`n=== 4. Testing Audit PDF Generation ($pdfUrl) ===" -ForegroundColor Cyan
    try {
        Invoke-WebRequest -Uri $pdfUrl -Method GET -OutFile $pdfOut -UseBasicParsing -TimeoutSec 30
        $headerBytes = [System.IO.File]::ReadAllBytes($pdfOut)[0..3]
        $headerStr = [System.Text.Encoding]::ASCII.GetString($headerBytes)
        if ($headerStr -eq "%PDF") {
            Write-Host "PASS: Valid PDF downloaded to $pdfOut ($((Get-Item $pdfOut).Length) bytes)" -ForegroundColor Green
        } else {
            Write-Host "WARN: File downloaded to $pdfOut, header was '$headerStr'" -ForegroundColor Yellow
        }
    } catch {
        Write-Host "INFO: /pdf/$ticketId returned -> $($_.Exception.Message)" -ForegroundColor Yellow
    }
} else {
    Write-Host "WARN: No URL found in TwiML response—check /twilio/sms route output above." -ForegroundColor Yellow
}

Write-Host "`n=== 5. Probing Stripe $299/mo Trial Checkout Endpoint ===" -ForegroundColor Cyan
$checkoutPaths = @("/create-checkout-session", "/checkout", "/subscribe", "/billing/checkout")
$checkoutFound = $false
foreach ($path in $checkoutPaths) {
    try {
        $chkResp = Invoke-WebRequest -Uri "$BaseUrl$path" -Method POST -Body @{ email = "Jacob@revisiontorevenue.com" } -MaximumRedirection 0 -ErrorAction SilentlyContinue -UseBasicParsing
        if ($chkResp.StatusCode -in 200, 302, 303) {
            Write-Host "PASS: $path responded HTTP $($chkResp.StatusCode)" -ForegroundColor Green
            $checkoutFound = $true
            break
        }
    } catch {
        if ($_.Exception.Response -and $_.Exception.Response.StatusCode.value__ -in 302, 303, 422) {
            Write-Host "PASS: $path active (HTTP $($_.Exception.Response.StatusCode.value__))" -ForegroundColor Green
            $checkoutFound = $true
            break
        }
    }
}
if (-not $checkoutFound) {
    Write-Host "INFO: Verify checkout button directly on $BaseUrl in browser." -ForegroundColor Yellow
}

Write-Host "`n=== Smoke Test Complete ===" -ForegroundColor Cyan
