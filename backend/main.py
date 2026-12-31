import os
import sqlite3
import json
import urllib.request
from datetime import datetime, timezone
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Any

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_NAME = os.path.join(BASE_DIR, "billing.db")
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

CURRENT_VERSION = "1.7"
VERSION_JSON_URL = "https://raw.githubusercontent.com/arnab1729-data/start_app/main/version.json"

# ==================== SUPABASE SYNC HELPERS ====================
def load_supabase_config():
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

def push_bill_to_supabase(bill_id, invoice_no, hospital_name, bill_date, total_amount, full_data_dict):
    cfg = load_supabase_config()
    url = cfg.get("supabase_url", "").rstrip("/")
    key = cfg.get("supabase_key", "")
    if not url or not key:
        return False

    endpoint = f"{url}/rest/v1/bills"
    payload = {
        "id": str(bill_id),
        "invoice_no": str(invoice_no),
        "hospital_name": str(hospital_name),
        "bill_date": str(bill_date),
        "total_amount": float(total_amount or 0),
        "data_json": full_data_dict,
        "updated_at": datetime.now(timezone.utc).isoformat()
    }

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(endpoint, data=data, method="POST")
    req.add_header("apikey", key)
    req.add_header("Authorization", f"Bearer {key}")
    req.add_header("Content-Type", "application/json")
    req.add_header("Prefer", "resolution=merge-duplicates")

    try:
        with urllib.request.urlopen(req, timeout=2) as resp:
            return resp.status in (200, 201, 204)
    except Exception:
        return False

def delete_bill_from_supabase(bill_id):
    cfg = load_supabase_config()
    url = cfg.get("supabase_url", "").rstrip("/")
    key = cfg.get("supabase_key", "")
    if not url or not key:
        return False

    endpoint = f"{url}/rest/v1/bills?id=eq.{bill_id}"
    req = urllib.request.Request(endpoint, method="DELETE")
    req.add_header("apikey", key)
    req.add_header("Authorization", f"Bearer {key}")

    try:
        with urllib.request.urlopen(req, timeout=2) as resp:
            return resp.status in (200, 204)
    except Exception:
        return False

