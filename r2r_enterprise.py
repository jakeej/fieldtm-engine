from __future__ import annotations
import hashlib, html, inspect, json, os, re, secrets, sqlite3, urllib.parse
from datetime import datetime
from pathlib import Path
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
import r2r_suite as _s

router = APIRouter()
APP_DIR = Path(__file__).resolve().parent
PERSIST_DIR = Path("/var/data") if Path("/var/data").exists() else APP_DIR

_raw_tc = getattr(_s, "_tconn", None) or getattr(_s, "_tc", None)
_raw_pg = getattr(_s, "_page", None) or getattr(_s, "_pg", None)
_raw_tks = getattr(_s, "_all_tickets", None) or getattr(_s, "_tks", None)
_bkup = getattr(_s, "backup_dbs", lambda: None)
SMS_D = getattr(_s, "SMS_DISP", None) or getattr(_s, "SMS_D", "(707) 940-5493")
SMS_E = getattr(_s, "SMS_E164", None) or getattr(_s, "SMS_E", "+17079405493")
PRICE_RE = re.compile(r"\$\s?\d[\d,]*(?:\.\d{2})?")
FX = "display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px"

EXTRA_CSS = "<style>.g3{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px}.btn.amb{background:#d97706;color:#fff}.btn.tl{background:#0d9488;color:#fff}canvas.pad{background:#fff;border:2px solid #475569;border-radius:8px;width:100%;max-width:440px;height:145px;touch-action:none;cursor:crosshair}</style>"
PAD_JS = "<script>window.initPad=window.initPad||function(cid,hid){const c=document.getElementById(cid),h=document.getElementById(hid);if(!c)return{clear:()=>{},cap:()=>true};const x=c.getContext('2d');let d=false,ink=false;x.strokeStyle='#0f172a';x.lineWidth=2.5;x.lineCap='round';const pt=e=>{const r=c.getBoundingClientRect(),t=e.touches?e.touches[0]:e;return[(t.clientX-r.left)*(c.width/r.width),(t.clientY-r.top)*(c.height/r.height)]};const st=e=>{d=true;ink=true;const[px,py]=pt(e);x.beginPath();x.moveTo(px,py);e.preventDefault()};const mv=e=>{if(!d)return;const[px,py]=pt(e);x.lineTo(px,py);x.stroke();e.preventDefault()};const en=()=>{d=false};c.addEventListener('mousedown',st);c.addEventListener('mousemove',mv);window.addEventListener('mouseup',en);c.addEventListener('touchstart',st,{passive:false});c.addEventListener('touchmove',mv,{passive:false});window.addEventListener('touchend',en);return{clear:()=>{x.clearRect(0,0,c.width,c.height);ink=false;if(h)h.value=''},cap:()=>{if(h)h.value=ink?c.toDataURL('image/png'):'ACK_NO_INK';return true}}};</script>"

def _esc(v) -> str:
    return html.escape(str(v or ""))

def _n10(ph) -> str:
    return re.sub(r"\D", "", str(ph or ""))[-10:]

def _pslug(s: str) -> str:
    fn = getattr(_s, "_pslug", None) or getattr(_s, "_slug", None)
    return fn(s) if fn else (re.sub(r"[^a-z0-9]+", "-", str(s or "project").lower()).strip("-") or "project")

def _burl(sc: dict) -> str:
    env_b = (os.getenv("BASE_URL") or "").strip().rstrip("/")
    if env_b:
        return env_b
    hdrs = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in sc.get("headers", [])}
    host = hdrs.get("host", "fieldtm-engine.onrender.com")
    proto = hdrs.get("x-forwarded-proto", sc.get("scheme", "https"))
    return f"{proto}://{host}"

async def _frm(req: Request) -> dict[str, str]:
    raw = (await req.body()).decode("utf-8", errors="replace")
    q = urllib.parse.parse_qs(raw, keep_blank_values=True)
    return {k: (v[0] if v else "").strip() for k, v in q.items()}

def _tc() -> sqlite3.Connection:
    if _raw_tc:
        return _raw_tc()
    c = sqlite3.connect(str(PERSIST_DIR / "r2r_tenants.db"))
    c.row_factory = sqlite3.Row
    return c

def _pg(title: str, body: str, pad: bool = False):
    pre = EXTRA_CSS + (PAD_JS if pad else "")
    if _raw_pg:
        try:
            if pad and len(inspect.signature(_raw_pg).parameters) >= 3:
                return _raw_pg(title, pre + body, True)
        except Exception:
            pass
        return _raw_pg(title, pre + body)
    return HTMLResponse(f"<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>{_esc(title)}</title></head><body style='background:#0b1120;color:#f8fafc;font-family:system-ui,sans-serif;padding:18px'><div class='wrap' style='max-width:1020px;margin:0 auto'>{pre}{body}</div></body></html>")

def _tks() -> list[dict]:
    if not _raw_tks:
        return []
    try:
        out = []
        for x in _raw_tks():
            d = dict(x) if not isinstance(x, dict) else x
            out.append({
                "id": d.get("id", ""),
                "p10": d.get("p10") or _n10(d.get("phone", "")),
                "project": d.get("project") or d.get("project_name") or "Commercial Project",
                "scope": d.get("scope") or d.get("description") or "Field Extra Work",
                "amount": float(d.get("amount") or d.get("total") or 0.0),
                "is_signed": bool(d.get("is_signed") or d.get("signed")),
                "created_at": str(d.get("created_at") or ""),
            })
        return out
    except Exception:
        return []

def _tcols(c: sqlite3.Connection, tbl: str) -> set[str]:
    return {r[1] for r in c.execute(f"PRAGMA table_info({tbl})").fetchall()}

def _epd_tag(desc: str) -> str:
    u = (desc or "").upper()
    if any(w in u for w in ("GYP", "TYPE X", "BOARD", "DRYWALL", "TABLAROCA")):
        return "CalGreen / Buy-Clean Type-III EPD: Gypsum (GA-EPD-2026) + Low-VOC Verified"
    if any(w in u for w in ("STUD", "TRACK", "STEEL", "METAL", "FRAM")):
        return "CalGreen / Buy-Clean Recycled Cold-Formed Steel Mill EPD Verified"
    if any(w in u for w in ("DUCT", "PIPE", "COPPER", "CONDUIT", "WIRE", "SWITCH")):
        return "MEP UL / CalGreen Low-Embodied-Carbon Assembly Logged"
    return "CalGreen / C-PACE Regional Haul (<100 Mi) & VOC Material Custody Verified"

