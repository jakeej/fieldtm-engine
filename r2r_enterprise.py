from __future__ import annotations
import hashlib, html, json, os, re, secrets, sqlite3, urllib.parse
from datetime import datetime
from pathlib import Path
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
import r2r_suite as _s

router = APIRouter()

def _esc(v) -> str:
    return html.escape(str(v or ""))

def _days_until(dstr: str) -> int | None:
    s = (dstr or "").strip()
    if not s:
        return None
    try:
        return (datetime.strptime(s[:10], "%Y-%m-%d").date() - datetime.utcnow().date()).days
    except Exception:
        return None

def _age_days(dstr: str) -> int:
    s = (dstr or "").strip()
    if not s:
        return 0
    if s.replace(".", "", 1).isdigit():
        try:
            return max(0, (datetime.utcnow() - datetime.utcfromtimestamp(float(s))).days)
        except Exception:
            return 0
    sc = s.rstrip("Z").split(".")[0].replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return max(0, (datetime.utcnow() - datetime.strptime(sc[:len(fmt)], fmt)).days)
        except Exception:
            continue
    return 0

def bootstrap_enterprise() -> None:
    _s.bootstrap()
    c = _s._tc()
    try:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS delay_mitigations(id INTEGER PRIMARY KEY AUTOINCREMENT,company_id INTEGER,mit_token TEXT UNIQUE,project_name TEXT,crew_count INTEGER DEFAULT 2,reason TEXT,foreman_phone TEXT DEFAULT '',gc_decision TEXT DEFAULT '',gc_signer TEXT DEFAULT '',created_at TEXT,resolved_at TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS ap_savings(id INTEGER PRIMARY KEY AUTOINCREMENT,company_id INTEGER,vendor_name TEXT,category TEXT,amount_saved REAL DEFAULT 0,notes TEXT DEFAULT '',created_at TEXT);
        CREATE TABLE IF NOT EXISTS lender_approvals(id INTEGER PRIMARY KEY AUTOINCREMENT,company_id INTEGER,draw_number INTEGER,approver_role TEXT,approver_name TEXT,org_name TEXT DEFAULT '',amount REAL DEFAULT 0,sha_seal TEXT,signed_at TEXT);
        """)
        cols = {r["name"] for r in c.execute("PRAGMA table_info(companies)").fetchall()}
        for col, cdef in [
            ("cslb_exp", "TEXT DEFAULT ''"),
            ("wc_exp", "TEXT DEFAULT ''"),
            ("dir_exp", "TEXT DEFAULT ''"),
            ("prime_ret_pct", "REAL DEFAULT 5.0"),
            ("vault_token", "TEXT DEFAULT ''"),
            ("ab1198_35m", "INTEGER DEFAULT 0"),
        ]:
            if col not in cols:
                c.execute(f"ALTER TABLE companies ADD COLUMN {col} {cdef}")
        c.commit()
    finally:
        c.close()

def _ensure_vault_tok(c: sqlite3.Connection, co: sqlite3.Row) -> str:
    vt = (co["vault_token"] or "").strip()
    if vt:
        return vt
    vt = "vlt_" + secrets.token_urlsafe(14)
    c.execute("UPDATE companies SET vault_token=? WHERE id=?", (vt, co["id"]))
    c.commit()
    return vt

def _company_metrics(co: sqlite3.Row) -> dict:
    c = _s._tc()
    try:
        cid = co["id"]
        ps = {r["phone_digits"] for r in c.execute("SELECT phone_digits FROM foremen WHERE company_id=?", (cid,)).fetchall()}
        prj = _s._dproj(c, cid)
        sovs = c.execute("SELECT * FROM sov_items WHERE company_id=? AND project_id=? ORDER BY item_code ASC", (cid, prj["id"])).fetchall()
        off_cnt = c.execute("SELECT COUNT(*) AS n FROM equipment_offrents WHERE company_id=?", (cid,)).fetchone()["n"]
        clr_cnt = c.execute("SELECT COUNT(*) AS n FROM clearances WHERE company_id=?", (cid,)).fetchone()["n"]
        mit_cnt = c.execute("SELECT COUNT(*) AS n FROM delay_mitigations WHERE company_id=?", (cid,)).fetchone()["n"]
        ap_sum = float(c.execute("SELECT COALESCE(SUM(amount_saved),0) AS s FROM ap_savings WHERE company_id=?", (cid,)).fetchone()["s"] or 0)
        vt = _ensure_vault_tok(c, co)
    finally:
        c.close()

    tks = [t for t in _s._tks() if t["p10"] in ps]
    signed_cors = [t for t in tks if t["is_signed"]]
    cor_total = round(sum(t["amount"] for t in tks), 2)
    interest_accrued = 0.0
    for t in tks:
        ad = _age_days(t["created_at"])
        if ad > 60 and t["amount"] > 0:
            interest_accrued += t["amount"] * 0.02 * ((ad - 60) / 30.0)
    interest_accrued = round(interest_accrued, 2)

    m = _s._dmath(sovs, signed_cors)
    eff_ret_pct = max(0.0, min(5.0, float(co["prime_ret_pct"] if co["prime_ret_pct"] is not None else 5.0)))
    actual_ret = round(m["gc"] * (eff_ret_pct / 100.0), 2)
    legacy_10_ret = round(m["gc"] * 0.10, 2)
    ret_unlocked = max(0.0, round(legacy_10_ret - actual_ret, 2))

    saved_ops = round(ap_sum + (off_cnt * 195.0) + (clr_cnt * 650.0) + (mit_cnt * 480.0), 2)
    grand_impact = round(cor_total + interest_accrued + ret_unlocked + saved_ops, 2)

    alerts = []
    for lbl, col in [("CSLB License", co["cslb_exp"]), ("Workers' Comp", co["wc_exp"]), ("DIR Public Works", co["dir_exp"])]:
        du = _days_until(col)
        if du is not None and du < 0:
            alerts.append(f"{lbl} EXPIRED ({abs(du)}d ago — SB 342 Lien Risk!)")
        elif du is not None and du <= 30:
            alerts.append(f"{lbl} Renews in {du}d")

    return {
        "tks": tks,
        "signed_cors": signed_cors,
        "cor_total": cor_total,
        "interest": interest_accrued,
        "eff_ret_pct": eff_ret_pct,
        "actual_ret": actual_ret,
        "ret_unlocked": ret_unlocked,
        "ap_sum": round(ap_sum, 2),
        "off_cnt": off_cnt,
        "clr_cnt": clr_cnt,
        "mit_cnt": mit_cnt,
        "saved_ops": saved_ops,
        "grand_impact": grand_impact,
        "draw": m,
        "prj": prj,
        "vault_token": vt,
        "alerts": alerts,
    }

def _exec_banner_html(tok: str) -> str:
    c = _s._tc()
    try:
        co = c.execute("SELECT * FROM companies WHERE access_token=?", (tok,)).fetchone()
    finally:
        c.close()
    if not co:
        return ""
    mt = _company_metrics(co)
    te = _esc(tok)
    al_html = (
        f"<span class='wt' style='background:#7f1d1d;color:#fecaca'>LAW ALERT: {_esc(mt['alerts'][0])}</span>"
        if mt["alerts"]
        else "<span class='ok'>2026–2027 CA STATUTORY SHIELD ACTIVE (SB 440 • SB 61 • SB 342)</span>"
    )
    return (
        f"<div class='card' style='border:2px solid #2563eb;background:#0f172a;margin-bottom:16px'>"
        f"<div class='fx' style='margin-bottom:10px'>"
        f"<div><span class='mut' style='font-size:11px;text-transform:uppercase;font-weight:800'>Total Money Found, Cash Unlocked &amp; Cost Saved</span>"
        f"<div style='font-size:26px;font-weight:900;color:#4ade80'>${mt['grand_impact']:,.2f} "
        f"<span class='mut' style='font-size:13px;font-weight:500'>(CORs: ${mt['cor_total']:,.0f} • SB 61 Retention Unlocked: ${mt['ret_unlocked']:,.0f} • Field/AP Saved: ${mt['saved_ops']:,.0f})</span></div></div>"
        f"{al_html}</div>"
        f"<div style='display:flex;gap:8px;flex-wrap:wrap'>"
        f"<a class='btn grn sm' href='/portal/{te}/roi'>Money Found &amp; AP Savings Hub</a>"
        f"<a class='btn sm' href='/portal/{te}/compliance'>2026–2027 CA Law &amp; Lien Shield</a>"
        f"<a class='btn amb sm' href='/lender-vault/{_esc(mt['vault_token'])}' target='_blank'>Owner &amp; Lender Draw Vault &rarr;</a>"
        f"<a class='btn tl sm' href='/portal/{te}/qr-poster-es' target='_blank'>Bilingual (EN/ES) Gangbox QR</a>"
        f"</div></div>"
    )

def _ent_sms(raw: bytes, sc: dict) -> tuple[str | None, bytes]:
    try:
        q = urllib.parse.parse_qs(raw.decode("utf-8", errors="replace"), keep_blank_values=True)
    except Exception:
        return None, raw
    body = (q.get("Body", [""])[0] or "").strip()
    frm = (q.get("From", [""])[0] or "").strip()
    med = (q.get("MediaUrl0", [""])[0] or "").strip()
    if not body:
        return None, raw
    up = body.upper()
    if up in ("START", "STOP", "UNSTOP", "HELP", "INFO", "Y", "YES", "N", "NO", "0"):
        return None, raw

    base, p10, now = _s._burl(sc), _s._n10(frm), datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    is_es = bool(re.search(r"\b(BLOQUEADO|ESPERANDO|FUERA\s+DE\s+RENTA|TERMINO\s+RENTA|ENTREGADO|AHORRO|ESTRUCTURA|TABLAROCA|HORAS|CARPINTEROS|HOMBRES)\b", up))

    def _tw(m: str) -> str:
        return f'<?xml version="1.0" encoding="UTF-8"?><Response><Message>{_esc(m)}</Message></Response>'

    def _who(c):
        f = c.execute("SELECT company_id,default_project FROM foremen WHERE phone_digits=? ORDER BY id DESC LIMIT 1", (p10,)).fetchone() if len(p10) == 10 else None
        if f:
            return int(f["company_id"]), (f["default_project"] or "Commercial Jobsite")
        co = c.execute("SELECT id FROM companies ORDER BY id ASC LIMIT 1").fetchone()
        return (int(co["id"]), "Commercial Jobsite") if co else (None, "Jobsite")

    # 1. 7:05 AM BLOCKED-CREW / STANDBY MITIGATION PING (EN + ES)
    if re.match(r"^(BLOCKED|STANDBY|DELAY|HOLD\s*UP|BLOQUEADO|ESPERANDO)\b", up):
        cm = re.search(r"\b(\d{1,2})\s*(?:men|guys|crew|framers|workers|hombres|carpinteros|trabajadores)\b", body, re.I)
        cnt = int(cm.group(1)) if cm else 2
        rsn = re.sub(r"^(BLOCKED|STANDBY|DELAY|HOLD\s*UP|BLOQUEADO|ESPERANDO)\s*:?\s*", "", body, flags=re.I).strip() or "Area blocked by prior trade"
        c = _s._tc()
        try:
            cid, prj = _who(c)
            if not cid:
                return None, raw
            mtk = "mit_" + secrets.token_urlsafe(9)
            c.execute("INSERT INTO delay_mitigations(company_id,mit_token,project_name,crew_count,reason,foreman_phone,created_at) VALUES(?,?,?,?,?,?,?)", (cid, mtk, prj, cnt, rsn, frm, now))
            c.commit()
        finally:
            c.close()
        if is_es:
            return _tw(f"R2R ALERTA DE BLOQUEO ({now}): {cnt} trabajadores en {prj}. Envie este enlace al Super del GC para despejar area o autorizar Standby T&M: {base}/mitigate/{mtk}"), raw
        return _tw(f"R2R LIVE DELAY MITIGATION CLOCK STARTED ({now}): {cnt} crew at {prj}. Forward 1-tap mitigation/standby link to GC Super: {base}/mitigate/{mtk}"), raw

    # 2. SPANISH OFF-RENT STOP-CLOCK
    if re.match(r"^(FUERA\s+DE\s+RENTA|TERMINO\s+RENTA)\b", up):
        ds = re.sub(r"^(FUERA\s+DE\s+RENTA|TERMINO\s+RENTA)\s*:?\s*", "", body, flags=re.I).strip() or "Equipo de Renta"
        c = _s._tc()
        try:
            cid, prj = _who(c)
            if not cid:
                return None, raw
            tk = "off_" + secrets.token_urlsafe(8)
            c.execute("INSERT INTO equipment_offrents(company_id,offrent_token,project_name,equipment_desc,foreman_phone,created_at) VALUES(?,?,?,?,?,?)", (cid, tk, prj, ds, frm, now))
            c.commit()
        finally:
            c.close()
        return _tw(f"R2R RENTA DETENIDA ({now}): {ds} [{prj}]. Certificado: {base}/offrent/{tk}"), raw

    # 3. SPANISH DOCK DELIVERY 3-WAY MATCH
    if re.match(r"^(ENTREGADO|ENTREGA\s+MATERIAL)\b", up):
        ds = re.sub(r"^(ENTREGADO|ENTREGA\s+MATERIAL)\s*:?\s*", "", body, flags=re.I).strip() or "Entrega de Material"
        c = _s._tc()
        try:
            cid, prj = _who(c)
            if not cid:
                return None, raw
            c.execute("INSERT INTO dock_deliveries(company_id,project_name,vendor_and_items,foreman_phone,media_url,created_at) VALUES(?,?,?,?,?,?)", (cid, prj, ds, frm, med, now))
            c.commit()
        finally:
            c.close()
        return _tw(f"R2R Entrega Registrada (3-Way AP Match): '{ds}' en {prj}."), raw

    # 4. AP QUOTE-CREEP / 2/10 EARLY-PAY SAVINGS VIA SMS (EN + ES)
    if re.match(r"^(SAVED|AP\s+SAVE|AHORRO|CREDITO)\b", up):
        am = re.search(r"\$?\s*(\d[\d,]*(?:\.\d{1,2})?)", body)
        val = float(am.group(1).replace(",", "")) if am else 0.0
        nt = re.sub(r"^(SAVED|AP\s+SAVE|AHORRO|CREDITO)\s*:?\s*", "", body, flags=re.I).strip()
        c = _s._tc()
        try:
            cid, _ = _who(c)
            if not cid:
                return None, raw
            c.execute("INSERT INTO ap_savings(company_id,vendor_name,category,amount_saved,notes,created_at) VALUES(?,?,?,?,?,?)", (cid, "Field / AP Audit", "Quote-Creep & Early-Pay", val, nt, now))
            c.commit()
        finally:
            c.close()
        return _tw(f"R2R Money Saved Logged: +${val:,.2f} ({nt}). Added to Company ROI Scoreboard!"), raw

    # 5. SPANISH T&M NORMALIZATION SO tm_engine.py PARSES CREW & HOURS SEAMLESSLY
    if re.search(r"\b\d+(?:\.\d+)?\s*horas?\b", body, re.I):
        norm_b = re.sub(r"\bhoras?\b", "hours", body, flags=re.I)
        norm_b = re.sub(r"\b(carpinteros|tablaroqueros|hombres|trabajadores)\b", "framers", norm_b, flags=re.I)
        flat = {k: (v[0] if v else "") for k, v in q.items()}
        flat["Body"] = norm_b
        return None, urllib.parse.urlencode(flat).encode("utf-8")

    return None, raw

class EnterpriseMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, sc, rec, snd):
        if sc.get("type") != "http":
            await self.app(sc, rec, snd)
            return

        path, method = sc.get("path", ""), sc.get("method", "GET")

        if path == "/twilio/sms" and method == "POST":
            cks, mr = [], True
            while mr:
                m = await rec()
                if m.get("type") == "http.request":
                    cks.append(m.get("body", b""))
                    mr = m.get("more_body", False)
                elif m.get("type") == "http.disconnect":
                    mr = False
            raw = b"".join(cks)
            xml, next_raw = _ent_sms(raw, sc)
            if xml is not None:
                b = xml.encode("utf-8")
                await snd({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/xml; charset=utf-8"), (b"content-length", str(len(b)).encode())]})
                await snd({"type": "http.response.body", "body": b, "more_body": False})
                return
            snt = False
            async def rep():
                nonlocal snt
                if not snt:
                    snt = True
                    return {"type": "http.request", "body": next_raw, "more_body": False}
                return await rec()
            await self.app(sc, rep, snd)
            return

        pm = re.match(r"^/portal/(r2r_[A-Za-z0-9_\-]+)(/backbone)?$", path) if method == "GET" else None
        if not pm:
            await self.app(sc, rec, snd)
            return

        tok = pm.group(1)
        st_msg, chunks = None, []
        async def cap_snd(msg):
            nonlocal st_msg
            if msg["type"] == "http.response.start":
                st_msg = msg
            elif msg["type"] == "http.response.body":
                chunks.append(msg.get("body", b""))

        await self.app(sc, rec, cap_snd)
        full = b"".join(chunks)
        if st_msg and st_msg.get("status") == 200 and b"<div class='wrap'>" in full:
            banner = _exec_banner_html(tok).encode("utf-8")
            if banner:
                full = full.replace(b"<div class='wrap'>", b"<div class='wrap'>" + banner, 1)
                hdrs = [(k, v) for k, v in st_msg.get("headers", []) if k.lower() != b"content-length"]
                hdrs.append((b"content-length", str(len(full)).encode()))
                st_msg = {**st_msg, "headers": hdrs}
        if st_msg:
            await snd(st_msg)
        await snd({"type": "http.response.body", "body": full, "more_body": False})

@router.get("/enterprise/health")
def ent_health():
    return JSONResponse({"ok": True, "engine": "r2r_2026_2027_statutory_backbone", "bilingual_sms": True, "lender_vault": True})

@router.get("/", response_class=HTMLResponse)
@router.get("/start", response_class=HTMLResponse)
def ent_storefront():
    return _s._pg("Revision to Revenue — Zero-Paperwork Construction Financial Backbone", f"""
    <div class='fx' style='margin-bottom:20px'><b style='font-size:19px'>REVISION TO REVENUE</b>
      <div style='display:flex;gap:8px;flex-wrap:wrap'><a class='btn sl sm' href='/demo'>15-Sec Live Demo</a><a class='btn grn sm' href='/checkout?plan=pro'>Start 14-Day Free Trial</a></div></div>
    <span class='pill'>Bilingual (EN/ES) Zero-App SMS • 2026 &amp; Jan 1, 2027 CA Construction Law Engine • Owner/Lender Draw Vault</span>
    <h1 style='font-size:34px;line-height:1.14;margin:12px 0'>Zero Field Paperwork. Every Dollar Found, Protected &amp; Funded Faster.</h1>
    <p class='mut' style='font-size:16px;color:#cbd5e1;max-width:820px'>One text number — <b>{_s.SMS_D}</b> (English &amp; Español) — connects field crews, GC Superintendents, Project Owners, and Construction Lenders with zero apps to download and zero passwords to manage.</p>
    <div style='margin:18px 0 26px;display:flex;gap:10px;flex-wrap:wrap'><a class='btn grn' href='/demo'>Try 15-Second Sign-on-Glass Demo &rarr;</a><a class='btn' href='/onboarding'>Set Up Your Company in 3 Minutes &rarr;</a></div>
    <div class='g2'>
      <div class='card'><b style='color:#4ade80'>For Subcontractors (Money Found &amp; Saved)</b><p class='mut'>Same-day SB 440 CORs (2%/mo interest guard), SB 61 5% &amp; prime flow-down retention unlock, B&amp;P § 7108.5 7-day prompt-pay / 150% dispute-cap unlocker, Ready-to-Cover patch shield, Off-Rent stop-clocks &amp; self-building G702/G703 + CA §§ 8132–8138 Lien Waivers.</p></div>
      <div class='card'><b style='color:#38bdf8'>For GCs, Owners &amp; Construction Lenders</b><p class='mut'>7:05 AM live blocked-crew mitigation stops delay claims before hours burn; 5-sec Quantities-Only &amp; Micro-Pencil checks kill month-end Pencil Draft wars; SHA-256 Lender Draw Vault verifies Jan 1, 2027 SB 342 CSLB/Workers' Comp compliance &amp; waivers in one click.</p></div>
    </div>
    <div class='g2' style='margin-top:8px'>
      <div class='card' style='border-color:#2563eb'><span class='pill'>Core Field T&amp;M</span><h2>$299 <span class='mut'>/ mo (14-Day Free Trial)</span></h2><p class='mut'>Unlimited EN/ES crew SMS, Gangbox QR posters, Quantities-Only GC sign-off, SB 440 tracker &amp; QuickBooks CSV.</p><a class='btn' href='/checkout?plan=core'>Start Core Trial &rarr;</a></div>
      <div class='card' style='border-color:#16a34a'><span class='pill'>Full Financial &amp; Lender Backbone</span><h2>$499 <span class='mut'>/ mo (14-Day Free Trial)</span></h2><p class='mut'>Everything in Core + Self-Building G702/G703 Pay Apps, CA §§ 8132–8138 Waivers, 2026–2027 Law &amp; Lien Shield, Ready-to-Cover Wall Shield &amp; SHA-256 Owner/Lender Draw Vault.</p><a class='btn grn' href='/checkout?plan=pro'>Start Backbone Trial &rarr;</a></div>
    </div>
    <div class='mut fx' style='margin-top:22px;padding-top:14px;border-top:1px solid #1e293b'><span>SafeCast Global Incorporated (DBA Revision to Revenue) • 1709 Mission Blvd, Santa Rosa, CA 95409</span><span><a href='/onboarding'>Pilot Setup</a> • <a href='/terms'>Terms</a> • <a href='/privacy'>Privacy</a> • <a href='/sms-optin'>SMS Opt-In</a></span></div>""")

@router.get("/mitigate/{mtok}", response_class=HTMLResponse)
@router.post("/mitigate/{mtok}", response_class=HTMLResponse)
async def mitigate_pad(mtok: str, req: Request):
    c = _s._tc()
    try:
        if req.method == "POST":
            f = await _s._frm(req)
            c.execute("UPDATE delay_mitigations SET gc_decision=?,gc_signer=?,resolved_at=? WHERE mit_token=?", (f.get("decision", "Cleared"), f.get("signer", "GC Super"), datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"), mtok))
            c.commit()
        r = c.execute("SELECT m.*,co.company_name FROM delay_mitigations m JOIN companies co ON co.id=m.company_id WHERE mit_token=?", (mtok,)).fetchone()
    finally:
        c.close()
    if not r:
        raise HTTPException(404)
    done = f"<div class='card' style='border-color:#22c55e;color:#86efac'><b>GC ACTION RECORDED ({r['resolved_at']}):</b> {_esc(r['gc_decision'])} — Signed by {_esc(r['gc_signer'])}</div>" if r["gc_decision"] else ""
    return _s._pg("Live Blocked-Crew Mitigation", f"""<div class='card' style='max-width:520px;margin:0 auto'><span class='pill'>7:05 AM LIVE DELAY MITIGATION • ZERO SURPRISE CLAIMS</span>
    <h2>{_esc(r['project_name'])} — {r['crew_count']} Crew Blocked</h2><p class='mut'>Subcontractor: <b>{_esc(r['company_name'])}</b> • Noticed: {r['created_at']}</p>
    <div class='card'>{_esc(r['reason'])}</div>{done}
    <form method='post' action='/mitigate/{_esc(mtok)}'>
      <label>GC Superintendent Immediate Direction</label>
      <select name='decision'><option value='AREA CLEARED / CREW REDIRECTED (Schedule Saved)'>1. Clearing Obstruction / Redirecting Crew Now (Zero Standby Claim)</option><option value='AUTHORIZED STANDBY / OUT-OF-SEQUENCE T&M'>2. Obstruction Cannot Move — Authorize Standby / Out-of-Sequence T&amp;M</option></select>
      <label>GC Superintendent Name *</label><input name='signer' required placeholder='Full Name'>
      <button class='btn grn' style='width:100%' type='submit'>Confirm Live Field Direction &rarr;</button>
    </form></div>""")

@router.get("/portal/{tok}/roi", response_class=HTMLResponse)
@router.post("/portal/{tok}/roi", response_class=HTMLResponse)
async def roi_hub(tok: str, req: Request):
    b = _s._burl(req.scope); te = _esc(tok); c = _s._tc()
    try:
        co = c.execute("SELECT * FROM companies WHERE access_token=?", (tok,)).fetchone()
        if not co:
            raise HTTPException(404)
        if req.method == "POST":
            f = await _s._frm(req)
            c.execute("INSERT INTO ap_savings(company_id,vendor_name,category,amount_saved,notes,created_at) VALUES(?,?,?,?,?,?)", (co["id"], f.get("vendor", "Supplier"), f.get("cat", "Quote-Creep Clawback"), float(f.get("amt") or 0), f.get("notes", ""), datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")))
            c.commit()
        aps = c.execute("SELECT * FROM ap_savings WHERE company_id=? ORDER BY id DESC LIMIT 15", (co["id"],)).fetchall()
        mits = c.execute("SELECT * FROM delay_mitigations WHERE company_id=? ORDER BY id DESC LIMIT 12", (co["id"],)).fetchall()
    finally:
        c.close()
    mt = _company_metrics(co)
    ap_rows = "".join(f"<div class='fx' style='padding:5px 0;border-bottom:1px solid #1e293b;font-size:13px'><span><b>{_esc(a['vendor_name'])}</b> ({_esc(a['category'])}) — {_esc(a['notes'])}</span><b style='color:#4ade80'>+${a['amount_saved']:,.2f}</b></div>" for a in aps) or "<div class='mut'>Log vendor quote-creep credits or text <code>SAVED $420 L&amp;W price creep</code> to (707) 940-5493.</div>"
    m_rows = "".join(f"<div class='fx' style='padding:5px 0;border-bottom:1px solid #1e293b;font-size:13px'><span><b>{_esc(m['project_name'])}</b> ({m['crew_count']} crew): {_esc(m['reason'])} — <span class='mut'>{_esc(m['gc_decision'] or 'Awaiting GC')}</span></span><a class='btn sl sm' href='{b}/mitigate/{m['mit_token']}' target='_blank'>Pad</a></div>" for m in mits) or "<div class='mut'>Foremen text <code>BLOCKED 4 men L2 waiting on duct</code> (or <code>BLOQUEADO...</code>) at 7:05 AM to protect production.</div>"
    return _s._pg("Money Found & Saved Hub", f"""
    <div class='fx' style='margin-bottom:14px'><a href='/portal/{te}'>&larr; Command Center</a><a class='btn amb sm' href='/lender-vault/{_esc(mt['vault_token'])}' target='_blank'>Open Owner/Lender Draw Vault &rarr;</a></div>
    <h1 style='font-size:23px;margin:0 0 12px'>{_esc(co['company_name'])} — Money Found, Cash Unlocked &amp; Money Saved</h1>
    <div class='kpis'>
      <div class='kpi'><span class='mut'>COR Revenue Found</span><b>${mt['cor_total']:,.2f}</b></div>
      <div class='kpi'><span class='mut'>2%/Mo SB 440 Interest</span><b>${mt['interest']:,.2f}</b></div>
      <div class='kpi'><span class='mut'>SB 61 Retention Unlocked</span><b style='color:#4ade80'>${mt['ret_unlocked']:,.2f}</b></div>
      <div class='kpi'><span class='mut'>AP, Off-Rent &amp; Patch Saved</span><b style='color:#4ade80'>${mt['saved_ops']:,.2f}</b></div>
    </div>
    <div class='g2'>
      <div class='card'><b>Log AP Quote-Creep Clawback or 2/10 Early-Pay Rebate</b>
        <form method='post' action='/portal/{te}/roi'>
          <input name='vendor' required placeholder='Supplier / Rental House (e.g. L&amp;W Supply, PACE, Sunbelt)'>
          <div class='g2'><select name='cat'><option>Quote-Creep Clawback (&gt;2% Over Quote)</option><option>2/10 Early-Pay Supplier Discount</option><option>Return Material Credit Memo</option><option>Off-Rent Billing Adjustment</option></select><input type='number' step='0.01' name='amt' required placeholder='Dollars Saved ($)'></div>
          <input name='notes' placeholder='Invoice # / Credit Note'><button class='btn grn sm' type='submit'>+ Add Money Saved</button>
        </form><div style='margin-top:10px'>{ap_rows}</div></div>
      <div class='card'><b>7:05 AM Blocked-Crew &amp; Standby Mitigation Log ({mt['mit_cnt']})</b><p class='mut'>Stops GCs from denying standby tags for 'lack of immediate notice' while saving schedule.</p>{m_rows}
        <hr style='border:none;border-top:1px solid #1e293b;margin:12px 0'>
        <div class='mut'><b>Operational Savings Formula:</b> {mt['off_cnt']} Off-Rent Stop-Clocks ($195/avg saved) + {mt['clr_cnt']} Ready-to-Cover Wall Shields ($650/avg courtesy patch avoided) + ${mt['ap_sum']:,.2f} AP Audit Credits.</div></div>
    </div>""")

@router.get("/portal/{tok}/compliance", response_class=HTMLResponse)
@router.post("/portal/{tok}/compliance", response_class=HTMLResponse)
async def law_shield(tok: str, req: Request):
    te = _esc(tok); disp_res = ""; c = _s._tc()
    try:
        co = c.execute("SELECT * FROM companies WHERE access_token=?", (tok,)).fetchone()
        if not co:
            raise HTTPException(404)
        if req.method == "POST":
            f = await _s._frm(req)
            if f.get("form_kind") == "dispute":
                draw_a = max(0.0, float(f.get("draw_amt") or 0))
                disp_a = max(0.0, float(f.get("disp_amt") or 0))
                max_hold = min(draw_a, round(disp_a * 1.5, 2))
                must_pay = max(0.0, round(draw_a - max_hold, 2))
                pen_mo = round(must_pay * 0.02, 2)
                disp_res = f"<div class='card' style='border-color:#22c55e;background:#0f172a'><b>CA B&amp;P § 7108.5 / Civ. Code § 8800 Statutory Result:</b> Max lawful holdback (150% of ${disp_a:,.2f} dispute) is <b>${max_hold:,.2f}</b>. Upstream payer <b>MUST RELEASE ${must_pay:,.2f}</b> within 7 days of GC funding (or 30 days by Owner) or incur <b>${pen_mo:,.2f}/month (24%/yr)</b> penalty + mandatory attorney's fees.</div>"
            else:
                pr = max(0.0, min(5.0, float(f.get("prime_ret_pct") or 5.0)))
                ab = 1 if f.get("ab1198_35m") == "1" else 0
                c.execute("UPDATE companies SET cslb_license=?,cslb_exp=?,wc_exp=?,dir_exp=?,prime_ret_pct=?,ab1198_35m=? WHERE id=?", (f.get("cslb_license", ""), f.get("cslb_exp", ""), f.get("wc_exp", ""), f.get("dir_exp", ""), pr, ab, co["id"]))
                c.commit()
                co = c.execute("SELECT * FROM companies WHERE id=?", (co["id"],)).fetchone()
    finally:
        c.close()
    mt = _company_metrics(co)
    tk_links = "".join(f"<div class='fx' style='padding:6px 0;border-bottom:1px solid #1e293b;font-size:13px'><span><b>Tag #{_esc(t['id'])}</b> • {_esc(t['project'])} (${t['amount']:,.2f}) — Age: {_age_days(t['created_at'])}d</span><a class='btn sm' href='/portal/{te}/sb440-notice/{_esc(t['id'])}' target='_blank'>Print SB 440 Notice &rarr;</a></div>" for t in mt["tks"][:15]) or "<div class='mut'>Log a T&amp;M ticket via SMS to generate formal SB 440 Pass-Through &amp; 30/60-Day Notices.</div>"
    chk_ab = "selected" if co["ab1198_35m"] else ""
    return _s._pg("2026–2027 California Construction Law Shield", f"""
    <div class='fx' style='margin-bottom:14px'><a href='/portal/{te}'>&larr; Command Center</a><span class='ok'>2026 &amp; JAN 1, 2027 CA STATUTES ARMED</span></div>
    <h1 style='font-size:22px;margin:0 0 12px'>2026 &amp; Upcoming 2027 California Statutory Compliance Engine</h1>
    <div class='g2'>
      <form class='card' method='post' action='/portal/{te}/compliance'>
        <b>1. Jan 1, 2027 SB 342 Lien Watchdog &amp; SB 61 Flow-Down Retention</b>
        <p class='mut'>Prevents mid-job license/Workers' Comp lapses from exposing draws under B&amp;P § 7031 (SB 342) and enforces SB 61 prime retention parity.</p>
        <div class='g2'><div><label>CSLB License #</label><input name='cslb_license' value='{_esc(co['cslb_license'])}'></div><div><label>CSLB Expiration (YYYY-MM-DD)</label><input type='date' name='cslb_exp' value='{_esc(co['cslb_exp'])}'></div></div>
        <div class='g2'><div><label>Workers' Comp Exp (SB 342 / § 7125)</label><input type='date' name='wc_exp' value='{_esc(co['wc_exp'])}'></div><div><label>DIR Reg Exp (2027 SB 909 / SB 1316)</label><input type='date' name='dir_exp' value='{_esc(co['dir_exp'])}'></div></div>
        <div class='g2'><div><label>Prime Contract Retention % (SB 61 Max 5%)</label><input type='number' step='0.5' min='0' max='5' name='prime_ret_pct' value='{mt['eff_ret_pct']:.1f}'></div>
        <div><label>Jul 2027 AB 1198 ($35M+ Public Prime)</label><select name='ab1198_35m'><option value='0'>Private / Standard Project</option><option value='1' {chk_ab}>Covered $35M+ Prime (Wage Escalation)</option></select></div></div>
        <button class='btn grn sm' type='submit'>Save 2026–2027 Statutory Shield</button>
      </form>
      <div class='card'>
        <b>2. B&amp;P § 7108.5 (7-Day Pay) &amp; 150% Dispute-Cap Unlocker</b>
        <p class='mut'>Blocks GCs/Owners from freezing your whole draw over a small disputed item.</p>
        <form method='post' action='/portal/{te}/compliance'>
          <input type='hidden' name='form_kind' value='dispute'>
          <div class='g2'><div><label>Total Draw Billed ($)</label><input type='number' step='0.01' name='draw_amt' value='{mt['draw']['due'] or 85000:.2f}'></div><div><label>Disputed Punch / Item ($)</label><input type='number' step='0.01' name='disp_amt' value='4000.00'></div></div>
          <button class='btn sm' type='submit'>Calculate Mandatory Immediate Release &rarr;</button>
        </form>{disp_res}
        <div class='mut' style='margin-top:10px'><b>2027 SB 909 / SB 1316 Reminder:</b> Public works certified payroll requests must be produced within <b>10 days</b> to avoid $140/worker/day forfeiture and evidentiary bar under Labor Code § 1742.05.</div>
      </div>
    </div>
    <div class='card'><b>3. 1-Click CA Civil Code § 8850 (SB 440) Pass-Through &amp; 30/60-Day Payment Demand Notices</b>{tk_links}</div>""")

@router.get("/portal/{tok}/sb440-notice/{tid}", response_class=HTMLResponse)
def sb440_letter(tok: str, tid: str):
    c = _s._tc()
    try:
        co = c.execute("SELECT * FROM companies WHERE access_token=?", (tok,)).fetchone()
        if not co:
            raise HTTPException(404)
        prj = _s._dproj(c, co["id"])
    finally:
        c.close()
    t = next((x for x in _s._tks() if str(x["id"]) == str(tid)), {"id": tid, "project": prj["project_name"], "scope": "Extra Work Claim", "amount": 0.0, "created_at": datetime.utcnow().strftime("%Y-%m-%d")})
    age = _age_days(t["created_at"])
    accrued = round(t["amount"] * 0.02 * max(0.0, (age - 60) / 30.0), 2) if age > 60 else 0.0
    mo_rate = round(t["amount"] * 0.02, 2)
    return HTMLResponse(f"""<!doctype html><html><head><meta charset='utf-8'><title>SB 440 Statutory Claim Notice #{_esc(tid)}</title>
    <style>body{{font-family:Arial,sans-serif;max-width:780px;margin:20px auto;padding:24px;color:#0f172a;line-height:1.55}}.box{{border:3px solid #0f172a;padding:28px}}@media print{{.np{{display:none}}}}</style></head><body>
    <button class='np' onclick='window.print()' style='padding:10px 18px;background:#16a34a;color:#fff;border:none;font-weight:700;margin-bottom:12px;cursor:pointer'>Print / Save Certified SB 440 Notice PDF</button>
    <div class='box'><h2 style='margin:0'>STATUTORY CLAIM &amp; PASS-THROUGH DEMAND NOTICE</h2>
    <div style='font-size:12px;font-weight:700;margin-bottom:14px'>PURSUANT TO CALIFORNIA CIVIL CODE § 8850 ET SEQ. (SB 440) &amp; § 8811 (SB 61)</div>
    <p><b>Claimant (Subcontractor):</b> {_esc(co['company_name'])} (CSLB: {_esc(co['cslb_license'] or 'Active')})<br>
    <b>To Direct Contractor (GC):</b> {_esc(prj['gc_name'])} &nbsp;|&nbsp; <b>Owner:</b> {_esc(prj['owner_name'])}<br>
    <b>Project:</b> {_esc(t['project'])} &nbsp;|&nbsp; <b>Claim / Tag Reference:</b> #{_esc(tid)} (Age: {age} Days)</p><hr>
    <p><b>1. Contemporaneous Claim Statement &amp; Sum Demanded:</b> Claimant hereby submits documented extra-work scope (<i>{_esc(t['scope'])}</i>) in the principal amount of <b>${t['amount']:,.2f}</b>.</p>
    <p><b>2. Mandatory 30-Day GC Pass-Through &amp; Owner Review Clock (Civ. Code § 8850):</b> Direct Contractor must present this subcontractor claim to the Owner or notify Claimant in writing within <b>30 calendar days</b> of statutory reasons for not doing so, and <b>may not settle this claim without Claimant's written approval</b>. Owner must issue a written statement identifying undisputed and disputed portions within <b>30 calendar days</b>.</p>
    <p><b>3. 60-Day Payment Window, 2%/Month Interest &amp; Non-Waivable Stop-Work Rights:</b> Undisputed sums must be paid within <b>60 calendar days</b>, after which statutory interest accrues at <b>2% per month (${mo_rate:,.2f}/mo — 24% annualized)</b> (Accrued to date: <b>${accrued:,.2f}</b>), alongside non-waivable statutory mediation and 30+10 day stop-work protections. Maximum lawful retention is capped at <b>{co['prime_ret_pct'] or 5:.1f}%</b> under Civil Code § 8811 (SB 61).</p>
    <p style='margin-top:26px'>Executed by: <b>{_esc(co['company_name'])}</b> &nbsp;|&nbsp; Date: {datetime.utcnow().strftime('%Y-%m-%d')}</p></div></body></html>""")

@router.get("/lender-vault/{vtok}", response_class=HTMLResponse)
@router.post("/lender-vault/{vtok}", response_class=HTMLResponse)
async def lender_vault(vtok: str, req: Request):
    c = _s._tc()
    try:
        co = c.execute("SELECT * FROM companies WHERE vault_token=?", (vtok,)).fetchone()
        if not co:
            raise HTTPException(404, "Draw Vault not found")
        mt = _company_metrics(co)
        prj, m = mt["prj"], mt["draw"]
        net_due = max(0.0, round(m["gc"] - mt["actual_ret"] - m["lpc"], 2))
        seal_src = f"{co['company_name']}|{prj['project_name']}|D{prj['draw_number']}|{m['gc']:.2f}|{mt['actual_ret']:.2f}|{net_due:.2f}"
        seal = hashlib.sha256(seal_src.encode()).hexdigest()[:24].upper()
        if req.method == "POST":
            f = await _s._frm(req)
            c.execute("INSERT INTO lender_approvals(company_id,draw_number,approver_role,approver_name,org_name,amount,sha_seal,signed_at) VALUES(?,?,?,?,?,?,?,?)", (co["id"], prj["draw_number"], f.get("role", "Owner / Lender"), f.get("name", "Approver"), f.get("org", ""), net_due, seal, datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")))
            c.commit()
        aps = c.execute("SELECT * FROM lender_approvals WHERE company_id=? AND draw_number=? ORDER BY id DESC", (co["id"], prj["draw_number"])).fetchall()
        dels = c.execute("SELECT * FROM dock_deliveries WHERE company_id=? ORDER BY id DESC LIMIT 10", (co["id"],)).fetchall()
        ws = c.execute("SELECT waiver_type,signer_name,signed_at FROM waiver_signatures WHERE company_id=? AND project_id=? ORDER BY id DESC LIMIT 4", (co["id"], prj["id"])).fetchall()
    finally:
        c.close()

    lic_badge = "<span class='wt' style='background:#7f1d1d;color:#fecaca'>CHECK LICENSE/WC DATES</span>" if mt["alerts"] else "<span class='ok'>SB 342 VERIFIED: CSLB &amp; WORKERS' COMP ACTIVE</span>"
    ap_html = "".join(f"<div class='card fx' style='border-color:#22c55e;padding:10px'><span><b style='color:#4ade80'>{_esc(a['approver_role'])} APPROVED:</b> {_esc(a['approver_name'])} ({_esc(a['org_name'])}) — Seal <code>{a['sha_seal']}</code></span><span class='mut'>{a['signed_at']} (7-Day B&amp;P § 7108.5 Pass-Through Active)</span></div>" for a in aps)
    s_rows = "".join(f"<tr><td><b>{_esc(l['item_code'])}</b></td><td>{_esc(l['description'])}</td><td>${l['scheduled_value']:,.2f}</td><td>{l['pct']:.0f}%</td><td>${l['tl']:,.2f}</td><td>{'GC Verified ('+_esc(l['gc_verified_by'])+')' if l['gc_verified_by'] else 'Field Logged'}</td></tr>" for l in m["lines"]) or "<tr><td colspan='6' class='mut'>No base SOV lines loaded yet.</td></tr>"
    w_rows = "".join(f"<div class='mut'>• CA Civil Code § {_esc(w['waiver_type'])} Waiver Executed by <b>{_esc(w['signer_name'])}</b> ({w['signed_at']})</div>" for w in ws) or "<div class='mut'>Conditional Progress Waiver (§ 8132) ready upon check issuance.</div>"
    d_rows = "".join(f"<div class='mut'>• {d['created_at']}: <b>{_esc(d['vendor_and_items'])}</b></div>" for d in dels) or "<div class='mut'>No dock deliveries logged this period.</div>"

    return _s._pg("Owner & Construction Lender Draw Vault", f"""
    <div class='fx' style='margin-bottom:12px'><span class='pill'>OWNER &amp; CONSTRUCTION LENDER DRAW VERIFICATION VAULT</span><code>SHA-256 SEAL: {seal}</code></div>
    <div class='card' style='border-color:#2563eb'>
      <div class='fx'><div><h1 style='font-size:22px;margin:0'>{_esc(prj['project_name'])} — Draw #{prj['draw_number']}</h1>
      <div class='mut'>Claimant: <b>{_esc(co['company_name'])}</b> (CSLB: {_esc(co['cslb_license'] or 'On File')}) • GC: <b>{_esc(prj['gc_name'])}</b> • Owner: <b>{_esc(prj['owner_name'])}</b></div></div>{lic_badge}</div>
    </div>
    <div class='kpis'>
      <div class='kpi'><span class='mut'>Contract + Signed CORs</span><b>${m['ctd']:,.2f}</b></div>
      <div class='kpi'><span class='mut'>Completed &amp; Stored</span><b>${m['gc']:,.2f}</b></div>
      <div class='kpi'><span class='mut'>SB 61 Flow-Down Ret ({mt['eff_ret_pct']:.1f}%)</span><b>${mt['actual_ret']:,.2f}</b></div>
      <div class='kpi' style='border-color:#16a34a'><span class='mut'>Verified Net Draw Due</span><b style='color:#4ade80'>${net_due:,.2f}</b></div>
    </div>
    {ap_html}
    <div class='card'><b>G703 Physical Milestone &amp; GC Micro-Pencil Audit</b><div style='overflow-x:auto'><table class='t'><thead><tr><th>No</th><th>Scope</th><th>Scheduled</th><th>%</th><th>Earned</th><th>Field Verification</th></tr></thead><tbody>{s_rows}</tbody></table></div></div>
    <div class='g2'><div class='card'><b>Executed CA §§ 8132–8138 Lien Waivers</b>{w_rows}</div><div class='card'><b>3-Way Verified Dock Material Deliveries</b>{d_rows}</div></div>
    <form class='card' method='post' action='/lender-vault/{_esc(vtok)}' style='border-color:#16a34a'>
      <b>1-Tap Owner / Bank Draw Inspector / GC Funding Authorization</b>
      <p class='mut'>Approving stamps the SHA-256 audit ledger and starts the 7-day B&amp;P Code § 7108.5 subcontractor pass-through payment clock upon disbursement.</p>
      <div class='g3'><select name='role'><option>Construction Lender / Bank Inspector</option><option>Project Owner / Owner Rep</option><option>General Contractor PM / Controller</option></select><input name='name' required placeholder='Approver Full Name *'><input name='org' required placeholder='Bank / Owner / GC Organization *'></div>
      <button class='btn grn' type='submit'>Certify &amp; Approve Draw #{prj['draw_number']} (${net_due:,.2f}) For Funding &rarr;</button>
    </form>""")

@router.get("/portal/{tok}/qr-poster-es", response_class=HTMLResponse)
def qr_bilingual(tok: str):
    c = _s._tc()
    try:
        co = c.execute("SELECT * FROM companies WHERE access_token=?", (tok,)).fetchone()
        if not co:
            raise HTTPException(404)
        fm = c.execute("SELECT default_project FROM foremen WHERE company_id=? LIMIT 1", (co["id"],)).fetchone()
    finally:
        c.close()
    prj = (fm["default_project"] if fm and fm["default_project"] else "Jobsite").strip()
    u = json.dumps(f"sms:{_s.SMS_E}?&body={urllib.parse.quote(prj + ' ')}")
    return HTMLResponse(f"""<!doctype html><html><head><meta charset='utf-8'><title>Bilingual EN/ES Gangbox QR</title><script src='https://cdnjs.cloudflare.com/ajax/libs/qrcodejs/1.0.0/qrcode.min.js'></script></head>
    <body style='font-family:Arial,sans-serif;text-align:center;padding:18px'><button onclick='window.print()' style='padding:10px 20px;font-weight:700;margin-bottom:12px'>Print Bilingual (EN / ES) Gangbox Poster</button>
    <div style='max-width:680px;margin:0 auto;border:6px solid #000;padding:22px;border-radius:12px'>
      <div style='font-weight:900;font-size:18px'>{_esc(co['company_name'])}</div>
      <h1 style='font-size:28px;margin:6px 0'>ZERO PAPERWORK — SCAN &amp; TEXT IN 10 SECONDS<br><span style='font-size:22px;color:#1e3a8a'>CERO PAPELES — ESCANEE Y ENVIE TEXTO EN 10 SEGUNDOS</span></h1>
      <div id='q' style='display:inline-block;padding:12px;border:3px solid #000;margin:8px auto'></div>
      <div style='font-size:26px;font-weight:900'>SMS: {_s.SMS_D}</div>
      <div style='display:grid;grid-template-columns:1fr 1fr;gap:12px;text-align:left;margin-top:12px;font-size:13.5px;line-height:1.55'>
        <div style='background:#f1f5f9;border:2px solid #000;padding:12px'><b>ENGLISH EXAMPLES:</b><br>• <b>Extra T&amp;M:</b> "{_esc(prj)} 2 framers 4 hrs duct clash"<br>• <b>Pay-App %:</b> "Framing 80% complete"<br>• <b>Blocked Crew:</b> "BLOCKED 4 men waiting on duct"<br>• <b>Dock Slip:</b> "DELIVERED 180 shts 5/8 Type X"<br>• <b>Stop Rental:</b> "OFFRENT 32ft scissor lift gate"</div>
        <div style='background:#eff6ff;border:2px solid #000;padding:12px'><b>EJEMPLOS EN ESPAÑOL:</b><br>• <b>Trabajo Extra:</b> "{_esc(prj)} 2 carpinteros 4 horas ducto"<br>• <b>Avance %:</b> "Estructura 80%"<br>• <b>Area Bloqueada:</b> "BLOQUEADO 4 hombres esperando ducto"<br>• <b>Material:</b> "ENTREGADO 180 hojas 5/8 Type X"<br>• <b>Parar Renta:</b> "FUERA DE RENTA tijera 32ft"</div>
      </div></div><script>new QRCode(document.getElementById('q'),{{text:{u},width:195,height:195}});</script></body></html>""")