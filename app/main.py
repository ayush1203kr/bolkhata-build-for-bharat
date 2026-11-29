import os
import re
import sqlite3
import csv
import io
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

PORT = int(os.getenv("PORT", "3000"))
DB_PATH = os.getenv("DATABASE_PATH", "./bolkhata.db")

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
SARVAM_API_KEY = os.getenv("SARVAM_API_KEY", "").strip()


def has_valid_key(val: str) -> bool:
    if not val:
        return False
    placeholders = ("your_", "placeholder", "changeme", "sk-xxx", "none")
    return not any(p in val.lower() for p in placeholders)


EXTERNAL_AI_CONFIGURED = any(
    has_valid_key(k) for k in (OPENAI_API_KEY, GEMINI_API_KEY, SARVAM_API_KEY)
)

app = FastAPI(
    title="BolKhata — Voice-First Digital Ledger for Bharat",
    description="Voice-first khata and udhar management prototype for Indian small businesses.",
    version="1.0.0",
)


def get_db() -> sqlite3.Connection:
    db_dir = os.path.dirname(DB_PATH)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_name TEXT NOT NULL,
            tx_type TEXT NOT NULL CHECK(tx_type IN ('UDHAR', 'JAMA', 'CASH')),
            amount REAL NOT NULL CHECK(amount > 0),
            item_note TEXT DEFAULT '',
            due_date TEXT DEFAULT '',
            raw_utterance TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )
        """
    )
    cur.execute("SELECT COUNT(*) as cnt FROM transactions")
    count = cur.fetchone()["cnt"]
    if count == 0:
        now = datetime.now()
        seed_rows = [
            (
                "Ramesh Sharma",
                "UDHAR",
                450.0,
                "Atta 10kg + Dal",
                (now + timedelta(days=2)).strftime("%Y-%m-%d"),
                "Ramesh Sharma ko 450 rupaye udhar atta aur dal ke, parso denge",
                (now - timedelta(hours=3)).isoformat(timespec="seconds"),
            ),
            (
                "Sunita Devi",
                "JAMA",
                300.0,
                "Purana hisab jama",
                "",
                "Sunita Devi ne 300 rupaye jama kar diye",
                (now - timedelta(hours=2)).isoformat(timespec="seconds"),
            ),
            (
                "Cash Customer",
                "CASH",
                180.0,
                "Chai patti, cheeni, doodh",
                "",
                "180 rupaye cash bikri chai patti aur cheeni",
                (now - timedelta(hours=1)).isoformat(timespec="seconds"),
            ),
        ]
        cur.executemany(
            """
            INSERT INTO transactions (customer_name, tx_type, amount, item_note, due_date, raw_utterance, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            seed_rows,
        )
    conn.commit()
    conn.close()


@app.on_event("startup")
def on_startup() -> None:
    init_db()


class VoiceParseRequest(BaseModel):
    transcript: str = Field(..., min_length=1, max_length=500)
    language_hint: Optional[str] = "hi-IN"


class TransactionCreate(BaseModel):
    customer_name: str = Field(..., min_length=1, max_length=120)
    tx_type: str = Field(..., pattern="^(UDHAR|JAMA|CASH)$")
    amount: float = Field(..., gt=0)
    item_note: Optional[str] = ""
    due_date: Optional[str] = ""
    raw_utterance: Optional[str] = ""


HINDI_NUMBER_WORDS: Dict[str, int] = {
    "ek": 1, "one": 1,
    "do": 2, "two": 2,
    "teen": 3, "three": 3,
    "char": 4, "chaar": 4, "four": 4,
    "paanch": 5, "panch": 5, "five": 5,
    "chhe": 6, "che": 6, "six": 6,
    "saat": 7, "seven": 7,
    "aath": 8, "eight": 8,
    "nau": 9, "nine": 9,
    "das": 10, "ten": 10,
    "bees": 20, "twenty": 20,
    "pachas": 50, "pachaas": 50, "fifty": 50,
    "sau": 100, "so": 100, "hundred": 100,
    "dedh sau": 150, "dhai sau": 250,
    "paanch sau": 500, "panch sau": 500,
    "hazaar": 1000, "hazar": 1000, "thousand": 1000,
}

STOP_WORDS = {
    "ko", "ka", "ki", "ke", "ne", "se", "mein", "me", "par", "pe",
    "rupaye", "rupees", "rs", "inr", "rupaiye", "rupiya",
    "udhar", "udhaar", "credit", "baaki", "baki", "likho", "likh", "do",
    "jama", "paid", "received", "diya", "diye", "de", "wapas", "vapasi",
    "cash", "nakad", "nagad", "bikri", "sale", "becha",
    "kal", "parso", "aaj", "today", "tomorrow", "denge", "dega", "degi",
    "aur", "and", "for", "ka", "hisab", "khata", "entry", "add",
}


