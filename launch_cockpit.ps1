$ErrorActionPreference = "Continue"
Clear-Host
Write-Host "======================================================" -ForegroundColor Cyan
Write-Host "   FIELD T&M ENGINE - 24/7 CLOUD & REVENUE LAUNCHER   " -ForegroundColor Cyan
Write-Host "======================================================" -ForegroundColor Cyan

# 1. Write Clean Cloud Deployment Files
@"
fastapi>=0.115.0
uvicorn>=0.30.0
python-multipart>=0.0.9
python-dotenv>=1.0.1
pymupdf>=1.24.0
stripe>=10.0.0
requests>=2.32.0
twilio>=9.0.0
"@ | Set-Content -Path "C:\FieldTM\requirements.txt" -Encoding UTF8

"web: uvicorn tm_engine:app --host 0.0.0.0 --port `$PORT" | Set-Content -Path "C:\FieldTM\Procfile" -Encoding UTF8

@"
.venv/
__pycache__/
*.pyc
*.log
*.exe
.env
*.db
generated_pdfs/
uploads/
"@ | Set-Content -Path "C:\FieldTM\.gitignore" -Encoding UTF8

@"
services:
  - type: web
    name: fieldtm-engine
    runtime: python
    plan: free
    buildCommand: pip install -r requirements.txt
    startCommand: uvicorn tm_engine:app --host 0.0.0.0 --port `$PORT
    envVars:
      - key: PYTHON_VERSION
        value: 3.12.0
      - key: PUBLIC_BASE_URL
        sync: false
      - key: STRIPE_SECRET_KEY
        sync: false
      - key: TWILIO_ACCOUNT_SID
        sync: false
      - key: TWILIO_AUTH_TOKEN
        sync: false
      - key: TWILIO_FROM_NUMBER
        sync: false
      - key: TWILIO_PHONE_DISPLAY
        sync: false
"@ | Set-Content -Path "C:\FieldTM\render.yaml" -Encoding UTF8

# 2. Generate Go-To-Market Sales Kit
@"
# FIELD T&M ENGINE — FIRST 10 SUBCONTRACTORS LAUNCH KIT

## 1. The 30-Second Subcontractor Text Pitch (Send to Drywall / Framing / MEP Owners & PMs)
"Hey [Name] — quick question: how many extra framing/drywall/MEP T&M tags did your foremen do last month where the GC super said 'just take care of it' and nobody got a signed ticket before Friday?
I built a zero-app SMS tool for commercial crews. Your foreman texts a photo + quick voice note (English or Spanish), walks over to the GC Super, gets a finger signature on glass in 15 seconds, and it instantly kicks out a priced Change Order Request PDF to your inbox.
Want me to text your phone a live test ticket right now so you can sign one with your thumb?"

## 2. Live Demo Close (Takes 45 Seconds on Their Phone)
1. Send them your permanent link (or have them text a photo + "2 guys 4 hours framing soffit around low duct, 12 studs, 6 sheets Type X" to your Twilio number).
2. Let them scribble their own thumb signature on glass and tap **Open Priced Change Order PDF**.
3. Point to the total ($1,400+ recovered on one tag): "One caught tag pays for 5 months of the system. Start the 14-day free trial right at the top button — $299/mo unlimited crew lines, zero apps for the guys to download."

## 3. Foreman Hard-Hat Sticker / Jobsite Instructions
- NO APP. NO LOGIN. NO PASSWORD.
- Step 1: Snap photo of extra work + text voice note to: [YOUR TWILIO NUMBER]
- Step 2: Tap reply link -> hand phone to GC Super for thumb signature.
- Step 3: Done. Office gets the priced Change Order PDF automatically.
"@ | Set-Content -Path "C:\FieldTM\FIRST_10_CUSTOMERS_PLAYBOOK.md" -Encoding UTF8

Write-Host "[1/4] Production cloud configs + Sales Playbook created!" -ForegroundColor Green

# 3. Git Init & Commit
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Host "Installing Git..." -ForegroundColor Yellow
    winget install --id Git.Git -e --source winget --accept-package-agreements --accept-source-agreements
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")
}
if (-not (Test-Path "C:\FieldTM\.git")) { git init | Out-Null }
git config user.email "founder@revisiontorevenue.com"
git config user.name "FieldTM Founder"
git branch -M main 2>$null
git add .
git commit -m "24/7 Production Launch Build" 2>$null | Out-Null
Write-Host "[2/4] Local Git repository committed on branch 'main'!" -ForegroundColor Green

# 4. Push to GitHub if remote isn't set yet
$remotes = git remote
if ($remotes -notcontains "origin") {
    Write-Host "`nOpening GitHub to create your private 'fieldtm-engine' repo..." -ForegroundColor Yellow
    Start-Process "https://github.com/new?name=fieldtm-engine&visibility=private"
    Write-Host " -> In Chrome, click the green 'Create repository' button." -ForegroundColor White
    $repoUrl = Read-Host " -> Paste your GitHub repo URL here (e.g. https://github.com/YOURNAME/fieldtm-engine.git) and press Enter"
    if ($repoUrl) {
        git remote add origin $repoUrl.Trim()
        git push -u origin main
    }
} else {
    Write-Host "Pushing latest build to GitHub..." -ForegroundColor Cyan
    git push -u origin main
}

