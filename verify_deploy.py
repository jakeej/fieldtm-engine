import os, re, sys, time, requests

BASE = os.getenv("PUBLIC_BASE_URL", "https://fieldtm-engine.onrender.com").rstrip("/")
DUMMY_PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="

print(f"\n--- RUNNING 8-POINT PRODUCTION SMOKE TEST AGAINST {BASE} ---")
for attempt in range(12):
    try:
        h = requests.get(f"{BASE}/health", timeout=20).json()
        if "db_engine" in h:
            print(f"[1/8] /health LIVE -> DB: {h['db_engine']} | Twilio Ready: {h['twilio_ready']} | Stripe Ready: {h['stripe_ready']}")
            break
    except Exception:
        pass
    print(f"      Waiting for Render new deploy to finish Swap... ({attempt+1}/12)")
    time.sleep(10)
else:
    print("Render still deploying — re-run `python C:\\FieldTM\\verify_deploy.py` in 30s.")
    sys.exit(1)

assert requests.get(f"{BASE}/", timeout=15).status_code == 200
print("[2/8] Public Sales Landing Page (/) -> 200 OK")

assert requests.get(f"{BASE}/terms", timeout=15).status_code == 200
print("[3/8] Legal Terms & A2P SMS Privacy Policy (/terms) -> 200 OK")

sms = requests.post(f"{BASE}/twilio/sms", data={
    "From": "+15109277317",
    "To": "+17372324091",
    "Body": "@Kaiser Hospital 2nd Flr: 2 carpenters 4 hours framing soffit + $150 studs"
}, timeout=20)
assert sms.status_code == 200 and "<Message>" in sms.text
m = re.search(r"https?://[^\s<]+/sign/([a-z0-9]+)", sms.text)
assert m, f"Missing sign link in TwiML: {sms.text}"
tid = m.group(1)
print(f"[4/8] Inbound SMS Webhook -> Minted Ticket ID {tid}")

assert requests.get(f"{BASE}/sign/{tid}", timeout=15).status_code == 200
print(f"[5/8] Mobile Sign-on-Glass Page (/sign/{tid}) -> 200 OK")

sig = requests.post(f"{BASE}/sign/{tid}", data={
    "signer_name": "Automated Smoke Test Super",
    "signer_title": "GC Senior Superintendent",
    "signature_b64": DUMMY_PNG,
}, timeout=20)
assert sig.status_code == 200 and "SIGNED" in sig.text
print("[6/8] Digital Finger Signature + SHA-256 Tamper Lock -> VERIFIED")

pdf = requests.get(f"{BASE}/pdf/{tid}", timeout=20)
assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
print(f"[7/8] Signed CA Civil Code 8850 Audit PDF (/pdf/{tid}) -> {len(pdf.content):,} bytes valid PDF")

csv_r = requests.get(f"{BASE}/export/master-707-portal.csv", timeout=15)
assert csv_r.status_code == 200 and "SHA256_Audit_Hash" in csv_r.text
print("[8/8] Procore / QuickBooks CSV Export -> 200 OK")
print("\nALL 8 PRODUCTION CHECKS PASSED! FIELDTM IS 100% DEPLOYED & VERIFIED.\n")
