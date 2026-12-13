from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from reportlab.lib import colors

out_path = r"C:\FieldTM\Revision_to_Revenue_Pilot_Packet.pdf"
c = canvas.Canvas(out_path, pagesize=letter)
w, h = letter

# Header Banner
c.setFillColor(colors.HexColor("#0f172a"))
c.rect(0, h - 92, w, 92, fill=1, stroke=0)
c.setFillColor(colors.HexColor("#eab308"))
c.setFont("Helvetica-Bold", 18)
c.drawString(42, h - 42, "REVISION TO REVENUE  |  FIELD T&M RECOVERY ENGINE")
c.setFillColor(colors.white)
c.setFont("Helvetica", 10)
c.drawString(42, h - 62, "Zero-App SMS-to-Sign-on-Glass Extra Work & CA Civil Code 8850 (SB 440) Change Order Packet")
c.drawString(42, h - 77, "SafeCast Global Incorporated  |  revisiontorevenue.com  |  Field Dispatch SMS: +1 (707) 940-5493")

y = h - 122
c.setFillColor(colors.HexColor("#0f172a"))
c.setFont("Helvetica-Bold", 12)
c.drawString(42, y, "1. THE FIELD PROBLEM: UNCOLLECTED EXTRA WORK & UNSIGNED T&M TAGS")
y -= 18
c.setFont("Helvetica", 10)
c.drawString(42, y, "- Foremen complete verbal GC extra work in the field, write paper tags that get lost, and lose closeout leverage.")
y -= 15
c.drawString(42, y, "- California Civil Code Section 8850 (SB 440) requires clear contemporaneous documentation and prompt-pay preservation.")

y -= 32
c.setFont("Helvetica-Bold", 12)
c.drawString(42, y, "2. HOW IT WORKS IN 30 SECONDS (NO APP, NO LOGIN, NO PASSWORD)")
y -= 20
steps = [
    ("STEP 1 - TEXT THE SCOPE:", "Foreman texts +1 (707) 940-5493 (e.g., '@Kaiser Santa Rosa: 2 carpenters 4 hrs framing soffit +  studs')."),
    ("STEP 2 - SIGN-ON-GLASS:", "Engine prices labor + markup, texts back a Sign-on-Glass link; GC Superintendent signs on phone screen."),
    ("STEP 3 - AUDIT PDF & COR:", "Generates SHA-256 timestamped T&M PDF + CA Civil Code 8850 Change Order Request packet in Command Portal."),
]
for title, desc in steps:
    c.setFont("Helvetica-Bold", 10)
    c.drawString(52, y, title)
    c.setFont("Helvetica", 10)
    c.drawString(205, y, desc[:85])
    if len(desc) > 85:
        y -= 13
        c.drawString(205, y, desc[85:])
    y -= 20

y -= 14
c.setFont("Helvetica-Bold", 12)
c.drawString(42, y, "3. FIELD SMS COMMANDS FOR SUPERINTENDENTS & FOREMEN")
y -= 18
c.setFont("Helvetica", 10)
c.drawString(52, y, "- Log T&M Ticket:   @ProjectName: 2 crew 4 hours <work description> +  materials")
y -= 15
c.drawString(52, y, "- Open Dashboard:   Text PORTAL  (instant Command Portal link, CSV export, and combined COR PDF packet)")
y -= 15
c.setFont("Helvetica", 10)
c.drawString(52, y, "- Set Labor Rate:   Text RATE 135   |   Add Foreman Phone: Text ADD +17075551234 ForemanName")

y -= 32
c.setFillColor(colors.HexColor("#f8fafc"))
c.setStrokeColor(colors.HexColor("#cbd5e1"))
c.roundRect(42, y - 78, w - 84, 88, 6, fill=1, stroke=1)
c.setFillColor(colors.HexColor("#0f172a"))
c.setFont("Helvetica-Bold", 12)
c.drawString(56, y - 10, "4. CONTRACTOR PILOT OFFER - 14-DAY FREE TRIAL ( DUE TODAY)")
c.setFont("Helvetica", 10)
c.drawString(56, y - 28, "- Full Access: Unlimited field SMS T&M tickets, Sign-on-Glass GC verification, SHA-256 PDFs, and COR packets.")
c.setFont("Helvetica", 10)
c.drawString(56, y - 44, "- Simple Flat Pricing: 14 days free, then /month per company (unlimited foremen, cancel online in 1 click).")
c.setFont("Helvetica", 10)
c.drawString(56, y - 60, "- Direct Onboarding & Support: Jacob Earl Johnson  |  Jacob@revisiontorevenue.com  |  https://revisiontorevenue.com")

c.setFillColor(colors.HexColor("#475569"))
c.setFont("Helvetica", 8)
c.drawString(42, 46, "Statutory Notice: Generated T&M tickets and Change Order Request packets preserve full payment and claim rights under")
c.drawString(42, 35, "the governing Subcontract and California Civil Code Section 8850 (SB 440). SafeCast Global Incorporated - Santa Rosa, CA.")

c.showPage()
c.save()
print("CREATED_PILOT_PACKET_OK")