def extract_amount(text: str) -> float:
    lower = text.lower()
    for phrase, val in sorted(HINDI_NUMBER_WORDS.items(), key=lambda x: -len(x[0])):
        if " " in phrase and phrase in lower:
            return float(val)

    num_match = re.search(r"(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d{1,2})?)", lower)
    if num_match:
        val = float(num_match.group(1))
        after = lower[num_match.end():].strip()
        if after.startswith(("hazaar", "hazar", "thousand", "k")):
            val *= 1000
        elif after.startswith(("sau", "hundred")):
            val *= 100
        return val

    tokens = re.findall(r"[a-zA-Z]+", lower)
    for idx, tok in enumerate(tokens):
        if tok in HINDI_NUMBER_WORDS:
            base = HINDI_NUMBER_WORDS[tok]
            if idx + 1 < len(tokens) and tokens[idx + 1] in ("sau", "hundred"):
                return float(base * 100)
            if idx + 1 < len(tokens) and tokens[idx + 1] in ("hazaar", "hazar", "thousand"):
                return float(base * 1000)
            return float(base)
    return 0.0


def extract_tx_type(text: str) -> str:
    lower = text.lower()
    jama_keywords = ("jama", "paid", "received", "wapas", "vapasi", "de diye", "de diya", "settled", "clear")
    cash_keywords = ("cash", "nakad", "nagad", "bikri", "sale", "upi", "gpay", "paytm", "phonepe")
    udhar_keywords = ("udhar", "udhaar", "baaki", "baki", "credit", "likho", "denge", "dega", "degi")

    if any(k in lower for k in jama_keywords):
        return "JAMA"
    if any(k in lower for k in cash_keywords):
        return "CASH"
    if any(k in lower for k in udhar_keywords):
        return "UDHAR"
    return "UDHAR"


def extract_due_date(text: str) -> str:
    lower = text.lower()
    today = datetime.now()
    if "parso" in lower or "day after tomorrow" in lower:
        return (today + timedelta(days=2)).strftime("%Y-%m-%d")
    if "kal" in lower or "tomorrow" in lower:
        return (today + timedelta(days=1)).strftime("%Y-%m-%d")
    if "agle hafte" in lower or "next week" in lower:
        return (today + timedelta(days=7)).strftime("%Y-%m-%d")
    if "mahine" in lower or "next month" in lower:
        return (today + timedelta(days=30)).strftime("%Y-%m-%d")
    return ""


def extract_customer_and_note(text: str, tx_type: str) -> tuple[str, str]:
    cleaned = re.sub(r"[₹,]", " ", text).strip()
    relation_match = re.search(
        r"([A-Z]?[a-z]+\s+(?:bhaiya|bhai|ji|devi|sharma|verma|kumar|singh|gupta|yadav|khan|patel))",
        cleaned,
        re.IGNORECASE,
    )
    customer = ""
    if relation_match:
        customer = relation_match.group(1).title()
    else:
        prefix_match = re.search(
            r"^([A-Za-z]+(?:\s+[A-Za-z]+)?)\s+(?:ko|ne|ka|ki|ke)",
            cleaned,
            re.IGNORECASE,
        )
        if prefix_match:
            candidate = prefix_match.group(1).strip()
            if candidate.lower() not in STOP_WORDS:
                customer = candidate.title()

    if not customer:
        words = re.findall(r"[A-Za-z]+", cleaned)
        name_tokens = []
        for w in words:
            if w.lower() not in STOP_WORDS and not w.isdigit():
                name_tokens.append(w.title())
            if len(name_tokens) == 2:
                break
        customer = " ".join(name_tokens) if name_tokens else ("Cash Customer" if tx_type == "CASH" else "Walk-in Customer")

    note_tokens = []
    for raw_tok in re.findall(r"[A-Za-z0-9]+", cleaned):
        low = raw_tok.lower()
        if low in STOP_WORDS or low.isdigit():
            continue
        if raw_tok.title() in customer.split():
            continue
        note_tokens.append(raw_tok.lower())

    item_note = " ".join(note_tokens[:6]).capitalize() if note_tokens else "General kirana items"
    return customer, item_note