# 5. Deploy on Render & Auto-Wire Twilio + Stripe
Write-Host "`n[3/4] Opening Render, Twilio Console, and Stripe API Keys..." -ForegroundColor Yellow
Start-Process "https://dashboard.render.com/select-repo?type=web"
Start-Process "https://console.twilio.com/"
Start-Process "https://dashboard.stripe.com/apikeys"

Write-Host "`nIn Render: Connect 'fieldtm-engine' -> click Deploy Web Service." -ForegroundColor White
$prodUrl = (Read-Host "Paste your permanent Render URL once created (e.g. https://fieldtm-engine.onrender.com)").Trim().TrimEnd('/')
$twilioSid = (Read-Host "Paste your TWILIO_ACCOUNT_SID (starts with AC...) [or press Enter to skip]").Trim()
$twilioToken = (Read-Host "Paste your TWILIO_AUTH_TOKEN [or press Enter to skip]").Trim()
$stripeKey = (Read-Host "Paste your STRIPE_SECRET_KEY (sk_test_... or sk_live_...) [or press Enter to skip]").Trim()

$twilioNum = ""
if ($twilioSid -and $twilioToken -and $prodUrl) {
    Write-Host "`n[4/4] Auto-programming your Twilio Phone Number Webhooks via Twilio API..." -ForegroundColor Cyan
    try {
        $pair = "${twilioSid}:${twilioToken}"
        $bytes = [System.Text.Encoding]::ASCII.GetBytes($pair)
        $b64 = [System.Convert]::ToBase64String($bytes)
        $headers = @{ Authorization = "Basic $b64" }
        $nums = Invoke-RestMethod -Uri "https://api.twilio.com/2010-04-01/Accounts/$twilioSid/IncomingPhoneNumbers.json" -Headers $headers -Method Get
        if ($nums.incoming_phone_numbers.Count -gt 0) {
            $numSid = $nums.incoming_phone_numbers[0].sid
            $twilioNum = $nums.incoming_phone_numbers[0].phone_number
            $body = @{
                SmsUrl = "$prodUrl/twilio/sms"
                SmsMethod = "POST"
                VoiceUrl = "$prodUrl/twilio/voice"
                VoiceMethod = "POST"
            }
            Invoke-RestMethod -Uri "https://api.twilio.com/2010-04-01/Accounts/$twilioSid/IncomingPhoneNumbers/$numSid.json" -Headers $headers -Method Post -Body $body | Out-Null
            Write-Host "[SUCCESS] Twilio number $twilioNum automatically wired to $prodUrl/twilio/sms & /twilio/voice!" -ForegroundColor Green
        } else {
            Write-Host "[NOTE] No active phone number found in this Twilio account yet. Grab a number in Twilio Console first!" -ForegroundColor Yellow
        }
    } catch {
        Write-Host "[WARNING] Could not auto-wire Twilio API: $($_.Exception.Message)" -ForegroundColor Red
    }
}

# Save updated .env locally + print exact block for Render Environment Variables
@"
PUBLIC_BASE_URL=$prodUrl
TWILIO_ACCOUNT_SID=$twilioSid
TWILIO_AUTH_TOKEN=$twilioToken
TWILIO_FROM_NUMBER=$twilioNum
TWILIO_PHONE_DISPLAY=$twilioNum
STRIPE_SECRET_KEY=$stripeKey
"@ | Set-Content -Path "C:\FieldTM\.env" -Encoding UTF8

Write-Host "`n======================================================" -ForegroundColor Green
Write-Host " COPY & PASTE THIS BLOCK INTO RENDER -> ENVIRONMENT -> 'Add from .env'" -ForegroundColor Green
Write-Host "======================================================" -ForegroundColor Green
Get-Content "C:\FieldTM\.env"
Write-Host "======================================================" -ForegroundColor Green
Write-Host "Sales Playbook saved at: C:\FieldTM\FIRST_10_CUSTOMERS_PLAYBOOK.md" -ForegroundColor Cyan
notepad "C:\FieldTM\FIRST_10_CUSTOMERS_PLAYBOOK.md"