def push_hospital_to_supabase(hid, name, default_doctors=""):
    cfg = load_supabase_config()
    url = cfg.get("supabase_url", "").rstrip("/")
    key = cfg.get("supabase_key", "")
    if not url or not key:
        return False

    endpoint = f"{url}/rest/v1/hospitals"
    payload = {
        "id": str(hid),
        "name": str(name),
        "default_doctors": str(default_doctors),
        "updated_at": datetime.now(timezone.utc).isoformat()
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(endpoint, data=data, method="POST")
    req.add_header("apikey", key)
    req.add_header("Authorization", f"Bearer {key}")
    req.add_header("Content-Type", "application/json")
    req.add_header("Prefer", "resolution=merge-duplicates")

    try:
        with urllib.request.urlopen(req, timeout=2) as resp:
            return resp.status in (200, 201, 204)
    except Exception:
        return False

def delete_hospital_from_supabase(hid):
    cfg = load_supabase_config()
    url = cfg.get("supabase_url", "").rstrip("/")
    key = cfg.get("supabase_key", "")
    if not url or not key:
        return False

    endpoint = f"{url}/rest/v1/hospitals?id=eq.{hid}"
    req = urllib.request.Request(endpoint, method="DELETE")
    req.add_header("apikey", key)
    req.add_header("Authorization", f"Bearer {key}")

    try:
        with urllib.request.urlopen(req, timeout=2) as resp:
            return resp.status in (200, 204)
    except Exception:
        return False

def pull_hospitals_from_supabase():
    cfg = load_supabase_config()
    url = cfg.get("supabase_url", "").rstrip("/")
    key = cfg.get("supabase_key", "")
    if not url or not key:
        return None

    endpoint = f"{url}/rest/v1/hospitals?select=*"
    req = urllib.request.Request(endpoint, method="GET")
    req.add_header("apikey", key)
    req.add_header("Authorization", f"Bearer {key}")

    try:
        with urllib.request.urlopen(req, timeout=2) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None

def pull_bills_from_supabase():
    cfg = load_supabase_config()
    url = cfg.get("supabase_url", "").rstrip("/")
    key = cfg.get("supabase_key", "")
    if not url or not key:
        return None

    endpoint = f"{url}/rest/v1/bills?select=*&order=updated_at.desc"
    req = urllib.request.Request(endpoint, method="GET")
    req.add_header("apikey", key)
    req.add_header("Authorization", f"Bearer {key}")

    try:
        with urllib.request.urlopen(req, timeout=2) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None

def push_pending_local_data():
    """Offline-e save kora sob pending hospital ar bill age cloud-e push korbe"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    # Pending hospitals push
    cursor.execute("SELECT id, name, defaultDoctors FROM hospitals WHERE synced = 0")
    pending_hospitals = cursor.fetchall()
    for hid, name, docs in pending_hospitals:
        if push_hospital_to_supabase(hid, name, docs or ""):
            cursor.execute("UPDATE hospitals SET synced = 1 WHERE id = ?", (hid,))

    # Pending bills push
    cursor.execute("""
        SELECT id, hospitalId, invoiceNo, date, challanNo, challanDate, orderNo, orderDate,
               pos, posDate, partyMode, patientName, manualDetails, admissionNo, bedNo, doctors,
               taxMode, gstRate, defaultHsn, extraHsn, discount, copyType, grandTotal, items_json
        FROM invoices WHERE synced = 0
    """)
    pending_bills = cursor.fetchall()
    for r in pending_bills:
        inv_dict = row_to_invoice(r)
        cursor.execute("SELECT name FROM hospitals WHERE id = ?", (inv_dict["hospitalId"],))
        h_row = cursor.fetchone()
        h_name = h_row[0] if h_row else inv_dict["hospitalId"]
        if push_bill_to_supabase(
            inv_dict["id"], inv_dict["invoiceNo"], h_name,
            inv_dict["date"], inv_dict["grandTotal"], inv_dict
        ):
            cursor.execute("UPDATE invoices SET synced = 1 WHERE id = ?", (inv_dict["id"],))

    conn.commit()
    conn.close()

def sync_hospitals_from_supabase():
    """Safe mirror sync for hospitals: pending offline hospital auto-push + delete protection"""
    push_pending_local_data()
    rows = pull_hospitals_from_supabase()
    if rows is None:
        return 0

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    remote_ids = set()

    for r in rows:
        hid = r.get("id")
        if not hid:
            continue
        remote_ids.add(hid)
        cursor.execute(
            "INSERT OR REPLACE INTO hospitals (id, name, defaultDoctors, synced) VALUES (?, ?, ?, 1)",
            (hid, r.get("name", ""), r.get("default_doctors", ""))
        )

    # Mirror Delete: only synced=1 (never delete pending synced=0 offline hospitals)
    if remote_ids:
        placeholders = ",".join("?" for _ in remote_ids)
        cursor.execute(f"DELETE FROM hospitals WHERE synced = 1 AND id NOT IN ({placeholders})", list(remote_ids))
    else:
        cursor.execute("DELETE FROM hospitals WHERE synced = 1")

    conn.commit()
    conn.close()
    return len(remote_ids)

def sync_pull_into_local_db():
    """Safe mirror sync for bills: pending offline bill auto-push + delete protection"""
    push_pending_local_data()
    remote_bills = pull_bills_from_supabase()
    if remote_bills is None:
        return 0

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    remote_bill_ids = set()
    synced_count = 0

    for row in remote_bills:
        data = row.get("data_json")
        if not data or not isinstance(data, dict):
            continue

        inv_id = data.get("id") or row.get("id")
        if not inv_id:
            continue

        remote_bill_ids.add(inv_id)
        hosp_id = data.get("hospitalId", "h1")
        hosp_name = (row.get("hospital_name") or "").strip() or hosp_id

        cursor.execute("SELECT id FROM hospitals WHERE id = ?", (hosp_id,))
        if not cursor.fetchone():
            cursor.execute(
                "INSERT OR IGNORE INTO hospitals (id, name, defaultDoctors, synced) VALUES (?, ?, ?, 1)",
                (hosp_id, hosp_name, "")
            )

        cursor.execute("""
            INSERT OR REPLACE INTO invoices
            (id, hospitalId, invoiceNo, date, challanNo, challanDate, orderNo, orderDate,
             pos, posDate, partyMode, patientName, manualDetails, admissionNo, bedNo, doctors,
             taxMode, gstRate, defaultHsn, extraHsn, discount, copyType, grandTotal, items_json, synced)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
        """, (
            inv_id, hosp_id, data.get("invoiceNo", ""), data.get("date", ""),
            data.get("challanNo", ""), data.get("challanDate", ""),
            data.get("orderNo", ""), data.get("orderDate", ""),
            data.get("pos", ""), data.get("posDate", ""),
            data.get("partyMode", "patient"), data.get("patientName", ""),
            data.get("manualDetails", ""), data.get("admissionNo", ""),
            data.get("bedNo", ""), data.get("doctors", ""),
            data.get("taxMode", "inclusive"), float(data.get("gstRate", 0.0) or 0.0),
            data.get("defaultHsn", "9954"), data.get("extraHsn", ""),
            float(data.get("discount", 0.0) or 0.0),
            data.get("copyType", "ORIGINAL FOR RECIPIENT"),
            float(data.get("grandTotal", 0.0) or 0.0),
            json.dumps(data.get("items", []))
        ))

        party_label = (data.get("patientName") or "").strip() or data.get("invoiceNo", "")
        cursor.execute("""
            INSERT OR REPLACE INTO ledger
            (id, hospitalId, date, invoiceNo, particulars, debit, credit, entryType)
            VALUES (?, ?, ?, ?, ?, ?, 0, 'INVOICE')
        """, (
            f"LED-{inv_id}", hosp_id, data.get("date", ""), data.get("invoiceNo", ""),
            f"Tax Invoice - {party_label}", float(data.get("grandTotal", 0.0) or 0.0)
        ))
        synced_count += 1

    # Mirror Delete: only synced=1 (never delete pending synced=0 offline bills)
    cursor.execute("SELECT id FROM invoices WHERE synced = 0")
    pending_ids = {r[0] for r in cursor.fetchall()}
    keep_ids = remote_bill_ids | pending_ids

    if keep_ids:
        placeholders = ",".join("?" for _ in keep_ids)
        cursor.execute(f"DELETE FROM invoices WHERE synced = 1 AND id NOT IN ({placeholders})", list(keep_ids))
        keep_ledger_ids = [f"LED-{bid}" for bid in keep_ids]
        led_placeholders = ",".join("?" for _ in keep_ledger_ids)
        cursor.execute(f"DELETE FROM ledger WHERE entryType = 'INVOICE' AND id NOT IN ({led_placeholders})", keep_ledger_ids)
    else:
        cursor.execute("DELETE FROM invoices WHERE synced = 1")
        cursor.execute("DELETE FROM ledger WHERE entryType = 'INVOICE'")

    conn.commit()
    conn.close()
    return synced_count

# ==================== FASTAPI APP ====================
app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def init_db():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS hospitals (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            defaultDoctors TEXT DEFAULT '',
            synced INTEGER DEFAULT 1
        )
    """)

    try:
        cursor.execute("ALTER TABLE hospitals ADD COLUMN synced INTEGER DEFAULT 1")
    except sqlite3.OperationalError:
        pass

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS invoices (
            id TEXT PRIMARY KEY,
            hospitalId TEXT NOT NULL,
            invoiceNo TEXT NOT NULL,
            date TEXT,
            challanNo TEXT DEFAULT '',
            challanDate TEXT DEFAULT '',
            orderNo TEXT DEFAULT '',
            orderDate TEXT DEFAULT '',
            pos TEXT DEFAULT '',
            posDate TEXT DEFAULT '',
            partyMode TEXT DEFAULT 'patient',
            patientName TEXT DEFAULT '',
            manualDetails TEXT DEFAULT '',
            admissionNo TEXT DEFAULT '',
            bedNo TEXT DEFAULT '',
            doctors TEXT DEFAULT '',
            taxMode TEXT,
            gstRate REAL,
            defaultHsn TEXT DEFAULT '9954',
            extraHsn TEXT DEFAULT '',
            discount REAL DEFAULT 0,
            copyType TEXT DEFAULT 'ORIGINAL FOR RECIPIENT',
            grandTotal REAL,
            items_json TEXT,
            synced INTEGER DEFAULT 1
        )
    """)

    for col_def in [
        "challanNo TEXT DEFAULT ''", "challanDate TEXT DEFAULT ''",
        "orderNo TEXT DEFAULT ''", "orderDate TEXT DEFAULT ''",
        "pos TEXT DEFAULT ''", "posDate TEXT DEFAULT ''",
        "partyMode TEXT DEFAULT 'patient'", "manualDetails TEXT DEFAULT ''",
        "defaultHsn TEXT DEFAULT '9954'", "extraHsn TEXT DEFAULT ''",
        "discount REAL DEFAULT 0", "copyType TEXT DEFAULT 'ORIGINAL FOR RECIPIENT'",
        "synced INTEGER DEFAULT 1"
    ]:
        try:
            cursor.execute(f"ALTER TABLE invoices ADD COLUMN {col_def}")
        except sqlite3.OperationalError:
            pass

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ledger (
            id TEXT PRIMARY KEY,
            hospitalId TEXT NOT NULL,
            date TEXT,
            invoiceNo TEXT,
            particulars TEXT,
            debit REAL DEFAULT 0,
            credit REAL DEFAULT 0,
            entryType TEXT DEFAULT 'INVOICE'
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS stock (
            itemName TEXT PRIMARY KEY,
            hsn TEXT DEFAULT '',
            unit TEXT DEFAULT 'SET',
            qty REAL DEFAULT 0,
            lastUpdated TEXT
        )
    """)

    conn.commit()
    conn.close()