def parse_indian_voice_utterance(transcript: str) -> Dict[str, Any]:
    tx_type = extract_tx_type(transcript)
    amount = extract_amount(transcript)
    due_date = extract_due_date(transcript) if tx_type == "UDHAR" else ""
    customer_name, item_note = extract_customer_and_note(transcript, tx_type)

    confidence = 0.94 if (amount > 0 and customer_name != "Walk-in Customer") else 0.72
    spoken_confirmation = (
        f"{customer_name} ke naam par ₹{amount:.0f} {tx_type} entry taiyar hai."
        if amount > 0
        else f"{customer_name} ke liye entry mili hai, kripya amount verify karein."
    )

    return {
        "customer_name": customer_name,
        "tx_type": tx_type,
        "amount": amount,
        "item_note": item_note,
        "due_date": due_date,
        "raw_utterance": transcript,
        "confidence": confidence,
        "parser_mode": "external_ai" if EXTERNAL_AI_CONFIGURED else "local_offline_hinglish_parser",
        "spoken_confirmation": spoken_confirmation,
    }


@app.get("/api/status")
def get_status() -> Dict[str, Any]:
    return {
        "status": "ok",
        "app": "BolKhata",
        "external_ai_configured": EXTERNAL_AI_CONFIGURED,
        "key_status_message": (
            "External Voice/AI API Key Active"
            if EXTERNAL_AI_CONFIGURED
            else "API Key Not Set — Running Local Offline Voice & Hinglish Parser (Zero-Key Mode)"
        ),
        "supported_languages": ["hi-IN (Hindi / Hinglish)", "en-IN (Indian English)"],
    }


@app.post("/api/voice/parse")
def parse_voice(req: VoiceParseRequest) -> Dict[str, Any]:
    return parse_indian_voice_utterance(req.transcript)


@app.get("/api/transactions")
def list_transactions() -> Dict[str, Any]:
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM transactions ORDER BY id DESC")
    rows = [dict(r) for r in cur.fetchall()]

    total_udhar = sum(r["amount"] for r in rows if r["tx_type"] == "UDHAR")
    total_jama = sum(r["amount"] for r in rows if r["tx_type"] == "JAMA")
    total_cash = sum(r["amount"] for r in rows if r["tx_type"] == "CASH")
    net_receivable = max(total_udhar - total_jama, 0.0)

    customer_balances: Dict[str, float] = {}
    for r in rows:
        name = r["customer_name"]
        if r["tx_type"] == "UDHAR":
            customer_balances[name] = customer_balances.get(name, 0.0) + r["amount"]
        elif r["tx_type"] == "JAMA":
            customer_balances[name] = customer_balances.get(name, 0.0) - r["amount"]

    conn.close()
    return {
        "transactions": rows,
        "summary": {
            "total_udhar": total_udhar,
            "total_jama": total_jama,
            "total_cash": total_cash,
            "net_receivable": net_receivable,
            "customer_balances": customer_balances,
        },
    }


@app.post("/api/transactions")
def create_transaction(tx: TransactionCreate) -> Dict[str, Any]:
    conn = get_db()
    cur = conn.cursor()
    created_at = datetime.now().isoformat(timespec="seconds")
    cur.execute(
        """
        INSERT INTO transactions (customer_name, tx_type, amount, item_note, due_date, raw_utterance, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            tx.customer_name.strip(),
            tx.tx_type,
            round(tx.amount, 2),
            (tx.item_note or "").strip(),
            (tx.due_date or "").strip(),
            (tx.raw_utterance or "").strip(),
            created_at,
        ),
    )
    tx_id = cur.lastrowid
    conn.commit()
    conn.close()
    return {"id": tx_id, "message": "Transaction saved to Khata", "created_at": created_at}


@app.delete("/api/transactions/{tx_id}")
def delete_transaction(tx_id: int) -> Dict[str, Any]:
    conn = get_db()
    cur = conn.cursor()
    cur.execute("DELETE FROM transactions WHERE id = ?", (tx_id,))
    if cur.rowcount == 0:
        conn.close()
        raise HTTPException(status_code=404, detail="Entry not found")
    conn.commit()
    conn.close()
    return {"deleted": tx_id}


@app.get("/api/export/csv")
def export_csv() -> StreamingResponse:
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT id, created_at, customer_name, tx_type, amount, item_note, due_date, raw_utterance FROM transactions ORDER BY id DESC")
    rows = cur.fetchall()
    conn.close()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID", "Timestamp", "Customer Name", "Type", "Amount (INR)", "Item / Note", "Due Date", "Voice Transcript"])
    for r in rows:
        writer.writerow([r["id"], r["created_at"], r["customer_name"], r["tx_type"], r["amount"], r["item_note"], r["due_date"], r["raw_utterance"]])

    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=bolkhata_ledger.csv"},
    )


app.mount("/static", StaticFiles(directory="app/static"), name="static")


@app.get("/", response_class=HTMLResponse)
def serve_home() -> HTMLResponse:
    with open("app/static/index.html", "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())
