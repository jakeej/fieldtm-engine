import csv, os, urllib.parse

BASE = os.getenv("PUBLIC_BASE_URL", "https://fieldtm-engine.onrender.com").rstrip("/")

PROSPECTS = [
    {"company": "Trainor Builders / Drywall", "contact": "John", "phone": "707-555-0101", "project": "Montgomery Village Commercial TI"},
    {"company": "North Bay Framing & Drywall", "contact": "Owner", "phone": "707-555-0102", "project": "Santa Rosa Medical Office TI"},
    {"company": "Sonoma Valley Electric", "contact": "PM", "phone": "707-555-0103", "project": "Petaluma Lab Tenant Improvement"},
]

with open("C:\\FieldTM\\north_bay_outreach_ready.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["Company", "Contact", "Phone", "Active_Permit_Project", "SMS_Pitch_Copy"])
    for p in PROSPECTS:
        sms = (
            f"Hey {p['contact']} — fellow North Bay commercial super here. Saw {p['company']} on the {p['project']} work. "
            f"Built a zero-app SMS tool so your foremen text extra T&M work and get the GC super's finger signature on glass before leaving the floor "
            f"(with CA Civil Code 8850 COR protection baked into the PDF). Spin up a free live test ticket for {p['company']} in 10 sec: {BASE}"
        )
        w.writerow([p["company"], p["contact"], p["phone"], p["project"], sms])

print("Generated C:\\FieldTM\\north_bay_outreach_ready.csv!")