init_db()

class HospitalPayload(BaseModel):
    name: str
    defaultDoctors: str = ""

class Invoice(BaseModel):
    id: str
    hospitalId: str
    invoiceNo: str
    date: str = ""
    challanNo: str = ""
    challanDate: str = ""
    orderNo: str = ""
    orderDate: str = ""
    pos: str = ""
    posDate: str = ""
    partyMode: str = "patient"
    patientName: str = ""
    manualDetails: str = ""
    admissionNo: str = ""
    bedNo: str = ""
    doctors: str = ""
    taxMode: str = "inclusive"
    gstRate: float = 0.0
    defaultHsn: str = "9954"
    extraHsn: str = ""
    discount: float = 0.0
    copyType: str = "ORIGINAL FOR RECIPIENT"
    grandTotal: float = 0.0
    items: List[Any] = []

class PaymentEntry(BaseModel):
    hospitalId: str
    date: str
    particulars: str
    amount: float

class StockEntry(BaseModel):
    itemName: str
    hsn: str = ""
    unit: str = "SET"
    qtyChange: float

def adjust_stock_internal(cursor, items_list, multiplier, default_hsn="9954"):
    now = datetime.now().strftime("%d/%m/%Y %H:%M")
    for it in items_list:
        name = (it.get("description") or "").strip().upper()
        qty = float(it.get("qty") or 0)
        if not name or qty == 0:
            continue
        hsn = (it.get("hsn") or default_hsn or "").strip()
        unit = (it.get("unit") or "SET").strip().upper()

        cursor.execute("SELECT qty FROM stock WHERE itemName = ?", (name,))
        row = cursor.fetchone()
        if row:
            new_qty = row[0] + (qty * multiplier)
            cursor.execute(
                "UPDATE stock SET qty = ?, hsn = CASE WHEN ? != '' THEN ? ELSE hsn END, lastUpdated = ? WHERE itemName = ?",
                (new_qty, hsn, hsn, now, name)
            )
        else:
            cursor.execute(
                "INSERT INTO stock (itemName, hsn, unit, qty, lastUpdated) VALUES (?, ?, ?, ?, ?)",
                (name, hsn, unit, qty * multiplier, now)
            )

