# SolarAgent — LinkedIn Post (ready to publish)

Attach: `solar-agent-linkedin-demo.mp4` (42s) or `solar-agent-linkedin-1080x1080.png`

---

I built **SolarAgent**, an AI Solar System Planner for Pakistan — in Python. ☀️

"Kitna solar lagega?" is the first question every home and business asks, and
most people get a guess. SolarAgent calculates the actual answer: select your
appliances (AC, fridge, fans, motor…) or enter your bijli bill units, and it
sizes the complete system — panels, inverter, battery, backup hours, roof
area, total cost in PKR, monthly savings and payback period.

What it does:
🔌 Load calculator — 18 appliances with quantity + hours → total load & daily units
🧾 Bill parsing — manual units, paste-text extraction, optional photo OCR
🧮 Smart sizing — 550W panels, hybrid/on-grid/off-grid inverter, lithium or tubular battery
💰 Cost & payback — PKR breakdown, monthly bachat, 25-year savings
🌙 Load-shedding planner — battery advice + day/night usage plan
📋 Dealer CRM — leads pipeline (new → survey → quoted → installed) with printable quotes
💬 Ready messages in English and Roman Urdu for every quote

Built with Python + FastAPI, JWT auth, multi-dealer isolation, SQLite /
PostgreSQL, Docker, and a responsive web UI served by the same Python app —
it runs on a phone browser too. 11/11 tests passing.

Honest tech note: all prices are editable estimates, not live dealer rates,
and generation assumes Pakistan-average sun hours — final quote always needs
a site survey. Bill-photo OCR runs only when tesseract is installed on the
server, otherwise the app clearly asks for manual entry (no fake results).
WhatsApp messages are copy-ready text; sending via the official Cloud API is
on the roadmap. Demo data is clearly labeled DEMO.

GitHub: https://github.com/httpsasad/solar-agent

#Python #FastAPI #AI #Solar #Pakistan #CleanEnergy #PropTech #BuildInPublic
