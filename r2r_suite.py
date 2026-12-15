from __future__ import annotations
import atexit, base64, csv, hashlib, hmac, html, io, json, os, re, secrets, shutil, sqlite3, threading, time, urllib.parse, urllib.request
from datetime import datetime
from pathlib import Path
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

router = APIRouter()
APP_DIR = Path(__file__).resolve().parent
IS_RENDER_DISK = (os.name != "nt") and os.path.isdir("/var/data")
PERSIST_ROOT = Path(os.getenv("R2R_DATA_DIR", "/var/data" if IS_RENDER_DISK else str(APP_DIR / "r2r_data")))
TENANT_DB = PERSIST_ROOT / "r2r_tenants.db"
SMS_DISP, SMS_E164 = "(707) 940-5493", "+17079405493"
_BG_STARTED = False

CSS = """*{box-sizing:border-box}body{font-family:system-ui,-apple-system,sans-serif;background:#0b1120;color:#f8fafc;margin:0}
a{color:#38bdf8}.wrap{max-width:1000px;margin:0 auto;padding:22px 16px 56px}
.pill{display:inline-block;background:#1e3a8a;color:#93c5fd;font-size:11px;font-weight:800;padding:4px 11px;border-radius:99px;text-transform:uppercase}
.card{background:#131c31;border:1px solid #26334d;border-radius:12px;padding:16px;margin-bottom:13px}
.flex{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px}
.btn{display:inline-block;background:#2563eb;color:#fff!important;text-decoration:none;padding:10px 16px;border-radius:8px;font-weight:700;font-size:13px;border:none;cursor:pointer}
.btn.grn{background:#16a34a}.btn.tl{background:#0f766e}.btn.sl{background:#334155}.btn.amb{background:#d97706}.btn.sm{padding:6px 11px;font-size:12px}
input,select,textarea{width:100%;padding:9px 11px;margin:4px 0 10px;border-radius:8px;border:1px solid #334155;background:#0b1120;color:#f8fafc;font-size:14px}
label{display:block;font-size:11px;font-weight:700;color:#cbd5e1;text-transform:uppercase}
.g2{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:14px}
.g3{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:11px;margin-bottom:16px}
.kpi{background:#131c31;border:1px solid #26334d;border-radius:10px;padding:13px}.kpi b{display:block;font-size:21px;color:#38bdf8;margin-top:4px}
.mut{color:#94a3b8;font-size:13px}.ok{background:#14532d;color:#86efac;font-size:11px;padding:3px 8px;border-radius:99px;font-weight:800}
.wt{background:#78350f;color:#fde68a;font-size:11px;padding:3px 8px;border-radius:99px;font-weight:800}
table.t{width:100%;border-collapse:collapse;font-size:13px}table.t th,table.t td{padding:8px 7px;border-bottom:1px solid #1e293b;text-align:left}
canvas.pad{width:100%;height:155px;background:#fff;border-radius:8px;touch-action:none;cursor:crosshair;display:block;border:2px solid #475569}"""

SIG_JS = """<script>function initPad(cid,hid){const c=document.getElementById(cid);if(!c)return null;const x=c.getContext('2d');
let d=false,ink=false;x.lineWidth=2.5;x.lineCap='round';x.strokeStyle='#0f172a';
const pt=e=>{const r=c.getBoundingClientRect(),p=e.touches?e.touches[0]:e;return{x:(p.clientX-r.left)*(c.width/r.width),y:(p.clientY-r.top)*(c.height/r.height)}};
c.addEventListener('pointerdown',e=>{d=true;ink=true;const p=pt(e);x.beginPath();x.moveTo(p.x,p.y)});
c.addEventListener('pointermove',e=>{if(!d)return;const p=pt(e);x.lineTo(p.x,p.y);x.stroke()});
window.addEventListener('pointerup',()=>d=false);
return{clear:()=>{x.clearRect(0,0,c.width,c.height);ink=false},cap:()=>{if(!ink){alert('Please sign on the white pad first.');return false}document.getElementById(hid).value=c.toDataURL('image/png');return true}}}</script>"""

PRESETS = {
    "drywall_framing": [("010","Mobilization, BIM & Layout",18500),("020","Exterior & Corridor Metal Framing",68000),("030","Backing, Blocking & Seismic Bracing",24000),("040","Shaftwalls, 1st-Side Gypsum & Insulation",52000),("050","2nd-Side Hanging & Firestopping",64000),("060","Taping, Topping & Level 4/5 Finish",58500)],
    "electrical": [("010","Mobilization, Submittals & Temp Power",22000),("020","Underground & Slab Conduit Rough",48000),("030","Branch Conduit, Boxes & Hangers",74000),("040","Switchgear, Panels & Feeder Wire",86000),("050","Fixtures, Devices & Title 24 Trim",62000)],
    "plumbing": [("010","Mobilization & Sleeving",19000),("020","Underground Sanitary/Storm Rough",56000),("030","Domestic Water & Med-Gas Piping",82000),("040","Carriers, Valves & Trim-Out",68000)],
    "hvac": [("010","Mobilization & Shop Drawings",24000),("020","Main Trunk Duct & Fire Dampers",78000),("030","VAVs, Branch Ducts & Piping",66000),("040","Equipment Set, TAB & Closeout",95000)],
}

WAIVERS = {
    "8132": ("CONDITIONAL WAIVER AND RELEASE ON PROGRESS PAYMENT","CA Civil Code § 8132","NOTICE: THIS DOCUMENT WAIVES THE CLAIMANT'S LIEN, STOP PAYMENT NOTICE, AND PAYMENT BOND RIGHTS EFFECTIVE ON RECEIPT OF PAYMENT. A PERSON SHOULD NOT RELY ON THIS DOCUMENT UNLESS SATISFIED THAT THE CLAIMANT HAS RECEIVED PAYMENT.","This document waives and releases lien, stop payment notice, and payment bond rights the claimant has for labor and service provided, and equipment and material delivered, to the customer on this job through the Through Date below, effective only upon receipt of payment in the check amount stated below."),
    "8134": ("UNCONDITIONAL WAIVER AND RELEASE ON PROGRESS PAYMENT","CA Civil Code § 8134","NOTICE TO CLAIMANT: THIS DOCUMENT WAIVES AND RELEASES LIEN, STOP PAYMENT NOTICE, AND PAYMENT BOND RIGHTS UNCONDITIONALLY AND STATES THAT YOU HAVE BEEN PAID FOR GIVING UP THOSE RIGHTS. THIS DOCUMENT IS ENFORCEABLE AGAINST YOU IF YOU SIGN IT, EVEN IF YOU HAVE NOT BEEN PAID.","The claimant has received and accepted progress payment in the sum stated below and unconditionally waives rights through the Through Date below, except unpaid retention and disputed/unpaid extras."),
    "8136": ("CONDITIONAL WAIVER AND RELEASE ON FINAL PAYMENT","CA Civil Code § 8136","NOTICE: THIS DOCUMENT WAIVES THE CLAIMANT'S LIEN, STOP PAYMENT NOTICE, AND PAYMENT BOND RIGHTS EFFECTIVE ON RECEIPT OF PAYMENT. A PERSON SHOULD NOT RELY ON THIS DOCUMENT UNLESS SATISFIED THAT THE CLAIMANT HAS RECEIVED PAYMENT.","This document waives all lien, stop payment notice, and payment bond rights for all work on this job, effective only upon receipt of final payment (including retention) in the amount below."),
    "8138": ("UNCONDITIONAL WAIVER AND RELEASE ON FINAL PAYMENT","CA Civil Code § 8138","NOTICE TO CLAIMANT: THIS DOCUMENT WAIVES AND RELEASES LIEN, STOP PAYMENT NOTICE, AND PAYMENT BOND RIGHTS UNCONDITIONALLY AND STATES THAT YOU HAVE BEEN PAID FOR GIVING UP THOSE RIGHTS.","The claimant has been paid in full for all labor, services, equipment, and material on this job and unconditionally releases all rights except listed disputed claims."),
}

PRICE_RE = re.compile(r"\$\s?\d[\d,]*(?:\.\d{2})?")

def _hide_dollars(txt: str) -> str:
    return PRICE_RE.sub("[Priced to PM]", txt or "")

