# ☀️ SolarAgent — AI Solar System Planner for Pakistan

Kitna solar lagega? Ab exact jawab. SolarAgent calculates the right solar
system for a Pakistani home or business — panels, inverter, battery, backup
hours, total cost in PKR, monthly savings and payback period — and gives
solar dealers a leads pipeline with ready-to-send quotes.

Built **Python-only**: FastAPI backend + responsive web UI served by the same
app. No Flutter, no React. Runs on a phone browser too.

## Screenshots

| Landing | Dashboard |
|---|---|
| ![Landing](screenshots/01-landing.png) | ![Dashboard](screenshots/02-dashboard.png) |

| Calculator + Sizing | Quote |
|---|---|
| ![Calculator](screenshots/03-calculator-sizing.png) | ![Quote](screenshots/04-quote.png) |

![Leads Pipeline](screenshots/05-pipeline.png)

## Features

- 🔌 **Appliances load calculator** — 18-appliance catalog (AC 1/1.5/2 ton,
  fridge, fans, lights, TV, washing machine, water motor, iron, microwave…)
  with quantity + hours/day → total load (kW) and daily/monthly units.
- 🧾 **Bill input** — manual monthly units + amount, paste-text bill parsing
  (regex extraction of units/amount), and optional bill-photo OCR when
  tesseract is installed on the server. If OCR is unavailable the API says so
  clearly — it never fabricates results.
- 🧮 **Smart sizing engine** — panel count × 550W, inverter size
  (hybrid / on-grid / off-grid), battery (lithium kWh or tubular lead-acid Ah),
  estimated backup hours, daily/monthly generation, roof area (sq ft + marla).
- 💰 **Cost estimate in PKR** — editable price assumptions (panel per watt,
  inverter, battery, structure, installation), monthly/yearly savings,
  payback period, 25-year net savings. **All prices are estimates.**
- 🌙 **Load-shedding planner** — battery sizing advice plus day/night usage plan.
- 📋 **Dealer leads pipeline** — new → survey → quoted → installed/lost,
  quotes attach to leads, printable quote view, ready WhatsApp message text
  in English + Roman Urdu (copy-only; WhatsApp sending is not live).
- 📊 **Analytics** — leads by stage, quotes total/pipeline value, average system size.
- 🔐 **JWT auth + multi-dealer isolation** — every dealer sees only their own
  leads and quotes.

## Run it

```bash
cd backend
pip install -r requirements.txt
SEED_DEMO=true python run.py
# open http://127.0.0.1:8000
```

Demo login (only when `SEED_DEMO=true`): `demo@solaragent.example` / `Demo1234!`
— a clearly labeled DEMO solar company with sample leads/quotes.

Environment: `PORT` (default 8000), `DATABASE_URL` (SQLite default,
PostgreSQL supported), `JWT_SECRET`, `SEED_DEMO`. See `.env.example`.
Docker: `docker compose up --build`.

## Tests

```bash
cd backend && python -m pytest tests -q   # 11 tests
```

Covers auth/isolation, load calculation, sizing engine, cost/payback,
bill text parsing, leads pipeline, quote messages and OCR honesty.

## Honest limits

- Prices are **editable estimates**, not live market/dealer rates — confirm
  current rates and do a site survey before quoting a customer.
- Generation assumes ~5 peak sun hours and 80% system efficiency (Pakistan
  average); actual output varies by city, season, shading and panel angle.
- Bill-photo OCR works only if `tesseract` is installed on the server;
  otherwise use manual entry or paste-text parsing.
- WhatsApp messages are copy-ready text only; sending via the official
  WhatsApp Cloud API is on the roadmap.
- DEMO seed data is sample data, clearly labeled — not real customers.

## Tech

Python • FastAPI • SQLAlchemy • SQLite/PostgreSQL • JWT • Docker • MIT License