def row_to_invoice(r):
    return {
        "id": r[0], "hospitalId": r[1], "invoiceNo": r[2], "date": r[3] or "",
        "challanNo": r[4] or "", "challanDate": r[5] or "",
        "orderNo": r[6] or "", "orderDate": r[7] or "",
        "pos": r[8] or "", "posDate": r[9] or "",
        "partyMode": r[10] or "patient", "patientName": r[11] or "",
        "manualDetails": r[12] or "", "admissionNo": r[13] or "",
        "bedNo": r[14] or "", "doctors": r[15] or "",
        "taxMode": r[16] or "inclusive", "gstRate": r[17] or 0.0,
        "defaultHsn": r[18] or "9954", "extraHsn": r[19] or "",
        "discount": r[20] or 0.0, "copyType": r[21] or "ORIGINAL FOR RECIPIENT",
        "grandTotal": r[22] or 0.0, "items": json.loads(r[23]) if r[23] else []
    }

@app.get("/")
def home():
    cfg = load_supabase_config()
    return {
        "message": "Arnab Enterprise Backend v2 running!",
        "version": CURRENT_VERSION,
        "supabase_configured": bool(cfg.get("supabase_url") and cfg.get("supabase_key")),
        "db_path": DB_NAME
    }

@app.get("/sync-now")
def sync_now():
    h_count = sync_hospitals_from_supabase()
    b_count = sync_pull_into_local_db()
    return {"synced_hospitals": h_count, "synced_bills": b_count}