def _http_post(url: str, data_dict: dict, user: str, pwd: str = "") -> tuple[int, dict]:
    body = urllib.parse.urlencode(data_dict).encode("utf-8")
    tok = base64.b64encode(f"{user}:{pwd}".encode("utf-8")).decode("ascii")
    req = urllib.request.Request(url, data=body, headers={"Authorization": f"Basic {tok}", "Content-Type": "application/x-www-form-urlencoded"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read().decode("utf-8", errors="replace")
            return r.status, (json.loads(raw) if raw.startswith("{") else {})
    except Exception as e:
        return getattr(e, "code", 500), {}

def _page(title: str, body: str, sig: bool = False) -> HTMLResponse:
    sjs = SIG_JS if sig else ""
    return HTMLResponse(f"<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>{html.escape(title)}</title><style>{CSS}</style>{sjs}</head><body><div class='wrap'>{body}</div></body></html>")

def _burl(scope: dict) -> str:
    env = os.getenv("BASE_URL", "").strip().rstrip("/")
    hdrs = {k.decode("latin1").lower(): v.decode("latin1") for k, v in scope.get("headers", [])}
    h = (hdrs.get("x-forwarded-host") or hdrs.get("host") or "").strip()
    if h and "127.0.0.1" not in h and "localhost" not in h:
        return f"https://{h}".rstrip("/")
    return env or "https://fieldtm-engine.onrender.com"

def _ckey() -> str:
    seed = (os.getenv("TWILIO_ACCOUNT_SID", "") or "r2r") + ":r2r-rollcall"
    return os.getenv("CRON_SECRET", "").strip() or hashlib.sha256(seed.encode()).hexdigest()[:14]

def _pslug(name: str) -> str:
    c = re.sub(r"[^a-z0-9]+", "-", (name or "jobsite").lower()).strip("-")[:28] or "jobsite"
    sig = hmac.new(_ckey().encode(), c.encode(), hashlib.sha256).hexdigest()[:10]
    return f"{c}--{sig}"

def _norm10(p: str) -> str:
    d = "".join(ch for ch in (p or "") if ch.isdigit())
    return d[-10:] if len(d) >= 10 else d

async def _form(req: Request) -> dict[str, str]:
    q = urllib.parse.parse_qs((await req.body()).decode("utf-8", errors="replace"), keep_blank_values=True)
    return {k: (v[0].strip() if v else "") for k, v in q.items()}

def _dbs() -> list[Path]:
    s = {p.resolve() for d in (APP_DIR, PERSIST_ROOT if "PERSIST_ROOT" in globals() else ROOT) if d.exists() for p in d.glob("*.db") if p.name != "r2r_tenants.db"}
    tm = APP_DIR / "tm_engine.py"
    if tm.exists():
        for m in re.findall(r'["\']([\w\-]+\.db)["\']', tm.read_text(encoding="utf-8", errors="ignore")):
            if m != "r2r_tenants.db":
                s.add((APP_DIR / m).resolve())
    return sorted(s)

def _cp_db(src: Path, dst: Path) -> None:
    if not src.exists() or src.stat().st_size == 0:
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    a, b = sqlite3.connect(str(src), timeout=12), sqlite3.connect(str(dst), timeout=12)
    try:
        a.backup(b)
    finally:
        b.close(); a.close()

def backup_dbs() -> None:
    if not IS_RENDER_DISK:
        return
    bd = PERSIST_ROOT / "db_backups"
    bd.mkdir(parents=True, exist_ok=True)
    for p in _dbs():
        if p.exists():
            try:
                _cp_db(p, bd / p.name)
            except Exception:
                pass

def _bg_loop() -> None:
    while True:
        time.sleep(25)
        backup_dbs()

def _tconn() -> sqlite3.Connection:
    PERSIST_ROOT.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(TENANT_DB), timeout=15)
    c.row_factory = sqlite3.Row
    return c

def bootstrap() -> None:
    global _BG_STARTED
    PERSIST_ROOT.mkdir(parents=True, exist_ok=True)
    c = _tconn()
    try:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS companies(id INTEGER PRIMARY KEY AUTOINCREMENT,access_token TEXT UNIQUE NOT NULL,company_name TEXT NOT NULL,cslb_license TEXT DEFAULT '',pm_email TEXT DEFAULT '',owner_phone TEXT DEFAULT '',labor_rate REAL DEFAULT 128.0,markup_pct REAL DEFAULT 15.0,project_type TEXT DEFAULT 'private_commercial',plan_tier TEXT DEFAULT 'core_299',stripe_customer_id TEXT DEFAULT '',created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS foremen(id INTEGER PRIMARY KEY AUTOINCREMENT,company_id INTEGER NOT NULL,foreman_name TEXT NOT NULL,phone_digits TEXT NOT NULL,phone_display TEXT NOT NULL,default_project TEXT DEFAULT '',created_at TEXT NOT NULL,UNIQUE(company_id,phone_digits));
        CREATE TABLE IF NOT EXISTS qty_verifications(id INTEGER PRIMARY KEY AUTOINCREMENT,ticket_ref TEXT NOT NULL,project_name TEXT DEFAULT '',signer_name TEXT NOT NULL,signer_title TEXT DEFAULT '',signature_data TEXT NOT NULL,signed_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS clearances(id INTEGER PRIMARY KEY AUTOINCREMENT,company_id INTEGER NOT NULL,clear_token TEXT UNIQUE NOT NULL,clearance_type TEXT NOT NULL,project_name TEXT NOT NULL,zone_desc TEXT NOT NULL,notes TEXT DEFAULT '',created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS clearance_sigs(id INTEGER PRIMARY KEY AUTOINCREMENT,clearance_id INTEGER NOT NULL,trade_role TEXT NOT NULL,signer_name TEXT NOT NULL,signer_company TEXT DEFAULT '',signature_data TEXT NOT NULL,signed_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sov_projects(id INTEGER PRIMARY KEY AUTOINCREMENT,company_id INTEGER NOT NULL,project_name TEXT NOT NULL,gc_name TEXT DEFAULT 'General Contractor',owner_name TEXT DEFAULT 'Project Owner',draw_number INTEGER DEFAULT 1,period_through TEXT DEFAULT '',created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sov_items(id INTEGER PRIMARY KEY AUTOINCREMENT,company_id INTEGER NOT NULL,project_id INTEGER NOT NULL,item_code TEXT NOT NULL,description TEXT NOT NULL,scheduled_value REAL DEFAULT 0,prev_billed REAL DEFAULT 0,pct_complete REAL DEFAULT 0,stored_materials REAL DEFAULT 0,pencil_token TEXT UNIQUE NOT NULL,gc_verified_by TEXT DEFAULT '',gc_verified_pct REAL DEFAULT 0,gc_verified_at TEXT DEFAULT '',gc_sig_data TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS dock_deliveries(id INTEGER PRIMARY KEY AUTOINCREMENT,company_id INTEGER NOT NULL,project_name TEXT NOT NULL,vendor_and_items TEXT NOT NULL,foreman_phone TEXT DEFAULT '',media_url TEXT DEFAULT '',invoice_matched INTEGER DEFAULT 0,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS equipment_offrents(id INTEGER PRIMARY KEY AUTOINCREMENT,company_id INTEGER NOT NULL,offrent_token TEXT UNIQUE NOT NULL,project_name TEXT NOT NULL,equipment_desc TEXT NOT NULL,foreman_phone TEXT DEFAULT '',created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS waiver_signatures(id INTEGER PRIMARY KEY AUTOINCREMENT,company_id INTEGER NOT NULL,project_id INTEGER NOT NULL,waiver_type TEXT NOT NULL,draw_number INTEGER NOT NULL,amount REAL NOT NULL,signer_name TEXT NOT NULL,signer_title TEXT DEFAULT '',sig_data TEXT NOT NULL,signed_at TEXT NOT NULL);
        """)
        c.commit()
    finally:
        c.close()
    if IS_RENDER_DISK:
        pf, lf = PERSIST_ROOT / "tm_files", APP_DIR / "tm_files"
        pf.mkdir(parents=True, exist_ok=True)
        if lf.exists() and not lf.is_symlink():
            for f in lf.iterdir():
                if f.is_file() and not (pf / f.name).exists():
                    shutil.copy2(str(f), str(pf / f.name))
            shutil.rmtree(str(lf)); os.symlink(str(pf), str(lf))
        elif not lf.exists():
            os.symlink(str(pf), str(lf))
        for p in _dbs():
            sn = PERSIST_ROOT / "db_backups" / p.name
            if sn.exists() and sn.stat().st_size > 0:
                _cp_db(sn, p)
        if not _BG_STARTED:
            _BG_STARTED = True
            threading.Thread(target=_bg_loop, daemon=True).start()
            atexit.register(backup_dbs)

def _all_tickets() -> list[dict]:
    tc = _tconn()
    try:
        qset = {str(r["ticket_ref"]) for r in tc.execute("SELECT ticket_ref FROM qty_verifications").fetchall()}
    finally:
        tc.close()
    out, seen = [], set()
    for p in _dbs():
        if not p.exists():
            continue
        c = sqlite3.connect(str(p), timeout=10); c.row_factory = sqlite3.Row
        try:
            if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tickets'").fetchone():
                continue
            cols = {r["name"] for r in c.execute("PRAGMA table_info(tickets)").fetchall()}
            pc = next((x for x in ("foreman_phone","from_phone","sender_phone","phone","from_number") if x in cols), None)
            ic = next((x for x in ("ticket_id","id") if x in cols), None)
            jc = next((x for x in ("project","project_name","job_name","site") if x in cols), None)
            sc = next((x for x in ("scope","summary","raw_text","description","body") if x in cols), None)
            ac = next((x for x in ("total","amount","price","estimated_total") if x in cols), None)
            stc = next((x for x in ("status","sig_status","signed_at") if x in cols), None)
            dc = next((x for x in ("created_at","timestamp","created_on") if x in cols), None)
            for row in c.execute("SELECT * FROM tickets ORDER BY rowid DESC LIMIT 350").fetchall():
                d = dict(row); tid = str(d.get(ic, d.get("id", "")) or "")
                k = f"{p.name}:{tid}"
                if k in seen:
                    continue
                seen.add(k)
                ph = str(d.get(pc, "") or "") if pc else ""
                try:
                    amt = float(str(d.get(ac, 0) or 0).replace("$","").replace(",",""))
                except ValueError:
                    amt = 0.0
                st = str(d.get(stc, "") or "").lower() if stc else ""
                proj_v = str(d.get(jc, "Commercial Jobsite") or "Commercial Jobsite") if jc else "Commercial Jobsite"
                scop_v = str(d.get(sc, "Field T&M Extra") or "Field T&M Extra") if sc else "Field T&M Extra"
                dt_v = str(d.get(dc, "") or "") if dc else ""
                out.append({"id":tid,"project":proj_v,"scope":scop_v,"amount":amt,"is_signed":("signed" in st) or bool(d.get("signed_at")) or (tid in qset),"created_at":dt_v,"foreman_phone":ph,"p10":_norm10(ph)})
        except sqlite3.Error:
            continue
        finally:
            c.close()
    return out

def _def_proj(conn: sqlite3.Connection, cid: int, name: str = "Main Commercial Project") -> sqlite3.Row:
    r = conn.execute("SELECT * FROM sov_projects WHERE company_id=? ORDER BY id ASC LIMIT 1", (cid,)).fetchone()
    if r:
        return r
    td = datetime.utcnow().strftime("%Y-%m-%d")
    cur = conn.execute("INSERT INTO sov_projects(company_id,project_name,period_through,created_at) VALUES(?,?,?,?)", (cid, name, td, td))
    conn.commit()
    return conn.execute("SELECT * FROM sov_projects WHERE id=?", (cur.lastrowid,)).fetchone()

def _draw_math(sov_rows, cors) -> dict:
    orig = prev_g = comp_s = 0.0; lines = []
    for r in sov_rows:
        sv = float(r["scheduled_value"] or 0)
        pv = float(r["prev_billed"] or 0)
        pct = max(0.0, min(100.0, float(r["pct_complete"] or 0)))
        st = max(0.0, float(r["stored_materials"] or 0))
        wn = max(0.0, round(sv * (pct / 100.0) - pv, 2))
        tl = min(sv, round(pv + wn + st, 2)) if sv > 0 else round(pv + wn + st, 2)
        ep = (tl / sv * 100.0) if sv > 0 else pct
        orig += sv; prev_g += pv; comp_s += tl
        lines.append({**dict(r), "work_now": wn, "tot_line": tl, "eff_pct": ep, "ret": round(tl * 0.05, 2)})
    nco = round(sum(x["amount"] for x in cors), 2)
    ctd = round(orig + nco, 2); gc = round(comp_s + nco, 2); ret = round(gc * 0.05, 2)
    elr = round(gc - ret, 2); lpc = round(prev_g * 0.95, 2); due = max(0.0, round(elr - lpc, 2))
    return {"lines":lines,"orig":round(orig,2),"nco":nco,"ctd":ctd,"gc":gc,"ret":ret,"elr":elr,"lpc":lpc,"due":due,"bal":max(0.0,round(ctd-elr,2))}

def _sms_classify(raw: bytes, scope: dict) -> str | None:
    try:
        q = urllib.parse.parse_qs(raw.decode("utf-8", errors="replace"), keep_blank_values=True)
    except Exception:
        return None
    body = (q.get("Body",[""])[0] or "").strip()
    frm = (q.get("From",[""])[0] or "").strip()
    media = (q.get("MediaUrl0",[""])[0] or "").strip()
    if not body:
        return None
    up = body.upper()
    if up in ("START","STOP","UNSTOP","HELP","INFO","Y","YES","N","NO","0") or up.startswith(("ADD ","SEND ")):
        return None
    base, p10, now = _burl(scope), _norm10(frm), datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")

    def _tw(msg: str) -> str:
        return f'<?xml version="1.0" encoding="UTF-8"?><Response><Message>{html.escape(msg)}</Message></Response>'

    def _cid(conn):
        f = conn.execute("SELECT company_id,default_project FROM foremen WHERE phone_digits=? ORDER BY id DESC LIMIT 1",(p10,)).fetchone() if len(p10)==10 else None
        if f:
            return int(f["company_id"]), (f["default_project"] or "Commercial Jobsite")
        co = conn.execute("SELECT id FROM companies ORDER BY id ASC LIMIT 1").fetchone()
        return (int(co["id"]), "Commercial Jobsite") if co else (None, "Jobsite")

    if re.match(r"^(OFF\s*-?\s*RENT|CALL\s+OFF)\b", up):
        desc = re.sub(r"^(OFF\s*-?\s*RENT|CALL\s+OFF)\s*:?\s*","",body,flags=re.I).strip() or "Rental Equipment"
        c = _tconn()
        try:
            cid, prj = _cid(c)
            if not cid:
                return None
            tok = "off_" + secrets.token_urlsafe(9)
            c.execute("INSERT INTO equipment_offrents(company_id,offrent_token,project_name,equipment_desc,foreman_phone,created_at) VALUES(?,?,?,?,?,?)",(cid,tok,prj,desc,frm,now)); c.commit()
        finally:
            c.close()
        return _tw(f"R2R OFF-RENT STOPPED ({now}): {desc} [{prj}]. Proof link: {base}/offrent/{tok}")

    if re.match(r"^(DELIVERED|DELIVERY|PACKING\s+SLIP)\b", up):
        desc = re.sub(r"^(DELIVERED|DELIVERY|PACKING\s+SLIP)\s*:?\s*","",body,flags=re.I).strip() or "Material Delivery"
        c = _tconn()
        try:
            cid, prj = _cid(c)
            if not cid:
                return None
            c.execute("INSERT INTO dock_deliveries(company_id,project_name,vendor_and_items,foreman_phone,media_url,created_at) VALUES(?,?,?,?,?,?)",(cid,prj,desc,frm,media,now)); c.commit()
        finally:
            c.close()
        return _tw(f"R2R 3-Way Dock Delivery Logged: '{desc}' at {prj}. Matched in Pay-App Backbone.")

    pm = re.search(r"\b(100|[1-9]?\d(?:\.\d+)?)\s*%", body)
    has_tm = bool(re.search(r"\b(hr|hrs|hour|hours|extra|t&m|tm|rework|clash|men|framers|electricians|plumbers)\b", body, re.I))
    if pm and (up.startswith(("SOV ","PROGRESS ","PENCIL ")) or not has_tm):
        pct = float(pm.group(1))
        cq = re.sub(r"\b(100|[1-9]?\d(?:\.\d+)?)\s*%|\b(SOV|PROGRESS|PENCIL|complete|completed|done)\b"," ",body,flags=re.I).strip(" -:,.")
        c = _tconn()
        try:
            cid, prj_n = _cid(c)
            if not cid:
                return None
            prj = _def_proj(c, cid, prj_n)
            rows = c.execute("SELECT * FROM sov_items WHERE company_id=? AND project_id=? ORDER BY item_code ASC",(cid,prj["id"])).fetchall()
            qtok = {w.lower() for w in re.findall(r"[a-zA-Z0-9]+", cq) if len(w)>=2}
            best, bsc = None, 0
            for r in rows:
                if r["item_code"].lower() in qtok:
                    best = r; break
                ov = len(qtok & {w.lower() for w in re.findall(r"[a-zA-Z0-9]+", r["description"]) if len(w)>=2})
                if ov > bsc:
                    bsc, best = ov, r
            if not best:
                ptok = "pcl_" + secrets.token_urlsafe(9)
                new_cd = f"{(len(rows)+1)*10:03d}"
                cur = c.execute("INSERT INTO sov_items(company_id,project_id,item_code,description,scheduled_value,pct_complete,pencil_token) VALUES(?,?,?,?,25000,?,?)",(cid,prj["id"],new_cd,cq.title() or "Contract Scope",pct,ptok))
                c.commit(); best = c.execute("SELECT * FROM sov_items WHERE id=?",(cur.lastrowid,)).fetchone()
            else:
                c.execute("UPDATE sov_items SET pct_complete=? WHERE id=?",(pct,best["id"])); c.commit()
            ptok, lbl = best["pencil_token"], f"#{best['item_code']} {best['description']}"
            earn = float(best["scheduled_value"] or 0) * (pct / 100.0)
        finally:
            c.close()
        return _tw(f"R2R Pay-App Updated: {lbl} -> {pct:.0f}% (${earn:,.2f}). GC 5-sec Micro-Pencil verify: {base}/pencil/{ptok}")
    return None

class BackboneSMSMiddleware:
    def __init__(self, app):
        self.app = app
    async def __call__(self, scope, receive, send):
        if scope.get("type")!="http" or scope.get("path")!="/twilio/sms" or scope.get("method")!="POST":
            await self.app(scope, receive, send); return
        chunks, more = [], True
        while more:
            m = await receive()
            if m.get("type")=="http.request":
                chunks.append(m.get("body",b"")); more = m.get("more_body",False)
            elif m.get("type")=="http.disconnect":
                more = False
        raw = b"".join(chunks)
        xml = _sms_classify(raw, scope)
        if xml is not None:
            b = xml.encode("utf-8")
            await send({"type":"http.response.start","status":200,"headers":[(b"content-type",b"application/xml; charset=utf-8"),(b"content-length",str(len(b)).encode())]})
            await send({"type":"http.response.body","body":b,"more_body":False}); return
        sent = False
        async def rep():
            nonlocal sent
            if not sent:
                sent = True; return {"type":"http.request","body":raw,"more_body":False}
            return await receive()
        await self.app(scope, rep, send)

@router.get("/backbone/health")
def health():
    return JSONResponse({"ok":True,"suite":"r2r_complete_backbone","persistent_disk":IS_RENDER_DISK})

@router.get("/", response_class=HTMLResponse)
@router.get("/start", response_class=HTMLResponse)
def storefront():
    return _page("Revision to Revenue — Construction Financial Backbone", f"""
    <div class='flex' style='margin-bottom:24px'><b style='font-size:18px'>REVISION TO REVENUE</b><div><a class='btn sl sm' href='/demo'>15-Sec Live Demo</a> <a class='btn grn sm' href='/checkout?plan=pro'>Start 14-Day Free Trial</a></div></div>
    <span class='pill'>California Specialty Contractors • SB 440 + SB 61 (5% Retention) + G702/G703 Backbone</span>
    <h1 style='font-size:34px;line-height:1.15;margin:14px 0'>One Text Number Runs Your T&amp;M Change Orders, Wall Clearances &amp; Self-Building Monthly Pay Apps.</h1>
    <p class='mut' style='font-size:17px;color:#cbd5e1;max-width:760px'>Zero apps for foremen to download. Zero logins for GC Superintendents. Crews text <b>{SMS_DISP}</b> to lock in SB 440 T&amp;M extras, update Schedule of Values %, log 3-way dock deliveries, stop rental clocks, and generate G702/G703 Pay Apps + California §§ 8132–8138 Lien Waivers automatically.</p>
    <div style='margin:22px 0 32px;display:flex;gap:12px;flex-wrap:wrap'><a class='btn grn' href='/demo'>Try 15-Second Interactive Demo &rarr;</a><a class='btn' href='/checkout?plan=core'>Launch Company Workspace (14 Days Free)</a></div>
    <div class='g3'>
      <div class='card'><b style='color:#38bdf8'>1. Same-Day SB 440 CORs</b><p class='mut'>Priced or Quantities-Only GC Sign-on-Glass stamps California's 30-day review &amp; 60-day 2%/mo interest clock immediately.</p></div>
      <div class='card'><b style='color:#38bdf8'>2. Self-Building Pay Apps</b><p class='mut'>Foremen text SOV % progress; GCs tap 5-sec Micro-Pencil links; signed CORs + 5% SB 61 retention + CA Lien Waivers build themselves.</p></div>
      <div class='card'><b style='color:#38bdf8'>3. Multi-Trade Wall Shield</b><p class='mut'>5-second Ready-to-Cover rough-in &amp; broom-swept zone clearances wipe out unpaid courtesy patches and bogus cleanup back-charges.</p></div>
    </div>
    <div class='g2' style='margin-top:18px'>
      <div class='card' style='border-color:#2563eb'><span class='pill'>Core Unlimited Crew</span><h2 style='margin:8px 0'>$299 <span class='mut'>/ mo (14-Day Free Trial)</span></h2><p class='mut'>Unlimited foremen, SMS T&amp;M, Gangbox QR posters, Quantities-Only GC sign-off, SB 440 tracker &amp; QuickBooks CSV.</p><a class='btn' href='/checkout?plan=core'>Start Core Trial &rarr;</a></div>
      <div class='card' style='border-color:#16a34a'><span class='pill' style='background:#14532d;color:#86efac'>Full Project Backbone</span><h2 style='margin:8px 0'>$499 <span class='mut'>/ mo (14-Day Free Trial)</span></h2><p class='mut'>Everything in Core + Self-Building G702/G703 Pay Apps, CA §§ 8132–8138 Lien Waivers, Ready-to-Cover Shield, 3-Way Dock Match &amp; Off-Rent Stop-Clock.</p><a class='btn grn' href='/checkout?plan=pro'>Start Backbone Trial &rarr;</a></div>
    </div>
    <div class='mut flex' style='margin-top:28px;padding-top:16px;border-top:1px solid #1e293b'><span>SafeCast Global Incorporated (DBA Revision to Revenue) • Santa Rosa, CA</span><span><a href='/onboarding'>Pilot Setup</a> • <a href='/terms'>Terms</a> • <a href='/privacy'>Privacy</a> • <a href='/sms-optin'>SMS Opt-In</a></span></div>""")

@router.get("/demo", response_class=HTMLResponse)
@router.post("/demo", response_class=HTMLResponse)
async def demo_page(req: Request):
    f = await _form(req) if req.method == "POST" else {}
    prj = f.get("project") or "Kaiser Santa Rosa — Level 3 North"
    crew = int(float(f.get("crew") or 2)); hrs = float(f.get("hrs") or 4)
    rate = float(f.get("rate") or 132); mat = float(f.get("mat") or 185); mk = float(f.get("mk") or 15)
    note = f.get("note") or "Re-frame 35 LF corridor soffit at Grid C-4 due to uncoordinated HVAC duct clash."
    mh = crew * hrs; tot = (mh * rate + mat) * (1 + mk / 100.0); ret5 = tot * 0.05
    return _page("15-Second Live Demo — Revision to Revenue", f"""
    <div class='flex' style='margin-bottom:14px'><a href='/start'>&larr; Home</a><a class='btn grn sm' href='/checkout?plan=pro'>Launch My Company Workspace &rarr;</a></div>
    <h1 style='font-size:24px;margin:0 0 14px'>Interactive Field Text &rarr; SB 440 COR &amp; Sign-on-Glass Sandbox</h1>
    <div class='g2'>
      <form class='card' method='post' action='/demo'>
        <label>Project</label><input name='project' value='{html.escape(prj)}'>
        <div class='g2'><div><label>Crew</label><input type='number' name='crew' value='{crew}'></div><div><label>Hours Each</label><input type='number' step='0.5' name='hrs' value='{hrs}'></div></div>
        <div class='g3'><div><label>Rate $/hr</label><input type='number' name='rate' value='{rate:.0f}'></div><div><label>Mat $</label><input type='number' name='mat' value='{mat:.0f}'></div><div><label>OH&amp;P %</label><input type='number' name='mk' value='{mk:.0f}'></div></div>
        <label>Foreman Text / Voice Note</label><textarea name='note' rows='2'>{html.escape(note)}</textarea>
        <button class='btn' style='width:100%' type='submit'>Recalculate SB 440 COR &rarr;</button>
      </form>
      <div class='card' style='border-color:#2563eb'>
        <div class='flex'><b style='color:#4ade80'>Instant Output</b><button type='button' class='btn sl sm' onclick="const el=document.getElementById('pb');el.style.display=el.style.display==='none'?'block':'none'">Toggle Quantities-Only (Hide $)</button></div>
        <p style='font-size:13px;line-height:1.5'><b>{html.escape(prj)}</b> • {crew} Crew &times; {hrs} hrs ({mh:.1f} MH)<br>{html.escape(note)}<br><span class='mut'>CA Civil Code § 8850 (SB 440) 30-day review / 60-day 2%/mo interest clock active.</span></p>
        <div id='pb' style='border-top:1px dashed #334155;padding-top:8px;margin-bottom:10px;font-size:14px'>Total Priced COR: <b style='color:#38bdf8;font-size:18px'>${tot:,.2f}</b> <span class='mut'>(SB 61 5% Max Ret: ${ret5:,.2f})</span></div>
        <input type='hidden' id='dsig'><canvas id='dpad' class='pad' width='420' height='155'></canvas>
        <div style='display:flex;gap:8px;margin-top:8px'><button type='button' class='btn sl' onclick='P.clear()'>Clear</button><button type='button' class='btn grn' style='flex:1' onclick="if(P.cap())document.getElementById('dok').style.display='block'">Test Finger Sign-on-Glass &rarr;</button></div>
        <div id='dok' style='display:none;margin-top:10px;background:#14532d;padding:10px;border-radius:8px;font-size:13px'>Verified &amp; Timestamped! <a href='/onboarding' style='color:#fff;font-weight:800'>Set Up Your Company in 3 Mins &rarr;</a></div>
      </div>
    </div><script>const P=initPad('dpad','dsig');</script>""", sig=True)

@router.get("/checkout")
def checkout(req: Request, plan: str = Query(default="core")):
    sk = os.getenv("STRIPE_SECRET_KEY", "").strip()
    is_pro = plan.lower() == "pro"
    tier = "pro_499" if is_pro else "core_299"
    if not sk:
        return RedirectResponse(f"/onboarding?plan={tier}", 303)
    base = _burl(req.scope)
    st, data = _http_post("https://api.stripe.com/v1/checkout/sessions", {
        "mode":"subscription","subscription_data[trial_period_days]":"14","success_url":f"{base}/onboarding?plan={tier}","cancel_url":f"{base}/start",
        "line_items[0][price_data][currency]":"usd","line_items[0][price_data][unit_amount]":"49900" if is_pro else "29900",
        "line_items[0][price_data][recurring][interval]":"month","line_items[0][price_data][product_data][name]":f"Revision to Revenue ({tier})","line_items[0][quantity]":"1"
    }, sk, "")
    if st in (200, 201) and data.get("url"):
        return RedirectResponse(data["url"], 303)
    return RedirectResponse(f"/onboarding?plan={tier}", 303)

@router.get("/onboarding", response_class=HTMLResponse)
def onboarding_get(plan: str = Query(default="pro_499")):
    return _page("3-Minute Company Workspace Setup", f"""
    <span class='pill'>Isolated Multi-Company Setup</span><h1 style='font-size:23px'>Create Your Company Command Center</h1>
    <form class='card' method='post' action='/onboarding'>
      <input type='hidden' name='plan_tier' value='{html.escape(plan)}'>
      <label>Company Legal / DBA Name *</label><input name='company_name' required placeholder='e.g. Sonoma Commercial Drywall, Inc.'>
      <div class='g2'><div><label>CSLB License #</label><input name='cslb_license' placeholder='C-9 #1048291'></div>
      <div><label>Contract Regime</label><select name='project_type'><option value='private_commercial'>Private Commercial (SB 440 + 5% Ret.)</option><option value='public_works'>Public Works</option></select></div></div>
      <div class='g2'><div><label>PM Billing Email *</label><input type='email' name='pm_email' required placeholder='pm@company.com'></div><div><label>Owner / PM Cell *</label><input name='owner_phone' required placeholder='(707) 555-0199'></div></div>
      <div class='g2'><div><label>Loaded Labor Rate ($/hr)</label><input type='number' step='0.01' name='labor_rate' value='128.00'></div><div><label>OH&amp;P Markup (%)</label><input type='number' step='0.1' name='markup_pct' value='15.0'></div></div>
      <div class='g3'><div><label>First Foreman Name</label><input name='foreman_name' placeholder='Sal Martinez'></div><div><label>Foreman Cell</label><input name='foreman_phone' placeholder='(707) 555-0144'></div><div><label>Active Jobsite</label><input name='default_project' placeholder='Kaiser Santa Rosa L3'></div></div>
      <button class='btn grn' style='width:100%;font-size:15px' type='submit'>Launch My Company Command Center &rarr;</button>
    </form>""")

@router.post("/onboarding")
async def onboarding_post(req: Request):
    f = await _form(req); tok = "r2r_" + secrets.token_urlsafe(16); now = datetime.utcnow().isoformat() + "Z"
    c = _tconn()
    try:
        cur = c.execute("INSERT INTO companies(access_token,company_name,cslb_license,pm_email,owner_phone,labor_rate,markup_pct,project_type,plan_tier,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (tok, f.get("company_name") or "Specialty Contractor", f.get("cslb_license",""), f.get("pm_email",""), f.get("owner_phone",""), float(f.get("labor_rate") or 128), float(f.get("markup_pct") or 15), f.get("project_type","private_commercial"), f.get("plan_tier","pro_499"), now))
        cid = cur.lastrowid; prj = f.get("default_project") or "Main Commercial Project"
        for nm, ph in [("Owner / PM", f.get("owner_phone","")), (f.get("foreman_name") or "Foreman", f.get("foreman_phone",""))]:
            if len(_norm10(ph)) == 10:
                c.execute("INSERT OR IGNORE INTO foremen(company_id,foreman_name,phone_digits,phone_display,default_project,created_at) VALUES(?,?,?,?,?,?)", (cid, nm, _norm10(ph), ph, prj, now))
        _def_proj(c, cid, prj); c.commit()
    finally:
        c.close()
    backup_dbs(); return RedirectResponse(f"/portal/{tok}", 303)

@router.get("/portal/{token}", response_class=HTMLResponse)
def portal_home(token: str, req: Request):
    base = _burl(req.scope); c = _tconn()
    try:
        co = c.execute("SELECT * FROM companies WHERE access_token=?", (token,)).fetchone()
        if not co:
            raise HTTPException(404, "Workspace not found")
        fmen = c.execute("SELECT * FROM foremen WHERE company_id=? ORDER BY id DESC", (co["id"],)).fetchall()
        clrs = c.execute("SELECT c.*,(SELECT COUNT(*) FROM clearance_sigs s WHERE s.clearance_id=c.id) AS n FROM clearances c WHERE company_id=? ORDER BY id DESC LIMIT 15", (co["id"],)).fetchall()
    finally:
        c.close()
    pset = {r["phone_digits"] for r in fmen}; tks = [t for t in _all_tickets() if t["p10"] in pset]
    tot = sum(t["amount"] for t in tks); scnt = sum(1 for t in tks if t["is_signed"]); tk_e = html.escape(token)

    f_parts = []
    for r in fmen:
        fn, fp, dp = html.escape(r["foreman_name"]), html.escape(r["phone_display"]), html.escape(r["default_project"])
        f_parts.append(f"<div class='flex' style='padding:5px 0;border-bottom:1px solid #1e293b;font-size:13px'><span><b>{fn}</b> • {fp} ({dp})</span></div>")
    f_rows = "".join(f_parts)

    t_parts = []
    for t in tks:
        tid_e = html.escape(str(t["id"]))
        prj_e = html.escape(t["project"])
        sc_e = html.escape(t["scope"])
        b_cls = "ok" if t["is_signed"] else "wt"
        b_txt = "SIGNED" if t["is_signed"] else "AWAITING GC"
        sms_q = urllib.parse.quote(f"Verify T&M tag #{t['id']}: {base}/sign-qty/{t['id']}")
        slug = _pslug(t["project"])
        t_parts.append(
            f"<div class='card'><div class='flex'><b>#{tid_e} • {prj_e}</b><span class='{b_cls}'>{b_txt}</span></div>"
            f"<p style='margin:7px 0;font-size:14px'>{sc_e}</p>"
            f"<div class='flex'><b style='font-size:18px;color:#38bdf8'>${t['amount']:,.2f}</b><div style='display:flex;gap:6px;flex-wrap:wrap'>"
            f"<a class='btn sm' href='/sign/{tid_e}' target='_blank'>Priced Sign</a>"
            f"<a class='btn sl sm' href='/sign-qty/{tid_e}' target='_blank'>Quantities-Only (No $)</a>"
            f"<a class='btn tl sm' href='sms:?&body={sms_q}'>Text GC</a>"
            f"<a class='btn amb sm' href='/gc-ledger/{slug}' target='_blank'>GC Ledger</a>"
            f"</div></div></div>"
        )
    t_rows = "".join(t_parts) or f"<div class='card mut'>No tickets from registered crew numbers yet. Text an extra to <b>{SMS_DISP}</b> and refresh!</div>"

    c_parts = []
    for r in clrs:
        ct_e, pn_e, zd_e = html.escape(r["clearance_type"]), html.escape(r["project_name"]), html.escape(r["zone_desc"])
        ctok = r["clear_token"]
        csms = urllib.parse.quote(f"Sign off {r['project_name']} ({r['zone_desc']}): {base}/clear/{ctok}")
        c_parts.append(
            f"<div class='card flex'><div><span class='pill'>{ct_e}</span> <b>{pn_e} — {zd_e}</b> <span class='mut'>({r['n']} signed)</span></div>"
            f"<div><a class='btn sl sm' href='/clear/{ctok}' target='_blank'>Open Sheet</a> <a class='btn grn sm' href='sms:?&body={csms}'>Text Co-Trades</a></div></div>"
        )
    c_rows = "".join(c_parts)

    return _page(f"{co['company_name']} — Command Center", f"""
    <div class='flex' style='margin-bottom:16px'><div><h1 style='font-size:22px;margin:0'>{html.escape(co['company_name'])}</h1><span class='mut'>Bookmark this private Company Command Center link</span></div>
      <div style='display:flex;gap:8px;flex-wrap:wrap'><a class='btn amb sm' href='/portal/{tk_e}/backbone'>Pay-App, SOV &amp; CA Lien Waivers &rarr;</a><a class='btn grn sm' href='/portal/{tk_e}/qr-poster' target='_blank'>Print Gangbox QR</a><a class='btn sl sm' href='/portal/{tk_e}/export.csv'>QuickBooks CSV</a></div></div>
    <div class='kpis'><div class='kpi'><span class='mut'>Crew Phones</span><b>{len(fmen)}</b></div><div class='kpi'><span class='mut'>T&amp;M Tickets</span><b>{len(tks)} ({scnt} Signed)</b></div><div class='kpi'><span class='mut'>COR Volume</span><b>${tot:,.2f}</b></div><div class='kpi'><span class='mut'>5% Max Ret (SB 61)</span><b>${tot*0.05:,.2f}</b></div></div>
    <div class='g2'>
      <form class='card' method='post' action='/portal/{tk_e}/foremen'><b>+ Add Crew / Foreman Phone</b><input name='foreman_name' required placeholder='Foreman Name'><input name='foreman_phone' required placeholder='Cell (707) 555-0188'><input name='default_project' placeholder='Jobsite Name'><button class='btn sm' type='submit'>Register Phone</button><div style='margin-top:8px'>{f_rows}</div></form>
      <form class='card' method='post' action='/portal/{tk_e}/clearances'><b>Multi-Trade Ready-to-Cover &amp; Broom-Swept Shield</b><select name='clearance_type'><option value='READY-TO-COVER ROUGH-IN'>Ready-to-Cover Wall/Ceiling Rough-In</option><option value='BROOM-SWEPT TURNOVER (48-HR CURE)'>Broom-Swept Zone Exit (48-Hr Cure)</option></select><input name='project_name' required placeholder='Project Name'><input name='zone_desc' required placeholder='Zone / Corridor / Gridlines'><button class='btn grn sm' type='submit'>Create Multi-Trade Sign-Off Link &rarr;</button></form>
    </div>
    {c_rows}<h2 style='font-size:18px'>Isolated SB 440 Field T&amp;M Ledger</h2>{t_rows}""")

@router.post("/portal/{token}/foremen")
async def add_foreman(token: str, req: Request):
    f = await _form(req); c = _tconn()
    try:
        co = c.execute("SELECT id FROM companies WHERE access_token=?", (token,)).fetchone()
        ph = f.get("foreman_phone", "")
        if co and len(_norm10(ph)) == 10:
            c.execute("INSERT OR REPLACE INTO foremen(company_id,foreman_name,phone_digits,phone_display,default_project,created_at) VALUES(?,?,?,?,?,?)",(co["id"],f.get("foreman_name") or "Foreman",_norm10(ph),ph,f.get("default_project") or "Active Jobsite",datetime.utcnow().isoformat()+"Z")); c.commit()
    finally:
        c.close()
    backup_dbs(); return RedirectResponse(f"/portal/{token}", 303)

@router.post("/portal/{token}/clearances")
async def add_clr(token: str, req: Request):
    f = await _form(req); c = _tconn()
    try:
        co = c.execute("SELECT id FROM companies WHERE access_token=?", (token,)).fetchone()
        if co:
            c.execute("INSERT INTO clearances(company_id,clear_token,clearance_type,project_name,zone_desc,created_at) VALUES(?,?,?,?,?,?)",(co["id"],"clr_"+secrets.token_urlsafe(10),f.get("clearance_type") or "READY-TO-COVER",f.get("project_name") or "Jobsite",f.get("zone_desc") or "Zone",datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"))); c.commit()
    finally:
        c.close()
    backup_dbs(); return RedirectResponse(f"/portal/{token}", 303)

@router.get("/clear/{ctok}", response_class=HTMLResponse)
@router.post("/clear/{ctok}", response_class=HTMLResponse)
async def clr_sheet(ctok: str, req: Request):
    c = _tconn()
    try:
        clr = c.execute("SELECT c.*,co.company_name FROM clearances c JOIN companies co ON co.id=c.company_id WHERE clear_token=?", (ctok,)).fetchone()
        if not clr:
            raise HTTPException(404, "Not found")
        if req.method == "POST":
            f = await _form(req)
            c.execute("INSERT INTO clearance_sigs(clearance_id,trade_role,signer_name,signer_company,signature_data,signed_at) VALUES(?,?,?,?,?,?)",(clr["id"],f.get("trade_role","Trade"),f.get("signer_name","Signer"),f.get("signer_company",""),f.get("sig",""),datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"))); c.commit()
        sigs = c.execute("SELECT * FROM clearance_sigs WHERE clearance_id=? ORDER BY id ASC", (clr["id"],)).fetchall()
    finally:
        c.close()
    sp = []
    for s in sigs:
        tr_e, sn_e, sc_e = html.escape(s["trade_role"]), html.escape(s["signer_name"]), html.escape(s["signer_company"])
        sp.append(f"<div class='card flex' style='padding:9px;border-color:#22c55e'><span><b style='color:#4ade80'>{tr_e}</b> — {sn_e} ({sc_e})</span><span class='mut'>{s['signed_at']}</span></div>")
    s_html = "".join(sp)
    return _page("Multi-Trade Zone Clearance", f"""<div class='card' style='max-width:540px;margin:0 auto'><span class='pill'>{html.escape(clr['clearance_type'])}</span>
      <h2>{html.escape(clr['project_name'])} — {html.escape(clr['zone_desc'])}</h2><p class='mut'>Issued by {html.escape(clr['company_name'])}. Subsequent cut-ins after rough-in sign-off require an authorized Rework T&amp;M ticket; cleanup/punch items require 48-hr cure notice.</p>
      {s_html}<form method='post' action='/clear/{html.escape(ctok)}' onsubmit='return P.cap()'>
        <select name='trade_role'><option>GC Superintendent</option><option>Electrical Foreman</option><option>Plumbing / Med-Gas Foreman</option><option>Mechanical / HVAC Foreman</option><option>Fire Sprinkler</option><option>Framing / Drywall</option></select>
        <div class='g2'><input name='signer_name' required placeholder='Your Full Name *'><input name='signer_company' required placeholder='Company *'></div>
        <input type='hidden' name='sig' id='csig'><canvas id='cpad' class='pad' width='440' height='155'></canvas>
        <div style='display:flex;gap:8px;margin-top:8px'><button type='button' class='btn sl' onclick='P.clear()'>Clear</button><button type='submit' class='btn grn' style='flex:1'>Sign &amp; Verify Zone &rarr;</button></div>
      </form></div><script>const P=initPad('cpad','csig');</script>""", sig=True)

@router.get("/portal/{token}/qr-poster", response_class=HTMLResponse)
def qr_poster(token: str):
    c = _tconn()
    try:
        co = c.execute("SELECT * FROM companies WHERE access_token=?", (token,)).fetchone()
        if not co:
            raise HTTPException(404)
        fm = c.execute("SELECT default_project FROM foremen WHERE company_id=? LIMIT 1", (co["id"],)).fetchone()
    finally:
        c.close()
    prj = (fm["default_project"] if fm and fm["default_project"] else "Jobsite").strip()
    uri_js = json.dumps(f"sms:{SMS_E164}?&body={urllib.parse.quote(prj + ' ')}")
    return HTMLResponse(f"""<!doctype html><html><head><meta charset='utf-8'><title>Gangbox QR</title><script src='https://cdnjs.cloudflare.com/ajax/libs/qrcodejs/1.0.0/qrcode.min.js'></script></head>
    <body style='font-family:Arial,sans-serif;text-align:center;padding:24px'><button onclick='window.print()' style='padding:10px 20px;font-weight:700;margin-bottom:14px'>Print Gangbox QR Poster</button>
    <div style='max-width:600px;margin:0 auto;border:6px solid #000;padding:24px;border-radius:12px'><div style='font-weight:900;font-size:18px'>{html.escape(co['company_name'])}</div>
    <h1 style='font-size:34px;margin:8px 0'>TEXT FIELD UPDATES IN 10 SECONDS</h1><div id='qr' style='display:inline-block;padding:14px;border:3px solid #000;margin:10px auto'></div>
    <div style='font-size:28px;font-weight:900'>TEXT: {SMS_DISP}</div>
    <div style='text-align:left;background:#f1f5f9;border:2px solid #000;padding:14px;margin-top:12px;font-size:15px;line-height:1.6'>
    • <b>T&amp;M Extra:</b> "{html.escape(prj)} 2 framers 4 hrs rework soffit duct clash"<br>• <b>Pay-App SOV %:</b> "Framing 80% complete"<br>• <b>Dock Packing Slip:</b> "DELIVERED 180 shts 5/8 Type X L&amp;W"<br>• <b>Stop Equipment Rental:</b> "OFFRENT 32ft scissor lift north gate"</div></div>
    <script>new QRCode(document.getElementById('qr'),{{text:{uri_js},width:220,height:220}});</script></body></html>""")

@router.get("/portal/{token}/export.csv")
def export_csv(token: str):
    c = _tconn()
    try:
        co = c.execute("SELECT * FROM companies WHERE access_token=?", (token,)).fetchone()
        if not co:
            raise HTTPException(404)
        pset = {r["phone_digits"] for r in c.execute("SELECT phone_digits FROM foremen WHERE company_id=?", (co["id"],)).fetchall()}
    finally:
        c.close()
    buf = io.StringIO(); w = csv.writer(buf); w.writerow(["Ticket_ID","Date","Project","Scope","Status","Gross_COR","Max_5Pct_Retention","Net_Billable"])
    for t in [x for x in _all_tickets() if x["p10"] in pset]:
        st = "SIGNED" if t["is_signed"] else "PENDING"
        w.writerow([t["id"],t["created_at"],t["project"],t["scope"],st,f"{t['amount']:.2f}",f"{t['amount']*0.05:.2f}",f"{t['amount']*0.95:.2f}"])
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition":'attachment; filename="R2R_QuickBooks_CORs.csv"'})

@router.get("/sign-qty/{tid}", response_class=HTMLResponse)
@router.post("/sign-qty/{tid}", response_class=HTMLResponse)
async def sign_qty(tid: str, req: Request):
    t = next((x for x in _all_tickets() if str(x["id"]) == str(tid)), None)
    prj = t["project"] if t else "Commercial Project"
    sc = _hide_dollars(t["scope"] if t else f"Field T&M Tag #{tid}")
    c = _tconn()
    try:
        if req.method == "POST":
            f = await _form(req)
            c.execute("INSERT INTO qty_verifications(ticket_ref,project_name,signer_name,signer_title,signature_data,signed_at) VALUES(?,?,?,?,?,?)",(str(tid),prj,f.get("signer_name","GC Super"),f.get("signer_title","GC Superintendent"),f.get("sig",""),datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"))); c.commit()
        ex = c.execute("SELECT * FROM qty_verifications WHERE ticket_ref=? ORDER BY id DESC LIMIT 1", (str(tid),)).fetchone()
    finally:
        c.close()
    tid_e = html.escape(str(tid))
    if ex:
        sn_e = html.escape(ex["signer_name"]); slug = _pslug(prj)
        return _page("Quantities Verified", f"<div class='card' style='max-width:500px;margin:0 auto;text-align:center;border-color:#22c55e'><span class='ok'>VERIFIED ON GLASS</span><h2>Tag #{tid_e} Quantities Verified</h2><p class='mut'>Signed by {sn_e} at {ex['signed_at']}</p><a class='btn grn' href='/gc-ledger/{slug}'>Open Free GC Project Extra-Work Ledger &rarr;</a></div>")
    return _page("Verify Field Quantities", f"""<div class='card' style='max-width:500px;margin:0 auto'><span class='pill'>QUANTITIES ONLY • NO DOLLAR APPROVAL</span><h2>Tag #{tid_e} • {html.escape(prj)}</h2>
      <div class='card'>{html.escape(sc)}</div><p class='mut'>Signing verifies witnessed field hours/materials only; pricing routes to Project Management.</p>
      <form method='post' action='/sign-qty/{tid_e}' onsubmit='return P.cap()'><input name='signer_name' required placeholder='GC Superintendent Name *'><input name='signer_title' value='GC Field Superintendent'><input type='hidden' name='sig' id='qsig'><canvas id='qpad' class='pad' width='440' height='155'></canvas>
      <div style='display:flex;gap:8px;margin-top:8px'><button type='button' class='btn sl' onclick='P.clear()'>Clear</button><button type='submit' class='btn grn' style='flex:1'>Verify Quantities &rarr;</button></div></form></div><script>const P=initPad('qpad','qsig');</script>""", sig=True)

@router.get("/gc-ledger/{slug}", response_class=HTMLResponse)
def gc_ledger(slug: str):
    pref = slug.rsplit("--", 1)[0] if "--" in slug else slug
    tks = [t for t in _all_tickets() if re.sub(r"[^a-z0-9]+","-",t["project"].lower()).strip("-")[:28] == pref]
    parts = []
    for t in tks:
        tid_e = html.escape(str(t["id"]))
        sc_e = html.escape(_hide_dollars(t["scope"]))
        lbl = "Verified" if t["is_signed"] else "Verify"
        parts.append(f"<div class='card flex'><div><b>Tag #{tid_e}</b> — {sc_e}</div><a class='btn sm' href='/sign-qty/{tid_e}'>{lbl}</a></div>")
    rows = "".join(parts) or "<div class='card mut'>No tags logged yet.</div>"
    return _page("Free GC Project Ledger", f"<span class='pill'>Free For GC Superintendents</span><h1>Live Project T&amp;M Tag Ledger ({len(tks)} Tags)</h1>{rows}<div class='card'><a class='btn grn sm' href='/demo'>Invite Other Project Trades (15-Sec Demo) &rarr;</a></div>")

@router.get("/portal/{token}/backbone", response_class=HTMLResponse)
def backbone_home(token: str, req: Request):
    base = _burl(req.scope); tk_e = html.escape(token); c = _tconn()
    try:
        co = c.execute("SELECT * FROM companies WHERE access_token=?", (token,)).fetchone()
        if not co:
            raise HTTPException(404)
        pset = {r["phone_digits"] for r in c.execute("SELECT phone_digits FROM foremen WHERE company_id=?", (co["id"],)).fetchall()}
        prj = _def_proj(c, co["id"])
        sovs = c.execute("SELECT * FROM sov_items WHERE company_id=? AND project_id=? ORDER BY item_code ASC,id ASC", (co["id"], prj["id"])).fetchall()
        dels = c.execute("SELECT * FROM dock_deliveries WHERE company_id=? ORDER BY id DESC LIMIT 15", (co["id"],)).fetchall()
        offs = c.execute("SELECT * FROM equipment_offrents WHERE company_id=? ORDER BY id DESC LIMIT 15", (co["id"],)).fetchall()
    finally:
        c.close()
    cors = [t for t in _all_tickets() if t["p10"] in pset and t["is_signed"]]
    m = _draw_math(sovs, cors)

    tr_parts = []
    for l in m["lines"]:
        ic_e, ds_e = html.escape(l["item_code"]), html.escape(l["description"])
        ptok = l["pencil_token"]
        badge = f"<span class='ok'>GC {l['gc_verified_pct']:.0f}%</span>" if l["gc_verified_by"] else "<span class='wt'>Logged</span>"
        psms = urllib.parse.quote(f"Verify {l['description']} ({l['eff_pct']:.0f}%): {base}/pencil/{ptok}")
        tr_parts.append(
            f"<tr><td><b>{ic_e}</b></td><td>{ds_e}</td><td>${l['scheduled_value']:,.0f}</td>"
            f"<td><form method='post' action='/portal/{tk_e}/sov/upd' style='display:flex;gap:4px;margin:0'><input type='hidden' name='id' value='{l['id']}'><input type='number' name='pct' value='{l['eff_pct']:.0f}' style='width:62px;margin:0;padding:4px'>% <button class='btn sm' type='submit'>Save</button></form></td>"
            f"<td><b style='color:#38bdf8'>${l['work_now']:,.2f}</b></td><td>{badge}</td>"
            f"<td><a class='btn sl sm' href='/pencil/{ptok}' target='_blank'>Pad</a> <a class='btn tl sm' href='sms:?&body={psms}'>Text GC</a></td></tr>"
        )
    s_tbl = f"<div style='overflow-x:auto'><table class='t'><thead><tr><th>Code</th><th>Description</th><th>Scheduled</th><th>% Complete</th><th>This Period</th><th>Micro-Pencil</th><th>Verify</th></tr></thead><tbody>{''.join(tr_parts)}</tbody></table></div>" if tr_parts else "<div class='mut'>Click <b>Load 1-Click SOV</b> above or add a line below to start your self-building Pay App.</div>"

    d_parts = [f"<div class='mut' style='padding:5px 0;border-bottom:1px solid #1e293b'><b style='color:#f8fafc'>{html.escape(d['vendor_and_items'])}</b> • {d['created_at']}</div>" for d in dels]
    d_rows = "".join(d_parts) or "<div class='mut'>Text <code>DELIVERED 180 shts 5/8 Type X</code> to log dock slips.</div>"

    o_parts = []
    for o in offs:
        eq_e, otok = html.escape(o["equipment_desc"]), o["offrent_token"]
        o_parts.append(f"<div class='flex' style='padding:5px 0;border-bottom:1px solid #1e293b;font-size:13px'><span><b style='color:#4ade80'>{eq_e}</b> • {o['created_at']}</span><a href='/offrent/{otok}' target='_blank'>Proof</a></div>")
    o_rows = "".join(o_parts) or "<div class='mut'>Text <code>OFFRENT 32ft scissor lift</code> to stop rental billing.</div>"

    pn_e, gn_e, on_e = html.escape(prj["project_name"]), html.escape(prj["gc_name"]), html.escape(prj["owner_name"])
    return _page("Self-Building Pay-App & Lien-Waiver Backbone", f"""
    <div class='flex' style='margin-bottom:14px'><div><a href='/portal/{tk_e}'>&larr; Command Center</a><h1 style='font-size:22px;margin:4px 0'>{html.escape(co['company_name'])} — Self-Building G702/G703 &amp; CA Lien-Waiver Backbone</h1></div>
      <div style='display:flex;gap:8px'><a class='btn grn' href='/portal/{tk_e}/draw-packet?waiver=8132' target='_blank'>Open Draw #{prj['draw_number']} + CA § 8132 Waiver &rarr;</a><a class='btn amb' href='/portal/{tk_e}/draw-packet.pdf' target='_blank'>Download PDF</a></div></div>
    <div class='kpis'><div class='kpi'><span class='mut'>Base Contract SOV</span><b>${m['orig']:,.2f}</b></div><div class='kpi'><span class='mut'>Signed SB 440 CORs ({len(cors)})</span><b>${m['nco']:,.2f}</b></div><div class='kpi'><span class='mut'>5% Max Ret (SB 61)</span><b>${m['ret']:,.2f}</b></div><div class='kpi' style='border-color:#16a34a'><span class='mut'>Current Draw #{prj['draw_number']} Due</span><b style='color:#4ade80'>${m['due']:,.2f}</b></div></div>
    <div class='card'>
      <div class='flex' style='margin-bottom:10px'><b>Schedule of Values (G703) — Foremen Text <code>"Framing 80%"</code> to {SMS_DISP}</b>
        <form method='post' action='/portal/{tk_e}/sov/preset' style='display:flex;gap:6px;margin:0'><select name='k' style='margin:0;width:auto;padding:5px'><option value='drywall_framing'>Drywall &amp; Framing Preset</option><option value='electrical'>Electrical Preset</option><option value='plumbing'>Plumbing Preset</option><option value='hvac'>HVAC Preset</option></select><button class='btn sl sm' type='submit'>Load 1-Click SOV</button></form></div>
      {s_tbl}
      <form method='post' action='/portal/{tk_e}/sov/add' style='display:grid;grid-template-columns:80px 1fr 130px auto;gap:8px;margin-top:12px'><input name='code' placeholder='070' required><input name='desc' placeholder='Add SOV Line Description' required><input type='number' name='val' placeholder='45000' required><button class='btn sm' type='submit'>+ Add</button></form>
      <form method='post' action='/portal/{tk_e}/sov/meta' style='display:grid;grid-template-columns:1fr 1fr 1fr auto;gap:8px;margin-top:6px'><input name='project_name' value='{pn_e}' placeholder='Project'><input name='gc_name' value='{gn_e}' placeholder='General Contractor'><input name='owner_name' value='{on_e}' placeholder='Owner'><button class='btn sl sm' type='submit'>Save Parties</button></form>
    </div>
    <div class='g2'><div class='card'><b>3-Way Dock Packing-Slip Match</b>{d_rows}</div><div class='card'><b>Equipment Off-Rent Stop-Clocks</b>{o_rows}</div></div>""")

@router.post("/portal/{token}/sov/preset")
async def sov_preset(token: str, req: Request):
    f = await _form(req); c = _tconn()
    try:
        co = c.execute("SELECT id FROM companies WHERE access_token=?", (token,)).fetchone()
        if co:
            prj = _def_proj(c, co["id"])
            for cd, ds, vl in PRESETS.get(f.get("k","drywall_framing"), PRESETS["drywall_framing"]):
                c.execute("INSERT INTO sov_items(company_id,project_id,item_code,description,scheduled_value,pencil_token) VALUES(?,?,?,?,?,?)",(co["id"],prj["id"],cd,ds,vl,"pcl_"+secrets.token_urlsafe(9)))
            c.commit()
    finally:
        c.close()
    backup_dbs(); return RedirectResponse(f"/portal/{token}/backbone", 303)

@router.post("/portal/{token}/sov/add")
async def sov_add(token: str, req: Request):
    f = await _form(req); c = _tconn()
    try:
        co = c.execute("SELECT id FROM companies WHERE access_token=?", (token,)).fetchone()
        if co:
            prj = _def_proj(c, co["id"])
            c.execute("INSERT INTO sov_items(company_id,project_id,item_code,description,scheduled_value,pencil_token) VALUES(?,?,?,?,?,?)",(co["id"],prj["id"],f.get("code","010"),f.get("desc","Scope"),float(f.get("val") or 0),"pcl_"+secrets.token_urlsafe(9))); c.commit()
    finally:
        c.close()
    return RedirectResponse(f"/portal/{token}/backbone", 303)

@router.post("/portal/{token}/sov/upd")
async def sov_upd(token: str, req: Request):
    f = await _form(req); c = _tconn()
    try:
        co = c.execute("SELECT id FROM companies WHERE access_token=?", (token,)).fetchone()
        if co and f.get("id","").isdigit():
            c.execute("UPDATE sov_items SET pct_complete=? WHERE id=? AND company_id=?",(max(0.0,min(100.0,float(f.get("pct") or 0))),int(f["id"]),co["id"])); c.commit()
    finally:
        c.close()
    return RedirectResponse(f"/portal/{token}/backbone", 303)

@router.post("/portal/{token}/sov/meta")
async def sov_meta(token: str, req: Request):
    f = await _form(req); c = _tconn()
    try:
        co = c.execute("SELECT id FROM companies WHERE access_token=?", (token,)).fetchone()
        if co:
            prj = _def_proj(c, co["id"])
            c.execute("UPDATE sov_projects SET project_name=?,gc_name=?,owner_name=? WHERE id=?",(f.get("project_name") or prj["project_name"],f.get("gc_name") or prj["gc_name"],f.get("owner_name") or prj["owner_name"],prj["id"])); c.commit()
    finally:
        c.close()
    return RedirectResponse(f"/portal/{token}/backbone", 303)

@router.get("/pencil/{ptok}", response_class=HTMLResponse)
@router.post("/pencil/{ptok}", response_class=HTMLResponse)
async def micro_pencil(ptok: str, req: Request):
    c = _tconn()
    try:
        if req.method == "POST":
            f = await _form(req); vp = max(0.0, min(100.0, float(f.get("pct") or 0)))
            c.execute("UPDATE sov_items SET pct_complete=?,gc_verified_pct=?,gc_verified_by=?,gc_verified_at=?,gc_sig_data=? WHERE pencil_token=?",(vp,vp,f.get("by") or "GC Super",datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),f.get("sig",""),ptok)); c.commit()
        r = c.execute("SELECT s.*,p.project_name,co.company_name FROM sov_items s JOIN sov_projects p ON p.id=s.project_id JOIN companies co ON co.id=s.company_id WHERE pencil_token=?", (ptok,)).fetchone()
    finally:
        c.close()
    if not r:
        raise HTTPException(404)
    vb = html.escape(r["gc_verified_by"])
    ok = f"<div class='card' style='border-color:#22c55e;color:#86efac'>Verified {r['gc_verified_pct']:.0f}% by <b>{vb}</b> ({r['gc_verified_at']})</div>" if r["gc_verified_by"] else ""
    pct_v = f"{r['pct_complete']:.0f}"
    return _page("GC 5-Sec Micro-Pencil Check", f"""<div class='card' style='max-width:500px;margin:0 auto'><span class='pill'>5-SEC GC MICRO-PENCIL • PHYSICAL % ONLY</span>
      <h2>{html.escape(r['project_name'])} — #{html.escape(r['item_code'])} {html.escape(r['description'])}</h2>{ok}
      <form method='post' action='/pencil/{html.escape(ptok)}' onsubmit='return P.cap()'><label>Verified Physical % Complete</label><input type='number' name='pct' value='{pct_v}'><label>GC Superintendent Name *</label><input name='by' required placeholder='Full Name'><input type='hidden' name='sig' id='psig'><canvas id='ppad' class='pad' width='440' height='155'></canvas>
      <div style='display:flex;gap:8px;margin-top:8px'><button type='button' class='btn sl' onclick='P.clear()'>Clear</button><button type='submit' class='btn grn' style='flex:1'>Verify Milestone % &rarr;</button></div></form></div><script>const P=initPad('ppad','psig');</script>""", sig=True)

@router.get("/offrent/{otok}", response_class=HTMLResponse)
def offrent_cert(otok: str):
    c = _tconn()
    try:
        r = c.execute("SELECT o.*,co.company_name FROM equipment_offrents o JOIN companies co ON co.id=o.company_id WHERE offrent_token=?", (otok,)).fetchone()
    finally:
        c.close()
    if not r:
        raise HTTPException(404)
    return _page("Off-Rent Stop-Clock Certificate", f"<div class='card' style='max-width:540px;margin:0 auto;border-color:#22c55e'><span class='ok'>OFF-RENT CLOCK STOPPED</span><h2>{html.escape(r['equipment_desc'])}</h2><p><b>Contractor:</b> {html.escape(r['company_name'])}<br><b>Project:</b> {html.escape(r['project_name'])}<br><b>Stopped At:</b> {r['created_at']}<br><b>Certificate:</b> <code>{html.escape(otok)}</code></p><p class='mut'>Rental billing accruing after this UTC timestamp is formally disputed.</p></div>")

@router.get("/portal/{token}/draw-packet", response_class=HTMLResponse)
@router.post("/portal/{token}/draw-packet", response_class=HTMLResponse)
async def draw_packet(token: str, req: Request, waiver: str = Query(default="8132")):
    wc = waiver if waiver in WAIVERS else "8132"; wt, wcite, wnot, wbod = WAIVERS[wc]; tk_e = html.escape(token); c = _tconn()
    try:
        co = c.execute("SELECT * FROM companies WHERE access_token=?", (token,)).fetchone()
        if not co:
            raise HTTPException(404)
        prj = _def_proj(c, co["id"])
        pset = {r["phone_digits"] for r in c.execute("SELECT phone_digits FROM foremen WHERE company_id=?", (co["id"],)).fetchall()}
        sovs = c.execute("SELECT * FROM sov_items WHERE company_id=? AND project_id=? ORDER BY item_code ASC", (co["id"], prj["id"])).fetchall()
        m = _draw_math(sovs, [t for t in _all_tickets() if t["p10"] in pset and t["is_signed"]])
        if req.method == "POST":
            f = await _form(req)
            c.execute("INSERT INTO waiver_signatures(company_id,project_id,waiver_type,draw_number,amount,signer_name,signer_title,sig_data,signed_at) VALUES(?,?,?,?,?,?,?,?,?)",(co["id"],prj["id"],wc,prj["draw_number"],m["due"],f.get("by","Authorized Officer"),f.get("title","Officer"),f.get("sig",""),datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"))); c.commit()
        wsig = c.execute("SELECT * FROM waiver_signatures WHERE company_id=? AND project_id=? AND waiver_type=? ORDER BY id DESC LIMIT 1", (co["id"], prj["id"], wc)).fetchone()
    finally:
        c.close()

    r_parts = []
    for l in m["lines"]:
        st_lbl = "GC Verified" if l["gc_verified_by"] else "Logged"
        r_parts.append(f"<tr><td>{html.escape(l['item_code'])}</td><td>{html.escape(l['description'])}</td><td>${l['scheduled_value']:,.2f}</td><td>${l['prev_billed']:,.2f}</td><td>${l['work_now']:,.2f}</td><td>${l['tot_line']:,.2f} ({l['eff_pct']:.0f}%)</td><td>${l['ret']:,.2f}</td><td>{st_lbl}</td></tr>")
    rows = "".join(r_parts)

    if wsig:
        sd, sn = wsig["sig_data"], html.escape(wsig["signer_name"])
        sblk = f"<div style='border:2px solid #16a34a;padding:10px;margin-top:12px'><img src='{sd}' style='max-height:75px;display:block'><b>Signed:</b> {sn} ({wsig['signed_at']})</div>"
    else:
        sblk = f"<form class='np' method='post' action='/portal/{tk_e}/draw-packet?waiver={wc}' onsubmit='return P.cap()' style='margin-top:12px;border:1px solid #94a3b8;padding:12px'><input name='by' required placeholder='Claimant Signer Name *' style='padding:7px;margin-bottom:6px;width:260px'> <input type='hidden' name='sig' id='wsig'><canvas id='wpad' style='width:380px;height:110px;border:2px solid #000;display:block;background:#fff' width='380' height='110'></canvas><button type='submit' style='margin-top:6px;padding:8px 14px;background:#16a34a;color:#fff;border:none;font-weight:700'>Sign Statutory Waiver on Glass</button></form>"

    return HTMLResponse(f"""<!doctype html><html><head><meta charset='utf-8'><title>Draw #{prj['draw_number']} Packet</title>{SIG_JS}<style>body{{font-family:Arial,sans-serif;background:#e2e8f0;color:#0f172a;margin:0;padding:16px}}.pg{{max-width:880px;margin:0 auto 18px;background:#fff;padding:28px;border:1px solid #cbd5e1;page-break-after:always}}table{{width:100%;border-collapse:collapse;font-size:12px;margin-top:8px}}th,td{{border:1px solid #94a3b8;padding:6px}}@media print{{.np{{display:none}}body{{background:#fff;padding:0}}.pg{{border:none}}}}</style></head><body>
    <div class='np' style='max-width:880px;margin:0 auto 12px;background:#0f172a;color:#fff;padding:12px;border-radius:8px;display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px'>
      <span>Waiver: <a href='?waiver=8132' style='color:#38bdf8'>§8132 Cond. Prog</a> | <a href='?waiver=8134' style='color:#38bdf8'>§8134 Uncond. Prog</a> | <a href='?waiver=8136' style='color:#38bdf8'>§8136 Cond. Final</a> | <a href='?waiver=8138' style='color:#38bdf8'>§8138 Uncond. Final</a></span>
      <span><a href='/portal/{tk_e}/draw-packet.pdf?waiver={wc}' style='color:#fde68a;margin-right:12px;font-weight:700'>Download Native PDF</a><button onclick='window.print()' style='padding:6px 12px;font-weight:700'>Print / Save PDF</button></span></div>
    <div class='pg'><h2 style='margin:0'>APPLICATION &amp; CERTIFICATE FOR PAYMENT (G702/G703) — DRAW #{prj['draw_number']}</h2>
      <p style='font-size:13px'><b>Claimant:</b> {html.escape(co['company_name'])} | <b>Customer (GC):</b> {html.escape(prj['gc_name'])} | <b>Project:</b> {html.escape(prj['project_name'])} | <b>Through:</b> {html.escape(prj['period_through'])}</p>
      <table><tr><td>1. Original Contract Sum (SOV)</td><td align='right'><b>${m['orig']:,.2f}</b></td></tr><tr><td>2. Net Signed SB 440 Change Orders</td><td align='right'><b>${m['nco']:,.2f}</b></td></tr><tr><td>3. Contract Sum to Date</td><td align='right'><b>${m['ctd']:,.2f}</b></td></tr><tr><td>4. Total Completed &amp; Stored to Date</td><td align='right'><b>${m['gc']:,.2f}</b></td></tr><tr><td>5. Max 5.0% Statutory Retention (CA Civil Code § 8811 / SB 61)</td><td align='right'><b>${m['ret']:,.2f}</b></td></tr><tr><td>6. Total Earned Less Retention</td><td align='right'><b>${m['elr']:,.2f}</b></td></tr><tr><td>7. Less Previous Certificates</td><td align='right'><b>${m['lpc']:,.2f}</b></td></tr><tr style='background:#f0fdf4;font-weight:800;font-size:14px'><td>8. CURRENT PAYMENT DUE THIS DRAW</td><td align='right'>${m['due']:,.2f}</td></tr></table>
      <h3 style='margin:16px 0 4px'>Schedule of Values Continuation (G703)</h3>
      <table><thead><tr style='background:#f1f5f9'><th>No</th><th>Description</th><th>Scheduled</th><th>Prev</th><th>This Period</th><th>Total (%)</th><th>5% Ret</th><th>Field Status</th></tr></thead><tbody>{rows}</tbody></table></div>
    <div class='pg'><h2 style='margin:0'>{wt} ({wcite})</h2><div style='border:2px solid #000;background:#fefce8;padding:10px;font-weight:800;font-size:12px;margin:10px 0'>{wnot}</div>
      <p style='font-size:13px;line-height:1.6'><b>Claimant:</b> {html.escape(co['company_name'])}<br><b>Customer:</b> {html.escape(prj['gc_name'])}<br><b>Job Location:</b> {html.escape(prj['project_name'])}<br><b>Owner:</b> {html.escape(prj['owner_name'])}<br><b>Through Date:</b> {html.escape(prj['period_through'])}<br><b>Amount of Check:</b> <b>${m['due']:,.2f}</b></p>
      <p style='font-size:13px;line-height:1.5'>{wbod}</p><p style='font-size:12px'><b>Exceptions:</b> Unpaid retention (${m['ret']:,.2f}), unpaid extras, and CA Civil Code § 8850 (SB 440) statutory rights.</p>{sblk}</div>
    <script>const P=initPad('wpad','wsig');</script></body></html>""")

@router.get("/portal/{token}/draw-packet.pdf")
def draw_pdf(token: str, waiver: str = Query(default="8132")):
    try:
        import fitz
    except ImportError:
        return RedirectResponse(f"/portal/{token}/draw-packet?waiver={waiver}", 303)
    wc = waiver if waiver in WAIVERS else "8132"; wt, wcite, wnot, wbod = WAIVERS[wc]; c = _tconn()
    try:
        co = c.execute("SELECT * FROM companies WHERE access_token=?", (token,)).fetchone()
        if not co:
            raise HTTPException(404)
        prj = _def_proj(c, co["id"])
        pset = {r["phone_digits"] for r in c.execute("SELECT phone_digits FROM foremen WHERE company_id=?", (co["id"],)).fetchall()}
        sovs = c.execute("SELECT * FROM sov_items WHERE company_id=? AND project_id=? ORDER BY item_code ASC", (co["id"], prj["id"])).fetchall()
    finally:
        c.close()
    m = _draw_math(sovs, [t for t in _all_tickets() if t["p10"] in pset and t["is_signed"]])
    doc = fitz.open(); p1 = doc.new_page(width=612, height=792)
    sov_lines = "\n".join(f"{l['item_code']}  {l['description'][:36]:36}  Sched: ${l['scheduled_value']:,.0f}  Now: ${l['work_now']:,.0f}  ({l['eff_pct']:.0f}%)" for l in m["lines"][:22])
    txt1 = f"APPLICATION & CERTIFICATE FOR PAYMENT (G702/G703) - DRAW #{prj['draw_number']}\nClaimant: {co['company_name']}  |  GC: {prj['gc_name']}  |  Project: {prj['project_name']}  |  Through: {prj['period_through']}\n\n1. Original Contract Sum: ${m['orig']:,.2f}\n2. Net Signed SB 440 Change Orders: ${m['nco']:,.2f}\n3. Contract Sum to Date: ${m['ctd']:,.2f}\n4. Total Completed & Stored: ${m['gc']:,.2f}\n5. 5.0% Max Retention (CA SB 61): ${m['ret']:,.2f}\n6. Earned Less Retention: ${m['elr']:,.2f}\n7. Less Previous Certificates: ${m['lpc']:,.2f}\n8. CURRENT PAYMENT DUE: ${m['due']:,.2f}\n\nSOV ITEMS:\n{sov_lines}"
    p1.insert_textbox(fitz.Rect(38, 38, 574, 754), txt1, fontsize=9.5, fontname="cour")
    p2 = doc.new_page(width=612, height=792)
    today_s = datetime.utcnow().strftime("%Y-%m-%d")
    txt2 = f"{wt} ({wcite})\n\n{wnot}\n\nClaimant: {co['company_name']}\nCustomer: {prj['gc_name']}\nJob Location: {prj['project_name']}\nOwner: {prj['owner_name']}\nThrough Date: {prj['period_through']}\nAmount of Check: ${m['due']:,.2f}\n\n{wbod}\n\nExceptions: Unpaid retention (${m['ret']:,.2f}) and unpaid extras.\n\nSignature: ___________________________________   Date: {today_s}"
    p2.insert_textbox(fitz.Rect(38, 38, 574, 754), txt2, fontsize=10, fontname="helv")
    b = doc.tobytes(); doc.close()
    dn = prj["draw_number"]
    return Response(b, media_type="application/pdf", headers={"Content-Disposition":f'attachment; filename="Draw_{dn}_CA_{wc}.pdf"'})

@router.post("/cron/rollcall")
def rollcall(dry_run: bool = Query(default=False), key: str = Query(default="")):
    if not dry_run and key != _ckey():
        raise HTTPException(403, "Invalid key")
    c = _tconn()
    try:
        rec = {"+1"+r["phone_digits"]: (r["default_project"] or "your jobsite") for r in c.execute("SELECT phone_digits,default_project FROM foremen").fetchall() if len(r["phone_digits"])==10}
    finally:
        c.close()
    sid = os.getenv("TWILIO_ACCOUNT_SID","").strip()
    tok = os.getenv("TWILIO_AUTH_TOKEN","").strip()
    mg = os.getenv("TWILIO_MESSAGING_SERVICE_SID","MGb55b52815412a100b56e7b36987f6ca4").strip()
    out = []
    for ph, prj in rec.items():
        msg = f"R2R 3:45 PM Check-In ({prj}): Reply with any extra T&M work, SOV % progress, or OFFRENT gear before leaving site, or 0 if base bid. STOP to opt out."
        if dry_run:
            out.append({"to":ph,"project":prj,"dry_run":True})
        else:
            st, _ = _http_post(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json", {"To":ph,"MessagingServiceSid":mg,"Body":msg}, sid, tok)
            out.append({"to":ph,"status":st})
    return JSONResponse({"count":len(out),"dry_run":dry_run,"results":out})