def _diplomat(txt: str) -> str:
    s = PRICE_RE.sub("[Priced Separately to PM]", txt or "")
    for pat, rep in [
        (r"\b(screwed\s+up|messed\s+up|botched|bad\s+drawing|wrong\s+plan)\b", "field layout coordination variance"),
        (r"\b(gc\s+fault|architect\s+error|engineer\s+mistake)\b", "on-site design/trade coordination"),
    ]:
        s = re.sub(pat, rep, s, flags=re.I)
    return s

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
    c = _tc()
    try:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS delay_mitigations(id INTEGER PRIMARY KEY AUTOINCREMENT,company_id INTEGER,mit_token TEXT UNIQUE,project_name TEXT,crew_count INTEGER DEFAULT 2,reason TEXT,foreman_phone TEXT DEFAULT '',gc_decision TEXT DEFAULT '',gc_signer TEXT DEFAULT '',created_at TEXT,resolved_at TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS ap_savings(id INTEGER PRIMARY KEY AUTOINCREMENT,company_id INTEGER,vendor_name TEXT,category TEXT,amount_saved REAL DEFAULT 0,notes TEXT DEFAULT '',created_at TEXT);
        CREATE TABLE IF NOT EXISTS lender_approvals(id INTEGER PRIMARY KEY AUTOINCREMENT,company_id INTEGER,draw_number INTEGER,approver_role TEXT,approver_name TEXT,org_name TEXT DEFAULT '',amount REAL DEFAULT 0,sha_seal TEXT,signed_at TEXT);
        CREATE TABLE IF NOT EXISTS prelim_notices(id INTEGER PRIMARY KEY AUTOINCREMENT,company_id INTEGER,supplier_name TEXT,prelim_amount REAL DEFAULT 0,waiver_status TEXT DEFAULT '§ 8134 Unconditional Exchanged',payment_rail TEXT DEFAULT 'Same-Day ACH (2/10 Early-Pay)',created_at TEXT);
        CREATE TABLE IF NOT EXISTS daily_logs(id INTEGER PRIMARY KEY AUTOINCREMENT,company_id INTEGER,project_name TEXT,crew_summary TEXT,foreman_phone TEXT DEFAULT '',log_date TEXT,created_at TEXT);
        CREATE TABLE IF NOT EXISTS stored_bailments(id INTEGER PRIMARY KEY AUTOINCREMENT,company_id INTEGER,bail_token TEXT UNIQUE,project_name TEXT,item_desc TEXT,declared_value REAL DEFAULT 0,storage_loc TEXT DEFAULT 'Segregated Jobsite / Yard Bay',media_url TEXT DEFAULT '',gc_verified_by TEXT DEFAULT '',created_at TEXT);
        CREATE TABLE IF NOT EXISTS closeout_items(id INTEGER PRIMARY KEY AUTOINCREMENT,company_id INTEGER,project_name TEXT,item_kind TEXT,description TEXT,receiver_name TEXT DEFAULT 'Project Facilities / GC',created_at TEXT);
        """)
        c_cols = _tcols(c, "companies")
        for col, cdef in [
            ("cslb_exp", "TEXT DEFAULT ''"), ("wc_exp", "TEXT DEFAULT ''"), ("dir_exp", "TEXT DEFAULT ''"),
            ("coi_exp", "TEXT DEFAULT ''"), ("city_lic_exp", "TEXT DEFAULT ''"),
            ("prime_ret_pct", "REAL DEFAULT 5.0"), ("vault_token", "TEXT DEFAULT ''"),
            ("ab1198_35m", "INTEGER DEFAULT 0"), ("cba_union_mode", "INTEGER DEFAULT 1"), ("procore_email", "TEXT DEFAULT ''"),
        ]:
            if col not in c_cols:
                c.execute(f"ALTER TABLE companies ADD COLUMN {col} {cdef}")
        q_cols = _tcols(c, "qty_verifications")
        if q_cols:
            for col, cdef in [("verify_mode", "TEXT DEFAULT 'full'"), ("verified_qty", "TEXT DEFAULT ''"), ("gc_note", "TEXT DEFAULT ''")]:
                if col not in q_cols:
                    c.execute(f"ALTER TABLE qty_verifications ADD COLUMN {col} {cdef}")
        cl_cols = _tcols(c, "clearances")
        if cl_cols and "xray_photo_url" not in cl_cols:
            c.execute("ALTER TABLE clearances ADD COLUMN xray_photo_url TEXT DEFAULT ''")
        c.commit()
    finally:
        c.close()

def _get_proj(c: sqlite3.Connection, cid: int) -> dict:
    dp = getattr(_s, "_def_proj", None) or getattr(_s, "_dproj", None)
    if dp:
        try:
            d = dict(dp(c, cid))
            return {
                "id": d.get("id", 1),
                "project_name": d.get("project_name") or d.get("name") or "Commercial Project",
                "gc_name": d.get("gc_name") or d.get("gc") or "General Contractor",
                "owner_name": d.get("owner_name") or d.get("owner") or "Project Owner",
                "draw_number": int(d.get("draw_number") or d.get("draw_no") or 1),
            }
        except Exception:
            pass
    r = c.execute("SELECT * FROM projects WHERE company_id=? ORDER BY id ASC LIMIT 1", (cid,)).fetchone()
    d = dict(r) if r else {}
    return {
        "id": d.get("id", 1),
        "project_name": d.get("project_name") or "Commercial Project",
        "gc_name": d.get("gc_name") or "General Contractor",
        "owner_name": d.get("owner_name") or "Project Owner",
        "draw_number": int(d.get("draw_number") or 1),
    }

def _calc_draw(sovs: list, signed_cors: list[dict]) -> dict:
    lines, orig, sov_earned, lpc = [], 0.0, 0.0, 0.0
    for r in sovs:
        d = dict(r)
        sv = float(d.get("scheduled_value") or 0.0)
        pct = max(0.0, min(100.0, float(d.get("pct_complete") or 0.0)))
        prev = float(d.get("prev_billed") or 0.0)
        tl = round(sv * (pct / 100.0), 2)
        orig += sv; sov_earned += tl; lpc += prev
        lines.append({
            "item_code": d.get("item_code") or "01",
            "description": d.get("description") or "Scope Item",
            "scheduled_value": sv,
            "pct": pct,
            "tl": tl,
            "gc_verified_by": d.get("gc_verified_by") or "",
        })
    cor_sum = round(sum(float(t.get("amount") or 0.0) for t in signed_cors), 2)
    ctd = round(orig + cor_sum, 2)
    gc = round(sov_earned + cor_sum, 2)
    due = max(0.0, round(gc - round(gc * 0.05, 2) - lpc, 2))
    return {"orig": round(orig, 2), "ctd": ctd, "gc": gc, "lpc": round(lpc, 2), "due": due, "lines": lines}

def _ensure_vtok(c: sqlite3.Connection, co: dict) -> str:
    vt = (co.get("vault_token") or "").strip()
    if vt:
        return vt
    vt = "vlt_" + secrets.token_urlsafe(14)
    c.execute("UPDATE companies SET vault_token=? WHERE id=?", (vt, co["id"]))
    c.commit()
    return vt

def _metrics(co_row) -> dict:
    co = dict(co_row); c = _tc()
    try:
        cid = co["id"]
        ps = {dict(r).get("phone_digits", "") for r in c.execute("SELECT * FROM foremen WHERE company_id=?", (cid,)).fetchall()}
        prj = _get_proj(c, cid)
        sovs = c.execute("SELECT * FROM sov_items WHERE company_id=? AND project_id=? ORDER BY id ASC", (cid, prj["id"])).fetchall()
        off_cnt = c.execute("SELECT COUNT(*) FROM equipment_offrents WHERE company_id=?", (cid,)).fetchone()[0]
        clr_cnt = c.execute("SELECT COUNT(*) FROM clearances WHERE company_id=?", (cid,)).fetchone()[0]
        mit_cnt = c.execute("SELECT COUNT(*) FROM delay_mitigations WHERE company_id=?", (cid,)).fetchone()[0]
        del_cnt = c.execute("SELECT COUNT(*) FROM dock_deliveries WHERE company_id=?", (cid,)).fetchone()[0]
        att_cnt = c.execute("SELECT COUNT(*) FROM closeout_items WHERE company_id=?", (cid,)).fetchone()[0]
        ap_sum = float(c.execute("SELECT COALESCE(SUM(amount_saved),0) FROM ap_savings WHERE company_id=?", (cid,)).fetchone()[0] or 0)
        st_sum = float(c.execute("SELECT COALESCE(SUM(declared_value),0) FROM stored_bailments WHERE company_id=?", (cid,)).fetchone()[0] or 0)
        vt = _ensure_vtok(c, co)
    finally:
        c.close()

    tks = [t for t in _tks() if t["p10"] in ps]
    signed_cors = [t for t in tks if t["is_signed"]]
    unbilled_verified = round(sum(t["amount"] for t in signed_cors), 2)
    cor_total = round(sum(t["amount"] for t in tks), 2)
    interest = round(sum(t["amount"] * 0.02 * ((_age_days(t["created_at"]) - 60) / 30.0) for t in tks if _age_days(t["created_at"]) > 60 and t["amount"] > 0), 2)
    m = _calc_draw(sovs, signed_cors)
    pr_val = co.get("prime_ret_pct")
    eff_ret = max(0.0, min(5.0, float(5.0 if pr_val is None else pr_val)))
    gross_earned = round(m["gc"] + st_sum, 2)
    act_ret = round(gross_earned * (eff_ret / 100.0), 2)
    ret_unlk = max(0.0, round((gross_earned * 0.10) - act_ret, 2))
    crew_prot = round((off_cnt * 195.0) + (clr_cnt * 650.0) + (mit_cnt * 480.0), 2)
    saved_ops = round(ap_sum + crew_prot, 2)
    grand = round(cor_total + interest + ret_unlk + saved_ops + st_sum, 2)

    alerts = []
    for lbl, col in [
        ("CSLB License (SB 342)", co.get("cslb_exp", "")), ("Workers' Comp (§ 7125)", co.get("wc_exp", "")),
        ("DIR Public Works (SB 909)", co.get("dir_exp", "")), ("GL COI Endorsement", co.get("coi_exp", "")),
        ("City Business Tax Lic", co.get("city_lic_exp", "")),
    ]:
        du = _days_until(col)
        if du is not None and du < 0:
            alerts.append(f"{lbl} EXPIRED ({abs(du)}d ago — Draw Freeze Risk!)")
        elif du is not None and du <= 30:
            alerts.append(f"{lbl} Renews in {du}d")

    co_pct = min(100, (35 if del_cnt > 0 else 15) + (35 if clr_cnt > 0 else 10) + (30 if att_cnt > 0 else 5))
    return {
        "co": co, "tks": tks, "signed_cors": signed_cors, "unbilled_verified": unbilled_verified,
        "cor_total": cor_total, "interest": interest, "eff_ret": eff_ret, "act_ret": act_ret,
        "ret_unlk": ret_unlk, "ap_sum": round(ap_sum, 2), "st_sum": round(st_sum, 2),
        "gross_earned": gross_earned, "off_cnt": off_cnt, "clr_cnt": clr_cnt, "mit_cnt": mit_cnt,
        "del_cnt": del_cnt, "att_cnt": att_cnt, "co_pct": co_pct, "crew_prot": crew_prot,
        "saved_ops": saved_ops, "grand": grand, "draw": m, "prj": prj, "vtok": vt, "alerts": alerts,
    }

def _banner_html(tok: str) -> str:
    c = _tc()
    try:
        co = c.execute("SELECT * FROM companies WHERE access_token=?", (tok,)).fetchone()
    finally:
        c.close()
    if not co:
        return ""
    mt = _metrics(co); te = _esc(tok); vt = _esc(mt["vtok"])
    al = f"<span class='wt' style='background:#7f1d1d;color:#fecaca'>PRE-DRAW WATCHDOG: {_esc(mt['alerts'][0])}</span>" if mt["alerts"] else "<span class='ok'>VELVET-GLOVE DAY 1 • SB 342 • COI • LENDER VAULT CLEAR</span>"
    return (
        f"<div class='card' style='border:2px solid #2563eb;background:#0f172a;margin-bottom:16px'>"
        f"<div style='{FX};margin-bottom:10px'><div><span class='mut' style='font-size:11px;text-transform:uppercase;font-weight:800'>Money Found, Stored Cash Accelerated &amp; Cost Saved (5x Guarantee Active)</span>"
        f"<div style='font-size:25px;font-weight:900;color:#4ade80'>${mt['grand']:,.2f} <span class='mut' style='font-size:12.5px;font-weight:500'>(CORs: ${mt['cor_total']:,.0f} • Stored Bailments: ${mt['st_sum']:,.0f} • SB 61 Unlocked: ${mt['ret_unlk']:,.0f} • Saved: ${mt['saved_ops']:,.0f})</span></div></div>{al}</div>"
        f"<div style='display:flex;gap:6px;flex-wrap:wrap'>"
        f"<a class='btn grn sm' href='/portal/{te}/roi'>ROI &amp; Crew Win</a>"
        f"<a class='btn sm' href='/portal/{te}/daily-report'>Auto Daily Report</a>"
        f"<a class='btn sm' href='/portal/{te}/closeout'>Closeout &amp; 5% Ret ({mt['co_pct']}%)</a>"
        f"<a class='btn sm' href='/portal/{te}/wip-certificate'>Surety/Bank WIP Cert</a>"
        f"<a class='btn sm' href='/portal/{te}/compliance'>2026–2027 Law &amp; COI Shield</a>"
        f"<a class='btn amb sm' href='/lender-vault/{vt}' target='_blank'>ALTA 33 &amp; Lender Vault &rarr;</a>"
        f"<a class='btn tl sm' href='/portal/{te}/qr-poster-es' target='_blank'>EN/ES QR</a>"
        f"<a class='btn sl sm' href='/portal/{te}/gate-qr' target='_blank'>Gate BOL QR</a>"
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

    base, p10, now = _burl(sc), _n10(frm), datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    today = datetime.utcnow().strftime("%Y-%m-%d")
    is_es = bool(re.search(r"\b(BLOQUEADO|ESPERANDO|FUERA\s+DE\s+RENTA|TERMINO\s+RENTA|ENTREGADO|ALMACENADO|CIERRE|AHORRO|REPORTE|HORAS|CARPINTEROS|HOMBRES)\b", up))
    tw = lambda m: f'<?xml version="1.0" encoding="UTF-8"?><Response><Message>{_esc(m)}</Message></Response>'

    def _who(c):
        f = c.execute("SELECT company_id,default_project FROM foremen WHERE phone_digits=? ORDER BY id DESC LIMIT 1", (p10,)).fetchone() if len(p10) == 10 else None
        if f:
            return int(f["company_id"]), (f["default_project"] or "Commercial Jobsite")
        co = c.execute("SELECT id FROM companies ORDER BY id ASC LIMIT 1").fetchone()
        return (int(co["id"]), "Commercial Jobsite") if co else (None, "Jobsite")

    ok_m = re.match(r"^(OK|VERIFY|APROBAR|ACK)\s+#?(\d+)\s*(.*)$", body, flags=re.I)
    if ok_m:
        verb, tid, tail = ok_m.group(1).upper(), ok_m.group(2), ok_m.group(3).strip()
        vmode = "ack_pm_review" if verb == "ACK" else ("partial" if tail else "offline_sms")
        qty_txt = tail or "Observed Quantities"
        c = _tc()
        try:
            c.execute("INSERT INTO qty_verifications(ticket_ref,project_name,signer_name,signer_title,signature_data,signed_at,verify_mode,verified_qty,gc_note) VALUES(?,?,?,?,?,?,?,?,?)",
                (tid, "Offline SMS Verified", f"GC Carrier SMS ({frm})", "GC Superintendent", "OFFLINE_CARRIER_SMS_SEAL", now, vmode, qty_txt, f"Offline basement SMS from {frm}"))
            c.commit()
        finally:
            c.close()
        _bkup()
        return tw(f"R2R Offline Verification Logged for Tag #{tid} ({qty_txt}; PM reviews pricing). Zero app/data required."), raw

    if re.match(r"^(STORED|ALMACENADO|PREFAB|BAILMENT)\b", up):
        am = re.search(r"\$\s*(\d[\d,]*(?:\.\d{1,2})?)|\b(\d{4,7}(?:\.\d{1,2})?)\b", body)
        val = float((am.group(1) or am.group(2)).replace(",", "")) if am else 15000.0
        ds = re.sub(r"^(STORED|ALMACENADO|PREFAB|BAILMENT)\s*:?\s*", "", body, flags=re.I).strip() or "Segregated Stored Materials"
        btk = "bail_" + secrets.token_urlsafe(9); c = _tc()
        try:
            cid, prj = _who(c)
            if not cid:
                return None, raw
            c.execute("INSERT INTO stored_bailments(company_id,bail_token,project_name,item_desc,declared_value,media_url,created_at) VALUES(?,?,?,?,?,?,?)", (cid, btk, prj, ds, val, med, now))
            c.commit()
        finally:
            c.close()
        _bkup()
        return tw(f"R2R G703 Col-F UCC Stored-Material Bailment Minted (${val:,.2f} - {prj}): Share custody/title certificate for early bank draw funding: {base}/bailment/{btk}"), raw

    if re.match(r"^(ATTIC|CLOSEOUT|CIERRE|WARRANTY|FIRESTOP)\b", up):
        ds = re.sub(r"^(ATTIC|CLOSEOUT|CIERRE|WARRANTY|FIRESTOP)\s*:?\s*", "", body, flags=re.I).strip() or "Closeout / Attic Stock Turnover"
        c = _tc(); tok = ""
        try:
            cid, prj = _who(c)
            if not cid:
                return None, raw
            c.execute("INSERT INTO closeout_items(company_id,project_name,item_kind,description,created_at) VALUES(?,?,?,?,?)", (cid, prj, "Attic Stock / Closeout Turnover", ds, now))
            co = c.execute("SELECT access_token FROM companies WHERE id=?", (cid,)).fetchone()
            tok = co["access_token"] if co else ""; c.commit()
        finally:
            c.close()
        _bkup()
        return tw(f"R2R Closeout & 5% Retention Unlocker Updated ({prj}): '{ds}'. Live Binder: {base}/portal/{tok}/closeout"), raw

    if re.match(r"^(DAILY|REPORT|REPORTE|TURNO)\b", up):
        summ = re.sub(r"^(DAILY|REPORT|REPORTE|TURNO)\s*:?\s*", "", body, flags=re.I).strip() or "Base contract production shift"
        c = _tc(); tok = ""
        try:
            cid, prj = _who(c)
            if not cid:
                return None, raw
            c.execute("INSERT INTO daily_logs(company_id,project_name,crew_summary,foreman_phone,log_date,created_at) VALUES(?,?,?,?,?,?)", (cid, prj, summ, frm, today, now))
            co = c.execute("SELECT access_token FROM companies WHERE id=?", (cid,)).fetchone()
            tok = co["access_token"] if co else ""; c.commit()
        finally:
            c.close()
        _bkup()
        return tw(f"R2R Auto-Built Daily Report Ready ({prj} - {today}): {base}/portal/{tok}/daily-report"), raw

    if re.match(r"^(BLOCKED|STANDBY|DELAY|HOLD\s*UP|BLOQUEADO|ESPERANDO)\b", up):
        cm = re.search(r"\b(\d{1,2})\s*(?:men|guys|crew|framers|workers|hombres|carpinteros|trabajadores)\b", body, re.I)
        cnt = int(cm.group(1)) if cm else 2
        rsn = re.sub(r"^(BLOCKED|STANDBY|DELAY|HOLD\s*UP|BLOQUEADO|ESPERANDO)\s*:?\s*", "", body, flags=re.I).strip() or "Zone blocked by prior trade"
        mtk = "mit_" + secrets.token_urlsafe(9); c = _tc()
        try:
            cid, prj = _who(c)
            if not cid:
                return None, raw
            c.execute("INSERT INTO delay_mitigations(company_id,mit_token,project_name,crew_count,reason,foreman_phone,created_at) VALUES(?,?,?,?,?,?,?)", (cid, mtk, prj, cnt, rsn, frm, now)); c.commit()
        finally:
            c.close()
        _bkup()
        msg = f"R2R Coordinacion ({now}): {cnt} trabajadores en {prj}. Enlace GC: {base}/mitigate/{mtk}" if is_es else f"R2R Live Schedule-Saver ({now}): {cnt} crew at {prj}. 1-tap GC Super link: {base}/mitigate/{mtk}"
        return tw(msg), raw

    if re.match(r"^(FUERA\s+DE\s+RENTA|TERMINO\s+RENTA)\b", up):
        ds = re.sub(r"^(FUERA\s+DE\s+RENTA|TERMINO\s+RENTA)\s*:?\s*", "", body, flags=re.I).strip() or "Equipo de Renta"
        tk = "off_" + secrets.token_urlsafe(8); c = _tc()
        try:
            cid, prj = _who(c)
            if not cid:
                return None, raw
            c.execute("INSERT INTO equipment_offrents(company_id,offrent_token,project_name,equipment_desc,foreman_phone,created_at) VALUES(?,?,?,?,?,?)", (cid, tk, prj, ds, frm, now)); c.commit()
        finally:
            c.close()
        _bkup()
        return tw(f"R2R Renta Detenida ({now}): {ds} [{prj}]. Certificado: {base}/offrent/{tk}"), raw

    if re.match(r"^(ENTREGADO|ENTREGA\s+MATERIAL|BOL)\b", up):
        ds = re.sub(r"^(ENTREGADO|ENTREGA\s+MATERIAL|BOL)\s*:?\s*", "", body, flags=re.I).strip() or "Gate BOL Delivery"
        c = _tc()
        try:
            cid, prj = _who(c)
            if not cid:
                return None, raw
            c.execute("INSERT INTO dock_deliveries(company_id,project_name,vendor_and_items,foreman_phone,media_url,created_at) VALUES(?,?,?,?,?,?)", (cid, prj, ds, frm, med, now)); c.commit()
        finally:
            c.close()
        _bkup()
        return tw(f"R2R 3-Way BOL + {_epd_tag(ds)} Logged ({prj})."), raw

    if re.match(r"^(SAVED|AP\s+SAVE|AHORRO|CREDITO)\b", up):
        am = re.search(r"\$?\s*(\d[\d,]*(?:\.\d{1,2})?)", body)
        val = float(am.group(1).replace(",", "")) if am else 0.0
        nt = re.sub(r"^(SAVED|AP\s+SAVE|AHORRO|CREDITO)\s*:?\s*", "", body, flags=re.I).strip()
        c = _tc()
        try:
            cid, _ = _who(c)
            if not cid:
                return None, raw
            c.execute("INSERT INTO ap_savings(company_id,vendor_name,category,amount_saved,notes,created_at) VALUES(?,?,?,?,?,?)", (cid, "AP / Field Audit", "Quote-Creep & Early-Pay", val, nt, now)); c.commit()
        finally:
            c.close()
        _bkup()
        return tw(f"R2R Money Saved Logged: +${val:,.2f} ({nt})!"), raw

    if re.search(r"\b\d+(?:\.\d+)?\s*horas?\b", body, re.I):
        nb = re.sub(r"\b(carpinteros|tablaroqueros|hombres|trabajadores)\b", "framers", re.sub(r"\bhoras?\b", "hours", body, flags=re.I), flags=re.I)
        flat = {k: (v[0] if v else "") for k, v in q.items()}; flat["Body"] = nb
        return None, urllib.parse.urlencode(flat).encode("utf-8")

    return None, raw

class EnterpriseMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, sc, rec, snd):
        if sc.get("type") != "http":
            await self.app(sc, rec, snd); return
        path, method = sc.get("path", ""), sc.get("method", "GET")
        if path == "/twilio/sms" and method == "POST":
            cks, mr = [], True
            while mr:
                m = await rec()
                if m.get("type") == "http.request":
                    cks.append(m.get("body", b"")); mr = m.get("more_body", False)
                elif m.get("type") == "http.disconnect":
                    mr = False
            raw = b"".join(cks); xml, next_raw = _ent_sms(raw, sc)
            if xml is not None:
                b = xml.encode("utf-8")
                await snd({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/xml; charset=utf-8"), (b"content-length", str(len(b)).encode())]})
                await snd({"type": "http.response.body", "body": b, "more_body": False}); return
            snt = False
            async def rep():
                nonlocal snt
                if not snt:
                    snt = True; return {"type": "http.request", "body": next_raw, "more_body": False}
                return await rec()
            await self.app(sc, rep, snd); return

        pm = re.match(r"^/portal/(r2r_[A-Za-z0-9_\-]+)(/backbone)?$", path) if method == "GET" else None
        if not pm:
            await self.app(sc, rec, snd); return
        tok = pm.group(1); st_msg, chunks = None, []
        async def cap_snd(msg):
            nonlocal st_msg
            if msg["type"] == "http.response.start":
                st_msg = msg
            elif msg["type"] == "http.response.body":
                chunks.append(msg.get("body", b""))
        await self.app(sc, rec, cap_snd); full = b"".join(chunks)
        if st_msg and st_msg.get("status") == 200 and b"<div class='wrap'>" in full:
            bn = _banner_html(tok).encode("utf-8")
            if bn:
                full = full.replace(b"<div class='wrap'>", b"<div class='wrap'>" + bn, 1)
                hdrs = [(k, v) for k, v in st_msg.get("headers", []) if k.lower() != b"content-length"] + [(b"content-length", str(len(full)).encode())]
                st_msg = {**st_msg, "headers": hdrs}
        if st_msg:
            await snd(st_msg)
        await snd({"type": "http.response.body", "body": full, "more_body": False})

@router.get("/enterprise/health")
def ent_health():
    return JSONResponse({"ok": True, "engine": "r2r_full_bank_and_field_backbone_v3", "persistent_disk": Path("/var/data").exists(), "bilingual_sms": True, "offline_sms_ok": True, "stored_bailments": True, "closeout_unlocker": True, "wip_borrowing_base": True, "lender_agency_hub": True})

@router.get("/", response_class=HTMLResponse)
@router.get("/start", response_class=HTMLResponse)
def ent_storefront():
    return _pg("Revision to Revenue — Zero-Paperwork Construction Financial & Lender Backbone", f"""
    <div style='{FX};margin-bottom:18px'><b style='font-size:19px'>REVISION TO REVENUE</b>
      <div style='display:flex;gap:7px;flex-wrap:wrap'><a class='btn amb sm' href='/lender-agency'>For Banks, Loan Agencies &amp; Sureties</a><a class='btn sl sm' href='/mandate-pack'>CSI 01 29 00 Spec</a><a class='btn sl sm' href='/demo'>15-Sec Demo</a><a class='btn grn sm' href='/onboarding'>Start 14-Day Free Trial</a></div></div>
    <span class='pill'>$0 Forever For Crews, GCs, Owners, Title &amp; Loan Agencies • EN/ES Offline SMS • 5x ROI Guarantee</span>
    <h1 style='font-size:32px;line-height:1.14;margin:12px 0'>From Stored-Material Pre-Funding to Final 5% Retention Release — All From One Text Number.</h1>
    <p class='mut' style='font-size:15.5px;color:#cbd5e1;max-width:860px'>Crews text <b>{SMS_D}</b> in English or Español (even offline in dead-zone basements). R2R auto-builds Daily Reports, UCC Stored-Material Bailments, Doorframe X-Ray Wall Passports, G702/G703 Pay Apps, CA §§ 8132–8138 Waivers, CalGreen EPD Closeout Binders, Surety WIP Certificates, and ALTA 33 Bank Draw Clearances.</p>
    <div style='margin:16px 0 22px;display:flex;gap:10px;flex-wrap:wrap'><a class='btn grn' href='/demo'>Try 15-Second Sign-on-Glass Demo &rarr;</a><a class='btn' href='/onboarding'>Launch Company Workspace (3 Mins) &rarr;</a><a class='btn amb' href='/lender-agency'>Bank &amp; Loan Agency Portal &rarr;</a></div>
    <div class='g3'>
      <div class='card'><b style='color:#4ade80'>Bottom-Up: Zero Field Chores</b><p class='mut'>Deletes 4 PM Daily Report typing, funds stored materials 60 days early, stops courtesy patches, and builds the Closeout Binder automatically.</p></div>
      <div class='card'><b style='color:#38bdf8'>Zero Pushback: GCs Look Great</b><p class='mut'>Velvet-Glove Day 1 tags (no $ prices), 3-Button Partial/Ack pad, offline <code>OK #</code> basement SMS, and 7:05 AM OAC Schedule-Saver credits.</p></div>
      <div class='card'><b style='color:#fde68a'>Top-Down: Banks &amp; Agencies Mandate It</b><p class='mut'>Stops draw diversion, cuts 14-day fee inspections to 10-min desk audits, unlocks C-PACE/Green basis-point discounts, and clears ALTA 33 Title.</p></div>
    </div>
    <div class='g2' style='margin-top:8px'>
      <div class='card' style='border-color:#2563eb'><span class='pill'>Fair-Share Shop Utility</span><h2>$199 <span class='mut'>/ mo • Unlimited Foremen &amp; Jobs</span></h2><p class='mut'><b>5x Pays-For-Itself Monthly Guarantee:</b> Finds, unlocks, or saves $1,000+/mo or that month is free. Includes EN/ES SMS T&amp;M, Auto Daily Reports, Gangbox QRs &amp; 3-Button GC Sign-Off.</p><a class='btn' href='/onboarding?plan=utility_199'>Start 14-Day Free Trial &rarr;</a></div>
      <div class='card' style='border-color:#16a34a'><span class='pill'>Full Pay-App, Closeout &amp; Lender Backbone</span><h2>$399 <span class='mut'>/ mo • + Optional 80/20 Dead-Loss Audit</span></h2><p class='mut'>Everything in Utility + G702/G703 Pay Apps, UCC Stored Bailments, Self-Building Closeout/5% Retention Binder, Surety WIP Cert, 2026–2027 Law/COI Shield &amp; ALTA 33 Bank Vault.</p><a class='btn grn' href='/onboarding?plan=backbone_399'>Start Full Backbone Trial &rarr;</a></div>
    </div>
    <div class='mut' style='margin-top:20px;padding-top:12px;border-top:1px solid #1e293b;{FX}'><span>SafeCast Global Incorporated (DBA Revision to Revenue) • 1709 Mission Blvd, Santa Rosa, CA 95409</span><span><a href='/mandate-pack'>CSI Spec</a> • <a href='/terms'>Terms</a> • <a href='/privacy'>Privacy</a> • <a href='/sms-optin'>SMS Opt-In</a></span></div>""")

@router.get("/lender-agency", response_class=HTMLResponse)
@router.post("/lender-agency", response_class=HTMLResponse)
async def lender_agency_hub(req: Request):
    f = await _frm(req) if req.method == "POST" else {}
    loan = max(1000000.0, float(f.get("loan") or 18000000))
    draws = max(4, int(float(f.get("draws") or 14)))
    bps = float(f.get("bps") or 0.35)
    insp_save = draws * 650.0
    green_save = loan * (bps / 100.0)
    int_res_save = (loan * 0.082 / 365.0) * 24.0
    tot_val = insp_save + green_save + int_res_save
    return _pg("For Construction Banks, Loan Agencies, Title & Sureties", f"""
    <div style='{FX};margin-bottom:14px'><a href='/start'>&larr; Platform Home</a><a class='btn grn sm' href='/mandate-pack'>Download Loan Commitment &amp; CSI 01 29 00 Rider &rarr;</a></div>
    <span class='pill'>$0 COST &amp; ZERO CUSTODY RISK FOR BANKS, SBA 504 / HUD / HCAI / C-PACE AGENCIES, TITLE &amp; SURETIES</span>
    <h1 style='font-size:28px;margin:10px 0'>Eliminate Draw Diversion, Senior Lien Surprises &amp; 14-Day Inspection Bottlenecks.</h1>
    <div class='g3'>
      <div class='card'><b style='color:#4ade80'>1. Zero Draw Diversion &amp; ALTA 33 Speed</b><p class='mut'>Matches CA § 8200 20-Day Prelims to 3-way jobsite BOLs and settles material vendors directly via existing escrow/ACH or Virtual Card with simultaneous § 8134 waivers.</p></div>
      <div class='card'><b style='color:#38bdf8'>2. 10-Min Remote Desk-Audit Draws</b><p class='mut'>Doorframe X-Ray Pre-Cover Photos + IOR passes + UCC Col-F Stored-Material Bailments let bank inspectors approve draws remotely in 10 minutes.</p></div>
      <div class='card'><b style='color:#fde68a'>3. C-PACE / Green Rate &amp; IRA Tax-Credit Guard</b><p class='mut'>Auto-harvests CalGreen Embodied-Carbon EPD tags from delivery texts and pairs daily crew headcounts with Jan 2027 SB 342 active CSLB/WC/DIR proof.</p></div>
    </div>
    <div class='g2'>
      <form class='card' method='post' action='/lender-agency'><b>Loan Agency &amp; Borrower Savings Calculator</b>
        <label>Project Construction Loan Size ($)</label><input type='number' name='loan' value='{loan:.0f}'>
        <div class='g2'><div><label>Total Monthly Draws</label><input type='number' name='draws' value='{draws}'></div><div><label>C-PACE / Green Rate Discount (bps %)</label><input type='number' step='0.05' name='bps' value='{bps:.2f}'></div></div>
        <button class='btn' style='width:100%' type='submit'>Calculate Project Financial Lift &rarr;</button></form>
      <div class='card' style='border-color:#16a34a'>
        <span class='ok'>VERIFIED LENDER &amp; BORROWER ROI</span>
        <h2 style='color:#4ade80;margin:8px 0'>${tot_val:,.0f} <span class='mut' style='font-size:14px'>Protected / Saved Per Loan</span></h2>
        <p class='mut' style='line-height:1.6'>• <b>Annual C-PACE / Green Tranche Interest Saved ({bps:.2f}%):</b> ${green_save:,.0f}/yr<br>• <b>24-Day Schedule &amp; Interest-Reserve Compression:</b> ${int_res_save:,.0f}<br>• <b>Remote Desk-Audit Fee-Inspection Savings:</b> ${insp_save:,.0f}<br>• <b>Senior Mechanics Lien / SB 342 Lapse Exposure:</b> Reduced to Zero</p>
        <a class='btn grn sm' href='/mandate-pack'>Copy 1-Paragraph Loan Commitment Rider &rarr;</a></div>
    </div>""")

@router.get("/bailment/{btok}", response_class=HTMLResponse)
@router.post("/bailment/{btok}", response_class=HTMLResponse)
async def ucc_bailment(btok: str, req: Request):
    c = _tc()
    try:
        if req.method == "POST":
            f = await _frm(req)
            c.execute("UPDATE stored_bailments SET storage_loc=?,gc_verified_by=? WHERE bail_token=?", (f.get("loc", "Segregated Bay"), f.get("by", "Inspector"), btok)); c.commit(); _bkup()
        r = c.execute("SELECT b.*,co.company_name,co.cslb_license FROM stored_bailments b JOIN companies co ON co.id=b.company_id WHERE bail_token=?", (btok,)).fetchone()
    finally:
        c.close()
    if not r:
        raise HTTPException(404)
    rd = dict(r)
    seal = hashlib.sha256(f"{btok}|{rd['declared_value']}|{rd['created_at']}".encode()).hexdigest()[:18].upper()
    v_ok = f"<div class='card' style='border-color:#22c55e;color:#86efac'><b>CUSTODY &amp; SEGREGATION VERIFIED BY:</b> {_esc(rd['gc_verified_by'])} • Location: {_esc(rd['storage_loc'])}</div>" if rd.get("gc_verified_by") else ""
    ph = f"<p><a href='{_esc(rd['media_url'])}' target='_blank'>View Timestamped Segregated Pallet MMS Photo &rarr;</a></p>" if rd.get("media_url") else ""
    loc_val = _esc(rd.get("storage_loc", "Segregated Bay"))
    return _pg("UCC Stored-Material Bailment & Bill of Sale", f"""<div class='card' style='max-width:620px;margin:0 auto;border-color:#2563eb'>
      <div style='{FX}'><span class='pill'>G703 COLUMN F • UCC STORED-MATERIAL BAILMENT &amp; BILL OF SALE</span><code>SEAL: {seal}</code></div>
      <h2>{_esc(rd['project_name'])} — ${rd['declared_value']:,.2f} Stored Materials</h2>
      <p class='mut'><b>Bailee / Subcontractor:</b> {_esc(rd['company_name'])} ({_esc(rd.get('cslb_license') or 'Active CSLB')}) • <b>Logged:</b> {rd['created_at']}</p>
      <div class='card'><b>Segregated Inventory:</b> {_esc(rd['item_desc'])}{ph}</div>
      <p class='mut' style='font-size:12.5px;line-height:1.5'><b>UCC Title &amp; Bailment Covenant:</b> Upon disbursement of G703 Column F draw funds (${rd['declared_value']:,.2f}), unencumbered legal title transfers immediately to Project Owner as Buyer in Ordinary Course; Bailee holds materials segregated, tagged exclusively for this project, and insured until installation.</p>
      {v_ok}
      <form method='post' action='/bailment/{_esc(btok)}'>
        <div class='g2'><input name='loc' value='{loc_val}' placeholder='Exact Yard / Connex Location *'><input name='by' required placeholder='GC Super / Bank Inspector Name *'></div>
        <button class='btn grn' style='width:100%' type='submit'>Certify Segregated Storage For Early G703 Col-F Funding &rarr;</button>
      </form></div>""")

@router.get("/portal/{tok}/closeout", response_class=HTMLResponse)
@router.post("/portal/{tok}/closeout", response_class=HTMLResponse)
async def closeout_binder(tok: str, req: Request):
    te = _esc(tok); c = _tc()
    try:
        co = c.execute("SELECT * FROM companies WHERE access_token=?", (tok,)).fetchone()
        if not co:
            raise HTTPException(404)
        cod = dict(co); prj = _get_proj(c, cod["id"])
        if req.method == "POST":
            f = await _frm(req)
            c.execute("INSERT INTO closeout_items(company_id,project_name,item_kind,description,receiver_name,created_at) VALUES(?,?,?,?,?,?)",
                (cod["id"], prj["project_name"], f.get("kind", "Attic Stock Receipt"), f.get("desc", "Turnover"), f.get("rec", "Owner Facilities"), datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")))
            c.commit(); _bkup()
        dels = [dict(r) for r in c.execute("SELECT * FROM dock_deliveries WHERE company_id=? ORDER BY id DESC", (cod["id"],)).fetchall()]
        clrs = [dict(r) for r in c.execute("SELECT c.*,(SELECT COUNT(*) FROM clearance_sigs s WHERE s.clearance_id=c.id) AS n FROM clearances c WHERE company_id=? ORDER BY id DESC", (cod["id"],)).fetchall()]
        atts = [dict(r) for r in c.execute("SELECT * FROM closeout_items WHERE company_id=? ORDER BY id DESC", (cod["id"],)).fetchall()]
    finally:
        c.close()
    mt = _metrics(cod)
    epd_h = "".join(f"<li><b>{_esc(d.get('vendor_and_items','Delivery'))}</b> ({d.get('created_at','')}) — <span style='color:#4ade80'>{_epd_tag(d.get('vendor_and_items',''))}</span></li>" for d in dels) or "<li>Auto-populates as crews text <code>DELIVERED ...</code> from the dock.</li>"
    clr_h = "".join(f"<li><b>{_esc(cl.get('zone_desc','Zone'))}</b> ({_esc(cl.get('clearance_type','Ready-to-Cover'))} • {cl.get('n',0)} Inspector/Trade Sigs) — <a href='/clear/{_esc(cl.get('clear_token',''))}' target='_blank'>Open Permanent X-Ray Wall Passport</a></li>" for cl in clrs) or "<li>Create Ready-to-Cover Wall Passports on your Command Center.</li>"
    att_h = "".join(f"<li><b>{_esc(a['item_kind'])}:</b> {_esc(a['description'])} (Accepted by {_esc(a['receiver_name'])} • {a['created_at']})</li>" for a in atts) or f"<li>Text <code>ATTIC 4 boxes ceiling tile Rm 104</code> to {SMS_D} or log below.</li>"
    return _pg("Self-Building Closeout, CalGreen EPD & 5% Retention Unlocker", f"""
    <div style='{FX};margin-bottom:12px'><a href='/portal/{te}'>&larr; Command Center</a><button class='btn grn sm' onclick='window.print()'>Print Complete Closeout &amp; 5% Retention Release Packet</button></div>
    <div class='card' style='border-color:#16a34a'>
      <div style='{FX}'><span class='ok'>CLOSEOUT BINDER {mt['co_pct']}% AUTO-ASSEMBLED FROM FIELD SMS</span><b>SB 61 Retention Protected: ${mt['act_ret']:,.2f}</b></div>
      <h1 style='font-size:22px;margin:8px 0 4px'>{_esc(cod['company_name'])} — Instant Closeout, Warranty &amp; Retention Release Binder</h1>
      <p class='mut'>Eliminates 6-month post-job 'closeout ransom' by compiling O&amp;M material submittals, CalGreen Embodied-Carbon EPDs, As-Built Wall Passports, and Attic-Stock receipts automatically during rough-in.</p>
      <b>1. Installed Material O&amp;M Log &amp; CalGreen / C-PACE Embodied-Carbon EPDs ({len(dels)}):</b><ul>{epd_h}</ul>
      <b>2. Doorframe Pre-Cover 'X-Ray' As-Builts &amp; IOR / MEP Inspection Passports ({len(clrs)}):</b><ul>{clr_h}</ul>
      <b>3. Attic Stock, UL Firestop &amp; 1-Year Workmanship Warranty Turnovers ({len(atts)}):</b><ul>{att_h}</ul>
      <div class='card' style='background:#0b1120;margin-top:10px;font-size:13px'><b>STATUTORY RETENTION RELEASE DEMAND (CA CIVIL CODE § 8811 / SB 61 &amp; § 8814):</b> All closeout deliverables above are contemporaneously delivered. Trade retention (capped at {mt['eff_ret']:.1f}% = <b>${mt['act_ret']:,.2f}</b>) must be released within statutory prompt-pay windows upon completion without cross-trade holdback.</div>
    </div>
    <form class='card' method='post' action='/portal/{te}/closeout'><b>+ Log Attic Stock / Firestop / Warranty Turnover</b>
      <div class='g3'><select name='kind'><option>Attic Stock Turnover Receipt</option><option>UL Firestop &amp; Acoustic Seal Log</option><option>Executed 1-Year Trade Warranty</option></select><input name='desc' required placeholder='e.g. 6 cartons ACT tile + 2 gal paint Rm B12'><input name='rec' required placeholder='Accepted By (Facilities / GC Super)'></div>
      <button class='btn sm' type='submit'>Add to Closeout Binder</button></form>""")

@router.get("/portal/{tok}/wip-certificate", response_class=HTMLResponse)
def wip_certificate(tok: str):
    c = _tc()
    try:
        co = c.execute("SELECT * FROM companies WHERE access_token=?", (tok,)).fetchone()
        if not co:
            raise HTTPException(404)
        mt = _metrics(co)
    finally:
        c.close()
    cod, prj, m = mt["co"], mt["prj"], mt["draw"]
    seal = hashlib.sha256(f"WIP|{cod['company_name']}|{mt['gross_earned']}|{mt['unbilled_verified']}".encode()).hexdigest()[:18].upper()
    bbase = max(0.0, round((mt["gross_earned"] - mt["act_ret"] - m["lpc"]) * 0.85, 2))
    lic_no = _esc(cod.get("cslb_license") or "Active")
    now_s = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    return _pg("Surety Bond & Bank Credit-Line WIP Borrowing-Base Certificate", f"""
    <div style='{FX};margin-bottom:12px'><a href='/portal/{_esc(tok)}'>&larr; Command Center</a><button class='btn grn sm' onclick='window.print()'>Print CPA / Surety WIP Certificate</button></div>
    <div class='card' style='border:2px solid #38bdf8'>
      <div style='{FX}'><span class='pill'>CPA • SURETY BOND UNDERWRITER • BANK LINE-OF-CREDIT WIP CERTIFICATE</span><code>SHA-256: {seal}</code></div>
      <h1 style='font-size:22px;margin:10px 0 4px'>{_esc(cod['company_name'])} — Verified Work-in-Progress (WIP) &amp; Borrowing-Base Schedule</h1>
      <p class='mut'>Project: <b>{_esc(prj['project_name'])}</b> • GC: <b>{_esc(prj['gc_name'])}</b> • CSLB: <b>{lic_no}</b> • Generated: {now_s}</p>
      <table class='t'>
        <tr><td>1. Base Contract Schedule of Values (G703)</td><td><b>${m['orig']:,.2f}</b></td><td>GC Micro-Pencil &amp; Field SMS Indexed</td></tr>
        <tr><td>2. GC-Verified Extra-Work / SB 440 CORs ({len(mt['signed_cors'])} Verified Tags)</td><td><b style='color:#4ade80'>${mt['unbilled_verified']:,.2f}</b></td><td>Upgraded from $0 Verbal Claim to Certified Asset</td></tr>
        <tr><td>3. G703 Col-F UCC Stored-Material Bailments</td><td><b style='color:#38bdf8'>${mt['st_sum']:,.2f}</b></td><td>Segregated Title-Transfer Bill of Sale On File</td></tr>
        <tr><td>4. Total Earned Revenue &amp; Stored Assets to Date</td><td><b>${mt['gross_earned']:,.2f}</b></td><td>Loan-in-Balance Verified</td></tr>
        <tr><td>5. Statutory Max Retention Held ({mt['eff_ret']:.1f}% CA SB 61 Parity)</td><td><b>${mt['act_ret']:,.2f}</b></td><td>Unlocked ${mt['ret_unlk']:,.2f} vs Legacy 10% Holdback</td></tr>
        <tr><td>6. Eligible 85% Bank Line-of-Credit / Surety Working-Capital Base</td><td><b style='color:#fde68a;font-size:16px'>${bbase:,.2f}</b></td><td>Backed by CA §§ 8132–8138 &amp; SB 342 Licensure Check</td></tr>
      </table></div>""")

@router.get("/sign-qty/{tid}", response_class=HTMLResponse)
@router.post("/sign-qty/{tid}", response_class=HTMLResponse)
async def velvet_gc_sign(tid: str, req: Request):
    t = next((x for x in _tks() if str(x["id"]) == str(tid)), None)
    prj = t["project"] if t else "Commercial Project"
    age = _age_days(t["created_at"]) if t else 0
    clean_sc = _diplomat(t["scope"] if t else f"Field Coordination Tag #{tid}")
    c = _tc()
    try:
        if req.method == "POST":
            f = await _frm(req)
            c.execute("INSERT INTO qty_verifications(ticket_ref,project_name,signer_name,signer_title,signature_data,signed_at,verify_mode,verified_qty,gc_note) VALUES(?,?,?,?,?,?,?,?,?)",
                (str(tid), prj, f.get("signer_name", "GC Super"), "GC Superintendent", f.get("sig", "ACK"), datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"), f.get("verify_mode", "full"), f.get("verified_qty", "Observed"), f.get("gc_note", "")))
            c.commit(); _bkup()
        ex = c.execute("SELECT * FROM qty_verifications WHERE ticket_ref=? ORDER BY id DESC LIMIT 1", (str(tid),)).fetchone()
    finally:
        c.close()
    te = _esc(tid)
    if ex:
        exd = dict(ex)
        vqty = _esc(exd.get("verified_qty") or "Observed")
        mlbl = {"full": "OBSERVED QUANTITIES VERIFIED", "partial": f"PARTIAL UNDISPUTED VERIFIED ({vqty})", "ack_pm_review": "PRESENCE ACKNOWLEDGED — PM SCOPE REVIEW", "offline_sms": "VERIFIED VIA OFFLINE BASEMENT SMS"}.get(exd.get("verify_mode", "full"), "VERIFIED")
        return _pg("Field Record Logged", f"<div class='card' style='max-width:520px;margin:0 auto;text-align:center;border-color:#22c55e'><span class='ok'>{mlbl}</span><h2>Tag #{te} • {_esc(prj)}</h2><p class='mut'>Recorded by <b>{_esc(exd.get('signer_name','GC'))}</b> ({exd.get('signed_at','')})</p><a class='btn grn' href='/gc-ledger/{_pslug(prj)}'>Open Free GC Project Ledger &rarr;</a></div>")
    vhdr = "<div class='mut' style='background:#172554;color:#93c5fd;padding:8px;border-radius:7px;margin-bottom:9px;font-size:12px'><b>Day 25+ Reminder:</b> CA Civ. Code § 8850 30-day review closing — please verify undisputed quantities.</div>" if age >= 25 else "<div class='mut' style='background:#0f172a;border:1px solid #334155;padding:8px;border-radius:7px;margin-bottom:9px;font-size:12px'><b>Cooperative Field Record (Zero Dollar Approval):</b> Confirms physical observations only; pricing &amp; contract review route strictly to Project Management.</div>"
    return _pg(f"Field Quantity Record #{tid}", f"""<div class='card' style='max-width:540px;margin:0 auto'><span class='pill'>FIELD QUANTITY COORDINATION • ZERO DOLLAR APPROVAL</span>
      <h2>Tag #{te} • {_esc(prj)}</h2><div class='card' style='background:#0b1120'>{_esc(clean_sc)}</div>{vhdr}
      <div class='mut' style='margin-bottom:8px;font-size:12px'><b>Dead-Zone Basement / No Data?</b> Text <code>OK {te}</code> (or <code>OK {te} 3 hrs</code> / <code>ACK {te}</code>) to <b>{SMS_D}</b>.</div>
      <form method='post' action='/sign-qty/{te}' onsubmit='return P.cap()'>
        <select name='verify_mode' onchange="document.getElementById('pbox').style.display=this.value==='partial'?'block':'none'">
          <option value='full'>Option A: Verify Observed Field Hours &amp; Quantities (PM Prices Separately)</option>
          <option value='partial'>Option B: Verify Partial Undisputed Quantities + Note Exception</option>
          <option value='ack_pm_review'>Option C: Acknowledge Crew Worked On-Site — Defer Scope Review to PM</option></select>
        <div id='pbox' style='display:none'><input name='verified_qty' placeholder='Undisputed Qty Approved Today (e.g. 2 men x 3 hrs)'></div>
        <div class='g2'><input name='signer_name' required placeholder='GC Superintendent Name *'><input name='gc_note' placeholder='Optional Note / RFI #'></div>
        <input type='hidden' name='sig' id='qsig'><canvas id='qpad' class='pad' width='440' height='145'></canvas>
        <div style='display:flex;gap:8px;margin-top:8px'><button type='button' class='btn sl' onclick='P.clear()'>Clear</button><button type='submit' class='btn grn' style='flex:1'>Record Field Observation &rarr;</button></div>
      </form></div><script>const P=initPad('qpad','qsig');</script>""", True)

@router.get("/clear/{ctok}", response_class=HTMLResponse)
@router.post("/clear/{ctok}", response_class=HTMLResponse)
async def xray_wall_passport(ctok: str, req: Request):
    c = _tc()
    try:
        clr = c.execute("SELECT c.*,co.company_name,co.cslb_license,co.owner_phone FROM clearances c JOIN companies co ON co.id=c.company_id WHERE clear_token=?", (ctok,)).fetchone()
        if not clr:
            raise HTTPException(404)
        cld = dict(clr)
        if req.method == "POST":
            f = await _frm(req)
            if f.get("xray_photo_url"):
                c.execute("UPDATE clearances SET xray_photo_url=? WHERE id=?", (f["xray_photo_url"], cld["id"]))
            if f.get("signer_name"):
                c.execute("INSERT INTO clearance_sigs(clearance_id,trade_role,signer_name,signer_company,signature_data,signed_at) VALUES(?,?,?,?,?,?)",
                    (cld["id"], f.get("trade_role", "Trade"), f["signer_name"], f.get("signer_company", ""), f.get("sig", ""), datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")))
            c.commit(); _bkup()
            cld = dict(c.execute("SELECT c.*,co.company_name,co.cslb_license,co.owner_phone FROM clearances c JOIN companies co ON co.id=c.company_id WHERE clear_token=?", (ctok,)).fetchone())
        sigs = [dict(r) for r in c.execute("SELECT * FROM clearance_sigs WHERE clearance_id=? ORDER BY id ASC", (cld["id"],)).fetchall()]
    finally:
        c.close()
    sh = "".join(f"<div class='card' style='padding:8px;border-color:#22c55e;{FX}'><span><b style='color:#4ade80'>{_esc(s.get('trade_role',''))}</b> — {_esc(s.get('signer_name',''))} ({_esc(s.get('signer_company',''))})</span><span class='mut'>{s.get('signed_at','')}</span></div>" for s in sigs)
    xurl = cld.get("xray_photo_url") or ""
    xr = f"<div class='card' style='border-color:#38bdf8'><b>Pre-Cover 'X-Ray' As-Built Photo:</b> <a href='{_esc(xurl)}' target='_blank'>Open In-Wall Utilities Photo &rarr;</a></div>" if xurl else ""
    sph = _n10(cld.get("owner_phone") or "") or "7079405493"
    ti_q = urllib.parse.quote(f"Facility TI Request at {cld.get('project_name','Building')} ({cld.get('zone_desc','Zone')}): ")
    return _pg("Doorframe X-Ray Wall Passport", f"""<div class='card' style='max-width:560px;margin:0 auto'><span class='pill'>NFC / QR DOORFRAME X-RAY WALL PASSPORT • BANK DESK-AUDIT PROOF</span>
      <h2>{_esc(cld.get('project_name','Project'))} — {_esc(cld.get('zone_desc','Zone'))}</h2><p class='mut'>Lead Trade: <b>{_esc(cld.get('company_name',''))}</b> ({_esc(cld.get('cslb_license') or 'CA Licensed')})</p>{xr}{sh}
      <form method='post' action='/clear/{_esc(ctok)}' onsubmit='return P.cap()'>
        <select name='trade_role'><option>Inspector of Record (IOR) / Building Inspector</option><option>Special Deputy Inspector / Fire Marshal</option><option>GC Superintendent</option><option>Electrical Foreman</option><option>Plumbing / Med-Gas Foreman</option><option>Mechanical / HVAC Foreman</option><option>Fire Sprinkler</option><option>Framing / Drywall</option></select>
        <div class='g2'><input name='signer_name' required placeholder='Full Name *'><input name='signer_company' required placeholder='Agency / Company *'></div>
        <input name='xray_photo_url' placeholder='Optional Pre-Cover X-Ray Photo URL'><input type='hidden' name='sig' id='csig'><canvas id='cpad' class='pad' width='440' height='145'></canvas>
        <div style='display:flex;gap:8px;margin-top:8px'><button type='button' class='btn sl' onclick='P.clear()'>Clear</button><button type='submit' class='btn grn' style='flex:1'>Sign Wall Passport &rarr;</button></div>
      </form><div style='margin-top:10px;text-align:center'><a class='btn amb sm' href='sms:+1{sph}?&body={ti_q}'>Building Facilities: Text Original Licensed Trade For Future TI Work &rarr;</a></div></div><script>const P=initPad('cpad','csig');</script>""", True)

@router.get("/portal/{tok}/daily-report", response_class=HTMLResponse)
@router.post("/portal/{tok}/daily-report", response_class=HTMLResponse)
async def auto_daily_report(tok: str, req: Request):
    today = datetime.utcnow().strftime("%Y-%m-%d"); te = _esc(tok); c = _tc()
    try:
        co = c.execute("SELECT * FROM companies WHERE access_token=?", (tok,)).fetchone()
        if not co:
            raise HTTPException(404)
        cod = dict(co); prj = _get_proj(c, cod["id"])
        if req.method == "POST":
            f = await _frm(req)
            if f.get("procore_email") is not None:
                c.execute("UPDATE companies SET procore_email=? WHERE id=?", (f["procore_email"], cod["id"]))
            if f.get("crew_summary"):
                c.execute("INSERT INTO daily_logs(company_id,project_name,crew_summary,foreman_phone,log_date,created_at) VALUES(?,?,?,?,?,?)", (cod["id"], prj["project_name"], f["crew_summary"], "Portal", today, datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")))
            c.commit(); cod = dict(c.execute("SELECT * FROM companies WHERE id=?", (cod["id"],)).fetchone())
        logs = [dict(r) for r in c.execute("SELECT * FROM daily_logs WHERE company_id=? ORDER BY id DESC LIMIT 8", (cod["id"],)).fetchall()]
        sovs = [dict(r) for r in c.execute("SELECT * FROM sov_items WHERE company_id=? AND project_id=?", (cod["id"], prj["id"])).fetchall()]
        dels = [dict(r) for r in c.execute("SELECT * FROM dock_deliveries WHERE company_id=? ORDER BY id DESC LIMIT 6", (cod["id"],)).fetchall()]
        offs = [dict(r) for r in c.execute("SELECT * FROM equipment_offrents WHERE company_id=? ORDER BY id DESC LIMIT 6", (cod["id"],)).fetchall()]
    finally:
        c.close()
    l_li = "".join(f"<li><b>{l['created_at']}:</b> {_esc(l['crew_summary'])} (IRA / DIR Headcount Stamped)</li>" for l in logs) or f"<li>Text <code>DAILY 6 men L3 corridor framing</code> to {SMS_D} at 3:45 PM!</li>"
    s_li = "".join(f"<li><b>#{_esc(s.get('item_code',''))} {_esc(s.get('description',''))}:</b> {float(s.get('pct_complete') or 0):.0f}%</li>" for s in sovs) or "<li>No SOV lines yet.</li>"
    d_li = "".join(f"<li>{d.get('created_at','')}: {_esc(d.get('vendor_and_items',''))}</li>" for d in dels) or "<li>None today.</li>"
    o_li = "".join(f"<li>{o.get('created_at','')}: {_esc(o.get('equipment_desc',''))}</li>" for o in offs) or "<li>None today.</li>"
    pe_val = _esc(cod.get("procore_email") or "")
    return _pg("Auto-Built Daily Report", f"""<div style='{FX};margin-bottom:12px'><a href='/portal/{te}'>&larr; Command Center</a><button class='btn grn sm' onclick='window.print()'>Print Daily Report PDF</button></div>
    <div class='card'><h1>AUTO-BUILT DAILY FIELD REPORT — {today}</h1><div class='mut'>{_esc(cod['company_name'])} • {_esc(prj['project_name'])} • Procore Bridge: {pe_val or 'Optional'}</div>
    <hr style='border:none;border-top:1px solid #26334d;margin:10px 0'><b>1. Manpower &amp; Production:</b><ul>{l_li}</ul><b>2. SOV Milestones:</b><ul>{s_li}</ul><b>3. Dock BOLs:</b><ul>{d_li}</ul><b>4. Off-Rents:</b><ul>{o_li}</ul></div>
    <form class='card' method='post' action='/portal/{te}/daily-report'><div class='g2'><input name='crew_summary' placeholder='Add Crew Note (or text DAILY ...)'><input name='procore_email' value='{pe_val}' placeholder='GC Procore Inbound Email'></div><button class='btn sm' type='submit'>Save</button></form>""")

@router.get("/mitigate/{mtok}", response_class=HTMLResponse)
@router.post("/mitigate/{mtok}", response_class=HTMLResponse)
async def mitigate_pad(mtok: str, req: Request):
    c = _tc()
    try:
        if req.method == "POST":
            f = await _frm(req)
            c.execute("UPDATE delay_mitigations SET gc_decision=?,gc_signer=?,resolved_at=? WHERE mit_token=?", (f.get("decision", "Cleared"), f.get("signer", "GC Super"), datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"), mtok)); c.commit(); _bkup()
        r = c.execute("SELECT m.*,co.company_name FROM delay_mitigations m JOIN companies co ON co.id=m.company_id WHERE mit_token=?", (mtok,)).fetchone()
    finally:
        c.close()
    if not r:
        raise HTTPException(404)
    done = f"<div class='card' style='border-color:#22c55e;color:#86efac'><b>OAC SCHEDULE CREDIT ({r['resolved_at']}):</b> {_esc(r['gc_decision'])} — {_esc(r['gc_signer'])}</div>" if r["gc_decision"] else ""
    return _pg("7:05 AM Schedule-Saver", f"<div class='card' style='max-width:520px;margin:0 auto'><span class='pill'>7:05 AM SCHEDULE SAVER • PROTECTS BANK INTEREST RESERVE</span><h2>{_esc(r['project_name'])} — {r['crew_count']} Crew</h2><div class='card'>{_esc(r['reason'])}</div>{done}<form method='post' action='/mitigate/{_esc(mtok)}'><select name='decision'><option value='SCHEDULE DELAY AVOIDED BY GC COORDINATION'>1. Clearing Zone / Redirecting Crew Now (Zero Delay Claim)</option><option value='AUTHORIZED STANDBY / OUT-OF-SEQUENCE T&M'>2. Authorize Standby / Out-of-Sequence T&amp;M</option></select><input name='signer' required placeholder='GC Superintendent Name *'><button class='btn grn' style='width:100%' type='submit'>Confirm Live Direction &rarr;</button></form></div>")

@router.get("/portal/{tok}/roi", response_class=HTMLResponse)
@router.post("/portal/{tok}/roi", response_class=HTMLResponse)
async def roi_hub(tok: str, req: Request):
    b = _burl(req.scope); te = _esc(tok); c = _tc()
    try:
        co = c.execute("SELECT * FROM companies WHERE access_token=?", (tok,)).fetchone()
        if not co:
            raise HTTPException(404)
        cod = dict(co)
        if req.method == "POST":
            f = await _frm(req)
            if f.get("toggle_cba"):
                c.execute("UPDATE companies SET cba_union_mode=? WHERE id=?", (0 if cod.get("cba_union_mode", 1) else 1, cod["id"]))
            else:
                c.execute("INSERT INTO ap_savings(company_id,vendor_name,category,amount_saved,notes,created_at) VALUES(?,?,?,?,?,?)", (cod["id"], f.get("vendor", "Vendor"), f.get("cat", "Quote-Creep Clawback"), float(f.get("amt") or 0), f.get("notes", ""), datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")))
            c.commit(); _bkup(); cod = dict(c.execute("SELECT * FROM companies WHERE id=?", (cod["id"],)).fetchone())
        aps = c.execute("SELECT * FROM ap_savings WHERE company_id=? ORDER BY id DESC LIMIT 10", (cod["id"],)).fetchall()
        bails = c.execute("SELECT * FROM stored_bailments WHERE company_id=? ORDER BY id DESC LIMIT 8", (cod["id"],)).fetchall()
    finally:
        c.close()
    mt = _metrics(cod)
    cba = f"<b>Union CBA-Safe Crew Win Active:</b> Crew protected <b>${mt['crew_prot']:,.0f}</b> — unlocks Friday Company Crew Lunch &amp; Recognition." if cod.get("cba_union_mode", 1) else f"<b>Open-Shop 3% Crew Win Pool:</b> <b>${mt['crew_prot']*0.03:,.2f}</b> earned from ${mt['crew_prot']:,.0f} protected."
    ap_h = "".join(f"<div style='{FX};padding:4px 0;border-bottom:1px solid #1e293b;font-size:13px'><span><b>{_esc(a['vendor_name'])}</b> ({_esc(a['category'])})</span><b style='color:#4ade80'>+${a['amount_saved']:,.2f}</b></div>" for a in aps) or f"<div class='mut'>Text <code>SAVED $420 L&amp;W price creep</code> to {SMS_D}.</div>"
    bl_h = "".join(f"<div style='{FX};padding:4px 0;border-bottom:1px solid #1e293b;font-size:13px'><span><b>{_esc(x['item_desc'])}</b> (${x['declared_value']:,.0f})</span><a class='btn sl sm' href='{b}/bailment/{x['bail_token']}' target='_blank'>UCC Cert</a></div>" for x in bails) or f"<div class='mut'>Text <code>STORED $48000 switchgear Connex A</code> to pre-fund materials 60 days early.</div>"
    return _pg("Money Saved, Stored Cash & Crew Win Hub", f"""
    <div style='{FX};margin-bottom:12px'><a href='/portal/{te}'>&larr; Command Center</a><a class='btn amb sm' href='/portal/{te}/wip-certificate'>Open Surety/Bank WIP Certificate &rarr;</a></div>
    <div class='kpis'><div class='kpi'><span class='mut'>CORs Found</span><b>${mt['cor_total']:,.2f}</b></div><div class='kpi'><span class='mut'>Stored Col-F Cash</span><b>${mt['st_sum']:,.2f}</b></div><div class='kpi'><span class='mut'>SB 61 Ret Unlocked</span><b style='color:#4ade80'>${mt['ret_unlk']:,.2f}</b></div><div class='kpi'><span class='mut'>AP &amp; Field Saved</span><b style='color:#4ade80'>${mt['saved_ops']:,.2f}</b></div></div>
    <div class='card' style='border-color:#16a34a;{FX}'><div>{cba}</div><form method='post' action='/portal/{te}/roi' style='margin:0'><input type='hidden' name='toggle_cba' value='1'><button class='btn sl sm' type='submit'>Toggle Union / Open-Shop</button></form></div>
    <div class='g2'>
      <div class='card'><b>80/20 Supplier Overcharge &amp; 2/10 Early-Pay Log</b><form method='post' action='/portal/{te}/roi'><input name='vendor' required placeholder='Supplier / Rental House'><div class='g2'><select name='cat'><option>Quote-Creep Clawback (&gt;2%)</option><option>Same-Day ACH 2/10 Early-Pay</option><option>Off-Rent Credit</option></select><input type='number' step='0.01' name='amt' required placeholder='Saved ($)'></div><button class='btn grn sm' type='submit'>+ Log Savings</button></form><div style='margin-top:8px'>{ap_h}</div></div>
      <div class='card'><b>G703 Col-F UCC Stored-Material Bailments</b><p class='mut'>Unlocks bank draw funding on yard/Connex materials 60 days before install.</p>{bl_h}</div>
    </div>""")

@router.get("/portal/{tok}/compliance", response_class=HTMLResponse)
@router.post("/portal/{tok}/compliance", response_class=HTMLResponse)
async def law_shield(tok: str, req: Request):
    te = _esc(tok); disp_res = ""; c = _tc()
    try:
        co_row = c.execute("SELECT * FROM companies WHERE access_token=?", (tok,)).fetchone()
        if not co_row:
            raise HTTPException(404)
        co = dict(co_row)
        if req.method == "POST":
            f = await _frm(req)
            if f.get("form_kind") == "dispute":
                da, xa = max(0.0, float(f.get("draw_amt") or 0)), max(0.0, float(f.get("disp_amt") or 0))
                mh = min(da, round(xa * 1.5, 2)); mp = max(0.0, round(da - mh, 2))
                disp_res = f"<div class='card' style='border-color:#22c55e'><b>B&amp;P § 7108.5 / Civ. Code § 8800:</b> Max 150% holdback = <b>${mh:,.2f}</b>. Payer <b>MUST RELEASE ${mp:,.2f}</b> within 7d of GC funding (30d Owner) or incur <b>${mp*0.02:,.2f}/mo</b> penalty + attorney's fees.</div>"
            else:
                c.execute("UPDATE companies SET cslb_license=?,cslb_exp=?,wc_exp=?,dir_exp=?,coi_exp=?,city_lic_exp=?,prime_ret_pct=?,ab1198_35m=? WHERE id=?",
                    (f.get("cslb_license", ""), f.get("cslb_exp", ""), f.get("wc_exp", ""), f.get("dir_exp", ""), f.get("coi_exp", ""), f.get("city_lic_exp", ""), max(0.0, min(5.0, float(f.get("prime_ret_pct") or 5.0))), 1 if f.get("ab1198_35m") == "1" else 0, co["id"]))
                c.commit(); co = dict(c.execute("SELECT * FROM companies WHERE id=?", (co["id"],)).fetchone())
    finally:
        c.close()
    mt = _metrics(co)
    tkl = "".join(f"<div style='{FX};padding:5px 0;border-bottom:1px solid #1e293b;font-size:13px'><span><b>Tag #{_esc(t['id'])}</b> (${t['amount']:,.2f}) — Age {_age_days(t['created_at'])}d</span><a class='btn sm' href='/portal/{te}/sb440-notice/{_esc(t['id'])}' target='_blank'>Day-25+ SB 440 Notice &rarr;</a></div>" for t in mt["tks"][:12]) or "<div class='mut'>Held quietly until Day 25+ so Day-1 GC tags stay 100% cooperative.</div>"
    ab_sel = "selected" if co.get("ab1198_35m") else ""
    draw_def = mt["draw"]["due"] or 85000.0
    return _pg("2026–2027 CA Law & Pre-Draw COI Shield", f"""
    <div style='{FX};margin-bottom:12px'><a href='/portal/{te}'>&larr; Command Center</a><span class='ok'>SB 440 • SB 61 • JAN 2027 SB 342 • PRE-DRAW COI ARMED</span></div>
    <div class='g2'>
      <form class='card' method='post' action='/portal/{te}/compliance'><b>1. 2027 SB 342 Lien Watchdog &amp; Day-28 Silent Accounting-Freeze Blocker</b>
        <div class='g2'><div><label>CSLB #</label><input name='cslb_license' value='{_esc(co.get("cslb_license",""))}'></div><div><label>CSLB Exp (SB 342)</label><input type='date' name='cslb_exp' value='{_esc(co.get("cslb_exp",""))}'></div></div>
        <div class='g2'><div><label>Workers' Comp Exp (§ 7125)</label><input type='date' name='wc_exp' value='{_esc(co.get("wc_exp",""))}'></div><div><label>DIR Exp (2027 SB 909)</label><input type='date' name='dir_exp' value='{_esc(co.get("dir_exp",""))}'></div></div>
        <div class='g2'><div><label>GL Insurance COI Exp</label><input type='date' name='coi_exp' value='{_esc(co.get("coi_exp",""))}'></div><div><label>City Business Tax Lic Exp</label><input type='date' name='city_lic_exp' value='{_esc(co.get("city_lic_exp",""))}'></div></div>
        <div class='g2'><div><label>Prime Ret % (SB 61 Max 5%)</label><input type='number' step='0.5' min='0' max='5' name='prime_ret_pct' value='{mt["eff_ret"]:.1f}'></div><div><label>Jul 2027 AB 1198 ($35M+)</label><select name='ab1198_35m'><option value='0'>Standard</option><option value='1' {ab_sel}>AB 1198 Escalation</option></select></div></div>
        <button class='btn grn sm' type='submit'>Save Statutory &amp; COI Pre-Clearance</button></form>
      <div class='card'><b>2. B&amp;P § 7108.5 150% Dispute-Cap Unlocker</b>
        <form method='post' action='/portal/{te}/compliance'><input type='hidden' name='form_kind' value='dispute'><div class='g2'><div><label>Draw Billed ($)</label><input type='number' name='draw_amt' value='{draw_def:.0f}'></div><div><label>Disputed Item ($)</label><input type='number' name='disp_amt' value='4000'></div></div><button class='btn sm' type='submit'>Calculate Mandatory Immediate Release &rarr;</button></form>{disp_res}
        <hr style='border:none;border-top:1px solid #1e293b;margin:10px 0'><b>3. Day-25+ Certified SB 440 Notices</b>{tkl}</div>
    </div>""")

@router.get("/portal/{tok}/sb440-notice/{tid}", response_class=HTMLResponse)
def sb440_letter(tok: str, tid: str):
    c = _tc()
    try:
        co = c.execute("SELECT * FROM companies WHERE access_token=?", (tok,)).fetchone()
        if not co:
            raise HTTPException(404)
        cod = dict(co); prj = _get_proj(c, cod["id"])
    finally:
        c.close()
    t = next((x for x in _tks() if str(x["id"]) == str(tid)), {"id": tid, "project": prj["project_name"], "scope": "Extra Work Claim", "amount": 0.0, "created_at": ""})
    age = _age_days(t["created_at"]); mo = round(t["amount"] * 0.02, 2); ret_c = float(cod.get("prime_ret_pct") or 5.0)
    return HTMLResponse(f"<!doctype html><html><head><meta charset='utf-8'><title>SB 440 Notice #{_esc(tid)}</title></head><body style='font-family:Arial;max-width:760px;margin:20px auto;padding:24px;line-height:1.55'><button onclick='window.print()' style='padding:9px 16px;background:#16a34a;color:#fff;border:none;font-weight:700;margin-bottom:12px'>Print Certified SB 440 Notice</button><div style='border:3px solid #000;padding:24px'><h2>STATUTORY CLAIM &amp; PASS-THROUGH NOTICE (CA CIV. CODE § 8850 / SB 440)</h2><p><b>Claimant:</b> {_esc(cod['company_name'])} | <b>GC:</b> {_esc(prj['gc_name'])} | <b>Owner:</b> {_esc(prj['owner_name'])} | <b>Project:</b> {_esc(t['project'])} | <b>Claim #{_esc(tid)}</b> (${t['amount']:,.2f} • Age {age}d)</p><p>Pursuant to CA Civil Code § 8850, Direct Contractor must pass through or state statutory grounds in writing within <b>30 days</b> (no settlement without Claimant written consent); Owner must respond in <b>30 days</b> and pay undisputed sums within <b>60 days</b> or incur <b>2%/month (${mo:,.2f}/mo — 24%/yr)</b> interest + 30+10 day stop-work rights. Retention capped at {ret_c:.1f}% (SB 61).</p></div></body></html>")

@router.get("/lender-vault/{vtok}", response_class=HTMLResponse)
@router.post("/lender-vault/{vtok}", response_class=HTMLResponse)
async def lender_vault(vtok: str, req: Request):
    b = _burl(req.scope); c = _tc()
    try:
        co_row = c.execute("SELECT * FROM companies WHERE vault_token=?", (vtok,)).fetchone()
        if not co_row:
            raise HTTPException(404)
        co = dict(co_row); mt = _metrics(co); prj, m = mt["prj"], mt["draw"]
        net_due = max(0.0, round(mt["gross_earned"] - mt["act_ret"] - m["lpc"], 2))
        seal = hashlib.sha256(f"{co['company_name']}|{prj['project_name']}|D{prj['draw_number']}|{net_due:.2f}".encode()).hexdigest()[:20].upper()
        if req.method == "POST":
            f = await _frm(req)
            if f.get("supplier_name"):
                c.execute("INSERT INTO prelim_notices(company_id,supplier_name,prelim_amount,waiver_status,payment_rail,created_at) VALUES(?,?,?,?,?,?)",
                    (co["id"], f["supplier_name"], float(f.get("prelim_amount") or 0), f.get("waiver_status", "§ 8134 Unconditional Exchanged"), f.get("payment_rail", "Same-Day ACH (2/10 Early-Pay)"), datetime.utcnow().strftime("%Y-%m-%d")))
            elif f.get("name"):
                c.execute("INSERT INTO lender_approvals(company_id,draw_number,approver_role,approver_name,org_name,amount,sha_seal,signed_at) VALUES(?,?,?,?,?,?,?,?)",
                    (co["id"], prj["draw_number"], f.get("role", "Loan Agency / Bank"), f["name"], f.get("org", ""), net_due, seal, datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")))
            c.commit(); _bkup()
        aps = c.execute("SELECT * FROM lender_approvals WHERE company_id=? AND draw_number=? ORDER BY id DESC", (co["id"], prj["draw_number"])).fetchall()
        pre = c.execute("SELECT * FROM prelim_notices WHERE company_id=? ORDER BY id DESC", (co["id"],)).fetchall()
        bails = c.execute("SELECT * FROM stored_bailments WHERE company_id=? ORDER BY id DESC LIMIT 6", (co["id"],)).fetchall()
        dels = [dict(r) for r in c.execute("SELECT * FROM dock_deliveries WHERE company_id=? ORDER BY id DESC LIMIT 6", (co["id"],)).fetchall()]
    finally:
        c.close()

    lic = "<span class='wt' style='background:#7f1d1d;color:#fecaca'>PRE-DRAW WATCHDOG ALERT</span>" if mt["alerts"] else "<span class='ok'>LOAN-IN-BALANCE • SB 342 • COI • CALGREEN EPD VERIFIED</span>"
    ap_h = "".join(f"<div class='card' style='border-color:#22c55e;padding:9px;{FX}'><b style='color:#4ade80'>{_esc(a['approver_role'])} APPROVED: {_esc(a['approver_name'])} ({_esc(a['org_name'])})</b><code>SEAL {a['sha_seal']}</code></div>" for a in aps)
    p_tr = "".join(f"<tr><td><b>{_esc(p['supplier_name'])}</b></td><td>${p['prelim_amount']:,.2f}</td><td>{_esc(p['payment_rail'])}</td><td><span class='ok'>{_esc(p['waiver_status'])}</span></td></tr>" for p in pre) or "<tr><td colspan='4' class='mut'>Log CA § 8200 20-Day Prelim suppliers below for zero-diversion direct payout &amp; 60-sec ALTA 33-06 Title endorsement.</td></tr>"
    bl_h = "".join(f"<div style='{FX};padding:4px 0;font-size:13px'><span><b>{_esc(x['item_desc'])}</b> — ${x['declared_value']:,.2f} ({_esc(x['gc_verified_by'] or 'Pending Custody Tap')})</span><a href='{b}/bailment/{x['bail_token']}' target='_blank'>UCC Bill of Sale</a></div>" for x in bails) or "<div class='mut'>No off-site/Connex stored bailments billed this period.</div>"
    epd_h = "".join(f"<div class='mut' style='font-size:12.5px'>• <b>{_esc(d.get('vendor_and_items',''))}</b> — <span style='color:#4ade80'>{_epd_tag(d.get('vendor_and_items',''))}</span></div>" for d in dels) or "<div class='mut'>Auto-populates from jobsite BOL texts for C-PACE / Green-Loan compliance.</div>"

    return _pg("ALTA 33 Title, Loan Agency & Construction Bank Draw Vault", f"""
    <div style='{FX};margin-bottom:10px'><span class='pill'>ZERO-CUSTODY LOAN AGENCY • CONSTRUCTION BANK • ALTA 33-06 TITLE VAULT</span><code>SHA-256: {seal}</code></div>
    <div class='card' style='border-color:#2563eb;{FX}'><div><h1 style='font-size:21px;margin:0'>{_esc(prj['project_name'])} — Draw #{prj['draw_number']} (${net_due:,.2f} Verified Net Due)</h1><span class='mut'>Claimant: <b>{_esc(co['company_name'])}</b> • GC: <b>{_esc(prj['gc_name'])}</b> • Col-F Stored Bailments: <b>${mt['st_sum']:,.2f}</b> • SB 61 Ret ({mt['eff_ret']:.1f}%): <b>${mt['act_ret']:,.2f}</b></span></div>{lic}</div>
    {ap_h}
    <div class='card'><b>Zero-Diversion CA § 8200 20-Day Prelim &amp; Direct Supplier Settlement Matrix (ALTA 33-06 Clearance)</b>
      <table class='t'><thead><tr><th>20-Day Prelim Supplier</th><th>Invoice / Prelim $</th><th>Direct Settlement Rail</th><th>Statutory Waiver</th></tr></thead><tbody>{p_tr}</tbody></table>
      <form method='post' action='/lender-vault/{_esc(vtok)}' style='display:grid;grid-template-columns:1.2fr .8fr 1.2fr 1.1fr auto;gap:7px;margin-top:10px'>
        <input name='supplier_name' required placeholder='Supplier (e.g. L&amp;W Supply)'><input type='number' step='0.01' name='prelim_amount' required placeholder='Amount ($)'><select name='payment_rail'><option>Same-Day ACH (2/10 Early-Pay Split)</option><option>Instant Virtual Card at Par (Day-5 Pay)</option></select><select name='waiver_status'><option>§ 8134 Unconditional Exchanged</option><option>§ 8132 Conditional On File</option></select><button class='btn sm' type='submit'>+ Match Prelim</button></form></div>
    <div class='g2'><div class='card'><b>G703 Col-F UCC Stored-Material Bailments (${mt['st_sum']:,.2f})</b>{bl_h}</div><div class='card'><b>C-PACE / CalGreen Embodied-Carbon &amp; Local-Haul Ledger</b>{epd_h}</div></div>
    <form class='card' method='post' action='/lender-vault/{_esc(vtok)}' style='border-color:#16a34a'>
      <b>1-Tap Remote Desk-Audit Approval (Bank Inspector / SBA-HUD-C-PACE Loan Agency / Title Officer)</b>
      <div class='g3'><select name='role'><option>Construction Bank / Loan Agency Officer</option><option>Remote Bank Draw Inspector (Desk Audit)</option><option>Title Officer (ALTA 33-06 Endorsement)</option><option>Project Owner / GC Controller</option></select><input name='name' required placeholder='Approver Full Name *'><input name='org' required placeholder='Bank / Agency / Title Co *'></div>
      <button class='btn grn' type='submit'>Certify Loan-in-Balance &amp; Approve Draw #{prj['draw_number']} (${net_due:,.2f}) &rarr;</button></form>""")

@router.get("/mandate-pack", response_class=HTMLResponse)
def mandate_pack():
    return _pg("CSI 01 29 00 Bid Spec & Bank Loan Commitment Riders", f"""
    <div style='{FX};margin-bottom:12px'><a href='/lender-agency'>&larr; Bank &amp; Loan Agency Hub</a><button class='btn grn sm' onclick='window.print()'>Print Spec &amp; Loan Riders</button></div>
    <div class='card'><h2>1. Construction Bank / SBA 504 / HUD / C-PACE Loan Commitment Rider</h2>
      <div class='card' style='background:#0b1120;font-family:monospace;font-size:12.5px;line-height:1.6'>BORROWER DRAW &amp; ANTI-DIVERSION COVENANT: To qualify for expedited remote desk-audit disbursements, G703 Column-F stored-material funding, and green-tranche pricing, Borrower and Direct Contractor shall maintain active project indexing via Revision to Revenue ({SMS_D}). All G703 progress lines shall link contemporaneous pre-cover wall passports and active B&amp;P § 7031 (SB 342) licensure/Workers' Comp checks; § 8200 20-Day Preliminary Notice suppliers shall settle via direct ACH/virtual-card rail against simultaneous § 8134 waivers for ALTA 33-06 endorsement.</div></div>
    <div class='card'><h2>2. CSI MasterFormat Section 01 29 00 — Bid Package Specification</h2>
      <div class='card' style='background:#0b1120;font-family:monospace;font-size:12.5px;line-height:1.6'>1.04 ZERO-APP FIELD VERIFICATION, STORED BAILMENTS &amp; SELF-BUILDING CLOSEOUT: Trade contractors shall log field extra-work quantities, dock BOLs (auto-tagging CalGreen EPDs), UCC stored-material bailments, and pre-cover IOR/MEP wall passports via SMS/NFC clearinghouse ({SMS_D}) at $0 cost to Owner, Lender, and Direct Contractor.</div></div>""")

@router.get("/portal/{tok}/qr-poster-es", response_class=HTMLResponse)
def qr_bilingual(tok: str):
    c = _tc()
    try:
        co = c.execute("SELECT * FROM companies WHERE access_token=?", (tok,)).fetchone()
        if not co:
            raise HTTPException(404)
        fm = c.execute("SELECT default_project FROM foremen WHERE company_id=? LIMIT 1", (co["id"],)).fetchone()
    finally:
        c.close()
    prj = (fm["default_project"] if fm and fm["default_project"] else "Jobsite").strip()
    u = json.dumps(f"sms:{SMS_E}?&body={urllib.parse.quote(prj + ' ')}")
    return HTMLResponse(f"<!doctype html><html><head><meta charset='utf-8'><title>EN/ES Crew QR</title><script src='https://cdnjs.cloudflare.com/ajax/libs/qrcodejs/1.0.0/qrcode.min.js'></script></head><body style='font-family:Arial;text-align:center;padding:16px'><button onclick='window.print()' style='padding:9px 18px;font-weight:700;margin-bottom:10px'>Print EN/ES Gangbox Poster</button><div style='max-width:690px;margin:0 auto;border:6px solid #000;padding:18px;border-radius:12px'><b>{_esc(co['company_name'])}</b><h1 style='font-size:24px;margin:5px 0'>ZERO PAPERWORK — TEXT IN 10 SECONDS / CERO PAPELES</h1><div id='q' style='display:inline-block;padding:8px;border:3px solid #000'></div><h2>SMS: {SMS_D}</h2><div style='display:grid;grid-template-columns:1fr 1fr;gap:10px;text-align:left;font-size:12.5px;line-height:1.5'><div style='background:#f1f5f9;border:2px solid #000;padding:10px'><b>ENGLISH:</b><br>• <b>Daily Report:</b> 'DAILY 6 men L3 framing'<br>• <b>Extra T&amp;M:</b> '{_esc(prj)} 2 framers 4 hrs clash'<br>• <b>Stored Cash:</b> 'STORED $35000 frames bay 2'<br>• <b>Closeout:</b> 'ATTIC 4 bxs tile Rm 104'<br>• <b>Blocked / Off-Rent:</b> 'BLOCKED...' / 'OFFRENT...'</div><div style='background:#eff6ff;border:2px solid #000;padding:10px'><b>ESPAÑOL:</b><br>• <b>Reporte Diario:</b> 'REPORTE 6 hombres L3'<br>• <b>Extra T&amp;M:</b> '{_esc(prj)} 2 carpinteros 4 horas'<br>• <b>Material Guardado:</b> 'ALMACENADO $35000 marcos'<br>• <b>Cierre:</b> 'CIERRE 4 cajas plafon Rm 104'<br>• <b>Bloqueado / Renta:</b> 'BLOQUEADO...' / 'FUERA DE RENTA...'</div></div></div><script>new QRCode(document.getElementById('q'),{{text:{u},width:175,height:175}});</script></body></html>")

@router.get("/portal/{tok}/gate-qr", response_class=HTMLResponse)
def gate_qr(tok: str):
    c = _tc()
    try:
        co = c.execute("SELECT * FROM companies WHERE access_token=?", (tok,)).fetchone()
        if not co:
            raise HTTPException(404)
        fm = c.execute("SELECT default_project FROM foremen WHERE company_id=? LIMIT 1", (co["id"],)).fetchone()
    finally:
        c.close()
    prj = (fm["default_project"] if fm and fm["default_project"] else "Jobsite").strip()
    u = json.dumps(f"sms:{SMS_E}?&body={urllib.parse.quote('DELIVERED ' + prj + ' - Vendor & BOL #: ')}")
    return HTMLResponse(f"<!doctype html><html><head><meta charset='utf-8'><title>Gate Delivery QR</title><script src='https://cdnjs.cloudflare.com/ajax/libs/qrcodejs/1.0.0/qrcode.min.js'></script></head><body style='font-family:Arial;text-align:center;padding:20px'><button onclick='window.print()' style='padding:9px 18px;font-weight:700;margin-bottom:10px'>Print Weatherproof Gate BOL Sign</button><div style='max-width:600px;margin:0 auto;border:6px solid #000;padding:22px;border-radius:12px'><b>{_esc(co['company_name'])} — {_esc(prj)}</b><h1 style='font-size:28px;margin:8px 0'>DELIVERY &amp; RENTAL DRIVERS:<br>SCAN TO LOG BOL FOR 5-DAY PAYOUT</h1><div id='q' style='display:inline-block;padding:12px;border:3px solid #000'></div><h2>TEXT BOL PHOTO: {SMS_D}</h2><p style='font-size:14px;font-weight:700'>Auto-Matches 3-Way AP + CalGreen EPD + Direct Bank Draw Settlement</p></div><script>new QRCode(document.getElementById('q'),{{text:{u},width:200,height:200}});</script></body></html>")