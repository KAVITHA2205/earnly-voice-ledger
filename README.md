# Earnly — Every Work Counts. Every Rupee Matters.

**Theme:** Livelihoods and Small Business  
**Team Members:** Kavin P, Kavitha S  
**Live Prototype:** https://earnly-voice-ledger.streamlit.app/



Earnly is a voice-first personal work and wage ledger built for India's informal daily-wage workers. Workers speak shifts, overtime, cash advances, and settlements in **Tamil, Hindi, or English** (including code-mixed Tanglish/Hinglish) using one large microphone button, verify extracted fields through an explicit confirmation gate, hear their updated payable balance spoken aloud like a UPI soundbox, and generate English PDF statements plus native Tamil/Hindi WhatsApp settlement slips.

---

## Quick Start (One-Command Zero-Key Docker Setup)

1. Clone this repository:
   ```bash
   git clone https://github.com/KAVITHA2205/earnly-voice-ledger.git
   cd earnly-voice-ledger
   ```
2. Start the application with Docker Compose (no `.env` file or secret API keys required):
   ```bash
   docker compose up
   ```
3. Open **http://localhost:8501** in your browser.
   - Without `GEMINI_API_KEY`, Earnly runs automatically using its deterministic **Local Demo Parser**.
   - To enable live multimodal cloud audio extraction, copy `.env.example` to `.env` and add your `GEMINI_API_KEY`.

---

## Key Features & Safeguards
- **Multilingual Voice Input & Native Soundbox Readout:** Supports Tamil (`தமிழ்`), Hindi (`हिन्दी`), and English speech capture and spoken balance announcements.
- **Worker Memory Without Silent Assumptions:** Suggests prior worksite wage rates when omitted by the worker, while requiring explicit confirmation (`Confirm & Save`) before writing to the ledger.
- **Zero Double-Counting Wage Math:** Tracks Gross Wages Earned, Shift-Applied Advances, Standalone Loans, and Settlements separately to compute accurate Remaining Payable Balances.
- **Tamper-Evident Ledger & Offline Queue:** Secures entries per worker with chained SHA-256 hashes and queues weak-network recordings as `Unprocessed – Pending Sync`.
- **Payday Proof:** One-tap English PDF statements for contractors and native-script Tamil/Hindi WhatsApp settlement slips for workers.

---

## Built Hands-Free With Wispr Flow & Nov 27 Problem Statement Alignment
- **Nov 27 Problem Statement Alignment ("Build for the way India talks"):** Rather than adapting a text-first ledger, Earnly was architected from scratch around how India's informal daily-wage workers actually communicate—speaking code-mixed shifts, advances, and settlements by voice and hearing verified balances spoken aloud.
- **Hands-Free Voice-Driven Development via Wispr Flow:** Throughout the Round 2 sprint, our team used **Wispr Flow** for hands-free voice dictation across our workflow—dictating architecture prompts, refining multilingual Tamil/Hindi UI copy, drafting documentation, and iterating on edge-case safeguards (Worker Memory confirmation gates, double-counting prevention, and offline queueing) by voice.