@app.get("/hospitals")
def get_hospitals():
    sync_hospitals_from_supabase()
    sync_pull_into_local_db()
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT id, name, defaultDoctors FROM hospitals ORDER BY rowid ASC")
    rows = cursor.fetchall()
    conn.close()
    return {"hospitals": [{"id": r[0], "name": r[1], "defaultDoctors": r[2] or ""} for r in rows]}

@app.post("/hospitals")
def add_hospital(h: HospitalPayload):
    name = h.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Hospital name is required")
    hid = f"h_{int(datetime.now().timestamp() * 1000)}"
    pushed = push_hospital_to_supabase(hid, name, h.defaultDoctors.strip())

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO hospitals (id, name, defaultDoctors, synced) VALUES (?, ?, ?, ?)",
        (hid, name, h.defaultDoctors.strip(), 1 if pushed else 0)
    )
    conn.commit()
    conn.close()
    return {"message": "Hospital added!", "hospital": {"id": hid, "name": name, "defaultDoctors": h.defaultDoctors.strip()}}

@app.put("/hospitals/{hospital_id}")
def update_hospital(hospital_id: str, h: HospitalPayload):
    name = h.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Hospital name is required")
    pushed = push_hospital_to_supabase(hospital_id, name, h.defaultDoctors.strip())

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE hospitals SET name = ?, defaultDoctors = ?, synced = ? WHERE id = ?",
        (name, h.defaultDoctors.strip(), 1 if pushed else 0, hospital_id)
    )
    conn.commit()
    conn.close()
    return {"message": "Hospital updated!", "hospital": {"id": hospital_id, "name": name, "defaultDoctors": h.defaultDoctors.strip()}}

@app.delete("/hospitals/{hospital_id}")
def delete_hospital(hospital_id: str):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT id, items_json, defaultHsn FROM invoices WHERE hospitalId = ?", (hospital_id,))
    bill_ids = []
    for inv_id, items_json, default_hsn in cursor.fetchall():
        bill_ids.append(inv_id)
        if items_json:
            adjust_stock_internal(cursor, json.loads(items_json), +1, default_hsn or "9954")
    cursor.execute("DELETE FROM invoices WHERE hospitalId = ?", (hospital_id,))
    cursor.execute("DELETE FROM ledger WHERE hospitalId = ?", (hospital_id,))
    cursor.execute("DELETE FROM hospitals WHERE id = ?", (hospital_id,))
    conn.commit()
    conn.close()
    for bid in bill_ids:
        delete_bill_from_supabase(bid)
    delete_hospital_from_supabase(hospital_id)
    return {"message": "Hospital deleted!"}

@app.get("/invoices")
def get_all_invoices():
    sync_hospitals_from_supabase()
    sync_pull_into_local_db()
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT i.id, i.hospitalId, i.invoiceNo, i.date, i.challanNo, i.challanDate, i.orderNo, i.orderDate,
               i.pos, i.posDate, i.partyMode, i.patientName, i.manualDetails, i.admissionNo, i.bedNo, i.doctors,
               i.taxMode, i.gstRate, i.defaultHsn, i.extraHsn, i.discount, i.copyType, i.grandTotal, i.items_json,
               COALESCE(h.name, i.hospitalId)
        FROM invoices i
        LEFT JOIN hospitals h ON i.hospitalId = h.id
        ORDER BY i.rowid DESC
    """)
    rows = cursor.fetchall()
    conn.close()
    result = []
    for r in rows:
        inv = row_to_invoice(r[:24])
        inv["hospitalName"] = r[24]
        result.append(inv)
    return {"invoices": result}

@app.get("/invoices/{hospital_id}")
def get_invoices(hospital_id: str):
    sync_pull_into_local_db()
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, hospitalId, invoiceNo, date, challanNo, challanDate, orderNo, orderDate,
               pos, posDate, partyMode, patientName, manualDetails, admissionNo, bedNo, doctors,
               taxMode, gstRate, defaultHsn, extraHsn, discount, copyType, grandTotal, items_json
        FROM invoices WHERE hospitalId = ?
        ORDER BY rowid DESC
    """, (hospital_id,))
    rows = cursor.fetchall()
    conn.close()
    return {"invoices": [row_to_invoice(r) for r in rows]}

