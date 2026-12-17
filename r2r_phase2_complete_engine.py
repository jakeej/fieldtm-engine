"""
================================================================================
REVISION TO REVENUE (R2R) - COMPLETE PHASE 2 & CAPABILITIES ENGINE (v2.6)
- Segregated Pre-Funded FBO Sub-Ledger (Zero Credit Float + 4-Hr TTL Auto-Release)
- GPS Lowest-Landed-Cost Local Supplier Auto-Award (25-Mi Gate + Haul + Tax - 2% Early-Pay)
- Hospital / HCAI / OSHPD SUBMITTAL_LOCKED Vendor Override Mode
- Pure-ASGI Twilio SMS Interceptor for BUY / COMPRAR / APPROVE / APROBAR (Zero Phase 1 Impact)
- 30-Minute Local Supply Counter Flash-Quote RFQ Desk + Zero-Login Mobile Bid Page
- Algorithmic AP Supplier Invoice Quote-Creep & Freight-Adder Clawback Scanner + CSV Import
- <20ms Synchronous 2-Second Stripe Issuing Branch-ZIP & Exact-Penny Ceiling Webhook Lock
- Statutory CA Civil Code Sections 8132 & 8134 Lien Waivers + CalGreen / BCCA GPS Haul Log
- Hosted Live Web Portals: /phase2/console, /phase2/rfq-portal/{rfq_id}, /capabilities
================================================================================
"""

import csv
import hashlib
import io
import json
import math
import os
import re
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qs
from xml.sax.saxutils import escape as xml_escape

try:
    import stripe
except ImportError:
    stripe = None

try:
    from fastapi import APIRouter, HTTPException, Request
    from fastapi.responses import HTMLResponse, JSONResponse
    from pydantic import BaseModel, Field
    FASTAPI_AVAILABLE = True
except ImportError:
    FASTAPI_AVAILABLE = False

    class HTTPException(Exception):
        def __init__(self, status_code: int, detail: str):
            super().__init__(detail)
            self.status_code = status_code
            self.detail = detail


DATA_DIR = "/var/data" if os.path.isdir("/var/data") else "."
DB_PATH = os.getenv("R2R_PHASE2_DB_PATH", os.path.join(DATA_DIR, "r2r_phase2_clearinghouse.db"))

STRIPE_SECRET_KEY = (os.getenv("STRIPE_LIVE_SECRET_KEY") or os.getenv("STRIPE_SECRET_KEY") or "").strip()
STRIPE_ISSUING_WEBHOOK_SECRET = (os.getenv("STRIPE_ISSUING_WEBHOOK_SECRET") or "").strip()
STRIPE_CARDHOLDER_ID = (os.getenv("STRIPE_ISSUING_CARD_PROFILE_ID") or os.getenv("STRIPE_CARDHOLDER_ID") or "").strip()
R2R_ENABLE_LIVE_ISSUANCE = os.getenv("R2R_ENABLE_LIVE_ISSUANCE", "false").lower() == "true"
STRIPE_DEFAULT_SINGLE_SWIPE_LIMIT_CENTS = int(os.getenv("R2R_STRIPE_SWIPE_CAP_CENTS", "1000000"))
CARD_TTL_HOURS = 4

