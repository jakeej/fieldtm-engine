from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

path = "C:\\FieldTM\\FieldTM_Pilot_Agreement.pdf"
c = canvas.Canvas(path, pagesize=letter)
w, h = letter
c.setFont("Helvetica-Bold", 18)
c.drawString(48, h - 54, "FIELDTM CONTRACTOR PILOT & SUBSCRIPTION AGREEMENT")
c.setFont("Helvetica", 10)
c.drawString(48, h - 70, "Provider: Revision to Revenue (Santa Rosa, CA) | Contact: Jacob@revisiontorevenue.com | (510) 927-7317")
c.line(48, h - 80, w - 48, h - 80)

clauses = [
    ("1. SCOPE OF SERVICE:",
     "Provider grants Subcontractor access to the FieldTM SMS/Voice T&M hotline, mobile Sign-on-Glass superintendent verification links, SHA-256 tamper-evident PDF ticket generator, and CA Civil Code 8850 Change Order Request (COR) summary exports."),
    ("2. 14-DAY FREE PILOT & FLAT MONTHLY PRICING:",
     "Subcontractor receives fourteen (14) days of unlimited crew & jobsite usage at $0.00. Unless canceled prior to Day 14, service continues month-to-month at $149.00/month flat (unlimited foremen, unlimited projects). Cancelable anytime in 1 click."),
    ("3. NO APP DOWNLOADS & CREW ONBOARDING:",
     "Provider will provision Subcontractor's blended hourly labor rates, material markup %, and initial foreman phone list on Day 1."),
    ("4. DOCUMENTATION DISCLAIMER:",
     "FieldTM is a jobsite documentation and workflow tool, not a law firm. Subcontractor remains responsible for prime contract notice timelines, preliminary notices, and lien rights. Liability is limited to the prior 30 days of subscription fees."),
]
y = h - 110
for title, body in clauses:
    c.setFont("Helvetica-Bold", 11)
    c.drawString(48, y, title)
    y -= 15
    c.setFont("Helvetica", 10)
    t = c.beginText(48, y)
    line = ""
    for wd in body.split():
        if len(line) + len(wd) > 92:
            t.textLine(line)
            line = wd + " "
            y -= 13
        else:
            line += wd + " "
    if line:
        t.textLine(line)
        y -= 13
    c.drawText(t)
    y -= 18

y -= 14
c.line(48, y, w - 48, y)
y -= 28
c.setFont("Helvetica-Bold", 11)
c.drawString(48, y, "SUBCONTRACTOR COMPANY: ____________________________________   CA LIC #: _______________")
y -= 28
c.drawString(48, y, "BLENDED T&M RATE ($/HR): $___________   MATERIAL MARKUP %: ______%   CELL: ___________________")
y -= 36
c.drawString(48, y, "AUTHORIZED SIGNATURE: ______________________________________   DATE: ___________________")
c.showPage()
c.save()
print("Generated B2B Pilot Agreement:", path)