@app.post("/invoices")
def save_invoice(inv: Invoice):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    cursor.execute("SELECT items_json, defaultHsn FROM invoices WHERE id = ?", (inv.id,))
    existing = cursor.fetchone()
    if existing and existing[0]:
        adjust_stock_internal(cursor, json.loads(existing[0]), +1, existing[1] or "9954")

    cursor.execute("SELECT name FROM hospitals WHERE id = ?", (inv.hospitalId,))
    h_row = cursor.fetchone()
    hospital_name = h_row[0] if h_row else inv.hospitalId

    # Online thakle direct push, offline thakle synced=0 diye local-e safe save
    pushed_h = push_hospital_to_supabase(inv.hospitalId, hospital_name, "")
    pushed_b = push_bill_to_supabase(
        bill_id=inv.id,
        invoice_no=inv.invoiceNo,
        hospital_name=hospital_name,
        bill_date=inv.date,
        total_amount=inv.grandTotal,
        full_data_dict=inv.model_dump()
    )
    if pushed_h:
        cursor.execute("UPDATE hospitals SET synced = 1 WHERE id = ?", (inv.hospitalId,))

    cursor.execute("""
        INSERT OR REPLACE INTO invoices
        (id, hospitalId, invoiceNo, date, challanNo, challanDate, orderNo, orderDate,
         pos, posDate, partyMode, patientName, manualDetails, admissionNo, bedNo, doctors,
         taxMode, gstRate, defaultHsn, extraHsn, discount, copyType, grandTotal, items_json, synced)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        inv.id, inv.hospitalId, inv.invoiceNo, inv.date, inv.challanNo, inv.challanDate,
        inv.orderNo, inv.orderDate, inv.pos, inv.posDate, inv.partyMode, inv.patientName,
        inv.manualDetails, inv.admissionNo, inv.bedNo, inv.doctors, inv.taxMode, inv.gstRate,
        inv.defaultHsn, inv.extraHsn, inv.discount, inv.copyType, inv.grandTotal, json.dumps(inv.items),
        1 if pushed_b else 0
    ))

    adjust_stock_internal(cursor, inv.items, -1, inv.defaultHsn)

    ledger_id = f"LED-{inv.id}"
    party_label = inv.patientName.strip() if inv.patientName.strip() else inv.invoiceNo
    cursor.execute("""
        INSERT OR REPLACE INTO ledger
        (id, hospitalId, date, invoiceNo, particulars, debit, credit, entryType)
        VALUES (?, ?, ?, ?, ?, ?, 0, 'INVOICE')
    """, (
        ledger_id, inv.hospitalId, inv.date, inv.invoiceNo,
        f"Tax Invoice - {party_label}", inv.grandTotal
    ))

    conn.commit()
    conn.close()

    return {
        "message": "Invoice saved & synced!" if pushed_b else "Invoice saved offline (will auto-sync when online).",
        "id": inv.id,
        "synced": pushed_b
    }

@app.delete("/invoices/{inv_id}")
def delete_invoice(inv_id: str):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    cursor.execute("SELECT items_json, defaultHsn FROM invoices WHERE id = ?", (inv_id,))
    existing = cursor.fetchone()
    if existing and existing[0]:
        adjust_stock_internal(cursor, json.loads(existing[0]), +1, existing[1] or "9954")

    cursor.execute("DELETE FROM invoices WHERE id = ?", (inv_id,))
    cursor.execute("DELETE FROM ledger WHERE id = ?", (f"LED-{inv_id}",))

    conn.commit()
    conn.close()

    delete_bill_from_supabase(inv_id)
    return {"message": "Invoice deleted!"}

@app.get("/ledger/{hospital_id}")
def get_ledger(hospital_id: str):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, hospitalId, date, invoiceNo, particulars, debit, credit, entryType
        FROM ledger WHERE hospitalId = ?
        ORDER BY rowid ASC
    """, (hospital_id,))
    rows = cursor.fetchall()
    conn.close()
    return {
        "entries": [
            {"id": r[0], "hospitalId": r[1], "date": r[2], "invoiceNo": r[3],
             "particulars": r[4], "debit": r[5], "credit": r[6], "entryType": r[7]}
            for r in rows
        ]
    }

