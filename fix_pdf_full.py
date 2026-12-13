from pathlib import Path
import shutil

path = Path(r"C:\FieldTM\tm_engine.py")
shutil.copy2(path, Path(r"C:\FieldTM\tm_engine.py.bak_full_pdf"))

text = path.read_text(encoding="utf-8")
start_marker = '@app.get("/pdf/{ticket_id}")'
end_marker = "# 4. OFFICE COMMAND PORTAL"

start_idx = text.find(start_marker)
end_idx = text.find(end_marker)
if start_idx == -1 or end_idx == -1:
    raise RuntimeError(f"Could not find markers: start={start_idx}, end={end_idx}")

new_fn = '''@app.get("/pdf/{ticket_id}")
def download_ticket_pdf(ticket_id: str):
    def _num(val, default=0.0):
        if val is None or val == "":
            return float(default)
        try:
            return float(val)
        except Exception:
            return float(default)

    with db() as conn:
        t_row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        if not t_row:
            raise HTTPException(status_code=404, detail="Ticket not found")
        t = dict(t_row)

        tenant = {}
        if t.get("tenant_id"):
            tn_row = conn.execute("SELECT * FROM tenants WHERE id = ?", (t["tenant_id"],)).fetchone()
            if tn_row:
                tenant = dict(tn_row)

    company_name = str(tenant.get("company_name") or "Revision to Revenue")
    license_no = str(tenant.get("license_no") or "").strip()
    lic = f" | License: {license_no}" if license_no else ""
    markup_pct = _num(tenant.get("markup_pct"), 0.0)

    ticket_num = str(t.get("ticket_num") or ticket_id)
    status = str(t.get("status") or "PENDING")
    created_at = str(t.get("created_at") or "")
    project_name = str(t.get("project_name") or "General Field Scope")

    workers = _num(t.get("workers"), 1)
    hours = _num(t.get("hours"), 0)
    hourly_rate = _num(t.get("hourly_rate"), _num(tenant.get("default_rate"), 0))
    labor_total = _num(
        t.get("worker_total") if t.get("worker_total") is not None else (
            t.get("labor_total") if t.get("labor_total") is not None else t.get("labor_cost")
        ),
        workers * hours * hourly_rate,
    )
    materials_cost = _num(t.get("materials_cost"), 0.0)
    total_amount = _num(t.get("total_amount"), labor_total + materials_cost)
    raw_description = str(t.get("raw_description") or "")

    workers_disp = int(workers) if workers.is_integer() else workers
    hours_disp = f"{hours:.1f}" if not hours.is_integer() else f"{hours:.1f}"

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    w, h = letter
    c.setFont("Helvetica-Bold", 17)
    c.drawString(48, h - 52, f"{company_name} - T&M EXTRA WORK TICKET #{ticket_num}")
    c.setFont("Helvetica", 10)
    c.drawString(48, h - 68, f"Status: {status} | Created: {created_at}{lic}")
    c.line(48, h - 78, w - 48, h - 78)

    y = h - 104
    c.setFont("Helvetica-Bold", 12)
    c.drawString(48, y, f"Project: {project_name}")
    c.drawRightString(w - 48, y, f"Total Verified T&M: ${total_amount:,.2f}")

    y -= 26
    c.setFont("Helvetica", 11)
    c.drawString(48, y, f"Labor Breakdown: {workers_disp} Workers x {hours_disp} Hours @ ${hourly_rate:,.2f}/hr = ${labor_total:,.2f}")
    y -= 18
    c.drawString(48, y, f"Materials (incl. {markup_pct:.0f}% markup): ${materials_cost:,.2f}")
    y -= 28
    c.setFont("Helvetica-Bold", 11)
    c.drawString(48, y, "Field Scope / Extra Work Description:")
    y -= 18
    c.setFont("Helvetica", 10)
    text_obj = c.beginText(48, y)
    line = ""
    for wd in raw_description.split():
        if len(line) + len(wd) > 88:
            text_obj.textLine(line)
            line = wd + " "
            y -= 14
        else:
            line += wd + " "
    if line:
        text_obj.textLine(line)
        y -= 14
    c.drawText(text_obj)

    # Embed authenticated MMS Jobsite Photo directly inside PDF evidence block
    photo_b64 = str(t.get("photo_b64") or "").strip()
    if photo_b64:
        try:
            raw_photo_b64 = photo_b64.split(",", 1)[1] if "," in photo_b64 else photo_b64
            raw_photo = _r2r_sig_to_bytes(raw_photo_b64)
            if raw_photo:
                c.drawImage(ImageReader(io.BytesIO(raw_photo)), 48, max(80, y - 145), width=200, height=130, preserveAspectRatio=True, mask="auto")
                y -= 150
        except Exception:
            pass

    y -= 24
    if status == "SIGNED":
        signer_name = str(t.get("signer_name") or "Verified Signer")
        signer_title = str(t.get("signer_title") or "Authorized Representative")
        signed_at = str(t.get("signed_at") or "N/A")
        signer_ip = str(t.get("signer_ip") or "N/A")
        sha256_hash = str(t.get("sha256_hash") or "N/A")
        c.setFont("Helvetica-Bold", 11)
        c.drawString(48, y, f"Field Verification Signature: {signer_name} ({signer_title})")
        y -= 15
        c.setFont("Helvetica", 9)
        c.drawString(48, y, f"Signed At: {signed_at} | Signer IP: {signer_ip}")
        y -= 13
        c.drawString(48, y, f"Cryptographic Audit SHA-256: {sha256_hash}")
        sig_b64 = str(t.get("signature_b64") or "").strip()
        if sig_b64:
            try:
                raw_sig_b64 = sig_b64.split(",", 1)[1] if "," in sig_b64 else sig_b64
                raw_png = _r2r_sig_to_bytes(raw_sig_b64)
                if raw_png:
                    c.drawImage(ImageReader(io.BytesIO(raw_png)), 48, max(60, y - 85), width=210, height=75, preserveAspectRatio=True, mask="auto")
            except Exception:
                pass
    else:
        c.setFont("Helvetica-Oblique", 11)
        c.drawString(48, y, f"STATUS: {status} (AWAITING GC SUPERINTENDENT SIGNATURE)")

    c.setFont("Helvetica", 8)
    c.drawString(48, 52, "Statutory Reservation: Field verification confirms T&M labor/material expended. Subject to")
    c.drawString(48, 40, "all Change Order & prompt-pay rights under the Subcontract and California Civil Code Section 8850 (SB 440).")
    c.showPage()
    c.save()
    pdf_bytes = buf.getvalue()
    if not pdf_bytes:
        raise HTTPException(status_code=500, detail="Generated PDF buffer was empty")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="TM_{ticket_num}_{status}.pdf"'},
    )


'''

updated = text[:start_idx] + new_fn + text[end_idx:]
path.write_text(updated, encoding="utf-8")
print("Updated download_ticket_pdf cleanly.")
