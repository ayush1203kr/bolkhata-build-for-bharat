# BolKhata — Voice-First Digital Ledger & Udhar Assistant for Indian Kirana & Street Vendors

**Build for Bharat · Round 2 Prototype**  
**Theme:** Livelihoods and Small Business  

BolKhata replaces tedious typing, tapping, and small-screen form entry with natural Hindi/Hinglish/Indian-English voice commands so micro-merchants can record credit (*udhar*), cash sales, and payments in seconds.

---

## Quick Start (One-Command Docker Setup)

No `.env` file or secret API keys are required to run the application.

```bash
docker compose up --build
```

Then open **http://localhost:3000** in your browser.

---

## Features & Round 2 Compliance

- **Zero-Key Startup:** Starts cleanly out-of-the-box without a `.env` file or API keys. When no external ASR/LLM key is configured, BolKhata runs in **Built-in Local Parser + Browser Web Speech API** mode and displays a clear `"API Key Not Set — Running Local Offline Voice & Rule Parser"` status badge.
- **End-to-End Voice Flow:**
  1. Speak (via microphone) or test with one-click realistic Hindi/Hinglish voice utterances.
  2. Real-time extraction of **Customer Name**, **Transaction Type** (`UDHAR / Credit Given`, `JAMA / Payment Received`, `CASH SALE`), **Amount (₹)**, **Item/Note**, and **Due Date**.
  3. Hands-free confirmation or instant edit, updating the live Khata ledger, customer balances, and daily summary.
- **Export:** Download the ledger anytime as a CSV file directly from the UI.
- **Environment Configuration:** See `.env.example` for optional external ASR/LLM keys (e.g., Sarvam AI, OpenAI, Google Gemini).

---

## Project Structure

```text
bolkhata-build-for-bharat/
├── docker-compose.yml       # Single-command startup mapping port 3000:3000
├── Dockerfile               # Lightweight Python 3.11 container
├── requirements.txt         # FastAPI + Uvicorn + Pydantic
├── .env.example             # Optional environment variables with placeholders
├── README.md                # Setup and architecture documentation
└── app/
    ├── __init__.py
    ├── main.py              # FastAPI backend + structured Indian Hinglish/Hindi NLP parser + SQLite persistence
    └── static/
        └── index.html       # Responsive mobile-first voice UI with Web Speech API + interactive ledger
```