@app.post("/ledger/payment")
def add_payment(pay: PaymentEntry):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    pay_id = f"PAY-{int(datetime.now().timestamp() * 1000)}"
    cursor.execute("""
        INSERT INTO ledger (id, hospitalId, date, invoiceNo, particulars, debit, credit, entryType)
        VALUES (?, ?, ?, '-', ?, 0, ?, 'PAYMENT')
    """, (pay_id, pay.hospitalId, pay.date, pay.particulars, pay.amount))
    conn.commit()
    conn.close()
    return {"message": "Payment recorded!", "id": pay_id}

@app.delete("/ledger/{entry_id}")
def delete_ledger_entry(entry_id: str):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM ledger WHERE id = ? AND entryType = 'PAYMENT'", (entry_id,))
    conn.commit()
    conn.close()
    return {"message": "Payment entry removed!"}

@app.get("/stock")
def get_stock():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT itemName, hsn, unit, qty, lastUpdated FROM stock ORDER BY itemName ASC")
    rows = cursor.fetchall()
    conn.close()
    return {
        "stock": [
            {"itemName": r[0], "hsn": r[1], "unit": r[2], "qty": r[3], "lastUpdated": r[4]}
            for r in rows
        ]
    }

@app.post("/stock/adjust")
def adjust_stock(entry: StockEntry):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    now = datetime.now().strftime("%d/%m/%Y %H:%M")
    name = entry.itemName.strip().upper()
    cursor.execute("SELECT qty FROM stock WHERE itemName = ?", (name,))
    row = cursor.fetchone()
    if row:
        new_qty = row[0] + entry.qtyChange
        cursor.execute(
            "UPDATE stock SET qty = ?, hsn = CASE WHEN ? != '' THEN ? ELSE hsn END, unit = ?, lastUpdated = ? WHERE itemName = ?",
            (new_qty, entry.hsn.strip(), entry.hsn.strip(), entry.unit.strip().upper(), now, name)
        )
    else:
        cursor.execute(
            "INSERT INTO stock (itemName, hsn, unit, qty, lastUpdated) VALUES (?, ?, ?, ?, ?)",
            (name, entry.hsn.strip(), entry.unit.strip().upper(), entry.qtyChange, now)
        )
    conn.commit()
    conn.close()
    return {"message": "Stock updated!"}

# ==================== AUTO-UPDATE ENDPOINTS ====================
@app.get("/check-update")
def check_update():
    try:
        req = urllib.request.Request(VERSION_JSON_URL, headers={"User-Agent": "ArnabBillingApp"})
        with urllib.request.urlopen(req, timeout=2) as resp:
            remote = json.loads(resp.read().decode("utf-8"))
        remote_ver = str(remote.get("version", CURRENT_VERSION))
        if remote_ver != CURRENT_VERSION:
            return {
                "updateAvailable": True,
                "currentVersion": CURRENT_VERSION,
                "latestVersion": remote_ver,
                "notes": remote.get("notes", "Bug fixes and improvements"),
                "indexUrl": remote.get("index_url", ""),
                "mainUrl": remote.get("main_url", "")
            }
        return {"updateAvailable": False, "currentVersion": CURRENT_VERSION}
    except Exception:
        return {"updateAvailable": False, "offline": True, "currentVersion": CURRENT_VERSION}

@app.post("/apply-update")
def apply_update(payload: dict):
    try:
        root_dir = os.path.dirname(BASE_DIR)
        index_path = os.path.join(root_dir, "index.html")
        main_path = os.path.join(BASE_DIR, "main.py")

        if payload.get("indexUrl"):
            urllib.request.urlretrieve(payload["indexUrl"], index_path)
        if payload.get("mainUrl"):
            urllib.request.urlretrieve(payload["mainUrl"], main_path)

        return {"success": True, "message": "Update downloaded! Please restart the app."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
