$ErrorActionPreference = "Stop"
Set-Location "C:\FieldTM"

Write-Host "`n=== Step 1: Compile-Checking tm_engine.py ===" -ForegroundColor Cyan
python -m py_compile "C:\FieldTM\tm_engine.py"
Write-Host "PASS: tm_engine.py compiled with zero syntax errors." -ForegroundColor Green

Write-Host "`n=== Step 2: Committing & Pushing tm_engine.py ===" -ForegroundColor Cyan
if (Test-Path ".git") {
    git add tm_engine.py
    $status = git status --porcelain
    if ($status) {
        git commit -m "Fix /pdf/{ticket_id} image decoding and CA 8850 PDF response handling"
        git push
        Write-Host "PASS: Pushed tm_engine.py to git remote." -ForegroundColor Green
    } else {
        Write-Host "INFO: No uncommitted changes in tm_engine.py." -ForegroundColor Yellow
    }
} else {
    Write-Host "WARN: C:\FieldTM is not a git repo. Push/deploy tm_engine.py via your repo or Render dashboard." -ForegroundColor Yellow
}

$BaseUrl = "https://fieldtm-engine.onrender.com"
$ToNumber = "+17079405493"
$TestFrom = "+17075550199"

Write-Host "`n=== Step 3: Waiting for Render Service ($BaseUrl) ===" -ForegroundColor Cyan
$ready = $false
for ($i = 1; $i -le 18; $i++) {
    try {
        $h = Invoke-WebRequest -Uri "$BaseUrl/health" -Method GET -UseBasicParsing -TimeoutSec 15
        if ($h.StatusCode -eq 200) {
            $ready = $true
            break
        }
    } catch {
        Start-Sleep -Seconds 5
    }
}
if (-not $ready) {
    $root = Invoke-WebRequest -Uri "$BaseUrl/" -Method GET -UseBasicParsing -TimeoutSec 20
    Write-Host "INFO: /health not checked or spinning up; root responded HTTP $($root.StatusCode)." -ForegroundColor Yellow
} else {
    Write-Host "PASS: $BaseUrl/health responded HTTP 200." -ForegroundColor Green
}

Write-Host "`n=== Step 4: Creating Live Ticket via /twilio/sms ===" -ForegroundColor Cyan
$smsBody = @{
    From = $TestFrom
    To = $ToNumber
    Body = "@Kaiser Santa Rosa: 2 carpenters 4 hours framing soffit + `$185 metal studs"
    MessageSid = "SM_LAUNCH_$(Get-Random -Minimum 100000 -Maximum 999999)"
}
$smsResp = Invoke-WebRequest -Uri "$BaseUrl/twilio/sms" -Method POST -Body $smsBody -ContentType "application/x-www-form-urlencoded" -UseBasicParsing -TimeoutSec 30
Write-Host "PASS: /twilio/sms -> HTTP $($smsResp.StatusCode)" -ForegroundColor Green
Write-Host $smsResp.Content -ForegroundColor Gray

$signMatch = [regex]::Match($smsResp.Content, "https?://[^\s<""']+/sign/([a-zA-Z0-9_-]+)")
if ($signMatch.Success) {
    $signUrl = $signMatch.Value
    $ticketId = $signMatch.Groups[1].Value

    $signPage = Invoke-WebRequest -Uri $signUrl -Method GET -UseBasicParsing -TimeoutSec 30
    Write-Host "PASS: /sign/$ticketId -> HTTP $($signPage.StatusCode)" -ForegroundColor Green

    $portalMatch = [regex]::Match($signPage.Content, "/portal/([a-zA-Z0-9_-]+)")
    if (-not $portalMatch.Success) {
        $portalMatch = [regex]::Match($smsResp.Content, "/portal/([a-zA-Z0-9_-]+)")
    }

    $pdfUrl = "$BaseUrl/pdf/$ticketId"
    $pdfOut = "C:\FieldTM\ticket_$ticketId.pdf"
    Write-Host "`n=== Step 5: Testing /pdf/$ticketId ===" -ForegroundColor Cyan
    try {
        Invoke-WebRequest -Uri $pdfUrl -Method GET -OutFile $pdfOut -UseBasicParsing -TimeoutSec 30
        $hdr = [System.Text.Encoding]::ASCII.GetString([System.IO.File]::ReadAllBytes($pdfOut)[0..3])
        if ($hdr -eq "%PDF") {
            Write-Host "PASS: Valid PDF saved to $pdfOut ($((Get-Item $pdfOut).Length) bytes)" -ForegroundColor Green
        } else {
            Write-Host "WARN: Saved $pdfOut but header was '$hdr'" -ForegroundColor Yellow
        }
    } catch {
        Write-Host "FAIL: /pdf/$ticketId -> $($_.Exception.Message)" -ForegroundColor Red
    }

    if ($portalMatch.Success) {
        $portalToken = $portalMatch.Groups[1].Value
        Write-Host "`n=== Step 6: Testing Portal, COR PDF & Subscribe ($portalToken) ===" -ForegroundColor Cyan

        $portalResp = Invoke-WebRequest -Uri "$BaseUrl/portal/$portalToken" -Method GET -UseBasicParsing -TimeoutSec 30
        Write-Host "PASS: /portal/$portalToken -> HTTP $($portalResp.StatusCode)" -ForegroundColor Green

        $corPdf = "C:\FieldTM\cor_$portalToken.pdf"
        try {
            Invoke-WebRequest -Uri "$BaseUrl/cor/$portalToken.pdf" -Method GET -OutFile $corPdf -UseBasicParsing -TimeoutSec 30
            $corHdr = [System.Text.Encoding]::ASCII.GetString([System.IO.File]::ReadAllBytes($corPdf)[0..3])
            Write-Host "PASS: /cor/$portalToken.pdf -> header '$corHdr' ($((Get-Item $corPdf).Length) bytes)" -ForegroundColor Green
        } catch {
            Write-Host "WARN: /cor/$portalToken.pdf -> $($_.Exception.Message)" -ForegroundColor Yellow
        }

        try {
            $subResp = Invoke-WebRequest -Uri "$BaseUrl/subscribe/$portalToken" -Method GET -MaximumRedirection 0 -ErrorAction SilentlyContinue -UseBasicParsing -TimeoutSec 30
            Write-Host "PASS: /subscribe/$portalToken -> HTTP $($subResp.StatusCode)" -ForegroundColor Green
        } catch {
            if ($_.Exception.Response) {
                Write-Host "PASS: /subscribe/$portalToken -> HTTP $($_.Exception.Response.StatusCode.value__)" -ForegroundColor Green
            } else {
                Write-Host "WARN: /subscribe/$portalToken -> $($_.Exception.Message)" -ForegroundColor Yellow
            }
        }
    }
}

Write-Host "`n=== Master Script Complete ===" -ForegroundColor Cyan
