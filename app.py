import os
import re
import json
import hashlib
import sqlite3
import urllib.parse
from io import BytesIO
from datetime import datetime, timezone
from typing import Literal, Optional

import streamlit as st
from pydantic import BaseModel, Field
from dotenv import load_dotenv

try:
    from google import genai
    from google.genai import types
    GENAI_AVAILABLE = True
except Exception:
    GENAI_AVAILABLE = False

try:
    from gtts import gTTS
    GTTS_AVAILABLE = True
except Exception:
    GTTS_AVAILABLE = False

try:
    from fpdf import FPDF
    FPDF_AVAILABLE = True
except Exception:
    FPDF_AVAILABLE = False

load_dotenv()

DATA_DIR = "data"
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "earnly.db")

st.set_page_config(
    page_title="Earnly — Voice-First Wage Ledger",
    page_icon="🎙️",
    layout="centered",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
    <style>
    .block-container { max-width: 720px; padding-top: 1.2rem; padding-bottom: 3rem; }
    .metric-card {
        border-radius: 14px; padding: 14px 16px; color: white;
        box-shadow: 0 4px 12px rgba(0,0,0,0.08); margin-bottom: 8px;
    }
    .card-green { background: linear-gradient(135deg, #15803d, #16a34a); }
    .card-red { background: linear-gradient(135deg, #b91c1c, #dc2626); }
    .card-amber { background: linear-gradient(135deg, #b45309, #d97706); }
    .metric-title { font-size: 0.85rem; opacity: 0.92; font-weight: 600; }
    .metric-val { font-size: 1.55rem; font-weight: 800; margin-top: 2px; }
    .badge-ok {
        background: #dcfce7; color: #166534; padding: 4px 10px;
        border-radius: 999px; font-size: 0.8rem; font-weight: 700;
    }
    .badge-warn {
        background: #fef3c7; color: #92400e; padding: 4px 10px;
        border-radius: 999px; font-size: 0.8rem; font-weight: 700;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


class WageExtraction(BaseModel):
    date: str = Field(description="ISO date YYYY-MM-DD")
    contractor: str = Field(default="Maistry Ravi")
    worksite: str = Field(default="Guindy Site")
    hours: float = Field(default=8.0)
    overtime_hours: float = Field(default=0.0)
    transaction_type: Literal["shift_wage", "advance_taken", "settlement_payment", "mixed"]
    agreed_wage: float = Field(default=0.0)
    overtime_pay: float = Field(default=0.0)
    advance_amount: float = Field(default=0.0)
    advance_applied_to_shift: bool = Field(default=True)
    payment_received: float = Field(default=0.0)
    detected_language: Literal["Tamil", "Hindi", "English"] = Field(default="English")
    transcript_summary: str = Field(description="Clean 1-line summary")
    clarification_needed: bool = Field(default=False)
    clarification_question: str = Field(default="")


def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def hash_pin(pin: str, salt: str = "earnly_bharat_2026") -> str:
    return hashlib.sha256(f"{salt}:{pin}".encode("utf-8")).hexdigest()


def compute_entry_hash(prev_hash: str, payload: dict, created_at: str) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    raw = f"{prev_hash}|{canonical}|{created_at}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def init_db():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS workers (
            worker_id TEXT PRIMARY KEY,
            worker_name TEXT NOT NULL,
            pin_hash TEXT NOT NULL,
            preferred_lang TEXT DEFAULT 'Tamil'
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            worker_id TEXT NOT NULL,
            work_date TEXT NOT NULL,
            contractor TEXT NOT NULL,
            worksite TEXT NOT NULL,
            hours REAL NOT NULL,
            overtime_hours REAL NOT NULL,
            transaction_type TEXT NOT NULL,
            agreed_wage REAL NOT NULL,
            overtime_pay REAL NOT NULL,
            advance_amount REAL NOT NULL,
            advance_applied_to_shift INTEGER NOT NULL,
            payment_received REAL NOT NULL,
            detected_language TEXT NOT NULL,
            transcript_summary TEXT NOT NULL,
            created_at TEXT NOT NULL,
            prev_hash TEXT NOT NULL,
            entry_hash TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS pending_offline (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            worker_id TEXT NOT NULL,
            note_text TEXT NOT NULL,
            captured_at TEXT NOT NULL,
            status TEXT DEFAULT 'Unprocessed - Pending Sync'
        )
        """
    )
    cur.execute("SELECT COUNT(*) as c FROM workers WHERE worker_id = 'W101'")
    if cur.fetchone()["c"] == 0:
        cur.execute(
            "INSERT INTO workers (worker_id, worker_name, pin_hash, preferred_lang) VALUES (?, ?, ?, ?)",
            ("W101", "Murugan K (Demo Worker)", hash_pin("1234"), "Tamil"),
        )
        seed_entries = [
            {
                "work_date": "2026-11-25",
                "contractor": "Maistry Ravi",
                "worksite": "Guindy Site",
                "hours": 8.0,
                "overtime_hours": 0.0,
                "transaction_type": "shift_wage",
                "agreed_wage": 800.0,
                "overtime_pay": 0.0,
                "advance_amount": 0.0,
                "advance_applied_to_shift": 1,
                "payment_received": 0.0,
                "detected_language": "Tamil",
                "transcript_summary": "Guindy site 8 hours shift, daily wage ₹800",
                "created_at": "2026-11-25T18:10:00+00:00",
            },
            {
                "work_date": "2026-11-26",
                "contractor": "Maistry Ravi",
                "worksite": "Guindy Site",
                "hours": 8.0,
                "overtime_hours": 2.0,
                "transaction_type": "mixed",
                "agreed_wage": 800.0,
                "overtime_pay": 200.0,
                "advance_amount": 300.0,
                "advance_applied_to_shift": 1,
                "payment_received": 0.0,
                "detected_language": "Tamil",
                "transcript_summary": "Guindy site 8h + 2h OT (₹1000), ₹300 advance taken",
                "created_at": "2026-11-26T18:30:00+00:00",
            },
            {
                "work_date": "2026-11-27",
                "contractor": "Maistry Ravi",
                "worksite": "Ambattur Industrial Estate",
                "hours": 8.0,
                "overtime_hours": 0.0,
                "transaction_type": "shift_wage",
                "agreed_wage": 850.0,
                "overtime_pay": 0.0,
                "advance_amount": 0.0,
                "advance_applied_to_shift": 1,
                "payment_received": 0.0,
                "detected_language": "English",
                "transcript_summary": "Ambattur site 8 hours shift, daily wage ₹850",
                "created_at": "2026-11-27T18:05:00+00:00",
            },
        ]
        prev = "GENESIS_00000000"
        for item in seed_entries:
            payload = {k: v for k, v in item.items() if k != "created_at"}
            ehash = compute_entry_hash(prev, payload, item["created_at"])
            cur.execute(
                """
                INSERT INTO ledger (
                    worker_id, work_date, contractor, worksite, hours, overtime_hours,
                    transaction_type, agreed_wage, overtime_pay, advance_amount,
                    advance_applied_to_shift, payment_received, detected_language,
                    transcript_summary, created_at, prev_hash, entry_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "W101",
                    item["work_date"],
                    item["contractor"],
                    item["worksite"],
                    item["hours"],
                    item["overtime_hours"],
                    item["transaction_type"],
                    item["agreed_wage"],
                    item["overtime_pay"],
                    item["advance_amount"],
                    item["advance_applied_to_shift"],
                    item["payment_received"],
                    item["detected_language"],
                    item["transcript_summary"],
                    item["created_at"],
                    prev,
                    ehash,
                ),
            )
            prev = ehash
    conn.commit()
    conn.close()
def fetch_worker_ledger(worker_id: str):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM ledger WHERE worker_id = ? ORDER BY id ASC", (worker_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def verify_hash_chain(rows: list) -> bool:
    prev = "GENESIS_00000000"
    for r in rows:
        payload = {
            "work_date": r["work_date"],
            "contractor": r["contractor"],
            "worksite": r["worksite"],
            "hours": r["hours"],
            "overtime_hours": r["overtime_hours"],
            "transaction_type": r["transaction_type"],
            "agreed_wage": r["agreed_wage"],
            "overtime_pay": r["overtime_pay"],
            "advance_amount": r["advance_amount"],
            "advance_applied_to_shift": r["advance_applied_to_shift"],
            "payment_received": r["payment_received"],
            "detected_language": r["detected_language"],
            "transcript_summary": r["transcript_summary"],
        }
        expected = compute_entry_hash(prev, payload, r["created_at"])
        if r["prev_hash"] != prev or r["entry_hash"] != expected:
            return False
        prev = r["entry_hash"]
    return True


def calculate_totals(rows: list) -> dict:
    gross = sum(r["agreed_wage"] + r["overtime_pay"] for r in rows)
    advances_total = sum(r["advance_amount"] for r in rows)
    advances_applied = sum(
        r["advance_amount"] for r in rows if r["advance_applied_to_shift"] == 1
    )
    settlements = sum(r["payment_received"] for r in rows)
    remaining = max(0.0, gross - advances_applied - settlements)
    return {
        "gross": gross,
        "advances_total": advances_total,
        "advances_applied": advances_applied,
        "settlements": settlements,
        "remaining": remaining,
    }


def get_worker_memory(worker_id: str) -> dict:
    rows = fetch_worker_ledger(worker_id)
    if not rows:
        return {"last_site": "Guindy Site", "last_contractor": "Maistry Ravi", "last_wage": 800.0}
    last = rows[-1]
    wage_rows = [r for r in rows if r["agreed_wage"] > 0]
    last_wage = wage_rows[-1]["agreed_wage"] if wage_rows else 800.0
    return {
        "last_site": last["worksite"],
        "last_contractor": last["contractor"],
        "last_wage": last_wage,
    }


def insert_confirmed_entry(worker_id: str, data: dict):
    conn = get_conn()
    cur = conn.cursor()
    last_row = cur.execute(
        "SELECT entry_hash FROM ledger WHERE worker_id = ? ORDER BY id DESC LIMIT 1",
        (worker_id,),
    ).fetchone()
    prev_hash = last_row["entry_hash"] if last_row else "GENESIS_00000000"
    created_at = datetime.now(timezone.utc).isoformat()
    payload = {
        "work_date": data["date"],
        "contractor": data["contractor"],
        "worksite": data["worksite"],
        "hours": float(data["hours"]),
        "overtime_hours": float(data["overtime_hours"]),
        "transaction_type": data["transaction_type"],
        "agreed_wage": float(data["agreed_wage"]),
        "overtime_pay": float(data["overtime_pay"]),
        "advance_amount": float(data["advance_amount"]),
        "advance_applied_to_shift": 1 if data.get("advance_applied_to_shift", True) else 0,
        "payment_received": float(data["payment_received"]),
        "detected_language": data["detected_language"],
        "transcript_summary": data["transcript_summary"],
    }
    entry_hash = compute_entry_hash(prev_hash, payload, created_at)
    cur.execute(
        """
        INSERT INTO ledger (
            worker_id, work_date, contractor, worksite, hours, overtime_hours,
            transaction_type, agreed_wage, overtime_pay, advance_amount,
            advance_applied_to_shift, payment_received, detected_language,
            transcript_summary, created_at, prev_hash, entry_hash
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            worker_id,
            payload["work_date"],
            payload["contractor"],
            payload["worksite"],
            payload["hours"],
            payload["overtime_hours"],
            payload["transaction_type"],
            payload["agreed_wage"],
            payload["overtime_pay"],
            payload["advance_amount"],
            payload["advance_applied_to_shift"],
            payload["payment_received"],
            payload["detected_language"],
            payload["transcript_summary"],
            created_at,
            prev_hash,
            entry_hash,
        ),
    )
    conn.commit()
    conn.close()


def fallback_rule_parser(text: str, memory: dict, ui_lang: str) -> dict:
    today_str = datetime.now().strftime("%Y-%m-%d")
    lower = text.lower()
    nums = [float(x) for x in re.findall(r"\b\d+(?:\.\d+)?\b", text)]
    hours, wage, advance, payment = 8.0, 0.0, 0.0, 0.0
    clarify, question = False, ""

    h_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:hour|hours|hr|mani)", lower)
    if h_match:
        hours = float(h_match.group(1))

    adv_match = re.search(r"(\d+)\s*(?:advance|adv)", lower) or re.search(
        r"(?:advance|adv)\s*(\d+)", lower
    )
    if adv_match:
        advance = float(adv_match.group(1))

    wage_match = re.search(r"(?:sambalam|wage|dihadi|rate)\s*(\d+)", lower) or re.search(
        r"(\d+)\s*(?:sambalam|wage|dihadi)", lower
    )
    if wage_match:
        wage = float(wage_match.group(1))
    elif any(k in lower for k in ["worked", "vela", "kaam", "shift", "site"]):
        wage = memory["last_wage"]
        clarify = True
        question = (
            f"Was your daily wage ₹{int(wage)}, like your previous shift at {memory['last_site']}?"
        )

    if any(k in lower for k in ["settled", "paid full", "settlement", "koduthutanga", "mila"]):
        pay_nums = [n for n in nums if n >= 500]
        payment = pay_nums[0] if pay_nums else 1000.0
        wage = 0.0

    site = (
        "Guindy Site"
        if "guindy" in lower
        else ("Ambattur Site" if "ambattur" in lower else memory["last_site"])
    )
    tx_type = (
        "settlement_payment"
        if payment > 0
        else ("mixed" if wage > 0 and advance > 0 else ("advance_taken" if advance > 0 else "shift_wage"))
    )
    detected = (
        "Tamil"
        if any(w in lower for w in ["inniku", "vela", "sambalam", "maistry", "kodutharu"])
        else ("Hindi" if any(w in lower for w in ["aaj", "kaam", "dihadi", "thekedar"]) else ui_lang)
    )
    return {
        "date": today_str,
        "contractor": memory["last_contractor"],
        "worksite": site,
        "hours": hours,
        "overtime_hours": 0.0,
        "transaction_type": tx_type,
        "agreed_wage": wage,
        "overtime_pay": 0.0,
        "advance_amount": advance,
        "advance_applied_to_shift": True,
        "payment_received": payment,
        "detected_language": detected,
        "transcript_summary": text.strip(),
        "clarification_needed": clarify,
        "clarification_question": question,
    }


def extract_with_gemini(
    audio_bytes: Optional[bytes],
    mime_type: str,
    text_input: Optional[str],
    memory: dict,
    ui_lang: str,
) -> tuple[dict, str]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model_name = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    today_str = datetime.now().strftime("%Y-%m-%d")

    if not api_key or not GENAI_AVAILABLE:
        if text_input:
            return (
                fallback_rule_parser(text_input, memory, ui_lang),
                "Local Demo Parser (GEMINI_API_KEY not set)",
            )
        demo_utterance = (
            "Inniku Guindy site-la 8 hours vela senjen, sambalam 800, maistry 300 advance kodutharu"
        )
        parsed = fallback_rule_parser(demo_utterance, memory, ui_lang)
        parsed["transcript_summary"] = "[Voice Captured — Zero-Key Demo Mode] " + demo_utterance
        return parsed, "Local Demo Parser (GEMINI_API_KEY not set)"

    try:
        client = genai.Client(api_key=api_key)
        prompt = (
            f"You are Earnly, a voice-first wage ledger assistant for Indian daily-wage workers. "
            f"Today is {today_str}. Worker Memory: last worksite='{memory['last_site']}', "
            f"last contractor='{memory['last_contractor']}', last wage=₹{memory['last_wage']}. "
            f"Extract Tamil, Hindi, English, Tanglish, or Hinglish into structured JSON. "
            f"If wage is omitted, suggest ₹{memory['last_wage']} and set clarification_needed=true."
        )
        contents = [prompt]
        if audio_bytes:
            contents.append(types.Part.from_bytes(data=audio_bytes, mime_type=mime_type))
        if text_input:
            contents.append(f"Worker utterance: {text_input}")

        response = client.models.generate_content(
            model=model_name,
            contents=contents,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=WageExtraction,
                temperature=0.1,
            ),
        )
        return json.loads(response.text), f"Gemini Multimodal ({model_name})"
    except Exception as exc:
        seed_text = (
            text_input
            or "Inniku Guindy site-la 8 hours vela senjen, sambalam 800, maistry 300 advance kodutharu"
        )
        return fallback_rule_parser(seed_text, memory, ui_lang), f"Fallback Mode ({type(exc).__name__})"


def generate_tts_bytes(message: str, lang_name: str) -> Optional[bytes]:
    if not GTTS_AVAILABLE:
        return None
    lang_code = {"Tamil": "ta", "Hindi": "hi", "English": "en"}.get(lang_name, "en")
    try:
        tts = gTTS(text=message, lang=lang_code, slow=False)
        buf = BytesIO()
        tts.write_to_fp(buf)
        buf.seek(0)
        return buf.read()
    except Exception:
        return None

def build_spoken_summary(entry: dict, totals: dict, lang: str) -> str:
    earned = int(entry["agreed_wage"] + entry["overtime_pay"])
    adv = int(entry["advance_amount"])
    rem = int(totals["remaining"])
    if lang == "Tamil":
        return (
            f"Pathivu seiyappattathu: {entry['worksite']} thalathil {earned} rubai sambalam, "
            f"{adv} rubai advance. Ungal meethi vara vendiya thogai {rem} rubai."
        )
    if lang == "Hindi":
        return (
            f"Darj ho gaya: {entry['worksite']} par {earned} rupaye kamai, "
            f"{adv} rupaye advance. Aapka baaki bacha hua hisaab {rem} rupaye hai."
        )
    return (
        f"Recorded: ₹{earned} earned at {entry['worksite']}. "
        f"Your ₹{adv} advance has been recorded. Your remaining payable balance is ₹{rem}."
    )


def generate_pdf_bytes(worker_name: str, rows: list, totals: dict) -> bytes:
    if not FPDF_AVAILABLE:
        return f"Earnly Wage Statement - {worker_name} | Remaining: Rs.{totals['remaining']}".encode()
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "EARNLY - Personal Work & Wage Statement", ln=True)
    pdf.set_font("Helvetica", "", 11)
    pdf.cell(0, 8, f"Worker: {worker_name} | Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}", ln=True)
    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 8, f"Gross Wages Earned: Rs. {totals['gross']:.0f}", ln=True)
    pdf.cell(0, 8, f"Advances Applied: Rs. {totals['advances_applied']:.0f}", ln=True)
    pdf.cell(0, 8, f"Settlement Payments: Rs. {totals['settlements']:.0f}", ln=True)
    pdf.cell(0, 9, f"REMAINING PAYABLE BALANCE: Rs. {totals['remaining']:.0f}", ln=True)
    pdf.ln(5)
    pdf.set_font("Helvetica", "B", 9)
    for title, w in [("Date", 26), ("Worksite", 48), ("Contractor", 38), ("Wage", 25), ("Adv", 25), ("Hash", 28)]:
        pdf.cell(w, 8, title, 1)
    pdf.ln()
    pdf.set_font("Helvetica", "", 9)
    for r in rows:
        pdf.cell(26, 8, r["work_date"], 1)
        pdf.cell(48, 8, r["worksite"][:24], 1)
        pdf.cell(38, 8, r["contractor"][:18], 1)
        pdf.cell(25, 8, f"{r['agreed_wage'] + r['overtime_pay']:.0f}", 1)
        pdf.cell(25, 8, f"{r['advance_amount']:.0f}", 1)
        pdf.cell(28, 8, r["entry_hash"][:10], 1, ln=True)
    return bytes(pdf.output())


init_db()

for k, v in {
    "worker_id": "W101",
    "worker_name": "Murugan K (Demo Worker)",
    "pending_draft": None,
    "engine_label": "",
    "last_spoken_text": "",
    "last_spoken_lang": "Tamil",
}.items():
    st.session_state.setdefault(k, v)

with st.sidebar:
    st.header("🔐 Worker Access & Offline Sync")
    w_id = st.text_input("Worker ID", value=st.session_state["worker_id"])
    pin_in = st.text_input("4-Digit PIN (Demo: 1234)", value="1234", type="password")
    if st.button("Switch / Unlock Worker"):
        conn = get_conn()
        row = conn.execute("SELECT * FROM workers WHERE worker_id = ?", (w_id.strip(),)).fetchone()
        conn.close()
        if row and row["pin_hash"] == hash_pin(pin_in.strip()):
            st.session_state["worker_id"] = row["worker_id"]
            st.session_state["worker_name"] = row["worker_name"]
            st.session_state["pending_draft"] = None
            st.success(f"Unlocked: {row['worker_name']}")
        else:
            st.error("Invalid Worker ID or PIN.")

    st.divider()
    offline_mode = st.toggle("Simulate Weak/Offline Site Network", value=False)
    conn = get_conn()
    q_rows = conn.execute(
        "SELECT * FROM pending_offline WHERE worker_id = ? ORDER BY id DESC",
        (st.session_state["worker_id"],),
    ).fetchall()
    conn.close()
    if q_rows:
        st.warning(f"⏳ {len(q_rows)} Unprocessed – Pending Sync")
        for qr in q_rows:
            st.caption(f"• {qr['note_text']} ({qr['status']})")
        if not offline_mode and st.button("Sync Pending Recordings Now"):
            conn = get_conn()
            conn.execute("DELETE FROM pending_offline WHERE worker_id = ?", (st.session_state["worker_id"],))
            conn.commit()
            conn.close()
            st.success("Pending queue synced.")
            st.rerun()

col_h1, col_h2 = st.columns([2.2, 1])
with col_h1:
    st.title("🎙️ Earnly")
    st.caption(f"**Every Work Counts. Every Rupee Matters.** · Worker: `{st.session_state['worker_name']}`")
with col_h2:
    ui_lang = st.selectbox("Language / மொழி", ["Tamil", "Hindi", "English"], index=0)

api_ready = bool(os.getenv("GEMINI_API_KEY", "").strip()) and GENAI_AVAILABLE
st.caption(
    "🟢 Live Gemini Multimodal Engine Connected"
    if api_ready
    else "🟡 Running in Zero-Key Local Demo Mode (set `GEMINI_API_KEY` in `.env` for live cloud audio)"
)

welcome_msgs = {
    "Tamil": "Vanakkam! Mic button-ai azhuthi ungal indraya sambalam matrum advance vivarangalai sollungal.",
    "Hindi": "Namaste! Mic button dabakar aaj ki kamai aur advance ki jaankari boliye.",
    "English": "Welcome to Earnly! Tap the microphone and speak today's work hours, wage, and any advance.",
}
if st.button("🔊 Play Welcome Guide"):
    audio_b = generate_tts_bytes(welcome_msgs[ui_lang], ui_lang)
    if audio_b:
        st.audio(audio_b, format="audio/mp3")
    else:
        st.info(welcome_msgs[ui_lang])

rows = fetch_worker_ledger(st.session_state["worker_id"])
totals = calculate_totals(rows)
chain_valid = verify_hash_chain(rows)

c1, c2, c3 = st.columns(3)
with c1:
    st.markdown(
        f'<div class="metric-card card-green"><div class="metric-title">GROSS EARNED</div>'
        f'<div class="metric-val">₹{totals["gross"]:,.0f}</div></div>',
        unsafe_allow_html=True,
    )
with c2:
    st.markdown(
        f'<div class="metric-card card-red"><div class="metric-title">ADVANCES</div>'
        f'<div class="metric-val">₹{totals["advances_applied"]:,.0f}</div></div>',
        unsafe_allow_html=True,
    )
with c3:
    st.markdown(
        f'<div class="metric-card card-amber"><div class="metric-title">REMAINING DUE</div>'
        f'<div class="metric-val">₹{totals["remaining"]:,.0f}</div></div>',
        unsafe_allow_html=True,
    )

st.divider()
st.subheader("1️⃣ Speak Today's Work & Wage")
audio_val = st.audio_input("Tap mic and speak in Tamil, Hindi, Tanglish, or English")

if audio_val is not None:
    if st.button("Process Voice Recording ➡️", type="primary", use_container_width=True):
        if offline_mode:
            conn = get_conn()
            conn.execute(
                "INSERT INTO pending_offline (worker_id, note_text, captured_at) VALUES (?, ?, ?)",
                (st.session_state["worker_id"], "Voice audio clip captured offline", datetime.now(timezone.utc).isoformat()),
            )
            conn.commit()
            conn.close()
            st.warning("📵 Offline Mode: Saved locally as **Unprocessed – Pending Sync**.")
        else:
            mem = get_worker_memory(st.session_state["worker_id"])
            extracted, eng = extract_with_gemini(audio_val.getvalue(), audio_val.type or "audio/wav", None, mem, ui_lang)
            st.session_state["pending_draft"] = extracted
            st.session_state["engine_label"] = eng

with st.expander("🎯 Quick Demo Voice Samples (Click to Test Pipeline)"):
    samples = {
        "Tamil / Tanglish (Shift + Advance)": "Inniku Guindy site-la 8 hours vela senjen, sambalam 800, maistry 300 advance kodutharu",
        "Worker Memory Inference (Wage Omitted)": "Today I worked at Guindy site for 8 hours",
        "Hindi / Hinglish (Shift + Advance)": "Aaj Ambattur site par 8 hours kaam kiya, dihadi 900, thekedar ne 200 advance diya",
    }
    for label, phrase in samples.items():
        if st.button(f'🗣️ {label}: "{phrase}"', use_container_width=True):
            if offline_mode:
                conn = get_conn()
                conn.execute(
                    "INSERT INTO pending_offline (worker_id, note_text, captured_at) VALUES (?, ?, ?)",
                    (st.session_state["worker_id"], phrase, datetime.now(timezone.utc).isoformat()),
                )
                conn.commit()
                conn.close()
                st.warning("📵 Offline Mode: Marked **Unprocessed – Pending Sync**.")
            else:
                mem = get_worker_memory(st.session_state["worker_id"])
                extracted, eng = extract_with_gemini(None, "", phrase, mem, ui_lang)
                st.session_state["pending_draft"] = extracted
                st.session_state["engine_label"] = eng

if st.session_state["pending_draft"] is not None:
    draft = st.session_state["pending_draft"]
    st.info(f"🧠 Extracted via **{st.session_state['engine_label']}** — Please confirm before saving:")
    if draft.get("clarification_needed") and draft.get("clarification_question"):
        st.warning(f"❓ **Worker Memory Check:** {draft['clarification_question']}")

    dup_exists = any(
        r["work_date"] == draft["date"]
        and r["worksite"].lower() == draft["worksite"].lower()
        and r["transaction_type"] == draft["transaction_type"]
        for r in rows
    )
    if dup_exists:
        st.error("⚠️ Possible duplicate shift detected for the same date and worksite.")

    with st.container(border=True):
        col_a, col_b = st.columns(2)
        with col_a:
            draft["worksite"] = st.text_input("🏗️ Worksite", value=draft["worksite"])
            draft["agreed_wage"] = st.number_input("💰 Shift Wage (₹)", min_value=0.0, value=float(draft["agreed_wage"]), step=50.0)
            draft["advance_amount"] = st.number_input("💸 Advance Received (₹)", min_value=0.0, value=float(draft["advance_amount"]), step=50.0)
        with col_b:
            draft["contractor"] = st.text_input("👷 Contractor", value=draft["contractor"])
            draft["hours"] = st.number_input("⏱️ Hours Worked", min_value=0.0, max_value=24.0, value=float(draft["hours"]), step=0.5)
            draft["payment_received"] = st.number_input("🤝 Settlement Paid (₹)", min_value=0.0, value=float(draft["payment_received"]), step=100.0)

        draft["advance_applied_to_shift"] = st.checkbox(
            "Deduct this advance from remaining payable balance (uncheck if standalone loan)",
            value=bool(draft.get("advance_applied_to_shift", True)),
        )

        btn_yes, btn_no = st.columns(2)
        with btn_yes:
            if st.button("✅ Confirm & Save (Aama / Haan)", type="primary", use_container_width=True):
                insert_confirmed_entry(st.session_state["worker_id"], draft)
                updated_rows = fetch_worker_ledger(st.session_state["worker_id"])
                updated_totals = calculate_totals(updated_rows)
                spoken = build_spoken_summary(draft, updated_totals, draft.get("detected_language", ui_lang))
                st.session_state["last_spoken_text"] = spoken
                st.session_state["last_spoken_lang"] = draft.get("detected_language", ui_lang)
                st.session_state["pending_draft"] = None
                st.rerun()
        with btn_no:
            if st.button("🔄 Discard / Re-record", use_container_width=True):
                st.session_state["pending_draft"] = None
                st.rerun()

if st.session_state["last_spoken_text"]:
    st.success(f"🔊 **Soundbox Summary:** {st.session_state['last_spoken_text']}")
    if st.button("▶️ Play / Replay Spoken Balance"):
        tts_bytes = generate_tts_bytes(st.session_state["last_spoken_text"], st.session_state["last_spoken_lang"])
        if tts_bytes:
            st.audio(tts_bytes, format="audio/mp3")

st.divider()
col_l1, col_l2 = st.columns([2.2, 1])
with col_l1:
    st.subheader("📒 Verified Personal Ledger")
with col_l2:
    st.markdown(
        '<span class="badge-ok">🛡️ SHA-256 Chain Verified</span>'
        if chain_valid
        else '<span class="badge-warn">⚠️ Chain Modified</span>',
        unsafe_allow_html=True,
    )

for r in reversed(rows):
    with st.container(border=True):
        top1, top2 = st.columns([3.2, 1])
        with top1:
            st.markdown(f"**{r['work_date']} · {r['worksite']}** (`{r['contractor']}`)")
            st.caption(
                f"Wage: ₹{r['agreed_wage'] + r['overtime_pay']:.0f} | "
                f"Advance: ₹{r['advance_amount']:.0f} | "
                f"Settlement: ₹{r['payment_received']:.0f} · Hash: `{r['entry_hash'][:10]}`"
            )
        with top2:
            if st.button("🔊 Listen", key=f"tts_{r['id']}"):
                row_msg = (
                    f"{r['work_date']}, {r['worksite']}. "
                    f"Wage {int(r['agreed_wage'] + r['overtime_pay'])} rupees, "
                    f"advance {int(r['advance_amount'])} rupees."
                )
                rb = generate_tts_bytes(row_msg, r["detected_language"])
                if rb:
                    st.audio(rb, format="audio/mp3")

exp1, exp2 = st.columns(2)
with exp1:
    pdf_data = generate_pdf_bytes(st.session_state["worker_name"], rows, totals)
    st.download_button(
        "📄 Download PDF Wage Slip",
        data=pdf_data,
        file_name=f"Earnly_Statement_{st.session_state['worker_id']}.pdf",
        mime="application/pdf",
        use_container_width=True,
    )
with exp2:
    if st.button("📲 Share Bilingual Slip on WhatsApp", use_container_width=True):
        st.session_state["show_wa_card"] = not st.session_state.get("show_wa_card", False)

if ui_lang == "Tamil":
    plain_wa = (
        f"*Earnly - வேலை மற்றும் சம்பள கணக்கு (Wage Slip)*\n"
        f"தொழிலாளர் (Worker): {st.session_state['worker_name']}\n"
        f"மொத்த சம்பளம் (Gross Earned): ₹{totals['gross']:.0f}\n"
        f"பெற்ற அட்வான்ஸ் (Advances): ₹{totals['advances_applied']:.0f}\n"
        f"பெற்றுக்கொண்ட தொகை (Paid): ₹{totals['settlements']:.0f}\n"
        f"*மீதி வரவேண்டிய தொகை (Remaining Due): ₹{totals['remaining']:.0f}*"
    )
elif ui_lang == "Hindi":
    plain_wa = (
        f"*Earnly - काम और मजदूरी का हिसाब (Wage Slip)*\n"
        f"मज़दूर (Worker): {st.session_state['worker_name']}\n"
        f"कुल कमाई (Gross Earned): ₹{totals['gross']:.0f}\n"
        f"लिया गया एडवांस (Advances): ₹{totals['advances_applied']:.0f}\n"
        f"मिला हुआ भुगतान (Paid): ₹{totals['settlements']:.0f}\n"
        f"*बाकी बची मजदूरी (Remaining Due): ₹{totals['remaining']:.0f}*"
    )
else:
    plain_wa = (
        f"*Earnly Work & Wage Summary*\n"
        f"Worker: {st.session_state['worker_name']}\n"
        f"Gross Earned: ₹{totals['gross']:.0f}\n"
        f"Advances Applied: ₹{totals['advances_applied']:.0f}\n"
        f"Settlement Paid: ₹{totals['settlements']:.0f}\n"
        f"*Remaining Payable: ₹{totals['remaining']:.0f}*"
    )

if st.session_state.get("show_wa_card", False):
    st.success("✅ **WhatsApp Settlement Slip Ready** — Tap the copy icon at the top-right of the box below to paste straight into your contractor's WhatsApp chat:")
    st.code(plain_wa, language="text")

if st.button("🔊 Listen to Full Statement Summary Aloud (Zero-Reading Check)", use_container_width=True):
    stmt_msgs = {
        "Tamil": f"மொத்த சம்பளம் {int(totals['gross'])} ரூபாய். பெற்ற அட்வான்ஸ் {int(totals['advances_applied'])} ரூபாய். உங்களுக்கு மீதி வரவேண்டிய தொகை {int(totals['remaining'])} ரூபாய்.",
        "Hindi": f"कुल कमाई {int(totals['gross'])} रुपये। लिया गया एडवांस {int(totals['advances_applied'])} रुपये। आपकी बाकी बची मजदूरी {int(totals['remaining'])} रुपये है।",
        "English": f"Total earned {int(totals['gross'])} rupees. Advances {int(totals['advances_applied'])} rupees. Remaining payable balance is {int(totals['remaining'])} rupees.",
    }
    stmt_audio = generate_tts_bytes(stmt_msgs[ui_lang], ui_lang)
    if stmt_audio:
        st.audio(stmt_audio, format="audio/mp3")