ALLOWED_CONSTRUCTION_MCCS = [
    "construction_materials",
    "lumber_building_materials_stores",
    "hardware_stores",
    "electrical_parts_equipment",
    "plumbing_heating_equipment",
]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_phase2_db(seed_north_bay: bool = True) -> None:
    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS projects_fbo (
                project_code TEXT PRIMARY KEY,
                project_name TEXT NOT NULL,
                contractor_name TEXT NOT NULL,
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                max_radius_miles REAL NOT NULL DEFAULT 25.0,
                sales_tax_rate REAL NOT NULL DEFAULT 0.0925,
                auto_approve_limit_cents INTEGER NOT NULL DEFAULT 250000,
                prefunded_available_cents INTEGER NOT NULL DEFAULT 0,
                reserved_escrow_cents INTEGER NOT NULL DEFAULT 0,
                settled_disbursed_cents INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS fbo_ledger_entries (
                entry_id TEXT PRIMARY KEY,
                project_code TEXT NOT NULL,
                entry_type TEXT NOT NULL,
                amount_cents INTEGER NOT NULL,
                reference_id TEXT NOT NULL,
                note TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS local_suppliers (
                supplier_id TEXT PRIMARY KEY,
                supplier_name TEXT NOT NULL,
                trade_focus TEXT NOT NULL,
                branch_city TEXT NOT NULL,
                branch_zip TEXT NOT NULL,
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                stripe_network_id TEXT DEFAULT '',
                descriptor_keyword TEXT NOT NULL,
                dispatch_sms TEXT DEFAULT '',
                dispatch_email TEXT DEFAULT '',
                base_delivery_fee REAL NOT NULL DEFAULT 95.0,
                per_mile_fee REAL NOT NULL DEFAULT 3.50,
                early_pay_discount_pct REAL NOT NULL DEFAULT 0.02,
                zero_surcharge_partner INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS supplier_price_book (
                supplier_id TEXT NOT NULL,
                sku TEXT NOT NULL,
                aliases TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL,
                unit TEXT NOT NULL,
                unit_price REAL NOT NULL,
                in_stock INTEGER NOT NULL DEFAULT 1,
                lead_time_days INTEGER NOT NULL DEFAULT 1,
                spec_locked_only INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (supplier_id, sku)
            );

            CREATE TABLE IF NOT EXISTS material_awards (
                award_id TEXT PRIMARY KEY,
                project_code TEXT NOT NULL,
                procurement_mode TEXT NOT NULL,
                winning_supplier_id TEXT NOT NULL,
                winning_supplier_name TEXT NOT NULL,
                branch_zip TEXT NOT NULL,
                distance_miles REAL NOT NULL,
                items_json TEXT NOT NULL,
                material_subtotal_cents INTEGER NOT NULL,
                delivery_fee_cents INTEGER NOT NULL,
                early_pay_discount_cents INTEGER NOT NULL,
                tax_cents INTEGER NOT NULL,
                authorized_ceiling_cents INTEGER NOT NULL,
                runner_up_savings_cents INTEGER NOT NULL DEFAULT 0,
                exceeds_default_swipe_cap INTEGER NOT NULL DEFAULT 0,
                stripe_card_id TEXT NOT NULL,
                card_mode TEXT NOT NULL,
                status TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                waiver_8132_hash TEXT DEFAULT '',
                waiver_8134_hash TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS flash_rfqs (
                rfq_id TEXT PRIMARY KEY,
                project_code TEXT NOT NULL,
                item_summary TEXT NOT NULL,
                qty REAL NOT NULL,
                unit TEXT NOT NULL,
                invited_suppliers_json TEXT NOT NULL,
                deadline_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'OPEN',
                winning_award_id TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS flash_quotes (
                quote_id TEXT PRIMARY KEY,
                rfq_id TEXT NOT NULL,
                supplier_id TEXT NOT NULL,
                quoted_material_subtotal REAL NOT NULL,
                quoted_delivery_fee REAL NOT NULL,
                in_stock_today INTEGER NOT NULL DEFAULT 1,
                eta_hours REAL NOT NULL DEFAULT 4.0,
                submitted_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS ap_invoice_audits (
                audit_id TEXT PRIMARY KEY,
                project_code TEXT NOT NULL,
                supplier_id TEXT NOT NULL,
                invoice_number TEXT NOT NULL,
                billed_total_cents INTEGER NOT NULL,
                verified_total_cents INTEGER NOT NULL,
                quote_creep_clawback_cents INTEGER NOT NULL,
                flags_json TEXT NOT NULL,
                audit_status TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )

        if seed_north_bay:
            cnt = conn.execute("SELECT COUNT(*) FROM local_suppliers").fetchone()[0]
            if cnt == 0:
                _seed_north_bay_network(conn)


def _seed_north_bay_network(conn: sqlite3.Connection) -> None:
    conn.executemany(
        "INSERT OR IGNORE INTO projects_fbo VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("KSR-2026", "Santa Rosa Medical Center Corridor TI", "North Bay Commercial Drywall Pilot", 38.4682, -122.7153, 25.0, 0.0925, 250000, 2500000, 0, 0),
            ("NAPA-TI-01", "Napa Valley Specialty Clinic Buildout", "Redwood Empire Interior Systems", 38.2975, -122.2869, 25.0, 0.0875, 250000, 1500000, 0, 0),
        ],
    )
    suppliers = [
        ("SUP-SR-REW", "REW Materials - Santa Rosa", "Drywall / Framing / Ceilings", "Santa Rosa", "95407", 38.4355, -122.7230, "merch_sr_rew01", "REW MATERIALS", "+17075264700", "counter@rew-sr.example", 95.0, 3.50, 0.02, 1),
        ("SUP-SR-LW", "L&W Supply - Santa Rosa", "Drywall / Metal Framing", "Santa Rosa", "95407", 38.4312, -122.7195, "merch_sr_lw02", "L&W SUPPLY", "+17075258775", "dispatch@lw-sr.example", 95.0, 3.50, 0.02, 1),
        ("SUP-PET-BLDG", "Petaluma Commercial Building Materials", "Drywall / Framing", "Petaluma", "94954", 38.2458, -122.6313, "merch_pet_cbm03", "PETALUMA COMM", "+17075550112", "dispatch@petcomm.example", 95.0, 3.50, 0.02, 1),
        ("SUP-SR-PACE", "Pace Supply - Santa Rosa", "Plumbing / Mechanical / Sleeves", "Santa Rosa", "95403", 38.4810, -122.7380, "merch_sr_pace04", "PACE SUPPLY", "+17075455555", "orders@pace-sr.example", 85.0, 3.25, 0.02, 1),
        ("SUP-SR-ELEC", "Santa Rosa Electrical Wholesale", "Electrical / Conduit / Wire", "Santa Rosa", "95401", 38.4421, -122.7295, "merch_sr_elec05", "PLATT ELECTRIC", "+17075457101", "willcall@srelec.example", 75.0, 3.00, 0.02, 1),
        ("SUP-NAPA-BLDG", "Napa Valley Commercial Supply", "Multi-Trade", "Napa", "94558", 38.2890, -122.2810, "merch_napa_06", "NAPA COMM", "+17075550115", "sales@napacomm.example", 95.0, 3.50, 0.02, 1),
        ("SUP-EB-BULK", "East Bay Bulk Drywall Depot", "Drywall / Framing", "Richmond", "94804", 37.9358, -122.3477, "merch_eb_07", "EAST BAY BULK", "+15105550116", "bulk@ebdepot.example", 145.0, 4.25, 0.00, 0),
    ]
    conn.executemany("INSERT OR IGNORE INTO local_suppliers VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", suppliers)

    skus = [
        ("SUP-SR-REW", "GWB-58X-10", "5/8 type x,drywall,hojas 5/8", "5/8 in. Type X Gypsum Board 4x10 (per MSF / 25 sheets)", "MSF", 425.00, 1, 1, 0),
        ("SUP-SR-REW", "STUD-362-20", "3-5/8 20ga,20ga studs,postes 20", "3-5/8 in. 20ga Structural/EQ Metal Stud (per LF)", "LF", 0.92, 1, 1, 0),
        ("SUP-SR-REW", "BACK-600-16", "16ga backing,notched backing", "6 in. 16ga Notched Heavy Backing (per LF)", "LF", 5.85, 1, 1, 0),
        ("SUP-SR-REW", "PAF-XU19-BOX", "paf pins,x-u 19,seismic pins", "0.145 dia x 3/4 in. Knurled Seismic PAF Pins (Box of 100)", "BOX", 64.50, 1, 1, 1),

        ("SUP-SR-LW", "GWB-58X-10", "5/8 type x,drywall,hojas 5/8", "5/8 in. Type X Gypsum Board 4x10 (per MSF / 25 sheets)", "MSF", 423.00, 1, 1, 0),
        ("SUP-SR-LW", "STUD-362-20", "3-5/8 20ga,20ga studs,postes 20", "3-5/8 in. 20ga Structural/EQ Metal Stud (per LF)", "LF", 0.91, 1, 1, 0),
        ("SUP-SR-LW", "BACK-600-16", "16ga backing,notched backing", "6 in. 16ga Notched Heavy Backing (per LF)", "LF", 5.80, 1, 1, 0),

        ("SUP-PET-BLDG", "GWB-58X-10", "5/8 type x,drywall,hojas 5/8", "5/8 in. Type X Gypsum Board 4x10 (per MSF / 25 sheets)", "MSF", 420.00, 1, 1, 0),
        ("SUP-PET-BLDG", "STUD-362-20", "3-5/8 20ga,20ga studs,postes 20", "3-5/8 in. 20ga Structural/EQ Metal Stud (per LF)", "LF", 0.90, 1, 1, 0),
        ("SUP-PET-BLDG", "BACK-600-16", "16ga backing,notched backing", "6 in. 16ga Notched Heavy Backing (per LF)", "LF", 5.75, 1, 1, 0),

        ("SUP-EB-BULK", "GWB-58X-10", "5/8 type x,drywall,hojas 5/8", "5/8 in. Type X Gypsum Board 4x10 (per MSF / 25 sheets)", "MSF", 412.00, 1, 1, 0),
        ("SUP-EB-BULK", "STUD-362-20", "3-5/8 20ga,20ga studs,postes 20", "3-5/8 in. 20ga Structural/EQ Metal Stud (per LF)", "LF", 0.88, 1, 1, 0),

        ("SUP-SR-PACE", "LINKSEAL-4IN", "link-seal,wall sleeve,waterstop", "Link-Seal Modular Wall Seal + 4 in. Waterstop Sleeve", "EA", 184.00, 1, 1, 1),
        ("SUP-SR-ELEC", "EMT-075-10", "3/4 emt,conduit,tubo emt", "3/4 in. x 10 ft. EMT Conduit Bundle (per 100 LF)", "CLF", 98.50, 1, 1, 0),
    ]
    conn.executemany("INSERT OR IGNORE INTO supplier_price_book VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", skus)
    conn.commit()


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r_earth = 3958.8
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    return 2.0 * r_earth * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def deposit_fbo_funds(project_code: str, amount_cents: int, reference_id: str, note: str = "Upstream ACH/Wire FBO Deposit") -> Dict:
    if amount_cents <= 0:
        raise HTTPException(status_code=400, detail="Deposit must be positive cents")
    init_phase2_db()
    with get_db() as conn:
        proj = conn.execute("SELECT * FROM projects_fbo WHERE project_code = ?", (project_code,)).fetchone()
        if not proj:
            raise HTTPException(status_code=404, detail=f"Project {project_code} not found")
        new_avail = proj["prefunded_available_cents"] + amount_cents
        conn.execute("UPDATE projects_fbo SET prefunded_available_cents = ? WHERE project_code = ?", (new_avail, project_code))
        conn.execute(
            "INSERT INTO fbo_ledger_entries VALUES (?, ?, 'DEPOSIT', ?, ?, ?, ?)",
            (f"LED-{uuid.uuid4().hex[:10].upper()}", project_code, amount_cents, reference_id, note, utc_now().isoformat()),
        )
        conn.commit()
        return {"project_code": project_code, "deposited_cents": amount_cents, "available_cents": new_avail}


def release_expired_ttl_reservations() -> int:
    init_phase2_db()
    now_iso = utc_now().isoformat()
    released = 0
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM material_awards WHERE status = 'ISSUED' AND expires_at < ?", (now_iso,)).fetchall()
        for row in rows:
            conn.execute("UPDATE material_awards SET status = 'EXPIRED_TTL_RELEASED' WHERE award_id = ?", (row["award_id"],))
            conn.execute(
                """
                UPDATE projects_fbo
                SET prefunded_available_cents = prefunded_available_cents + ?,
                    reserved_escrow_cents = MAX(reserved_escrow_cents - ?, 0)
                WHERE project_code = ?
                """,
                (row["authorized_ceiling_cents"], row["authorized_ceiling_cents"], row["project_code"]),
            )
            conn.execute(
                "INSERT INTO fbo_ledger_entries VALUES (?, ?, 'TTL_RELEASE', ?, ?, ?, ?)",
                (f"LED-{uuid.uuid4().hex[:10].upper()}", row["project_code"], row["authorized_ceiling_cents"], row["award_id"], "4-hr TTL expired; returned to FBO ledger", now_iso),
            )
            released += 1
        conn.commit()
    return released


@dataclass
class OrderLine:
    sku: str
    qty: float


def _mint_virtual_card(project_code: str, award_id: str, winner: Dict, ceiling_cents: int) -> Tuple[str, str]:
    card_mode = "DRY_RUN_SANDBOX"
    stripe_card_id = f"ic_sim_{uuid.uuid4().hex[:12]}"
    if stripe and STRIPE_SECRET_KEY and STRIPE_CARDHOLDER_ID and (
        R2R_ENABLE_LIVE_ISSUANCE or STRIPE_SECRET_KEY.startswith("sk_test_")
    ):
        stripe.api_key = STRIPE_SECRET_KEY
        card = stripe.issuing.Card.create(
            cardholder=STRIPE_CARDHOLDER_ID,
            currency="usd",
            type="virtual",
            status="active",
            spending_controls={
                "allowed_categories": ALLOWED_CONSTRUCTION_MCCS,
                "spending_limits": [{"amount": ceiling_cents, "interval": "all_time"}],
            },
            metadata={
                "award_id": award_id,
                "project_code": project_code,
                "winning_supplier_id": winner["supplier_id"],
                "expected_zip": winner["branch_zip"],
                "expected_keyword": winner["descriptor_keyword"].upper(),
                "expected_network_id": winner["stripe_network_id"],
            },
        )
        stripe_card_id = card.id
        card_mode = "STRIPE_LIVE" if STRIPE_SECRET_KEY.startswith("sk_live_") else "STRIPE_TEST"
    return stripe_card_id, card_mode


def award_lowest_local_supplier(
    project_code: str,
    items: List[OrderLine],
    procurement_mode: str = "OPEN_LOWEST_GPS",
    approved_submittal_supplier_id: Optional[str] = None,
    max_lead_time_days: int = 3,
    radius_override_miles: Optional[float] = None,
    force_pm_approved: bool = False,
) -> Dict:
    init_phase2_db()
    release_expired_ttl_reservations()
    with get_db() as conn:
        proj = conn.execute("SELECT * FROM projects_fbo WHERE project_code = ?", (project_code,)).fetchone()
        if not proj:
            raise HTTPException(status_code=404, detail=f"Project {project_code} not found")
        if procurement_mode == "SUBMITTAL_LOCKED" and not approved_submittal_supplier_id:
            raise HTTPException(status_code=400, detail="SUBMITTAL_LOCKED requires approved_submittal_supplier_id")

        radius_limit = radius_override_miles or proj["max_radius_miles"]
        suppliers = conn.execute("SELECT * FROM local_suppliers").fetchall()
        ranked_bids = []

        for sup in suppliers:
            if procurement_mode == "SUBMITTAL_LOCKED" and sup["supplier_id"] != approved_submittal_supplier_id:
                continue
            dist = haversine_miles(proj["lat"], proj["lon"], sup["lat"], sup["lon"])
            if dist > radius_limit and procurement_mode != "SUBMITTAL_LOCKED":
                continue

            mat_subtotal = 0.0
            all_ready = True
            line_details = []
            for item in items:
                row = conn.execute(
                    "SELECT description, unit, unit_price, in_stock, lead_time_days, spec_locked_only FROM supplier_price_book WHERE supplier_id = ? AND sku = ?",
                    (sup["supplier_id"], item.sku),
                ).fetchone()
                if not row or not row["in_stock"] or row["lead_time_days"] > max_lead_time_days:
                    all_ready = False
                    break
                ext = round(row["unit_price"] * item.qty, 2)
                mat_subtotal += ext
                line_details.append({
                    "sku": item.sku,
                    "description": row["description"],
                    "qty": item.qty,
                    "unit": row["unit"],
                    "unit_price": row["unit_price"],
                    "extended": ext,
                    "spec_locked_only": bool(row["spec_locked_only"]),
                })
            if not all_ready:
                continue

            delivery_fee = round(sup["base_delivery_fee"] + (dist * sup["per_mile_fee"]), 2)
            discount = round(mat_subtotal * sup["early_pay_discount_pct"], 2) if sup["zero_surcharge_partner"] else 0.0
            taxable_net = max(mat_subtotal - discount, 0.0)
            tax = round(taxable_net * proj["sales_tax_rate"], 2)
            landed_total = round(taxable_net + tax + delivery_fee, 2)

            ranked_bids.append({
                "supplier_id": sup["supplier_id"],
                "supplier_name": sup["supplier_name"],
                "branch_city": sup["branch_city"],
                "branch_zip": sup["branch_zip"],
                "stripe_network_id": sup["stripe_network_id"],
                "descriptor_keyword": sup["descriptor_keyword"],
                "distance_miles": round(dist, 2),
                "material_subtotal": round(mat_subtotal, 2),
                "delivery_fee": delivery_fee,
                "early_pay_discount": discount,
                "tax": tax,
                "landed_total": landed_total,
                "authorized_ceiling_cents": int(round(landed_total * 100)),
                "lines": line_details,
            })

        if not ranked_bids:
            raise HTTPException(status_code=400, detail="No stocked local supplier within GPS radius. Trigger /phase2/flash-rfq.")

        ranked_bids.sort(key=lambda b: (b["landed_total"], b["distance_miles"]))
        winner = ranked_bids[0]
        ceiling_cents = winner["authorized_ceiling_cents"]
        runner_up_savings_cents = ranked_bids[1]["authorized_ceiling_cents"] - ceiling_cents if len(ranked_bids) > 1 else 0

        if proj["prefunded_available_cents"] < ceiling_cents:
            shortfall = (ceiling_cents - proj["prefunded_available_cents"]) / 100.0
            raise HTTPException(status_code=402, detail=f"Insufficient pre-funded FBO balance (shortfall ${shortfall:,.2f}). Zero float enforced.")

        award_id = f"AWD-{uuid.uuid4().hex[:8].upper()}"
        now_dt = utc_now()
        exp_dt = now_dt + timedelta(hours=CARD_TTL_HOURS)
        exceeds_cap = int(ceiling_cents > STRIPE_DEFAULT_SINGLE_SWIPE_LIMIT_CENTS)
        needs_pm = (ceiling_cents > proj["auto_approve_limit_cents"]) and not force_pm_approved

        if needs_pm:
            stripe_card_id = "PENDING_PM_APPROVAL"
            card_mode = "AWAITING_PM_SMS_APPROVE"
            status = "PENDING_PM_APPROVAL"
        else:
            stripe_card_id, card_mode = _mint_virtual_card(project_code, award_id, winner, ceiling_cents)
            status = "ISSUED"
            conn.execute(
                "UPDATE projects_fbo SET prefunded_available_cents = prefunded_available_cents - ?, reserved_escrow_cents = reserved_escrow_cents + ? WHERE project_code = ?",
                (ceiling_cents, ceiling_cents, project_code),
            )
            conn.execute(
                "INSERT INTO fbo_ledger_entries VALUES (?, ?, 'RESERVE_CARD', ?, ?, ?, ?)",
                (f"LED-{uuid.uuid4().hex[:10].upper()}", project_code, ceiling_cents, award_id, f"Reserved 4-hr card for {winner['supplier_name']}", now_dt.isoformat()),
            )

        waiver_8132 = hashlib.sha256(f"CA8132|{award_id}|{project_code}|{ceiling_cents}".encode()).hexdigest()[:16].upper()
        conn.execute(
            "INSERT INTO material_awards VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?)",
            (
                award_id, project_code, procurement_mode, winner["supplier_id"], winner["supplier_name"],
                winner["branch_zip"], winner["distance_miles"], json.dumps(winner["lines"]),
                int(round(winner["material_subtotal"] * 100)), int(round(winner["delivery_fee"] * 100)),
                int(round(winner["early_pay_discount"] * 100)), int(round(winner["tax"] * 100)),
                ceiling_cents, runner_up_savings_cents, exceeds_cap, stripe_card_id, card_mode, status,
                exp_dt.isoformat(), waiver_8132, now_dt.isoformat(),
            ),
        )
        conn.commit()
        return {
            "award_id": award_id,
            "project_code": project_code,
            "status": status,
            "procurement_mode": procurement_mode,
            "winning_supplier": winner,
            "runner_up_savings": round(runner_up_savings_cents / 100.0, 2),
            "exceeds_default_10k_swipe_cap": bool(exceeds_cap),
            "stripe_card_id": stripe_card_id,
            "card_mode": card_mode,
            "expires_at": exp_dt.isoformat(),
            "ca_8132_conditional_waiver_ref": waiver_8132,
            "competing_local_bids": ranked_bids,
        }


def approve_pending_award(award_id: str) -> Dict:
    init_phase2_db()
    with get_db() as conn:
        award = conn.execute("SELECT * FROM material_awards WHERE award_id = ?", (award_id,)).fetchone()
        if not award:
            raise HTTPException(status_code=404, detail=f"Award {award_id} not found")
        if award["status"] != "PENDING_PM_APPROVAL":
            return {"award_id": award_id, "status": award["status"], "stripe_card_id": award["stripe_card_id"], "authorized_ceiling": round(award["authorized_ceiling_cents"] / 100.0, 2)}

        proj = conn.execute("SELECT * FROM projects_fbo WHERE project_code = ?", (award["project_code"],)).fetchone()
        ceiling = award["authorized_ceiling_cents"]
        if proj["prefunded_available_cents"] < ceiling:
            raise HTTPException(status_code=402, detail="Insufficient pre-funded FBO balance.")

        sup = conn.execute("SELECT * FROM local_suppliers WHERE supplier_id = ?", (award["winning_supplier_id"],)).fetchone()
        card_id, card_mode = _mint_virtual_card(
            award["project_code"],
            award_id,
            {"supplier_id": sup["supplier_id"], "branch_zip": sup["branch_zip"], "descriptor_keyword": sup["descriptor_keyword"], "stripe_network_id": sup["stripe_network_id"]},
            ceiling,
        )
        exp_dt = (utc_now() + timedelta(hours=CARD_TTL_HOURS)).isoformat()
        conn.execute(
            "UPDATE projects_fbo SET prefunded_available_cents = prefunded_available_cents - ?, reserved_escrow_cents = reserved_escrow_cents + ? WHERE project_code = ?",
            (ceiling, ceiling, award["project_code"]),
        )
        conn.execute(
            "INSERT INTO fbo_ledger_entries VALUES (?, ?, 'RESERVE_CARD', ?, ?, ?, ?)",
            (f"LED-{uuid.uuid4().hex[:10].upper()}", award["project_code"], ceiling, award_id, f"PM Approved -> Reserved for {award['winning_supplier_name']}", utc_now().isoformat()),
        )
        conn.execute("UPDATE material_awards SET status = 'ISSUED', stripe_card_id = ?, card_mode = ?, expires_at = ? WHERE award_id = ?", (card_id, card_mode, exp_dt, award_id))
        conn.commit()
        return {"award_id": award_id, "status": "ISSUED", "stripe_card_id": card_id, "card_mode": card_mode, "authorized_ceiling": round(ceiling / 100.0, 2), "expires_at": exp_dt}


def evaluate_realtime_stripe_auth(auth_obj: Dict) -> Dict:
    init_phase2_db()
    card_obj = auth_obj.get("card") or {}
    card_id = card_obj.get("id", "")
    meta = card_obj.get("metadata") or {}
    award_id = meta.get("award_id", "")

    pending = auth_obj.get("pending_request") or {}
    req_amount = pending.get("amount", auth_obj.get("amount", 0))
    merch = auth_obj.get("merchant_data") or {}
    merch_name = (merch.get("name") or "").upper()
    merch_zip = (merch.get("postal_code") or "")[:5]
    merch_net_id = merch.get("network_id") or ""

    with get_db() as conn:
        award = conn.execute("SELECT * FROM material_awards WHERE award_id = ? OR stripe_card_id = ?", (award_id, card_id)).fetchone()
        if not award:
            return {"approved": False, "metadata": {"decline_reason": "unknown_award_card"}}
        if award["status"] != "ISSUED":
            return {"approved": False, "metadata": {"decline_reason": f"card_not_active_{award['status']}"}}
        if utc_now().isoformat() > award["expires_at"]:
            conn.execute("UPDATE material_awards SET status = 'EXPIRED_TTL' WHERE award_id = ?", (award["award_id"],))
            conn.commit()
            return {"approved": False, "metadata": {"decline_reason": "card_4hr_ttl_expired"}}
        if req_amount <= 0 or req_amount > award["authorized_ceiling_cents"]:
            return {"approved": False, "metadata": {"decline_reason": "exceeds_awarded_po_ceiling"}}

        sup = conn.execute("SELECT * FROM local_suppliers WHERE supplier_id = ?", (award["winning_supplier_id"],)).fetchone()
        network_match = bool(sup["stripe_network_id"] and merch_net_id == sup["stripe_network_id"])
        keyword_zip_match = (sup["descriptor_keyword"].upper() in merch_name) and (merch_zip == sup["branch_zip"][:5])
        if not (network_match or keyword_zip_match):
            return {"approved": False, "metadata": {"decline_reason": "merchant_not_awarded_local_branch"}}

        waiver_8134 = hashlib.sha256(f"CA8134|{award['award_id']}|{req_amount}|{utc_now().isoformat()}".encode()).hexdigest()[:16].upper()
        conn.execute("UPDATE material_awards SET status = 'AUTHORIZED_SINGLE_USE_LOCKED', waiver_8134_hash = ? WHERE award_id = ?", (waiver_8134, award["award_id"]))
        unused = award["authorized_ceiling_cents"] - req_amount
        conn.execute(
            """
            UPDATE projects_fbo
            SET reserved_escrow_cents = MAX(reserved_escrow_cents - ?, 0),
                prefunded_available_cents = prefunded_available_cents + ?,
                settled_disbursed_cents = settled_disbursed_cents + ?
            WHERE project_code = ?
            """,
            (award["authorized_ceiling_cents"], unused, req_amount, award["project_code"]),
        )
        conn.execute(
            "INSERT INTO fbo_ledger_entries VALUES (?, ?, 'SETTLE_SWIPE', ?, ?, ?, ?)",
            (f"LED-{uuid.uuid4().hex[:10].upper()}", award["project_code"], req_amount, award["award_id"], f"Settled to {sup['supplier_name']}; CA 8134 {waiver_8134}", utc_now().isoformat()),
        )
        conn.commit()
        return {"approved": True, "metadata": {"award_id": award["award_id"], "winning_supplier_id": sup["supplier_id"], "ca_8134_unconditional_waiver_ref": waiver_8134}}


def create_30min_flash_rfq(project_code: str, item_summary: str, qty: float, unit: str = "EA") -> Dict:
    init_phase2_db()
    with get_db() as conn:
        proj = conn.execute("SELECT * FROM projects_fbo WHERE project_code = ?", (project_code,)).fetchone()
        if not proj:
            raise HTTPException(status_code=404, detail=f"Project {project_code} not found")
        suppliers = conn.execute("SELECT * FROM local_suppliers").fetchall()
        nearby = []
        for s in suppliers:
            d = haversine_miles(proj["lat"], proj["lon"], s["lat"], s["lon"])
            if d <= proj["max_radius_miles"]:
                nearby.append({"supplier_id": s["supplier_id"], "supplier_name": s["supplier_name"], "branch_city": s["branch_city"], "distance_miles": round(d, 2)})
        nearby.sort(key=lambda x: x["distance_miles"])
        top3 = nearby[:3]
        rfq_id = f"RFQ-{uuid.uuid4().hex[:8].upper()}"
        deadline = (utc_now() + timedelta(minutes=30)).isoformat()
        conn.execute("INSERT INTO flash_rfqs VALUES (?, ?, ?, ?, ?, ?, ?, 'OPEN', '')", (rfq_id, project_code, item_summary, qty, unit, json.dumps(top3), deadline))
        conn.commit()
        return {"rfq_id": rfq_id, "project_code": project_code, "portal_path": f"/phase2/rfq-portal/{rfq_id}", "invited_closest_3_yards": top3, "deadline_at": deadline}


def submit_flash_quote_and_evaluate(rfq_id: str, supplier_id: str, material_subtotal: float, delivery_fee: float, in_stock_today: bool = True, eta_hours: float = 3.0) -> Dict:
    init_phase2_db()
    with get_db() as conn:
        rfq = conn.execute("SELECT * FROM flash_rfqs WHERE rfq_id = ?", (rfq_id,)).fetchone()
        if not rfq:
            raise HTTPException(status_code=404, detail="Flash RFQ not found")
        qid = f"FQ-{uuid.uuid4().hex[:8].upper()}"
        conn.execute("INSERT INTO flash_quotes VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (qid, rfq_id, supplier_id, material_subtotal, delivery_fee, int(in_stock_today), eta_hours, utc_now().isoformat()))
        conn.commit()
        quotes = conn.execute(
            """
            SELECT fq.*, ls.supplier_name, ls.branch_zip, ls.early_pay_discount_pct, ls.zero_surcharge_partner
            FROM flash_quotes fq JOIN local_suppliers ls ON ls.supplier_id = fq.supplier_id
            WHERE fq.rfq_id = ? AND fq.in_stock_today = 1
            """,
            (rfq_id,),
        ).fetchall()
        proj = conn.execute("SELECT * FROM projects_fbo WHERE project_code = ?", (rfq["project_code"],)).fetchone()
        scored = []
        for q in quotes:
            disc = round(q["quoted_material_subtotal"] * q["early_pay_discount_pct"], 2) if q["zero_surcharge_partner"] else 0.0
            net_mat = max(q["quoted_material_subtotal"] - disc, 0.0)
            tax = round(net_mat * proj["sales_tax_rate"], 2)
            landed = round(net_mat + tax + q["quoted_delivery_fee"], 2)
            scored.append({"supplier_id": q["supplier_id"], "supplier_name": q["supplier_name"], "branch_zip": q["branch_zip"], "landed_total": landed, "eta_hours": q["eta_hours"]})
        scored.sort(key=lambda x: (x["landed_total"], x["eta_hours"]))
        return {"rfq_id": rfq_id, "quote_id": qid, "current_leader": scored[0] if scored else None, "all_stocked_quotes": scored}


def audit_ap_supplier_invoice(project_code: str, supplier_id: str, invoice_number: str, billed_lines: List[Dict], billed_freight: float = 0.0) -> Dict:
    init_phase2_db()
    with get_db() as conn:
        proj = conn.execute("SELECT * FROM projects_fbo WHERE project_code = ?", (project_code,)).fetchone()
        sup = conn.execute("SELECT * FROM local_suppliers WHERE supplier_id = ?", (supplier_id,)).fetchone()
        if not proj or not sup:
            raise HTTPException(status_code=404, detail="Project or Supplier not found")
        dist = haversine_miles(proj["lat"], proj["lon"], sup["lat"], sup["lon"])
        allowed_freight = round(sup["base_delivery_fee"] + (dist * sup["per_mile_fee"]), 2)
        billed_sub, verified_sub, flags = 0.0, 0.0, []
        for line in billed_lines:
            sku, qty, billed_rate = line["sku"], float(line["qty"]), float(line["billed_unit_price"])
            billed_sub += round(qty * billed_rate, 2)
            base = conn.execute("SELECT unit_price FROM supplier_price_book WHERE supplier_id = ? AND sku = ?", (supplier_id, sku)).fetchone()
            if base:
                locked = float(base["unit_price"])
                verified_sub += round(qty * min(billed_rate, locked), 2)
                if billed_rate > locked + 0.001:
                    flags.append(f"SKU {sku}: Billed ${billed_rate:.2f} vs Baseline ${locked:.2f} (Clawback ${round((billed_rate - locked)*qty, 2):.2f})")
            else:
                verified_sub += round(qty * billed_rate, 2)
                flags.append(f"SKU {sku}: Unlisted spot item - flagged for PM review")
        verified_freight = min(billed_freight, allowed_freight)
        if billed_freight > allowed_freight + 0.01:
            flags.append(f"Freight Creep: Billed ${billed_freight:.2f} vs GPS Formula ${allowed_freight:.2f} (Clawback ${round(billed_freight - allowed_freight, 2):.2f})")
        billed_cents = int(round((billed_sub + billed_freight) * 100))
        verified_cents = int(round((verified_sub + verified_freight) * 100))
        clawback_cents = max(billed_cents - verified_cents, 0)
        status = "CLEAN_APPROVED" if clawback_cents == 0 else "CLAWBACK_ADJUSTED"
        audit_id = f"AUD-{uuid.uuid4().hex[:8].upper()}"
        conn.execute("INSERT INTO ap_invoice_audits VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (audit_id, project_code, supplier_id, invoice_number, billed_cents, verified_cents, clawback_cents, json.dumps(flags), status, utc_now().isoformat()))
        conn.commit()
        return {"audit_id": audit_id, "invoice_number": invoice_number, "status": status, "billed_total": round(billed_cents / 100.0, 2), "verified_approved_total": round(verified_cents / 100.0, 2), "quote_creep_clawback_saved": round(clawback_cents / 100.0, 2), "flags": flags}


def bulk_import_pricebook_csv(csv_text: str) -> Dict:
    init_phase2_db()
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    upserted = 0
    with get_db() as conn:
        for r in reader:
            conn.execute(
                "INSERT OR REPLACE INTO supplier_price_book VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    r["supplier_id"].strip(),
                    r["sku"].strip(),
                    r.get("aliases", "").strip(),
                    r["description"].strip(),
                    r.get("unit", "EA").strip(),
                    float(r["unit_price"]),
                    int(r.get("in_stock", 1)),
                    int(r.get("lead_time_days", 1)),
                    int(r.get("spec_locked_only", 0)),
                ),
            )
            upserted += 1
        conn.commit()
    return {"ok": True, "upserted_skus": upserted}


def handle_phase2_sms_command(raw_text: str, default_project_code: str = "KSR-2026", sender_phone: str = "") -> Dict:
    init_phase2_db()
    txt = raw_text.strip()
    upper = txt.upper()

    if upper.startswith("APPROVE ") or upper.startswith("APROBAR "):
        m = re.search(r"(AWD-[A-Z0-9]+)", upper)
        if not m:
            return {"handled": True, "reply_sms": "R2R BaaS: Include award ID, e.g. APPROVE AWD-1234ABCD."}
        res = approve_pending_award(m.group(1))
        return {
            "handled": True,
            "action": "APPROVED_CARD",
            "data": res,
            "reply_sms": f"R2R CARD ISSUED [{res['award_id']}]: Single-use card ({res['stripe_card_id']}) locked for ${res['authorized_ceiling']:,.2f} (4-hr TTL). CA Sec 8132 Waiver logged.",
        }

    is_es = upper.startswith("COMPRAR")
    if not (upper.startswith("BUY") or is_es):
        return {"handled": False}

    proj_code = default_project_code
    with get_db() as conn:
        for r in conn.execute("SELECT project_code FROM projects_fbo").fetchall():
            if r["project_code"].upper() in upper:
                proj_code = r["project_code"]
                break

    lines: List[OrderLine] = []
    lower = txt.lower()
    m_sheets = re.search(r"(\d+)\s*(?:sheets|hojas)", lower)
    if m_sheets and ("5/8" in lower or "type x" in lower or "drywall" in lower or "hojas" in lower):
        lines.append(OrderLine(sku="GWB-58X-10", qty=round((float(m_sheets.group(1)) * 40.0) / 1000.0, 3)))

    m_studs = re.search(r"(\d+)\s*(?:lf|pies|studs|postes)", lower)
    if m_studs and ("20ga" in lower or "stud" in lower or "poste" in lower):
        val = float(m_studs.group(1))
        lf = val * 10.0 if ("studs" in lower or "postes" in lower) and "lf" not in lower and val <= 500 else val
        lines.append(OrderLine(sku="STUD-362-20", qty=lf))

    m_back = re.search(r"(\d+)\s*(?:lf|ft|pies)\s*(?:16ga\s*)?backing", lower)
    if m_back:
        lines.append(OrderLine(sku="BACK-600-16", qty=float(m_back.group(1))))

    m_emt = re.search(r"(\d+)\s*(?:lf|ft|pies)\s*(?:3/4\s*)?(?:emt|conduit|tubo)", lower)
    if m_emt:
        lines.append(OrderLine(sku="EMT-075-10", qty=round(float(m_emt.group(1)) / 100.0, 2)))

    if not lines:
        msg = (
            "R2R COMPRAS: Envie cantidad y material, ej. 'COMPRAR 200 hojas 5/8, 150 postes 20ga'"
            if is_es else
            "R2R BUY DESK: Text qty + item, e.g. 'BUY 200 sheets 5/8 Type X, 150 studs 20ga'"
        )
        return {"handled": True, "reply_sms": msg}

    try:
        award = award_lowest_local_supplier(project_code=proj_code, items=lines)
    except HTTPException as exc:
        return {"handled": True, "reply_sms": f"R2R BUY ALERT: {exc.detail}"}

    w = award["winning_supplier"]
    if award["status"] == "PENDING_PM_APPROVAL":
        reply = (
            f"R2R GPS AWARD [{award['award_id']}]: {w['supplier_name']} ({w['branch_city']}, {w['distance_miles']} mi) "
            f"WON @ ${w['landed_total']:,.2f} landed (saved ${award['runner_up_savings']:,.2f} vs runner-up, incl 2% early-pay). "
            f"Reply APPROVE {award['award_id']} to mint 4-hr branch-locked card."
        )
    else:
        reply = (
            f"R2R AUTO-ISSUED [{award['award_id']}]: {w['supplier_name']} ({w['branch_city']}, {w['distance_miles']} mi) "
            f"locked @ ${w['landed_total']:,.2f} on card {award['stripe_card_id']} (4-hr TTL)."
        )
    return {"handled": True, "action": "GPS_AWARD", "data": award, "reply_sms": reply}


class Phase2TwilioBuyInterceptorMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        ctype = headers.get(b"content-type", b"").decode("latin1").lower()
        path = scope.get("path", "")
        if "application/x-www-form-urlencoded" not in ctype or path.startswith("/phase2/"):
            await self.app(scope, receive, send)
            return

        chunks = []
        more_body = True
        while more_body:
            message = await receive()
            if message["type"] == "http.request":
                chunks.append(message.get("body", b""))
                more_body = message.get("more_body", False)
            elif message["type"] == "http.disconnect":
                more_body = False
        raw_body = b"".join(chunks)

        try:
            parsed = parse_qs(raw_body.decode("utf-8", errors="ignore"))
            sms_body = (parsed.get("Body") or [""])[0].strip()
            sms_from = (parsed.get("From") or [""])[0].strip()
            upper = sms_body.upper()
            if sms_body and (
                upper.startswith("BUY ")
                or upper.startswith("COMPRAR ")
                or upper.startswith("APPROVE AWD-")
                or upper.startswith("APROBAR AWD-")
            ):
                res = handle_phase2_sms_command(sms_body, sender_phone=sms_from)
                if res.get("handled"):
                    reply_xml = (
                        '<?xml version="1.0" encoding="UTF-8"?>'
                        f"<Response><Message>{xml_escape(res['reply_sms'])}</Message></Response>"
                    ).encode("utf-8")
                    await send({
                        "type": "http.response.start",
                        "status": 200,
                        "headers": [
                            (b"content-type", b"application/xml; charset=utf-8"),
                            (b"content-length", str(len(reply_xml)).encode("ascii")),
                        ],
                    })
                    await send({"type": "http.response.body", "body": reply_xml})
                    return
        except Exception:
            pass

        replayed = False

        async def replay_receive():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": raw_body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)


def render_ca_statutory_waiver_html(award_id: str) -> str:
    init_phase2_db()
    with get_db() as conn:
        award = conn.execute("SELECT * FROM material_awards WHERE award_id = ?", (award_id,)).fetchone()
        if not award:
            raise HTTPException(status_code=404, detail="Award not found")
        proj = conn.execute("SELECT * FROM projects_fbo WHERE project_code = ?", (award["project_code"],)).fetchone()

    is_settled = bool(award["waiver_8134_hash"])
    statute = "CALIFORNIA CIVIL CODE &sect; 8134 &mdash; UNCONDITIONAL WAIVER AND RELEASE UPON PROGRESS PAYMENT" if is_settled else "CALIFORNIA CIVIL CODE &sect; 8132 &mdash; CONDITIONAL WAIVER AND RELEASE UPON PROGRESS PAYMENT"
    ref_hash = award["waiver_8134_hash"] if is_settled else award["waiver_8132_hash"]
    amt_str = f"${award['authorized_ceiling_cents'] / 100.0:,.2f}"
    notice_banner = (
        "NOTICE TO CLAIMANT: THIS DOCUMENT WAIVES AND RELEASES LIEN, STOP PAYMENT NOTICE, AND PAYMENT BOND RIGHTS UNCONDITIONALLY AND STATES THAT YOU HAVE BEEN PAID FOR GIVING UP THOSE RIGHTS."
        if is_settled else
        "NOTICE: THIS DOCUMENT WAIVES THE CLAIMANT'S LIEN, STOP PAYMENT NOTICE, AND PAYMENT BOND RIGHTS EFFECTIVE ON RECEIPT OF PAYMENT."
    )
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>CA Statutory Waiver {award_id}</title>
<style>body{{font-family:Calibri,Arial,sans-serif;max-width:820px;margin:28px auto;padding:24px;border:2px solid #0f172a;color:#0f172a;}}
.notice{{background:#fef3c7;border:1px solid #d97706;padding:10px 14px;font-weight:bold;font-size:12.5px;margin-bottom:16px;}}
table{{width:100%;border-collapse:collapse;margin:14px 0;}} td{{padding:8px 10px;border:1px solid #cbd5e1;font-size:13.5px;}}</style></head>
<body><h2 style="margin:0 0 6px 0;font-size:17px;">{statute}</h2><div class="notice">{notice_banner}</div>
<table>
  <tr><td><strong>Award &amp; SHA-256 Audit Ref:</strong></td><td>{award_id} / {ref_hash}</td></tr>
  <tr><td><strong>Claimant (Local Material Branch):</strong></td><td>{award['winning_supplier_name']} (ZIP {award['branch_zip']})</td></tr>
  <tr><td><strong>Customer (Contractor):</strong></td><td>{proj['contractor_name']}</td></tr>
  <tr><td><strong>Job Location &amp; Code:</strong></td><td>{proj['project_name']} ({proj['project_code']})</td></tr>
  <tr><td><strong>Payment Amount &amp; Instrument:</strong></td><td><strong>{amt_str}</strong> ({award['stripe_card_id']})</td></tr>
  <tr><td><strong>CalGreen / BCCA GPS Haul Distance:</strong></td><td>{award['distance_miles']} miles one-way</td></tr>
</table>
<p style="font-size:12px;color:#475569;">Revision to Revenue Automated Statutory Clearinghouse &bull; {award['created_at']}</p></body></html>"""


if FASTAPI_AVAILABLE:
    router = APIRouter(tags=["R2R Phase 2 BaaS & Capabilities"])

    class DepositPayload(BaseModel):
        project_code: str
        amount_cents: int
        reference_id: str
        note: str = "Upstream ACH/Wire FBO Deposit"

    class OrderItemPayload(BaseModel):
        sku: str
        qty: float = Field(..., gt=0)

    class AwardPayload(BaseModel):
        project_code: str = "KSR-2026"
        items: List[OrderItemPayload]
        procurement_mode: str = "OPEN_LOWEST_GPS"
        approved_submittal_supplier_id: Optional[str] = None
        force_pm_approved: bool = False

    class SmsBuyPayload(BaseModel):
        text: str
        project_code: str = "KSR-2026"

    class FlashRfqPayload(BaseModel):
        project_code: str = "KSR-2026"
        item_summary: str
        qty: float = Field(..., gt=0)
        unit: str = "EA"

    class FlashQuoteSubmitPayload(BaseModel):
        rfq_id: str
        supplier_id: str
        material_subtotal: float = Field(..., gt=0)
        delivery_fee: float = Field(default=85.0, ge=0)
        in_stock_today: bool = True
        eta_hours: float = 3.0

    class ApAuditPayload(BaseModel):
        project_code: str = "KSR-2026"
        supplier_id: str
        invoice_number: str
        billed_lines: List[Dict]
        billed_freight: float = 0.0

    class CsvImportPayload(BaseModel):
        csv_text: str

    @router.get("/phase2/health")
    async def phase2_health():
        init_phase2_db()
        with get_db() as conn:
            sup_cnt = conn.execute("SELECT COUNT(*) FROM local_suppliers").fetchone()[0]
            sku_cnt = conn.execute("SELECT COUNT(*) FROM supplier_price_book").fetchone()[0]
            awd_cnt = conn.execute("SELECT COUNT(*) FROM material_awards").fetchone()[0]
        return {
            "ok": True,
            "phase": "phase2_gps_baas_clearinghouse_v2_6",
            "persistent_disk": os.path.isdir("/var/data"),
            "db_path": DB_PATH,
            "seeded_north_bay_suppliers": sup_cnt,
            "seeded_skus": sku_cnt,
            "recorded_awards": awd_cnt,
            "live_stripe_configured": bool(STRIPE_SECRET_KEY and STRIPE_CARDHOLDER_ID),
            "live_issuance_enabled": R2R_ENABLE_LIVE_ISSUANCE,
        }

    @router.post("/phase2/fbo-deposit")
    async def api_fbo_deposit(payload: DepositPayload):
        return deposit_fbo_funds(payload.project_code, payload.amount_cents, payload.reference_id, payload.note)

    @router.post("/phase2/award-lowest-local")
    async def api_award_lowest(payload: AwardPayload):
        lines = [OrderLine(sku=i.sku, qty=i.qty) for i in payload.items]
        return award_lowest_local_supplier(
            project_code=payload.project_code,
            items=lines,
            procurement_mode=payload.procurement_mode,
            approved_submittal_supplier_id=payload.approved_submittal_supplier_id,
            force_pm_approved=payload.force_pm_approved,
        )

    @router.post("/phase2/approve/{award_id}")
    async def api_approve_award(award_id: str):
        return approve_pending_award(award_id)

    @router.post("/phase2/sms-buy")
    async def api_sms_buy(payload: SmsBuyPayload):
        return handle_phase2_sms_command(payload.text, payload.project_code)

    @router.post("/phase2/flash-rfq")
    async def api_flash_rfq(payload: FlashRfqPayload):
        return create_30min_flash_rfq(payload.project_code, payload.item_summary, payload.qty, payload.unit)

    @router.post("/phase2/flash-quote")
    async def api_flash_quote(payload: FlashQuoteSubmitPayload):
        return submit_flash_quote_and_evaluate(
            payload.rfq_id, payload.supplier_id, payload.material_subtotal, payload.delivery_fee, payload.in_stock_today, payload.eta_hours
        )

    @router.post("/phase2/ap-audit")
    async def api_ap_audit(payload: ApAuditPayload):
        return audit_ap_supplier_invoice(payload.project_code, payload.supplier_id, payload.invoice_number, payload.billed_lines, payload.billed_freight)

    @router.post("/phase2/upload-pricebook-csv")
    async def api_upload_csv(payload: CsvImportPayload):
        return bulk_import_pricebook_csv(payload.csv_text)

    @router.get("/phase2/waiver/{award_id}", response_class=HTMLResponse)
    async def api_waiver_html(award_id: str):
        return HTMLResponse(content=render_ca_statutory_waiver_html(award_id))

    @router.get("/phase2/rfq-portal/{rfq_id}", response_class=HTMLResponse)
    async def api_rfq_portal(rfq_id: str):
        init_phase2_db()
        with get_db() as conn:
            rfq = conn.execute("SELECT * FROM flash_rfqs WHERE rfq_id = ?", (rfq_id,)).fetchone()
            if not rfq:
                raise HTTPException(status_code=404, detail="Flash RFQ not found")
            invited = json.loads(rfq["invited_suppliers_json"])
        opts = "".join(f"<option value='{s['supplier_id']}'>{s['supplier_name']} ({s['distance_miles']} mi)</option>" for s in invited)
        return HTMLResponse(f"""<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>R2R 30-Min Local Supply Counter Flash Quote - {rfq_id}</title>
<style>body{{background:#0f172a;color:#f8fafc;font-family:system-ui,sans-serif;padding:20px;max-width:560px;margin:0 auto;}}
.card{{background:#1e293b;border:1px solid #334155;border-radius:12px;padding:20px;}}
input,select,button{{width:100%;padding:11px;margin:6px 0 14px 0;border-radius:8px;border:1px solid #475569;background:#0f172a;color:#fff;font-size:14px;}}
button{{background:#10b981;color:#052e16;font-weight:700;border:none;cursor:pointer;}}</style></head>
<body><div class="card"><h2 style="margin-top:0;">30-Min Local Counter Flash Quote</h2>
<p style="color:#94a3b8;font-size:13.5px;"><strong>Project:</strong> {rfq['project_code']} &bull; <strong>Need:</strong> {rfq['qty']} {rfq['unit']} &mdash; {rfq['item_summary']}<br>
Lowest stocked landed quote receives instant Day-1 virtual card payment on dispatch.</p>
<label>Select Your Supply Branch</label><select id="sup">{opts}</select>
<label>Material Subtotal ($ Pre-Tax)</label><input id="mat" type="number" step="0.01" value="1850.00">
<label>Local Delivery Fee ($)</label><input id="del" type="number" step="0.01" value="85.00">
<label>Delivery / Will-Call ETA (Hours)</label><input id="eta" type="number" step="0.5" value="2.5">
<button onclick="sub()">Submit Instant-Pay Counter Quote</button><pre id="res" style="font-size:12px;color:#34d399;white-space:pre-wrap;"></pre></div>
<script>async function sub(){{const r=await fetch('/phase2/flash-quote',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{rfq_id:'{rfq_id}',supplier_id:document.getElementById('sup').value,material_subtotal:parseFloat(document.getElementById('mat').value),delivery_fee:parseFloat(document.getElementById('del').value),in_stock_today:true,eta_hours:parseFloat(document.getElementById('eta').value)}})}});document.getElementById('res').innerText=JSON.stringify(await r.json(),null,2);}}</script></body></html>""")

    @router.get("/capabilities", response_class=HTMLResponse)
    async def api_capabilities_page():
        return HTMLResponse("""<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Revision to Revenue - Complete Platform Capabilities</title>
<style>body{background:#0f172a;color:#f8fafc;font-family:'Segoe UI',system-ui,sans-serif;margin:0;padding:26px;line-height:1.55;}
.wrap{max-width:1040px;margin:0 auto;} .hero{background:#1e293b;border-left:6px solid #10b981;padding:20px 24px;border-radius:12px;margin-bottom:20px;}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px;}
.card{background:#1e293b;border:1px solid #334155;border-radius:10px;padding:16px 18px;}
.card h3{margin:0 0 6px 0;color:#34d399;font-size:15.5px;} .card p{margin:0;color:#cbd5e1;font-size:13.5px;}
a.btn{display:inline-block;margin-top:14px;margin-right:10px;padding:10px 16px;background:#10b981;color:#052e16;font-weight:700;text-decoration:none;border-radius:8px;font-size:13.5px;}</style></head>
<body><div class="wrap"><div class="hero"><h1 style="margin:0 0 6px 0;font-size:24px;">Revision to Revenue &mdash; Complete Construction Revenue &amp; Clearinghouse Platform</h1>
<p style="margin:0;color:#94a3b8;">One Bilingual SMS Line: <strong>(707) 940-5493</strong> &bull; Zero Crew Apps &bull; Zero GC Superintendent Dollar Friction &bull; 5x Pays-For-Itself Guarantee</p>
<a class="btn" href="/demo">15-Second Live Phone Demo &rarr;</a><a class="btn" href="/start">Start 14-Day Free Pilot &rarr;</a><a class="btn" href="/phase2/console">Phase 2 GPS &amp; BaaS Console &rarr;</a></div>
<div class="grid">
<div class="card"><h3>1. Zero-App EN/ES Field SMS &amp; Basement Dispatch</h3><p>Foremen text photos or notes in English or Espa&ntilde;ol to (707) 940-5493. Works over basic cellular SMS in hospital basements with zero logins.</p></div>
<div class="card"><h3>2. 3-Button GC Sign-Off &amp; SB 440 COR Engine</h3><p>GC Superintendents confirm Day-1 physical quantities only (or reply OK # offline) while priced CA Civil Code &sect; 8850 (SB 440) CORs route to the PM.</p></div>
<div class="card"><h3>3. Auto 4 PM Daily Reports, Wall Passports &amp; Off-Rent</h3><p>Builds timestamped Daily Field Reports, pre-cover IOR/MEP X-Ray Wall Passports, and scissor-lift/equipment OFF RENT stop-clocks automatically.</p></div>
<div class="card"><h3>4. Stored-Material Cash, G702/G703 &amp; SB 61 5% Cap</h3><p>Text STORED for UCC stored-material bailments, AIA-style G702/G703 draw schedules, CA &sect;&sect; 8132&ndash;8138 waivers, and SB 61 5% max retention enforcement.</p></div>
<div class="card"><h3>5. GPS Lowest-Supplier Auto-Award &amp; Locked Virtual Cards</h3><p>Ranks nearby yards within 25 miles by total landed cost (or enforces hospital SUBMITTAL_LOCKED specs) and locks 4-hr single-use cards to the winning branch ZIP.</p></div>
<div class="card"><h3>6. AP Quote-Creep Scanner, Closeout &amp; Lender Hub</h3><p>Claws back invoice unit-price/freight creep, compiles CalGreen EPDs &amp; Surety WIP certificates, and powers bank/title draw verification at /lender-agency.</p></div>
</div></div></body></html>""")

    @router.get("/phase2/console", response_class=HTMLResponse)
    async def api_phase2_console():
        init_phase2_db()
        with get_db() as conn:
            projs = [dict(r) for r in conn.execute("SELECT * FROM projects_fbo").fetchall()]
            awards = [dict(r) for r in conn.execute("SELECT * FROM material_awards ORDER BY created_at DESC LIMIT 12").fetchall()]
        proj_rows = "".join(
            f"<tr><td><code>{p['project_code']}</code></td><td>{p['project_name']}</td>"
            f"<td>${p['prefunded_available_cents']/100:,.2f}</td><td>${p['reserved_escrow_cents']/100:,.2f}</td>"
            f"<td>${p['settled_disbursed_cents']/100:,.2f}</td></tr>"
            for p in projs
        )
        awd_rows = "".join(
            f"<tr><td><code>{a['award_id']}</code></td><td>{a['winning_supplier_name']} ({a['branch_zip']})</td>"
            f"<td>{a['distance_miles']} mi</td><td>${a['authorized_ceiling_cents']/100:,.2f}</td>"
            f"<td><strong>{a['status']}</strong></td>"
            f"<td><a href='/phase2/waiver/{a['award_id']}' target='_blank' style='color:#34d399;'>CA Waiver &rarr;</a></td></tr>"
            for a in awards
        ) or "<tr><td colspan='6'>No material awards yet &mdash; test an SMS BUY or COMPRAR command below.</td></tr>"
        return HTMLResponse(f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>R2R Phase 2 - Live GPS &amp; BaaS Console</title>
<style>body{{background:#0f172a;color:#f8fafc;font-family:'Segoe UI',system-ui,sans-serif;margin:0;padding:24px;}}
.wrap{{max-width:1080px;margin:0 auto;}} .card{{background:#1e293b;border:1px solid #334155;border-radius:12px;padding:18px 20px;margin-bottom:18px;}}
table{{width:100%;border-collapse:collapse;font-size:13px;margin-top:8px;}} th,td{{padding:8px 10px;border-bottom:1px solid #334155;text-align:left;}}
th{{color:#94a3b8;text-transform:uppercase;font-size:11.5px;}} code{{background:#0f172a;color:#38bdf8;padding:2px 6px;border-radius:4px;}}
input,button{{padding:9px 13px;border-radius:8px;border:1px solid #475569;font-size:13.5px;}}
input{{background:#0f172a;color:#fff;width:66%;}} button{{background:#10b981;color:#052e16;font-weight:700;border:none;cursor:pointer;margin-left:6px;}}
pre{{background:#0f172a;padding:12px;border-radius:8px;overflow:auto;font-size:12.5px;color:#a7f3d0;}}</style></head>
<body><div class="wrap">
  <div class="card" style="border-left:6px solid #10b981;">
    <h2 style="margin:0 0 4px 0;">Revision to Revenue &mdash; Phase 2 GPS Lowest-Supplier &amp; Virtual Card Console</h2>
    <p style="margin:0;color:#94a3b8;font-size:13.5px;">Non-Custodial FBO Sub-Ledger &bull; 25-Mi GPS Landed-Cost Auto-Award &bull; 4-Hr Branch-Locked Cards &bull; CA &sect;&sect; 8132/8134 Waivers</p>
  </div>
  <div class="card"><h3 style="margin:0 0 8px 0;">1. Segregated Project FBO Sub-Ledgers (Zero Credit Float)</h3>
    <table><tr><th>Code</th><th>Project</th><th>Available Pre-Funded</th><th>4-Hr Card Escrow</th><th>Settled Disbursed</th></tr>{proj_rows}</table>
  </div>
  <div class="card"><h3 style="margin:0 0 8px 0;">2. Live Bilingual SMS BUY / COMPRAR &amp; PM APPROVE Simulator</h3>
    <input id="smsTxt" value="BUY KSR-2026 200 sheets 5/8 Type X, 150 studs 20ga" />
    <button onclick="sendSms()">Run Live GPS Award &rarr;</button>
    <pre id="outBox">Click "Run Live GPS Award" to execute against /var/data SQLite...</pre>
  </div>
  <div class="card"><h3 style="margin:0 0 8px 0;">3. Recent GPS Material Awards &amp; Statutory Waivers</h3>
    <table><tr><th>Award ID</th><th>Winning Local Branch</th><th>GPS Haul</th><th>Ceiling</th><th>Status</th><th>CA Waiver</th></tr>{awd_rows}</table>
  </div>
</div>
<script>async function sendSms(){{const txt=document.getElementById('smsTxt').value;const r=await fetch('/phase2/sms-buy',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{text:txt}})}});document.getElementById('outBox').innerText=JSON.stringify(await r.json(),null,2);}}</script></body></html>""")

    @router.post("/webhooks/stripe-issuing-auth")
    async def api_stripe_issuing_auth(request: Request):
        raw = await request.body()
        if stripe and STRIPE_ISSUING_WEBHOOK_SECRET:
            sig = request.headers.get("stripe-signature", "")
            try:
                event = stripe.Webhook.construct_event(raw, sig, STRIPE_ISSUING_WEBHOOK_SECRET)
            except Exception:
                raise HTTPException(status_code=400, detail="Invalid Stripe signature")
        else:
            event = json.loads(raw.decode("utf-8"))
        if event.get("type") == "issuing_authorization.request":
            return JSONResponse(content=evaluate_realtime_stripe_auth(event["data"]["object"]))
        return JSONResponse(content={"received": True})


def mount_onto_fastapi_app(target_app) -> None:
    if not FASTAPI_AVAILABLE or target_app is None:
        return
    existing_paths = {getattr(r, "path", "") for r in getattr(target_app, "routes", [])}
    if "/phase2/health" not in existing_paths:
        target_app.include_router(router)
    if not getattr(target_app.state, "r2r_phase2_interceptor_mounted", False):
        target_app.add_middleware(Phase2TwilioBuyInterceptorMiddleware)
        target_app.state.r2r_phase2_interceptor_mounted = True