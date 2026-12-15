import r2r_suite as _r2r_suite
import r2r_enterprise as _r2r_ent
_r2r_ent.bootstrap_enterprise()
import os, re, io, csv, uuid, hmac, time, json, sqlite3, hashlib, base64
from datetime import datetime, timezone
import requests
import stripe
from dotenv import load_dotenv
from fastapi import FastAPI, Form, Request, HTTPException
from fastapi.responses import HTMLResponse, Response, RedirectResponse, JSONResponse
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader

load_dotenv()

PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "https://fieldtm-engine.onrender.com").rstrip("/")
TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_FROM_NUMBER = os.getenv("TWILIO_FROM_NUMBER", "+17079405493")
TWILIO_PHONE_DISPLAY = os.getenv("TWILIO_PHONE_DISPLAY", "(737) 232-4091")
ENFORCE_TWILIO_SIG = os.getenv("ENFORCE_TWILIO_SIG", "0") == "1"

STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY", "")
STRIPE_PRICE_ID = os.getenv("STRIPE_PRICE_ID", "")
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "")
ADMIN_KEY = os.getenv("ADMIN_KEY", "fieldtm-admin-707")

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)
DB_PATH = os.getenv("DB_PATH", "fieldtm_prod.db")

if STRIPE_SECRET_KEY:
    stripe.api_key = STRIPE_SECRET_KEY


def _r2r_sig_to_bytes(sig_val):
    import base64, io
    if not sig_val:
        return None
    if isinstance(sig_val, (bytes, bytearray)):
        raw = bytes(sig_val)
        if raw.startswith(b"data:image"):
            b64_part = raw.split(b",", 1)[-1]
            b64_part += b"=" * ((4 - len(b64_part) % 4) % 4)
            return (_r2r_sig_to_bytes(b64_part) or b'')
        return raw
    s = str(sig_val).strip()
    if not s:
        return None
    if s.startswith("data:image"):
        s = s.split(",", 1)[-1]
    s = re.sub(r"\s+", "", s)
    s += "=" * ((4 - len(s) % 4) % 4)
    try:
        return (_r2r_sig_to_bytes(s) or b'')
    except Exception:
        return None

def _r2r_image_reader(sig_val):
    import io
    from PIL import Image
    from reportlab.lib.utils import ImageReader
    raw = _r2r_sig_to_bytes(sig_val)
    if not raw:
        return None
    try:
        im = Image.open(io.BytesIO(raw))
        if im.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            if im.mode == "P":
                im = im.convert("RGBA")
            alpha = im.split()[-1] if im.mode in ("RGBA", "LA") else None
            bg.paste(im.convert("RGB"), mask=alpha)
            im = bg
        else:
            im = im.convert("RGB")
        out = io.BytesIO()
        im.save(out, format="PNG")
        out.seek(0)
        return ImageReader(out)
    except Exception:
        return None

app = FastAPI(title="FieldTM | Market-Ready Sign-on-Glass T&M & COR SaaS")
app.add_middleware(_r2r_suite.BackboneSMSMiddleware)
app.add_middleware(_r2r_ent.EnterpriseMiddleware)
app.include_router(_r2r_ent.router)
app.include_router(_r2r_suite.router)

# ==============================================================================
# DUAL-MODE DATABASE ADAPTER (POSTGRESQL IN PROD, SQLITE FALLBACK)
# ==============================================================================
class DBWrapper:
    def __init__(self):
        self.is_pg = bool(DATABASE_URL)
        if self.is_pg:
            import psycopg2, psycopg2.extras
            self.conn = psycopg2.connect(DATABASE_URL)
            self.cur_factory = psycopg2.extras.RealDictCursor
        else:
            self.conn = sqlite3.connect(DB_PATH)
            self.conn.row_factory = sqlite3.Row

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self.conn.commit()
        else:
            self.conn.rollback()
        self.conn.close()

    def _sql(self, q: str) -> str:
        return q.replace("?", "%s") if self.is_pg else q

    def execute(self, q: str, params: tuple = ()):
        cur = self.conn.cursor(cursor_factory=self.cur_factory) if self.is_pg else self.conn.cursor()
        cur.execute(self._sql(q), params)
        return cur

def db():
    return DBWrapper()

