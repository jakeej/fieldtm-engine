from pathlib import Path
import shutil

path = Path(r"C:\FieldTM\tm_engine.py")
backup = Path(r"C:\FieldTM\tm_engine.py.bak_pdf")
shutil.copy2(path, backup)
print("Backed up to:", backup)

lines = path.read_text(encoding="utf-8").splitlines()
start_idx = next(i for i, l in enumerate(lines) if l.strip().startswith("# Embed authenticated MMS Jobsite Photo"))
end_idx = next(i for i, l in enumerate(lines) if l.strip().startswith("# 4. OFFICE COMMAND PORTAL"))

replacement = """        # Embed authenticated MMS Jobsite Photo directly inside PDF evidence block
        photo_b64 = (t.get("photo_b64") or "").strip()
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
        if t.get("status") == "SIGNED":
            c.setFont("Helvetica-Bold", 11)
            c.drawString(48, y, f"Field Verification Signature: {t.get('signer_name') or 'Verified Signer'} ({t.get('signer_title') or 'Authorized Representative'})")
            y -= 15
            c.setFont("Helvetica", 9)
            c.drawString(48, y, f"Signed At: {t.get('signed_at') or 'N/A'} | Signer IP: {t.get('signer_ip') or 'N/A'}")
            y -= 13
            c.drawString(48, y, f"Cryptographic Audit SHA-256: {t.get('sha256_hash') or 'N/A'}")
            sig_b64 = (t.get("signature_b64") or "").strip()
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
            c.drawString(48, y, f"STATUS: {t.get('status') or 'PENDING'} (AWAITING GC SUPERINTENDENT SIGNATURE)")

        c.setFont("Helvetica", 8)
        c.drawString(48, 52, "Statutory Reservation: Field verification confirms T&M labor/material expended. Subject to")
        c.drawString(48, 40, "all Change Order & prompt-pay rights under the Subcontract and California Civil Code Section 8850 (SB 440).")
        c.showPage()
        c.save()
        pdf_bytes = buf.getvalue()
        if not pdf_bytes:
            raise HTTPException(status_code=500, detail="Generated PDF buffer was empty")
        ticket_num = t.get("ticket_num") or ticket_id
        ticket_status = t.get("status") or "DRAFT"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="TM_{ticket_num}_{ticket_status}.pdf"'},
        )
"""

new_lines = lines[:start_idx] + replacement.splitlines() + lines[end_idx:]
path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
print(f"Patched lines {start_idx+1}..{end_idx} -> {len(replacement.splitlines())} lines.")