def init_db():
    ddl = [
        """CREATE TABLE IF NOT EXISTS tenants (
            id TEXT PRIMARY KEY,
            company_name TEXT NOT NULL,
            owner_name TEXT DEFAULT '',
            owner_phone TEXT NOT NULL,
            owner_email TEXT DEFAULT '',
            license_no TEXT DEFAULT '',
            default_rate REAL DEFAULT 135.0,
            markup_pct REAL DEFAULT 15.0,
            portal_token TEXT UNIQUE NOT NULL,
            stripe_customer_id TEXT DEFAULT '',
            subscription_status TEXT DEFAULT 'trialing',
            trial_ends_at BIGINT DEFAULT 0,
            terms_accepted_at TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS crew_phones (
            phone TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            foreman_name TEXT DEFAULT 'Field Foreman',
            opted_out INTEGER DEFAULT 0,
            created_at TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS tickets (
            id TEXT PRIMARY KEY,
            ticket_num INTEGER,
            tenant_id TEXT NOT NULL,
            project_name TEXT DEFAULT 'Active Commercial Jobsite',
            foreman_phone TEXT NOT NULL,
            raw_description TEXT NOT NULL,
            workers INTEGER DEFAULT 1,
            hours REAL DEFAULT 1.0,
            hourly_rate REAL DEFAULT 135.0,
            materials_cost REAL DEFAULT 0.0,
            total_amount REAL DEFAULT 135.0,
            media_url TEXT DEFAULT '',
            photo_b64 TEXT DEFAULT '',
            status TEXT DEFAULT 'PENDING',
            signer_name TEXT DEFAULT '',
            signer_title TEXT DEFAULT 'GC Superintendent',
            signer_ip TEXT DEFAULT '',
            signature_b64 TEXT DEFAULT '',
            sha256_hash TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            signed_at TEXT DEFAULT ''
        )""",
        """CREATE TABLE IF NOT EXISTS field_logs (
            id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            log_type TEXT NOT NULL,
            foreman_phone TEXT NOT NULL,
            amount REAL DEFAULT 0.0,
            details TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS processed_sids (
            sid TEXT PRIMARY KEY,
            created_at TEXT NOT NULL
        )"""
    ]
    with db() as conn:
        for stmt in ddl:
            conn.execute(stmt)
        # Safe column migration if upgrading an existing DB without photo_b64
        try:
            conn.execute("ALTER TABLE tickets ADD COLUMN photo_b64 TEXT DEFAULT ''")
        except Exception:
            pass
    with db() as conn:
        row = conn.execute("SELECT id FROM tenants WHERE id = ?", ("master",)).fetchone()
        if not row:
            now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
            trial_end = int(time.time()) + (365 * 86400)
            conn.execute("""
                INSERT INTO tenants (id, company_name, owner_name, owner_phone, owner_email, license_no, default_rate, portal_token, subscription_status, trial_ends_at, terms_accepted_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, ("master", "Revision to Revenue FieldTM", "Jacob Johnson", "+15109277317", "Jacob@revisiontorevenue.com", "CA C-9", 135.0, "master-707-portal", "active", trial_end, now, now))
            conn.execute("""
                INSERT INTO crew_phones (phone, tenant_id, foreman_name, opted_out, created_at)
                VALUES (?, ?, ?, ?, ?)
            """, ("+15109277317", "master", "Jacob (Superintendent)", 0, now))

init_db()

def norm_phone(p: str) -> str:
    digits = re.sub(r"\D", "", p or "")
    if len(digits) == 10:
        return "+1" + digits
    if len(digits) == 11 and digits.startswith("1"):
        return "+" + digits
    return "+" + digits if digits else "+10000000000"

def fetch_twilio_mms_b64(media_url: str) -> str:
    """Downloads Twilio-protected MMS image bytes using Account SID/Token so photos never 401 & embed straight into PDFs."""
    if not media_url:
        return ""
    try:
        auth = (TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN) if (TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN and "twilio.com" in media_url) else None
        r = requests.get(media_url, auth=auth, timeout=12)
        if r.status_code == 200 and r.headers.get("Content-Type", "").startswith("image/"):
            mime = r.headers.get("Content-Type", "image/jpeg").split(";")[0]
            return f"data:{mime};base64," + base64.b64encode(r.content).decode("ascii")
    except Exception:
        pass
    return ""

def verify_twilio_signature(request: Request, form_dict: dict) -> bool:
    if not (ENFORCE_TWILIO_SIG and TWILIO_AUTH_TOKEN):
        return True
    sig = request.headers.get("X-Twilio-Signature", "")
    url = f"{PUBLIC_BASE_URL}{request.url.path}"
    s = url + "".join(k + str(form_dict[k]) for k in sorted(form_dict.keys()))
    computed = base64.b64encode(hmac.new(TWILIO_AUTH_TOKEN.encode("utf-8"), s.encode("utf-8"), hashlib.sha1).digest()).decode("utf-8")
    return hmac.compare_digest(computed, sig)

def send_sms(to_phone: str, body: str) -> bool:
    if not (TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN and TWILIO_FROM_NUMBER):
        return False
    dest = norm_phone(to_phone)
    with db() as conn:
        chk = conn.execute("SELECT opted_out FROM crew_phones WHERE phone = ?", (dest,)).fetchone()
        if chk and chk["opted_out"] == 1:
            return False
    try:
        requests.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{TWILIO_ACCOUNT_SID}/Messages.json",
            auth=(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN),
            data={"From": TWILIO_FROM_NUMBER, "To": dest, "Body": body},
            timeout=10,
        )
        return True
    except Exception:
        return False

def parse_field_text(text: str, default_rate: float, markup_pct: float):
    project = "Active Commercial TI"
    proj_match = re.search(r"@([A-Za-z0-9 _\-/#]+?)(?:[:,\-]|$)", text)
    clean = text
    if proj_match:
        project = proj_match.group(1).strip()
        clean = text.replace(proj_match.group(0), " ").strip()

    workers = 1
    w_match = re.search(r"(\d+)\s*(?:guys?|men|workers?|carpenters?|framers?|hangers?|tapers?|techs?|electricians?|plumbers?|laborers?|journeym[ae]n|forem[ae]n|crew)", clean, re.I)
    if w_match:
        workers = max(1, int(w_match.group(1)))

    hours = 1.0
    h_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:hrs?|hours?)", clean, re.I)
    if h_match:
        hours = max(0.5, float(h_match.group(1)))

    mat_raw = 0.0
    m_match = re.search(r"\$\s*(\d+(?:\.\d+)?)", clean)
    if m_match:
        mat_raw = float(m_match.group(1))

    mat_billed = round(mat_raw * (1.0 + markup_pct / 100.0), 2)
    total = round((workers * hours * default_rate) + mat_billed, 2)
    return project, workers, hours, mat_billed, total

def resolve_tenant(from_phone: str) -> dict:
    p = norm_phone(from_phone)
    with db() as conn:
        row = conn.execute("""
            SELECT t.* FROM crew_phones c
            JOIN tenants t ON t.id = c.tenant_id
            WHERE c.phone = ?
        """, (p,)).fetchone()
        if row:
            return dict(row)
        tid = "t_" + uuid.uuid4().hex[:8]
        ptok = uuid.uuid4().hex[:16]
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        trial_end = int(time.time()) + (14 * 86400)
        conn.execute("""
            INSERT INTO tenants (id, company_name, owner_phone, default_rate, portal_token, subscription_status, trial_ends_at, terms_accepted_at, created_at)
            VALUES (?, ?, ?, ?, ?, 'trialing', ?, ?, ?)
        """, (tid, f"Contractor {p[-4:]}", p, 135.0, ptok, trial_end, now, now))
        conn.execute("INSERT INTO crew_phones (phone, tenant_id, opted_out, created_at) VALUES (?, ?, 0, ?)", (p, tid, now))
        return dict(conn.execute("SELECT * FROM tenants WHERE id = ?", (tid,)).fetchone())

def create_ticket_record(tenant: dict, foreman_phone: str, body_text: str, media_url: str = "", override_project: str = "") -> dict:
    project, workers, hours, mat_billed, total = parse_field_text(
        body_text, float(tenant["default_rate"]), float(tenant["markup_pct"])
    )
    if override_project:
        project = override_project
    photo_b64 = fetch_twilio_mms_b64(media_url)
    tid = uuid.uuid4().hex[:10]
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    with db() as conn:
        cnt_row = conn.execute("SELECT COUNT(*) AS c FROM tickets WHERE tenant_id = ?", (tenant["id"],)).fetchone()
        cnt = (cnt_row["c"] if isinstance(cnt_row, dict) else cnt_row[0]) + 1001
        conn.execute("""
            INSERT INTO tickets (id, ticket_num, tenant_id, project_name, foreman_phone, raw_description,
                                 workers, hours, hourly_rate, materials_cost, total_amount, media_url, photo_b64, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', ?)
        """, (tid, cnt, tenant["id"], project, norm_phone(foreman_phone), body_text.strip() or "Photo T&M Extra Work",
              workers, hours, tenant["default_rate"], mat_billed, total, media_url, photo_b64, now))
        return dict(conn.execute("SELECT * FROM tickets WHERE id = ?", (tid,)).fetchone())

# ==============================================================================
# 1. HEALTH, SALES PAGE, ZERO-PHONE LIVE SIMULATOR (/demo) & LEGAL TERMS
# ==============================================================================
@app.get("/health")
def health():
    return {
        "ok": True,
        "service": "FieldTM Market-Ready SaaS",
        "db_engine": "postgresql" if DATABASE_URL else "sqlite",
        "stripe_ready": bool(STRIPE_SECRET_KEY),
        "twilio_ready": bool(TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN),
        "from_number": TWILIO_FROM_NUMBER,
        "time": datetime.now(timezone.utc).isoformat(),
    }

def legal_terms():
    return """<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>FieldTM | Terms of Service & SMS Privacy Policy</title></head>
    <body style="font-family:-apple-system,sans-serif;max-width:760px;margin:36px auto;padding:0 20px;line-height:1.6;color:#0f172a;">
      <h1>FieldTM Terms of Service, Privacy &amp; SMS Disclosure</h1>
      <p><strong>Operator:</strong> Revision to Revenue ("Provider") | Santa Rosa, CA | Jacob@revisiontorevenue.com</p>
      <p><strong>1. Field Documentation Utility (Not Legal Advice):</strong> FieldTM provides SMS/voice field capture, sign-on-glass time-and-material (T&amp;M) quantity verification, equipment off-rent logging, and PDF record generation. Provider is not a law firm. Statutory citations (including California Civil Code &sect; 8850 / SB 440) serve solely as standard reservation-of-rights notices; Customer remains solely responsible for contract notice deadlines, preliminary notices, and mechanics lien compliance.</p>
      <p><strong>2. Limitation of Liability:</strong> A field signature verifies labor/material observed on-site and does not guarantee Change Order payment by a General Contractor or Owner. Provider's maximum cumulative liability for any claim shall not exceed the subscription fees paid by Customer in the preceding 30 days.</p>
      <p><strong>3. Transactional Jobsite SMS &amp; Privacy Policy:</strong> Mobile phone numbers and SMS opt-in data are used strictly for transactional T&amp;M ticket links and signature alerts and are <strong>never sold or shared with third parties for marketing</strong>. Message and data rates may apply. Reply <strong>STOP</strong> anytime to opt out or <strong>HELP</strong> for support.</p>
      <p><strong>4. Billing &amp; 1-Click Cancellation:</strong> After the 14-day free trial, plans bill at $299/month and may be canceled online in one click anytime from your Command Portal.</p>
      <p><a href="/">&larr; Return to FieldTM</a></p>
    
<script>
(function () {
  function wireSignature() {
    const canvas = document.querySelector("canvas");
    if (!canvas || canvas.dataset.r2rPatched) return;
    canvas.dataset.r2rPatched = "1";
    canvas.style.touchAction = "none";

    const form = canvas.closest("form") || document.querySelector("form");
    let sigInput = document.querySelector('input[name="signature_b64"], #signature_b64');
    if (!sigInput && form) {
      sigInput = document.createElement("input");
      sigInput.type = "hidden";
      sigInput.name = "signature_b64";
      sigInput.id = "signature_b64";
      form.appendChild(sigInput);
    }

    const ctx = canvas.getContext("2d");
    let drawing = false;
    let hasInk = false;

    function initSize() {
      const rect = canvas.getBoundingClientRect();
      const w = Math.max(300, Math.floor(rect.width || 300));
      const h = Math.max(140, Math.floor(rect.height || 160));
      if (canvas.width !== w || canvas.height !== h) {
        const snap = hasInk ? canvas.toDataURL("image/png") : null;
        canvas.width = w;
        canvas.height = h;
        if (snap) {
          const img = new Image();
          img.onload = () => ctx.drawImage(img, 0, 0, w, h);
          img.src = snap;
        }
      }
      ctx.lineWidth = 2.5;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.strokeStyle = "#111827";
    }

    function getPt(e) {
      const rect = canvas.getBoundingClientRect();
      const src = (e.touches && e.touches[0]) || (e.changedTouches && e.changedTouches[0]) || e;
      return {
        x: (src.clientX - rect.left) * (canvas.width / Math.max(1, rect.width)),
        y: (src.clientY - rect.top) * (canvas.height / Math.max(1, rect.height))
      };
    }

    function sync() {
      if (sigInput) {
        sigInput.value = hasInk ? canvas.toDataURL("image/png") : "";
      }
    }

    function down(e) {
      e.preventDefault();
      initSize();
      const pt = getPt(e);
      drawing = true;
      hasInk = true;
      ctx.beginPath();
      ctx.moveTo(pt.x, pt.y);
      sync();
    }

    function move(e) {
      if (!drawing) return;
      e.preventDefault();
      const pt = getPt(e);
      ctx.lineTo(pt.x, pt.y);
      ctx.stroke();
    }

    function up(e) {
      if (!drawing) return;
      e.preventDefault();
      drawing = false;
      sync();
    }

    initSize();
    window.addEventListener("resize", initSize);

    if (window.PointerEvent) {
      canvas.addEventListener("pointerdown", down, { passive: false });
      canvas.addEventListener("pointermove", move, { passive: false });
      window.addEventListener("pointerup", up, { passive: false });
    } else {
      canvas.addEventListener("touchstart", down, { passive: false });
      canvas.addEventListener("touchmove", move, { passive: false });
      window.addEventListener("touchend", up, { passive: false });
      canvas.addEventListener("mousedown", down);
      canvas.addEventListener("mousemove", move);
      window.addEventListener("mouseup", up);
    }

    document.querySelectorAll("button, a").forEach((el) => {
      if (/clear/i.test(el.textContent || "")) {
        el.addEventListener("click", () => {
          ctx.clearRect(0, 0, canvas.width, canvas.height);
          hasInk = false;
          if (sigInput) sigInput.value = "";
        });
      }
    });

    if (form) {
      form.addEventListener("submit", () => sync(), true);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", wireSignature);
  } else {
    wireSignature();
  }
})();
</script>
</body>
</html>"""

@app.get("/", response_class=HTMLResponse)
def landing_page():
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>FieldTM | Same-Day Sign-on-Glass T&M Tickets for Specialty Contractors</title>
<style>
  body {{ font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; margin:0; background:#0f172a; color:#f8fafc; }}
  .wrap {{ max-width:980px; margin:0 auto; padding:32px 20px; }}
  .badge {{ display:inline-block; background:#1e293b; border:1px solid #38bdf8; color:#38bdf8; padding:6px 14px; border-radius:999px; font-size:13px; font-weight:700; }}
  h1 {{ font-size:40px; line-height:1.12; margin:18px 0 14px; color:#fff; }}
  .sub {{ font-size:19px; color:#cbd5e1; max-width:740px; line-height:1.5; margin-bottom:22px; }}
  .demo-bar {{ margin-bottom:26px; }}
  .demo-btn {{ display:inline-block; background:#38bdf8; color:#0f172a; padding:12px 20px; border-radius:8px; font-weight:800; text-decoration:none; font-size:15px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(310px,1fr)); gap:24px; align-items:start; }}
  .card {{ background:#1e293b; border:1px solid #334155; border-radius:14px; padding:24px; }}
  label {{ display:block; font-size:13px; color:#94a3b8; margin:11px 0 5px; font-weight:600; }}
  input[type=text], input[type=email], input[type=number] {{ width:100%; box-sizing:border-box; padding:12px; border-radius:8px; border:1px solid #475569; background:#0f172a; color:#fff; font-size:15px; }}
  button {{ width:100%; margin-top:16px; padding:14px; background:#eab308; color:#0f172a; font-weight:800; font-size:16px; border:none; border-radius:8px; cursor:pointer; }}
  .step {{ margin-bottom:15px; font-size:15px; color:#e2e8f0; line-height:1.45; }}
  .step strong {{ color:#eab308; }}
</style></head><body>
<div class="wrap">
  <span class="badge">ZERO APP DOWNLOADS • SMS, PHOTO &amp; VOICE • CA CIVIL CODE § 8850 COR PACKETS</span>
  <h1>Stop Losing $4,000/Month in Unsigned Field Extra Work.</h1>
  <p class="sub">Your foreman texts a quick note (plus an optional jobsite photo) from the floor. In 3 seconds, FieldTM replies with a Sign-on-Glass ticket the GC Superintendent signs with their finger—locking an audit-proof PDF and formal CA § 8850 Change Order Request.</p>
  <div class="demo-bar"><a class="demo-btn" href="/demo">&#9889; Try 10-Second Interactive Sign-on-Glass Demo Right in Browser &rarr;</a></div>
  <div class="grid">
    <div class="card">
      <h3 style="margin-top:0;">Start Free 14-Day Contractor Trial</h3>
      <form method="POST" action="/onboard">
        <label>Company Name *</label>
        <input type="text" name="company_name" placeholder="North Bay Drywall & Framing Inc." required>
        <label>Owner / PM Name *</label>
        <input type="text" name="owner_name" placeholder="John Smith" required>
        <label>Your Cell Phone (receives instant live demo ticket) *</label>
        <input type="text" name="owner_phone" placeholder="(707) 555-0199" required>
        <label>Billing Email *</label>
        <input type="email" name="owner_email" placeholder="office@yourcompany.com" required>
        <label>Blended T&amp;M Labor Rate ($/hr) *</label>
        <input type="number" name="default_rate" step="0.5" value="135" required>
        <label>Contractor License # (Printed on Signed PDFs)</label>
        <input type="text" name="license_no" placeholder="CA C-9 / C-10 # (Optional)">
        <label style="display:flex;gap:8px;align-items:flex-start;margin-top:14px;font-weight:400;color:#cbd5e1;font-size:12px;">
          <input type="checkbox" name="accept_terms" value="1" required style="margin-top:3px;">
          <span>I agree to the <a href="/terms" target="_blank" style="color:#38bdf8;">Terms of Service &amp; SMS Policy</a> and consent to receive transactional jobsite T&amp;M SMS links (reply STOP anytime).</span>
        </label>
        <button type="submit">Launch Command Portal + Instant Demo Ticket &rarr;</button>
      </form>
      <p style="font-size:12px;color:#94a3b8;text-align:center;margin:12px 0 0;">14 days free • Unlimited foremen • $299/mo flat after trial • Cancel in 1 click.</p>
    </div>
    <div class="card">
      <h3 style="margin-top:0;">Built by a Commercial Superintendent</h3>
      <div class="step"><strong>1. Foreman Texts or Calls {TWILIO_PHONE_DISPLAY}:</strong><br>"@Kaiser 2nd Floor: 2 carpenters 4 hours framing unforeseen plumbing chase + $180 studs" (attach photo if desired).</div>
      <div class="step"><strong>2. GC Signs on Glass (In-Person or Texted Across Site):</strong><br>Foreman hands phone to GC Super—or taps 1 button to text the signing link across campus. Captures signature, IP, UTC time, embedded photo, and SHA-256 hash.</div>
      <div class="step"><strong>3. 1-Click CA Civil Code § 8850 COR Demand Packet:</strong><br>Bundle all signed tags + 15% OH&amp;P into a formal statutory Change Order Request PDF + Procore CSV—plus track <code>OFFRENT</code> lifts &amp; supplier <code>CREDIT</code> memos via text.</div>
      <hr style="border:0;border-top:1px solid #334155;margin:18px 0;">
      <p style="font-size:13px;color:#94a3b8;margin:0;">Questions? Email <strong>Jacob@revisiontorevenue.com</strong> or text <strong>PORTAL</strong> to <strong>{TWILIO_PHONE_DISPLAY}</strong>.</p>
    </div>
  </div>
</div></body></html>"""

@app.get("/demo", response_class=HTMLResponse)
def instant_browser_demo():
    return """<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>FieldTM | 10-Second Interactive Live Demo</title></head>
    <body style="font-family:-apple-system,sans-serif;background:#0f172a;color:#f8fafc;margin:0;padding:28px 18px;">
      <div style="max-width:560px;margin:0 auto;background:#1e293b;border:1px solid #334155;border-radius:14px;padding:24px;">
        <div style="color:#38bdf8;font-size:12px;font-weight:800;">INTERACTIVE LIVE SIMULATOR</div>
        <h2 style="margin:8px 0 10px;">Simulate a Foreman Jobsite Text</h2>
        <p style="color:#cbd5e1;font-size:14px;line-height:1.5;">Edit the company name or foreman text below and click Generate to test-drive the live GC Superintendent Sign-on-Glass flow and SHA-256 Audit PDF.</p>
        <form method="POST" action="/demo">
          <label style="display:block;font-size:12px;color:#94a3b8;margin:12px 0 4px;font-weight:700;">YOUR COMPANY NAME</label>
          <input name="company_name" value="North Bay Framing & Drywall" required style="width:100%;box-sizing:border-box;padding:12px;border-radius:8px;border:1px solid #475569;background:#0f172a;color:#fff;font-size:15px;">
          <label style="display:block;font-size:12px;color:#94a3b8;margin:12px 0 4px;font-weight:700;">FOREMAN SMS MESSAGE</label>
          <input name="sample_sms" value="@Montgomery Village TI: 2 carpenters 4.5 hours framing unforeseen MEP soffit drop + $185 metal studs" required style="width:100%;box-sizing:border-box;padding:12px;border-radius:8px;border:1px solid #475569;background:#0f172a;color:#fff;font-size:15px;">
          <button type="submit" style="width:100%;margin-top:16px;padding:14px;background:#eab308;color:#0f172a;font-weight:900;font-size:16px;border:none;border-radius:8px;cursor:pointer;">Generate Live Sign-on-Glass Ticket &rarr;</button>
        </form>
        <p style="text-align:center;margin:16px 0 0;font-size:13px;"><a href="/" style="color:#38bdf8;">&larr; Ready to onboard your crew? Start 14-Day Free Trial</a></p>
      </div>
    </body></html>"""

@app.post("/demo")
def run_instant_browser_demo(company_name: str = Form(...), sample_sms: str = Form(...)):
    tid = "demo_" + uuid.uuid4().hex[:6]
    ptok = uuid.uuid4().hex[:16]
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    trial_end = int(time.time()) + (14 * 86400)
    with db() as conn:
        conn.execute("""
            INSERT INTO tenants (id, company_name, owner_name, owner_phone, default_rate, portal_token, subscription_status, trial_ends_at, terms_accepted_at, created_at)
            VALUES (?, ?, 'Demo Contractor', '+17075550199', 135.0, ?, 'trialing', ?, ?, ?)
        """, (tid, company_name.strip(), ptok, trial_end, now, now))
        tenant = dict(conn.execute("SELECT * FROM tenants WHERE id = ?", (tid,)).fetchone())
    t = create_ticket_record(tenant, "+17075550199", sample_sms)
    return RedirectResponse(url=f"/sign/{t['id']}", status_code=303)

@app.post("/onboard")
def onboard_contractor(
    company_name: str = Form(...),
    owner_name: str = Form(...),
    owner_phone: str = Form(...),
    owner_email: str = Form(...),
    default_rate: float = Form(135.0),
    license_no: str = Form(""),
    accept_terms: str = Form("1"),
):
    phone = norm_phone(owner_phone)
    tid = "t_" + uuid.uuid4().hex[:8]
    ptok = uuid.uuid4().hex[:18]
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    trial_end = int(time.time()) + (14 * 86400)
    with db() as conn:
        conn.execute("""
            INSERT INTO tenants (id, company_name, owner_name, owner_phone, owner_email, license_no, default_rate, portal_token, subscription_status, trial_ends_at, terms_accepted_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'trialing', ?, ?, ?)
        """, (tid, company_name.strip(), owner_name.strip(), phone, owner_email.strip(), license_no.strip(), default_rate, ptok, trial_end, now, now))
        conn.execute("DELETE FROM crew_phones WHERE phone = ?", (phone,))
        conn.execute("INSERT INTO crew_phones (phone, tenant_id, foreman_name, opted_out, created_at) VALUES (?, ?, ?, 0, ?)",
                     (phone, tid, owner_name.strip(), now))
        tenant = dict(conn.execute("SELECT * FROM tenants WHERE id = ?", (tid,)).fetchone())

    demo = create_ticket_record(
        tenant, phone,
        "@Sample Commercial TI: 2 journeymen 4 hours framing unforeseen MEP soffit drop + $140 metal studs",
        override_project="Sample Commercial TI",
    )
    send_sms(phone, f"FieldTM Ready ({company_name})!\n1) Test Sign-on-Glass: {PUBLIC_BASE_URL}/sign/{demo['id']}\n2) Office Portal: {PUBLIC_BASE_URL}/portal/{ptok}\nReply STOP to opt out.")
    return RedirectResponse(url=f"/portal/{ptok}?welcome=1", status_code=303)

# ==============================================================================
# 2. TWILIO SMS / MMS (WITH OFFRENT, CREDIT, SEND GC RELAY & A2P COMPLIANCE)
# ==============================================================================
def twiml_sms(msg: str) -> Response:
    safe = (msg or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return Response(content=f'<?xml version="1.0" encoding="UTF-8"?><Response><Message>{safe}</Message></Response>', media_type="application/xml")

@app.post("/twilio/sms")
async def twilio_sms(request: Request):
    form = await request.form()
    form_dict = {k: form[k] for k in form.keys()}
    if not verify_twilio_signature(request, form_dict):
        raise HTTPException(403, "Invalid Twilio signature")

    msg_sid = str(form.get("MessageSid", "")).strip()
    if msg_sid:
        with db() as conn:
            if conn.execute("SELECT sid FROM processed_sids WHERE sid = ?", (msg_sid,)).fetchone():
                return Response(content='<?xml version="1.0" encoding="UTF-8"?><Response></Response>', media_type="application/xml")
            conn.execute("INSERT INTO processed_sids (sid, created_at) VALUES (?, ?)", (msg_sid, datetime.now(timezone.utc).isoformat()))

    from_phone = norm_phone(str(form.get("From", "")))
    body = str(form.get("Body", "")).strip()
    media_url = str(form.get("MediaUrl0", "")).strip()
    cmd = body.upper()

    if cmd in ("STOP", "UNSUBSCRIBE", "CANCEL", "END", "QUIT"):
        with db() as conn:
            conn.execute("UPDATE crew_phones SET opted_out = 1 WHERE phone = ?", (from_phone,))
        return twiml_sms("FieldTM: Unsubscribed from SMS alerts. Reply START anytime to re-enable jobsite T&M links.")
    if cmd in ("START", "YES", "UNSTOP"):
        with db() as conn:
            conn.execute("UPDATE crew_phones SET opted_out = 0 WHERE phone = ?", (from_phone,))
        return twiml_sms("FieldTM: SMS jobsite T&M alerts re-enabled! Text extra work anytime.")
    if cmd in ("HELP", "INFO"):
        return twiml_sms(f"FieldTM Commands: Text crew+hours+scope for T&M, OFFRENT <equip>, CREDIT $<amt> <vendor>, SEND <GC_phone>, ADD <phone> <name>, or PORTAL. Support: Jacob@revisiontorevenue.com")

    tenant = resolve_tenant(from_phone)
    portal_url = f"{PUBLIC_BASE_URL}/portal/{tenant['portal_token']}"

    if tenant["subscription_status"] not in ("active", "trialing") or (
        tenant["subscription_status"] == "trialing" and int(tenant["trial_ends_at"]) < int(time.time())
    ):
        return twiml_sms(f"FieldTM 14-day trial ended for {tenant['company_name']}. Activate unlimited T&M recovery ($299/mo): {PUBLIC_BASE_URL}/subscribe/{tenant['portal_token']}")

    if cmd in ("PORTAL", "DASHBOARD", "OFFICE"):
        return twiml_sms(f"{tenant['company_name']} Command Portal:\n{portal_url}")

    if cmd.startswith("RATE "):
        try:
            new_rate = float(re.findall(r"\d+(?:\.\d+)?", cmd)[0])
            with db() as conn:
                conn.execute("UPDATE tenants SET default_rate = ? WHERE id = ?", (new_rate, tenant["id"]))
            return twiml_sms(f"Updated {tenant['company_name']} T&M labor rate to ${new_rate:.2f}/hr.")
        except Exception:
            return twiml_sms("Format: RATE 135")

    if cmd.startswith("ADD "):
        parts = body.split(maxsplit=2)
        if len(parts) >= 2:
            f_phone = norm_phone(parts[1])
            f_name = parts[2] if len(parts) > 2 else "Field Foreman"
            now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
            with db() as conn:
                conn.execute("DELETE FROM crew_phones WHERE phone = ?", (f_phone,))
                conn.execute("INSERT INTO crew_phones (phone, tenant_id, foreman_name, opted_out, created_at) VALUES (?, ?, ?, 0, ?)",
                             (f_phone, tenant["id"], f_name, now))
            send_sms(f_phone, f"{tenant['company_name']} added you to FieldTM! Text extra T&M work here anytime for instant GC sign-on-glass links. Reply STOP to opt out.")
            return twiml_sms(f"Added foreman {f_name} ({f_phone}) to {tenant['company_name']}!")

    # NEW: Equipment Off-Rent & Supplier Credit Memo SMS Commands
    if cmd.startswith("OFFRENT ") or cmd.startswith("OFF-RENT "):
        details = body.split(maxsplit=1)[1].strip()
        lid = "OFF-" + uuid.uuid4().hex[:6].upper()
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        with db() as conn:
            conn.execute("INSERT INTO field_logs (id, tenant_id, log_type, foreman_phone, amount, details, created_at) VALUES (?, ?, 'OFFRENT', ?, 0, ?, ?)",
                         (lid, tenant["id"], from_phone, details, now))
        return twiml_sms(f"OFF-RENT LOGGED ({lid}): {details}\nTimestamped in {tenant['company_name']} AP Portal to block rental overbilling.")

    if cmd.startswith("CREDIT "):
        details = body.split(maxsplit=1)[1].strip()
        m = re.search(r"\$?\s*(\d+(?:\.\d+)?)", details)
        amt = float(m.group(1)) if m else 0.0
        lid = "CRD-" + uuid.uuid4().hex[:6].upper()
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        with db() as conn:
            conn.execute("INSERT INTO field_logs (id, tenant_id, log_type, foreman_phone, amount, details, created_at) VALUES (?, ?, 'CREDIT', ?, ?, ?, ?)",
                         (lid, tenant["id"], from_phone, amt, details, now))
        return twiml_sms(f"SUPPLIER CREDIT LOGGED ({lid} - ${amt:,.2f}): {details}\nSaved in Office AP Portal.")

    # NEW: Remote GC Superintendent SMS Relay (SEND 7075559999)
    if cmd.startswith("SEND "):
        parts = body.split()
        if len(parts) >= 2:
            gc_phone = norm_phone(parts[1])
            with db() as conn:
                last_t = conn.execute("SELECT * FROM tickets WHERE tenant_id = ? AND status = 'PENDING' ORDER BY created_at DESC LIMIT 1", (tenant["id"],)).fetchone()
            if not last_t:
                return twiml_sms("No pending T&M ticket found to forward.")
            sign_url = f"{PUBLIC_BASE_URL}/sign/{last_t['id']}"
            send_sms(gc_phone, f"{tenant['company_name']} T&M Ticket #{last_t['ticket_num']} ({last_t['project_name']} - ${last_t['total_amount']:,.2f}) awaiting your field verification signature:\n{sign_url}")
            return twiml_sms(f"Sent T&M #{last_t['ticket_num']} signing link to GC Super at {gc_phone}!")

    if not body and not media_url:
        return twiml_sms(f"FieldTM ({tenant['company_name']}): Text '@Project 2 framers 4 hours soffit + $120 studs', OFFRENT <lift>, CREDIT $<amt> <vendor>, or PORTAL.")

    ticket = create_ticket_record(tenant, from_phone, body, media_url=media_url)
    sign_url = f"{PUBLIC_BASE_URL}/sign/{ticket['id']}"
    photo_tag = " [Photo Embedded]" if ticket.get("photo_b64") else ""
    return twiml_sms(
        f"T&M #{ticket['ticket_num']}{photo_tag} (${ticket['total_amount']:,.2f})\n"
        f"{ticket['workers']} crew x {ticket['hours']}h @ ${ticket['hourly_rate']:.0f}/hr\n"
        f"GC Sign-on-Glass (or text SEND <GC_Phone>):\n{sign_url}"
    )

@app.post("/twilio/voice")
async def twilio_voice(request: Request):
    xml = f"""<?xml version="1.0" encoding="UTF-8"?><Response>
  <Say voice="alice">Field T and M hotline. After the beep, state the project name, crew count, hours, materials, and extra scope, then hang up.</Say>
  <Record maxLength="60" transcribe="true" transcribeCallback="{PUBLIC_BASE_URL}/twilio/transcription" playBeep="true"/>
</Response>"""
    return Response(content=xml, media_type="application/xml")

@app.post("/twilio/transcription")
async def twilio_transcription(request: Request):
    form = await request.form()
    from_phone = norm_phone(str(form.get("From", "")))
    text = str(form.get("TranscriptionText", "")).strip()
    rec_url = str(form.get("RecordingUrl", "")).strip()
    if text:
        tenant = resolve_tenant(from_phone)
        ticket = create_ticket_record(tenant, from_phone, f"[Voice Call] {text}", media_url=rec_url)
        send_sms(from_phone, f"Voice T&M #{ticket['ticket_num']} (${ticket['total_amount']:,.2f}) ready for GC signature:\n{PUBLIC_BASE_URL}/sign/{ticket['id']}")
    return {"ok": True}

# ==============================================================================
# 3. SIGN-ON-GLASS, REMOTE GC SHARE, PHOTO UPLOAD/EMBED & AUDIT PDF
# ==============================================================================
@app.get("/sign/{ticket_id}", response_class=HTMLResponse)
def sign_ticket_page(ticket_id: str):
    with db() as conn:
        t = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "T&M Ticket not found")
        tenant = conn.execute("SELECT * FROM tenants WHERE id = ?", (t["tenant_id"],)).fetchone()

    if t["status"] == "VOID":
        return HTMLResponse(f"<body style='font-family:sans-serif;padding:40px;text-align:center;'><h2>Ticket #{t['ticket_num']} Was Voided</h2></body>")

    sign_url = f"{PUBLIC_BASE_URL}/sign/{t['id']}"
    sms_share_body = f"Please verify & sign {tenant['company_name']} T&M Ticket #{t['ticket_num']} ({t['project_name']}): {sign_url}"
    import urllib.parse
    native_sms_href = f"sms:?&body={urllib.parse.quote(sms_share_body)}"

    signed_banner = ""
    if t["status"] == "SIGNED":
        signed_banner = f"""
        <div style="background:#dcfce7;border:2px solid #16a34a;color:#14532d;padding:16px;border-radius:10px;margin-bottom:18px;">
          <strong>&#10003; SIGNED &amp; LOCKED</strong><br>
          Verified by <strong>{t['signer_name']}</strong> ({t['signer_title']}) on {t['signed_at']}<br>
          <span style="font-size:11px;word-break:break-all;">SHA-256: {t['sha256_hash']}</span><br><br>
          <a href="/pdf/{t['id']}" style="display:inline-block;background:#15803d;color:#fff;padding:10px 16px;border-radius:6px;text-decoration:none;font-weight:700;">Download Signed Audit PDF</a>
        </div>"""

    photo_html = ""
    if t["photo_b64"]:
        photo_html = f'<div style="margin-top:10px;"><img src="{t["photo_b64"]}" style="width:100%;max-height:220px;object-fit:cover;border-radius:8px;border:1px solid #cbd5e1;"></div>'
    elif t["media_url"]:
        photo_html = f'<p><a href="{t["media_url"]}" target="_blank">View Attached Field Media &rarr;</a></p>'

    form_html = ""
    if t["status"] == "PENDING":
        form_html = f"""
        <div style="margin-top:12px;display:flex;gap:8px;">
          <a href="{native_sms_href}" style="flex:1;text-align:center;background:#0284c7;color:#fff;padding:10px;border-radius:8px;text-decoration:none;font-size:13px;font-weight:700;">&#128241; Text Link to GC Super's Phone</a>
        </div>
        <details style="margin-top:10px;background:#f8fafc;padding:10px 12px;border-radius:8px;border:1px solid #cbd5e1;font-size:13px;">
          <summary style="cursor:pointer;font-weight:700;color:#334155;">Foreman Adjustment (Fix Crew / Hours / Materials Before Signing)</summary>
          <form method="POST" action="/ticket/{t['id']}/edit" style="margin-top:10px;display:grid;gap:8px;">
            <input name="project_name" value="{t['project_name']}" placeholder="Project Name" style="padding:8px;border-radius:6px;border:1px solid #cbd5e1;">
            <div style="display:flex;gap:8px;">
              <input name="workers" type="number" value="{t['workers']}" style="flex:1;padding:8px;border-radius:6px;border:1px solid #cbd5e1;" placeholder="Crew">
              <input name="hours" type="number" step="0.5" value="{t['hours']}" style="flex:1;padding:8px;border-radius:6px;border:1px solid #cbd5e1;" placeholder="Hours">
              <input name="materials_cost" type="number" step="0.01" value="{t['materials_cost']}" style="flex:1;padding:8px;border-radius:6px;border:1px solid #cbd5e1;" placeholder="Mat $">
            </div>
            <input name="raw_description" value="{t['raw_description'].replace('"', '&quot;')}" style="padding:8px;border-radius:6px;border:1px solid #cbd5e1;">
            <button type="submit" style="padding:9px;background:#0f172a;color:#fff;border:none;border-radius:6px;font-weight:700;">Update Quantities</button>
          </form>
        </details>
        <form id="sigForm" method="POST" action="/sign/{t['id']}">
          <label style="display:block;font-weight:700;margin:14px 0 4px;">Approving Superintendent / PM Name *</label>
          <input name="signer_name" required placeholder="Full Name" style="width:100%;box-sizing:border-box;padding:12px;border:1px solid #cbd5e1;border-radius:8px;font-size:16px;">
          <label style="display:block;font-weight:700;margin:12px 0 4px;">Title / Company *</label>
          <input name="signer_title" required value="GC Superintendent" style="width:100%;box-sizing:border-box;padding:12px;border:1px solid #cbd5e1;border-radius:8px;font-size:16px;">
          <label style="display:block;font-weight:700;margin:14px 0 6px;">Sign on Glass With Finger *</label>
          <canvas id="pad" width="360" height="170" style="width:100%;height:170px;border:2px dashed #64748b;border-radius:10px;background:#fff;touch-action:none;"></canvas>
          <input type="hidden" name="signature_b64" id="sigInput">
          <div style="display:flex;gap:10px;margin-top:10px;">
            <button type="button" onclick="clearPad()" style="flex:1;padding:12px;background:#e2e8f0;border:none;border-radius:8px;font-weight:700;">Clear</button>
            <button type="submit" style="flex:2;padding:14px;background:#16a34a;color:#fff;border:none;border-radius:8px;font-weight:800;font-size:16px;">Verify &amp; Sign T&amp;M Ticket</button>
          </div>
          <p style="font-size:11px;color:#64748b;margin-top:10px;line-height:1.4;">
            Field signature acknowledges T&amp;M labor and material expended on-site. All Change Order &amp; prompt-pay rights reserved pursuant to subcontract and CA Civil Code &sect; 8850.
          </p>
        </form>
        <script>
          const c = document.getElementById('pad'), ctx = c.getContext('2d');
          let drawing = false, hasInk = false;
          function resize() {{
            const ratio = Math.max(window.devicePixelRatio || 1, 1);
            c.width = c.offsetWidth * ratio; c.height = c.offsetHeight * ratio;
            ctx.scale(ratio, ratio); ctx.lineWidth = 2.6; ctx.lineCap = 'round'; ctx.strokeStyle = '#0f172a';
          }}
          window.addEventListener('load', resize);
          function pos(e) {{
            const r = c.getBoundingClientRect();
            const pt = e.touches ? e.touches[0] : e;
            return {{ x: pt.clientX - r.left, y: pt.clientY - r.top }};
          }}
          c.addEventListener('pointerdown', e => {{ drawing = true; hasInk = true; const p = pos(e); ctx.beginPath(); ctx.moveTo(p.x, p.y); }});
          c.addEventListener('pointermove', e => {{ if(!drawing) return; const p = pos(e); ctx.lineTo(p.x, p.y); ctx.stroke(); }});
          window.addEventListener('pointerup', () => drawing = false);
          function clearPad() {{ ctx.clearRect(0, 0, c.width, c.height); hasInk = false; }}
          document.getElementById('sigForm').addEventListener('submit', e => {{
            if(!hasInk) {{ e.preventDefault(); alert('Please sign inside the box with your finger.'); return; }}
            document.getElementById('sigInput').value = c.toDataURL('image/png');
          }});
        </script>"""

    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>T&amp;M #{t['ticket_num']} | {tenant['company_name']}</title></head>
    <body style="font-family:-apple-system,sans-serif;background:#f1f5f9;margin:0;padding:16px;color:#0f172a;">
      <div style="max-width:480px;margin:0 auto;background:#fff;border-radius:14px;padding:20px;box-shadow:0 4px 16px rgba(0,0,0,.08);">
        <div style="display:flex;justify-content:space-between;align-items:center;border-bottom:2px solid #e2e8f0;padding-bottom:12px;margin-bottom:14px;">
          <div>
            <div style="font-size:12px;font-weight:700;color:#64748b;text-transform:uppercase;">{tenant['company_name']}</div>
            <div style="font-size:22px;font-weight:800;">T&amp;M Ticket #{t['ticket_num']}</div>
          </div>
          <div style="text-align:right;">
            <div style="font-size:22px;font-weight:900;">${t['total_amount']:,.2f}</div>
            <div style="font-size:11px;font-weight:700;color:{'#16a34a' if t['status']=='SIGNED' else '#d97706'};">{t['status']}</div>
          </div>
        </div>
        {signed_banner}
        <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;padding:14px;font-size:14px;line-height:1.6;">
          <div><strong>Project:</strong> {t['project_name']}</div>
          <div><strong>Created:</strong> {t['created_at']}</div>
          <div><strong>Labor:</strong> {t['workers']} Crew &times; {t['hours']} Hrs @ ${t['hourly_rate']:.2f}/hr</div>
          <div><strong>Materials:</strong> ${t['materials_cost']:,.2f}</div>
          <div style="margin-top:8px;padding-top:8px;border-top:1px solid #e2e8f0;"><strong>Field Scope:</strong><br>{t['raw_description']}</div>
          {photo_html}
        </div>
        {form_html}
      </div>
    </body></html>"""

@app.post("/ticket/{ticket_id}/edit")
def edit_pending_ticket(
    ticket_id: str,
    project_name: str = Form(...),
    workers: int = Form(...),
    hours: float = Form(...),
    materials_cost: float = Form(0.0),
    raw_description: str = Form(...),
):
    with db() as conn:
        t = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        if not t or t["status"] != "PENDING":
            raise HTTPException(400, "Signed tickets are locked and cannot be edited.")
        total = round((max(1, workers) * max(0.5, hours) * float(t["hourly_rate"])) + max(0.0, materials_cost), 2)
        conn.execute("""
            UPDATE tickets SET project_name=?, workers=?, hours=?, materials_cost=?, total_amount=?, raw_description=?
            WHERE id=?
        """, (project_name.strip(), max(1, workers), max(0.5, hours), max(0.0, materials_cost), total, raw_description.strip(), ticket_id))
    return RedirectResponse(url=f"/sign/{ticket_id}", status_code=303)

@app.post("/ticket/{ticket_id}/void")
def void_pending_ticket(ticket_id: str, portal_token: str = Form(...)):
    with db() as conn:
        tenant = conn.execute("SELECT * FROM tenants WHERE portal_token = ?", (portal_token,)).fetchone()
        t = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        if tenant and t and t["tenant_id"] == tenant["id"] and t["status"] == "PENDING":
            conn.execute("UPDATE tickets SET status='VOID' WHERE id=?", (ticket_id,))
    return RedirectResponse(url=f"/portal/{portal_token}", status_code=303)

@app.post("/sign/{ticket_id}")
async def submit_signature(
    ticket_id: str,
    request: Request,
    signer_name: str = Form(...),
    signer_title: str = Form("GC Superintendent"),
    signature_b64: str = Form(...),
):
    ip = request.headers.get("x-forwarded-for", request.client.host if request.client else "unknown").split(",")[0].strip()
    signed_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    with db() as conn:
        t = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "Ticket not found")
        if t["status"] == "SIGNED":
            return RedirectResponse(url=f"/sign/{ticket_id}", status_code=303)
        tenant = conn.execute("SELECT * FROM tenants WHERE id = ?", (t["tenant_id"],)).fetchone()
        payload = f"{ticket_id}|{t['total_amount']}|{signer_name}|{signer_title}|{ip}|{signed_at}|{signature_b64[:120]}"
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        conn.execute("""
            UPDATE tickets SET status='SIGNED', signer_name=?, signer_title=?, signer_ip=?, signature_b64=?, sha256_hash=?, signed_at=?
            WHERE id=?
        """, (signer_name.strip(), signer_title.strip(), ip, signature_b64, digest, signed_at, ticket_id))

    msg = f"SIGNED! T&M #{t['ticket_num']} (${t['total_amount']:,.2f}) verified by {signer_name} ({signer_title}).\nAudit PDF: {PUBLIC_BASE_URL}/pdf/{ticket_id}"
    send_sms(t["foreman_phone"], msg)
    if tenant["owner_phone"] and norm_phone(tenant["owner_phone"]) != norm_phone(t["foreman_phone"]):
        send_sms(tenant["owner_phone"], msg)
    return RedirectResponse(url=f"/sign/{ticket_id}", status_code=303)

@app.get("/pdf/{ticket_id}")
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


# 4. OFFICE COMMAND PORTAL (WITH COR BUNDLE PDF, 30-DAY CLOCK & OFFRENT LEDGER)
# ==============================================================================
@app.get("/portal/{portal_token}", response_class=HTMLResponse)
def contractor_portal(portal_token: str):
    with db() as conn:
        tenant = conn.execute("SELECT * FROM tenants WHERE portal_token = ?", (portal_token,)).fetchone()
        if not tenant:
            raise HTTPException(404, "Portal not found")
        tickets = conn.execute("SELECT * FROM tickets WHERE tenant_id = ? AND status != 'VOID' ORDER BY created_at DESC", (tenant["id"],)).fetchall()
        crew = conn.execute("SELECT * FROM crew_phones WHERE tenant_id = ?", (tenant["id"],)).fetchall()
        logs = conn.execute("SELECT * FROM field_logs WHERE tenant_id = ? ORDER BY created_at DESC LIMIT 25", (tenant["id"],)).fetchall()

    signed_sum = sum(r["total_amount"] for r in tickets if r["status"] == "SIGNED")
    pending_sum = sum(r["total_amount"] for r in tickets if r["status"] == "PENDING")
    credit_sum = sum(l["amount"] for l in logs if l["log_type"] == "CREDIT")

    rows_html = ""
    now_dt = datetime.now(timezone.utc)
    for r in tickets:
        badge_color = "#16a34a" if r["status"] == "SIGNED" else "#d97706"
        clock_note = ""
        if r["status"] == "SIGNED" and r["signed_at"]:
            try:
                sdt = datetime.strptime(r["signed_at"], "%Y-%m-%d %H:%M:%S UTC").replace(tzinfo=timezone.utc)
                days_left = max(0, 30 - (now_dt - sdt).days)
                clock_note = f"<br><span style='font-size:11px;color:#0284c7;font-weight:700;'>§8850 Clock: {days_left}d left</span>"
            except Exception:
                pass
        void_form = (
            f'<form method="POST" action="/ticket/{r["id"]}/void" style="display:inline;" onsubmit="return confirm(\'Void ticket #{r["ticket_num"]}?\');">'
            f'<input type="hidden" name="portal_token" value="{portal_token}">'
            f'<button type="submit" style="background:none;border:none;color:#dc2626;cursor:pointer;padding:0;font-size:13px;">Void</button></form>'
            if r["status"] == "PENDING" else ""
        )
        rows_html += f"""
        <tr>
          <td><strong>#{r['ticket_num']}</strong><br><span style="font-size:11px;color:#64748b;">{r['created_at'][:16]}</span></td>
          <td><strong>{r['project_name']}</strong><br><span style="font-size:13px;color:#334155;">{r['raw_description']}</span></td>
          <td>{r['workers']}&times;{r['hours']}h<br><span style="font-size:12px;color:#64748b;">@${r['hourly_rate']:.0f}/hr</span></td>
          <td><strong>${r['total_amount']:,.2f}</strong>{clock_note}</td>
          <td><span style="background:{badge_color};color:#fff;padding:4px 8px;border-radius:6px;font-size:11px;font-weight:700;">{r['status']}</span><br><span style="font-size:11px;color:#64748b;">{r['signer_name']}</span></td>
          <td><a href="/sign/{r['id']}" target="_blank">Open</a> | <a href="/pdf/{r['id']}" target="_blank">PDF</a> {('| ' + void_form) if void_form else ''}</td>
        </tr>"""

    log_rows = "".join(
        f"<tr><td><strong>{l['id']}</strong></td><td>{l['log_type']}</td><td>{l['details']}</td><td>${l['amount']:,.2f}</td><td>{l['created_at'][:16]}</td></tr>"
        for l in logs
    )
    crew_list = ", ".join(f"{c['foreman_name']} ({c['phone']})" for c in crew)

    if tenant["subscription_status"] == "active" and tenant["stripe_customer_id"]:
        sub_btn = f'<a href="/billing/{portal_token}" style="background:#334155;color:#fff;padding:10px 14px;border-radius:8px;text-decoration:none;font-size:13px;font-weight:700;">Manage / Cancel Plan</a>'
    elif tenant["subscription_status"] == "active":
        sub_btn = '<span style="color:#4ade80;font-weight:700;">&#9679; Active Plan</span>'
    else:
        sub_btn = f'<a href="/subscribe/{portal_token}" style="background:#eab308;color:#0f172a;padding:10px 16px;border-radius:8px;text-decoration:none;font-weight:800;">Activate $299/mo Unlimited Plan</a>'

    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>{tenant['company_name']} | FieldTM Command Portal</title>
    <style>
      body {{ font-family:-apple-system,sans-serif; background:#f8fafc; margin:0; color:#0f172a; }}
      .top {{ background:#0f172a; color:#fff; padding:20px 28px; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; }}
      .wrap {{ max-width:1100px; margin:24px auto; padding:0 18px 40px; }}
      .kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(210px,1fr)); gap:16px; margin-bottom:22px; }}
      .kpi {{ background:#fff; border:1px solid #e2e8f0; border-radius:12px; padding:18px; }}
      table {{ width:100%; border-collapse:collapse; background:#fff; border-radius:12px; overflow:hidden; border:1px solid #e2e8f0; margin-bottom:26px; }}
      th, td {{ padding:12px 14px; text-align:left; border-bottom:1px solid #e2e8f0; font-size:14px; }}
      th {{ background:#f1f5f9; font-size:12px; text-transform:uppercase; color:#475569; }}
    </style></head><body>
      <div class="top">
        <div>
          <div style="font-size:12px;color:#38bdf8;font-weight:700;">FIELDTM COMMAND PORTAL</div>
          <div style="font-size:22px;font-weight:800;">{tenant['company_name']}</div>
          <div style="font-size:13px;color:#cbd5e1;">Crew Hotline: <strong>{TWILIO_PHONE_DISPLAY}</strong> | Blended Rate: <strong>${tenant['default_rate']:.2f}/hr</strong></div>
        </div>
        <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;">
          {sub_btn}
          <a href="/cor/{portal_token}.pdf" target="_blank" style="background:#16a34a;color:#fff;padding:10px 16px;border-radius:8px;text-decoration:none;font-weight:800;">Generate CA § 8850 COR Bundle PDF</a>
          <a href="/export/{portal_token}.csv" style="background:#38bdf8;color:#0f172a;padding:10px 16px;border-radius:8px;text-decoration:none;font-weight:800;">Export Procore / QB CSV</a>
        </div>
      </div>
      <div class="wrap">
        <div class="kpis">
          <div class="kpi"><div style="font-size:12px;color:#64748b;font-weight:700;">SIGNED &amp; RECOVERED T&amp;M</div><div style="font-size:28px;font-weight:900;color:#16a34a;">${signed_sum:,.2f}</div></div>
          <div class="kpi"><div style="font-size:12px;color:#64748b;font-weight:700;">PENDING GC SIGNATURE</div><div style="font-size:28px;font-weight:900;color:#d97706;">${pending_sum:,.2f}</div></div>
          <div class="kpi"><div style="font-size:12px;color:#64748b;font-weight:700;">LOGGED SUPPLIER CREDITS</div><div style="font-size:28px;font-weight:900;color:#0284c7;">${credit_sum:,.2f}</div></div>
          <div class="kpi"><div style="font-size:12px;color:#64748b;font-weight:700;">AUTHORIZED CREW PHONES</div><div style="font-size:12px;margin-top:6px;">{crew_list}<br><span style="color:#64748b;">(Text <strong>ADD 7075551234 Name</strong> to {TWILIO_PHONE_DISPLAY})</span></div></div>
        </div>

        <h3 style="margin:0 0 10px;">Field Extra Work &amp; Sign-on-Glass T&amp;M Ledger</h3>
        <table>
          <thead><tr><th>Ticket</th><th>Project &amp; Extra Scope</th><th>Labor</th><th>Amount</th><th>Status</th><th>Actions</th></tr></thead>
          <tbody>{rows_html or '<tr><td colspan="6">No tickets yet — text extra work to ' + TWILIO_PHONE_DISPLAY + '</td></tr>'}</tbody>
        </table>

        <h3 style="margin:0 0 10px;">Equipment Off-Rent &amp; Supplier Return Credit Guardrail Ledger</h3>
        <table>
          <thead><tr><th>Ref ID</th><th>Type</th><th>Equipment / Supplier Details</th><th>Credit $</th><th>Logged UTC</th></tr></thead>
          <tbody>{log_rows or '<tr><td colspan="5">Foremen can text <strong>OFFRENT Scissor Lift #4 Sunbelt</strong> or <strong>CREDIT $240 Platt returned conduit</strong> to ' + TWILIO_PHONE_DISPLAY + '</td></tr>'}</tbody>
        </table>
      </div>
    </body></html>"""

@app.get("/cor/{portal_token}.pdf")
def generate_statutory_cor_bundle_pdf(portal_token: str, project: str = "", ohp_pct: float = 15.0):
    with db() as conn:
        tenant = conn.execute("SELECT * FROM tenants WHERE portal_token = ?", (portal_token,)).fetchone()
        if not tenant:
            raise HTTPException(404, "Portal not found")
        if project:
            tickets = conn.execute("SELECT * FROM tickets WHERE tenant_id = ? AND status = 'SIGNED' AND project_name = ? ORDER BY ticket_num ASC",
                                   (tenant["id"], project)).fetchall()
        else:
            tickets = conn.execute("SELECT * FROM tickets WHERE tenant_id = ? AND status = 'SIGNED' ORDER BY ticket_num ASC",
                                   (tenant["id"],)).fetchall()

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    w, h = letter
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    cor_num = f"COR-{datetime.now(timezone.utc).strftime('%y%m%d')}-{len(tickets)}"

    c.setFont("Helvetica-Bold", 16)
    c.drawString(48, h - 50, f"FORMAL CHANGE ORDER REQUEST & STATUTORY DEMAND ({cor_num})")
    c.setFont("Helvetica", 10)
    c.drawString(48, h - 66, f"Subcontractor: {tenant['company_name']} | Date Issued: {now_str} | Scope: {project or 'All Signed T&M Tags'}")
    c.line(48, h - 76, w - 48, h - 76)

    subtotal = sum(float(r["total_amount"]) for r in tickets)
    ohp_amt = round(subtotal * (ohp_pct / 100.0), 2)
    grand_total = round(subtotal + ohp_amt, 2)

    y = h - 100
    c.setFont("Helvetica-Bold", 11)
    c.drawString(48, y, "FIELD-VERIFIED & SUPERINTENDENT-SIGNED T&M SUMMARY:")
    y -= 18
    c.setFont("Helvetica", 10)
    if not tickets:
        c.drawString(48, y, "No signed T&M tickets available yet. Obtain GC Superintendent signature on pending tags first.")
        y -= 20
    else:
        for r in tickets:
            line = f"Tag #{r['ticket_num']} | {r['project_name'][:24]} | {r['workers']}x{r['hours']}h + ${r['materials_cost']:.0f} mat | Signed: {r['signer_name']} | ${r['total_amount']:,.2f}"
            c.drawString(48, y, line[:102])
            y -= 14
            if y < 170:
                c.showPage()
                y = h - 60
                c.setFont("Helvetica", 10)

    y -= 10
    c.line(48, y, w - 48, y)
    y -= 20
    c.setFont("Helvetica-Bold", 11)
    c.drawString(48, y, f"Verified Field T&M Subtotal: ${subtotal:,.2f}")
    y -= 16
    c.drawString(48, y, f"Contractual Overhead & Profit ({ohp_pct:.1f}%): ${ohp_amt:,.2f}")
    y -= 18
    c.setFont("Helvetica-Bold", 13)
    c.drawString(48, y, f"TOTAL CHANGE ORDER REQUEST AMOUNT DUE: ${grand_total:,.2f}")

    y -= 32
    c.setFont("Helvetica-Bold", 10)
    c.drawString(48, y, "CALIFORNIA CIVIL CODE SECTION 8850 (SB 440) STATUTORY NOTICE:")
    y -= 14
    c.setFont("Helvetica", 9)
    for nl in [
        "Pursuant to California Civil Code Section 8850, this submission constitutes a formal Change Order Request for field-verified",
        "extra work directed and signed on-site by General Contractor supervision. Please issue a written Change Order or written",
        "statutory response within the timeframe mandated by Civil Code Section 8850 so undisputed sums may be billed on the",
        "current progress payment application without improper retention or prompt-payment penalties.",
    ]:
        c.drawString(48, y, nl)
        y -= 12

    c.showPage()
    c.save()
    return Response(content=buf.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{cor_num}_{tenant["id"]}.pdf"'})

@app.get("/export/{portal_token}.csv")
def export_csv(portal_token: str):
    with db() as conn:
        tenant = conn.execute("SELECT * FROM tenants WHERE portal_token = ?", (portal_token,)).fetchone()
        if not tenant:
            raise HTTPException(404, "Portal not found")
        tickets = conn.execute("SELECT * FROM tickets WHERE tenant_id = ? AND status != 'VOID' ORDER BY ticket_num ASC", (tenant["id"],)).fetchall()

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Ticket_Num", "Status", "Project", "Created_UTC", "Workers", "Hours", "Hourly_Rate", "Materials", "Total_Amount", "Approved_By", "Title", "Signed_UTC", "SHA256_Audit_Hash", "PDF_URL", "Description"])
    for r in tickets:
        writer.writerow([
            r["ticket_num"], r["status"], r["project_name"], r["created_at"],
            r["workers"], r["hours"], r["hourly_rate"], r["materials_cost"], r["total_amount"],
            r["signer_name"], r["signer_title"], r["signed_at"], r["sha256_hash"],
            f"{PUBLIC_BASE_URL}/pdf/{r['id']}", r["raw_description"]
        ])
    return Response(content=out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="FieldTM_COR_Export_{tenant["id"]}.csv"'})

# ==============================================================================
# 5. STRIPE SUBSCRIPTION, SELF-SERVE CANCEL & ADMIN / DEMO MINTING
# ==============================================================================
@app.get("/subscribe/{portal_token}")
def subscribe_checkout(portal_token: str):
    with db() as conn:
        tenant = conn.execute("SELECT * FROM tenants WHERE portal_token = ?", (portal_token,)).fetchone()
        if not tenant:
            raise HTTPException(404, "Tenant not found")
    if not STRIPE_SECRET_KEY:
        return HTMLResponse(f"<body style='font-family:sans-serif;padding:40px;'><h2>Stripe Key Pending</h2><p>Set STRIPE_SECRET_KEY in Render Environment to activate automated $299/mo card checkout.</p><p><a href='/portal/{portal_token}'>&larr; Back to Portal</a></p></body>")

    line_item = {"price": STRIPE_PRICE_ID, "quantity": 1} if STRIPE_PRICE_ID else {
        "price_data": {"currency": "usd", "recurring": {"interval": "month"},
                       "product_data": {"name": "FieldTM Unlimited Contractor T&M Recovery"}, "unit_amount": 29900},
        "quantity": 1,
    }
    sess = stripe.checkout.Session.create(
        mode="subscription", line_items=[line_item], subscription_data={"trial_period_days": 14},
        client_reference_id=tenant["id"], customer_email=tenant["owner_email"] or None,
        success_url=f"{PUBLIC_BASE_URL}/portal/{portal_token}?subscribed=1",
        cancel_url=f"{PUBLIC_BASE_URL}/portal/{portal_token}",
    )
    return RedirectResponse(url=sess.url, status_code=303)

@app.get("/billing/{portal_token}")
def stripe_customer_portal(portal_token: str):
    with db() as conn:
        tenant = conn.execute("SELECT * FROM tenants WHERE portal_token = ?", (portal_token,)).fetchone()
        if not tenant or not tenant["stripe_customer_id"] or not STRIPE_SECRET_KEY:
            return RedirectResponse(url=f"/portal/{portal_token}", status_code=303)
    sess = stripe.billing_portal.Session.create(
        customer=tenant["stripe_customer_id"],
        return_url=f"{PUBLIC_BASE_URL}/portal/{portal_token}",
    )
    return RedirectResponse(url=sess.url, status_code=303)

@app.post("/stripe/webhook")
async def stripe_webhook(request: Request):
    payload = await request.body()
    sig = request.headers.get("stripe-signature", "")
    try:
        event = stripe.Webhook.construct_event(payload, sig, STRIPE_WEBHOOK_SECRET) if STRIPE_WEBHOOK_SECRET else stripe.Event.construct_from(await request.json(), stripe.api_key)
    except Exception as e:
        raise HTTPException(400, str(e))

    if event["type"] == "checkout.session.completed":
        obj = event["data"]["object"]
        if obj.get("client_reference_id"):
            with db() as conn:
                conn.execute("UPDATE tenants SET subscription_status='active', stripe_customer_id=? WHERE id=?",
                             (obj.get("customer", ""), obj["client_reference_id"]))
    elif event["type"] in ("customer.subscription.deleted", "invoice.payment_failed"):
        cust = event["data"]["object"].get("customer", "")
        if cust:
            with db() as conn:
                conn.execute("UPDATE tenants SET subscription_status='past_due' WHERE stripe_customer_id=?", (cust,))
    return {"received": True}

@app.get("/admin")
def admin_overview(key: str = ""):
    if key != ADMIN_KEY:
        raise HTTPException(403, "Invalid admin key")
    with db() as conn:
        tenants = [dict(r) for r in conn.execute("SELECT * FROM tenants ORDER BY created_at DESC").fetchall()]
        t_cnt = conn.execute("SELECT COUNT(*) AS c FROM tickets").fetchone()
        s_vol = conn.execute("SELECT COALESCE(SUM(total_amount),0) AS s FROM tickets WHERE status='SIGNED'").fetchone()
    return JSONResponse({
        "db_engine": "postgresql" if DATABASE_URL else "sqlite",
        "total_tenants": len(tenants),
        "total_tickets": t_cnt["c"] if isinstance(t_cnt, dict) else t_cnt[0],
        "total_signed_volume": s_vol["s"] if isinstance(s_vol, dict) else s_vol[0],
        "tenants": tenants,
    })

@app.get("/admin/backup")
def admin_json_backup(key: str = ""):
    if key != ADMIN_KEY:
        raise HTTPException(403, "Invalid admin key")
    with db() as conn:
        return JSONResponse({
            "backed_up_at": datetime.now(timezone.utc).isoformat(),
            "tenants": [dict(r) for r in conn.execute("SELECT * FROM tenants").fetchall()],
            "crew_phones": [dict(r) for r in conn.execute("SELECT * FROM crew_phones").fetchall()],
            "tickets": [dict(r) for r in conn.execute("SELECT * FROM tickets").fetchall()],
            "field_logs": [dict(r) for r in conn.execute("SELECT * FROM field_logs").fetchall()],
        })

@app.post("/admin/mint_demo")
async def admin_mint_prospect_demo(
    key: str = Form(""),
    company_name: str = Form(...),
    owner_name: str = Form("Owner"),
    owner_phone: str = Form("+17075550100"),
    project_name: str = Form(...),
    scope_sample: str = Form("2 journeymen 4 hours framing unforeseen MEP soffit drop + $145 studs"),
    rate: float = Form(135.0),
):
    if key != ADMIN_KEY:
        raise HTTPException(403, "Invalid admin key")
    phone = norm_phone(owner_phone)
    tid = "t_" + uuid.uuid4().hex[:8]
    ptok = uuid.uuid4().hex[:18]
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    trial_end = int(time.time()) + (14 * 86400)
    with db() as conn:
        conn.execute("""
            INSERT INTO tenants (id, company_name, owner_name, owner_phone, default_rate, portal_token, subscription_status, trial_ends_at, terms_accepted_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'trialing', ?, ?, ?)
        """, (tid, company_name.strip(), owner_name.strip(), phone, rate, ptok, trial_end, now, now))
        conn.execute("DELETE FROM crew_phones WHERE phone = ?", (phone,))
        conn.execute("INSERT INTO crew_phones (phone, tenant_id, foreman_name, opted_out, created_at) VALUES (?, ?, ?, 0, ?)",
                     (phone, tid, owner_name.strip(), now))
        tenant = dict(conn.execute("SELECT * FROM tenants WHERE id = ?", (tid,)).fetchone())
    t = create_ticket_record(tenant, phone, f"@{project_name}: {scope_sample}", override_project=project_name)
    return {
        "company": company_name,
        "project": project_name,
        "live_sign_url": f"{PUBLIC_BASE_URL}/sign/{t['id']}",
        "live_portal_url": f"{PUBLIC_BASE_URL}/portal/{ptok}",
    }

from fastapi.responses import HTMLResponse

@app.get("/sms-optin", response_class=HTMLResponse)
def sms_optin_page():
    return """
    <!DOCTYPE html>
    <html><head><title>Revision to Revenue - Field T&amp;M SMS Opt-In</title></head>
    <body style="font-family:sans-serif;max-width:680px;margin:40px auto;padding:0 20px;line-height:1.6;">
      <h1>Revision to Revenue (SafeCast Global Incorporated)</h1>
      <h2>Field T&amp;M &amp; Sign-on-Glass SMS Opt-In</h2>
      <p><strong>How to Opt In:</strong> Authorized field foremen and specialty construction contractors opt in by texting <strong>START</strong> to <strong>+1 (707) 940-5493</strong>, then replying <strong>Y</strong> to confirm double opt-in enrollment.</p>
      <p><strong>Program Details:</strong> Once enrolled, users receive automated transactional Time &amp; Materials (T&amp;M) ticket confirmations, Sign-on-Glass verification links, and Change Order Request portal notifications. Message frequency varies based on jobsite activity. <strong>Message and data rates may apply.</strong></p>
      <p><strong>Opt-Out &amp; Support:</strong> Reply <strong>STOP</strong> at any time to unsubscribe. Reply <strong>HELP</strong> for assistance or email <a href="mailto:Jacob@revisiontorevenue.com">Jacob@revisiontorevenue.com</a>.</p>
      <hr>
      <p><a href="/privacy">Privacy Policy</a> | <a href="/terms">Terms &amp; Conditions</a></p>
    
        <div style="margin-top:16px;padding:14px;border:1px solid #334155;border-radius:8px;background:#0f172a;color:#e2e8f0;font-size:14px;line-height:1.5;">
          <strong>Program Operator &amp; Consent Flows ? SafeCast Global Incorporated (DBA Revision to Revenue):</strong><br>
          1. <strong>Foreman Direct Opt-In:</strong> Foremen text <code>START</code> to <strong>(707) 940-5493</strong> and reply <code>Y</code> to confirm double opt-in for T&amp;M ticket logging and shift roll-call alerts.<br>
          2. <strong>Owner-Initiated Crew Enrollment (<code>ADD &lt;phone&gt;</code>):</strong> Authorized contractor admins may enroll an active field foreman by texting <code>ADD &lt;phone&gt;</code>; the foreman receives a single opt-in verification prompt and must reply <code>Y</code> before recurring alerts begin.<br>
          3. <strong>Jobsite Sign-on-Glass Dispatch (<code>SEND &lt;GC_phone&gt;</code>):</strong> When a foreman submits an extra-work ticket and triggers <code>SEND &lt;GC_phone&gt;</code>, a one-time transactional Sign-on-Glass authorization link is dispatched to the designated General Contractor Superintendent for that specific ticket.<br>
          Message frequency varies by jobsite activity. Msg &amp; data rates may apply. Reply <code>STOP</code> to opt out or <code>HELP</code> for support.
        </div>

</body></html>
    """

@app.get("/privacy", response_class=HTMLResponse)
def privacy_policy():
    return """
    <!DOCTYPE html>
    <html><head><title>Privacy Policy - Revision to Revenue</title></head>
    <body style="font-family:sans-serif;max-width:680px;margin:40px auto;padding:0 20px;line-height:1.6;">
      <h1>Privacy Policy</h1>
      <p>SafeCast Global Incorporated (DBA Revision to Revenue), located at 1709 Mission Blvd, Santa Rosa, CA 95409, collects mobile phone numbers and jobsite Time &amp; Materials ticket logs solely to deliver transactional SMS confirmations and Sign-on-Glass verification links.</p>
      <p><strong>Mobile Information Sharing Policy:</strong> No mobile information will be shared with third parties or affiliates for marketing or promotional purposes. All text messaging originator opt-in data and consent will not be shared with any third parties.</p>
      <p>To opt out of SMS messages at any time, reply <strong>STOP</strong>. For support, reply <strong>HELP</strong> or contact <a href="mailto:Jacob@revisiontorevenue.com">Jacob@revisiontorevenue.com</a>.</p>
    </body></html>
    """

@app.get("/terms", response_class=HTMLResponse)
def terms_and_conditions():
    return """
    <!DOCTYPE html>
    <html><head><title>Terms &amp; Conditions - Revision to Revenue</title></head>
    <body style="font-family:sans-serif;max-width:680px;margin:40px auto;padding:0 20px;line-height:1.6;">
      <h1>Terms &amp; Conditions</h1>
      <p><strong>Program Name:</strong> Revision to Revenue Field T&amp;M (operated by SafeCast Global Incorporated).</p>
      <p><strong>Consent &amp; Double Opt-In:</strong> By texting <strong>START</strong> to +1 (707) 940-5493 and replying <strong>Y</strong>, you consent to receive transactional jobsite T&amp;M ticket confirmations and Sign-on-Glass SMS links. Message frequency varies. Message and data rates may apply.</p>
      <p><strong>Cancellation &amp; Support:</strong> Reply <strong>STOP</strong> to cancel at any time. Reply <strong>HELP</strong> for help or email <a href="mailto:Jacob@revisiontorevenue.com">Jacob@revisiontorevenue.com</a>.</p>
    </body></html>
    """
