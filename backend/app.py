"""SolarAgent — AI Solar System Planner for Pakistan.

Python-only: FastAPI backend + responsive web UI served by the same app.
All prices are editable ESTIMATES, not live dealer rates.
"""
import hashlib, hmac, io, json, math, os, re, secrets, shutil, subprocess, tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text, create_engine
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

BASE = Path(__file__).parent
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{BASE / 'solar_agent.db'}")
SECRET = os.getenv("JWT_SECRET", "dev-only-change-me-in-production")
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {})
SessionLocal = sessionmaker(bind=engine, autoflush=False)
Base = declarative_base()

# ---------------------------------------------------------------- models
class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    name = Column(String(120)); company = Column(String(160))
    email = Column(String(200), unique=True, index=True)
    password_hash = Column(String(300)); salt = Column(String(64))
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

class Lead(Base):
    __tablename__ = "leads"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, ForeignKey("users.id"), index=True)
    name = Column(String(160)); phone = Column(String(40), default="")
    city = Column(String(80), default=""); address = Column(String(300), default="")
    stage = Column(String(30), default="new")  # new|survey|quoted|installed|lost
    monthly_units = Column(Float, default=0); monthly_bill = Column(Float, default=0)
    notes = Column(Text, default="")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    quotes = relationship("Quote", back_populates="lead", cascade="all, delete-orphan")

class Quote(Base):
    __tablename__ = "quotes"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, ForeignKey("users.id"), index=True)
    lead_id = Column(Integer, ForeignKey("leads.id"), nullable=True)
    title = Column(String(200), default="Solar System Quote")
    data = Column(Text)  # JSON: inputs + sizing + cost result
    system_kw = Column(Float, default=0); total_cost = Column(Float, default=0)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    lead = relationship("Lead", back_populates="quotes")

Base.metadata.create_all(engine)

# ---------------------------------------------------------------- catalog & pricing (estimates)
APPLIANCES = [
    {"key": "ac_1", "name": "AC 1 Ton (inverter)", "watts": 1100, "category": "Cooling"},
    {"key": "ac_15", "name": "AC 1.5 Ton (inverter)", "watts": 1650, "category": "Cooling"},
    {"key": "ac_2", "name": "AC 2 Ton (inverter)", "watts": 2200, "category": "Cooling"},
    {"key": "fridge", "name": "Refrigerator", "watts": 180, "category": "Kitchen"},
    {"key": "deep_freezer", "name": "Deep Freezer", "watts": 250, "category": "Kitchen"},
    {"key": "ceiling_fan", "name": "Ceiling Fan", "watts": 75, "category": "Fans & Lights"},
    {"key": "pedestal_fan", "name": "Pedestal Fan", "watts": 60, "category": "Fans & Lights"},
    {"key": "led_light", "name": "LED Light / Bulb", "watts": 12, "category": "Fans & Lights"},
    {"key": "tv", "name": "LED TV 43\"", "watts": 90, "category": "Entertainment"},
    {"key": "washing_machine", "name": "Washing Machine", "watts": 500, "category": "Laundry"},
    {"key": "water_motor", "name": "Water Motor 1 HP", "watts": 750, "category": "Water"},
    {"key": "iron", "name": "Iron (Istri)", "watts": 1000, "category": "Laundry"},
    {"key": "microwave", "name": "Microwave Oven", "watts": 1200, "category": "Kitchen"},
    {"key": "geyser_electric", "name": "Electric Geyser", "watts": 2000, "category": "Water"},
    {"key": "computer", "name": "Desktop Computer", "watts": 250, "category": "Office"},
    {"key": "laptop", "name": "Laptop", "watts": 65, "category": "Office"},
    {"key": "router", "name": "WiFi Router", "watts": 10, "category": "Office"},
    {"key": "ups_load", "name": "Other / Custom Load (per 100W)", "watts": 100, "category": "Other"},
]
APPLIANCE_MAP = {a["key"]: a for a in APPLIANCES}

# Editable price assumptions — ESTIMATES only (PKR), dealer can override per quote.
DEFAULT_PRICES = {
    "panel_per_watt": 55,          # PKR per watt of panel
    "inverter_per_kw": 45000,      # hybrid inverter, PKR per kW
    "battery_lithium_per_kwh": 95000,
    "battery_lead_per_ah_12v": 450,  # per Ah at 12V
    "structure_per_panel": 12000,
    "installation_flat": 60000,
    "wiring_accessories_flat": 45000,
    "panel_watt": 550,
    "sun_hours": 5.0,              # avg peak sun hours, Pakistan
    "system_efficiency": 0.80,
    "grid_rate_per_unit": 60,      # PKR/unit incl. taxes (estimate)
}

STAGES = ["new", "survey", "quoted", "installed", "lost"]

# ---------------------------------------------------------------- auth helpers
def hash_pw(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000).hex()

def make_token(user: User) -> str:
    return jwt.encode({"sub": str(user.id), "email": user.email,
                       "exp": datetime.now(timezone.utc) + timedelta(days=7)}, SECRET, algorithm="HS256")

def get_db():
    db = SessionLocal()
    try: yield db
    finally: db.close()

from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
bearer = HTTPBearer(auto_error=False)

def current_user(creds: HTTPAuthorizationCredentials = Depends(bearer), db=Depends(get_db)) -> User:
    if not creds:
        raise HTTPException(401, "Login required")
    try:
        payload = jwt.decode(creds.credentials, SECRET, algorithms=["HS256"])
    except Exception:
        raise HTTPException(401, "Invalid or expired token")
    user = db.get(User, int(payload["sub"]))
    if not user:
        raise HTTPException(401, "User not found")
    return user

# ---------------------------------------------------------------- core engines
def calculate_load(items: list[dict]) -> dict:
    total_w, daily_kwh, lines = 0.0, 0.0, []
    for it in items:
        app = APPLIANCE_MAP.get(it.get("key"))
        if not app:
            raise HTTPException(400, f"Unknown appliance: {it.get('key')}")
        qty = max(0, float(it.get("qty", 0))); hours = min(24.0, max(0.0, float(it.get("hours", 0))))
        watts = float(it.get("watts") or app["watts"])
        load_w = watts * qty; kwh = load_w * hours / 1000
        total_w += load_w; daily_kwh += kwh
        lines.append({"key": app["key"], "name": app["name"], "watts": watts, "qty": qty,
                      "hours": hours, "load_w": round(load_w), "daily_kwh": round(kwh, 2)})
    return {"total_load_w": round(total_w), "total_load_kw": round(total_w / 1000, 2),
            "daily_kwh": round(daily_kwh, 2), "monthly_kwh": round(daily_kwh * 30),
            "lines": lines}

def size_system(daily_kwh: float, peak_load_kw: float, system_type: str = "hybrid",
                load_shedding_hours: float = 4, battery_type: str = "lithium",
                prices: dict | None = None) -> dict:
    p = {**DEFAULT_PRICES, **(prices or {})}
    if daily_kwh <= 0:
        raise HTTPException(400, "Daily usage (kWh) must be greater than zero")
    # Panels: cover daily energy with sun hours + efficiency, min 2 panels
    required_kw = daily_kwh / (p["sun_hours"] * p["system_efficiency"])
    panel_watt = p["panel_watt"]
    panels = max(2, math.ceil(required_kw * 1000 / panel_watt))
    array_kw = panels * panel_watt / 1000
    daily_generation = array_kw * p["sun_hours"] * p["system_efficiency"]
    # Inverter: cover peak load with 25% headroom, standard sizes
    inv_needed = max(array_kw, peak_load_kw * 1.25, 1.0)
    std = [1, 1.5, 2, 3, 3.5, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30]
    inverter_kw = next((s for s in std if s >= inv_needed), math.ceil(inv_needed))
    # Battery: cover load-shedding hours at average load (daily_kwh/24), 60% of peak cap
    avg_load_kw = daily_kwh / 24
    backup_load_kw = min(max(avg_load_kw, 0.3), max(peak_load_kw * 0.6, 0.3)) if peak_load_kw else max(avg_load_kw, 0.3)
    battery = None
    if system_type in ("hybrid", "off-grid"):
        usable_kwh = backup_load_kw * max(load_shedding_hours, 0)
        if battery_type == "lithium":
            nominal_kwh = usable_kwh / 0.90 if usable_kwh else 0
            std_kwh = [2.5, 5, 7.5, 10, 15, 20, 30]
            chosen = next((s for s in std_kwh if s >= nominal_kwh), math.ceil(nominal_kwh)) if nominal_kwh else 0
            battery = {"type": "lithium", "capacity_kwh": chosen,
                       "label": f"Lithium {chosen} kWh" if chosen else "No battery",
                       "usable_kwh": round(chosen * 0.90, 2)}
        else:
            nominal_kwh = usable_kwh / 0.50 if usable_kwh else 0  # lead-acid 50% DoD
            ah_12v = nominal_kwh * 1000 / 12
            std_ah = [100, 150, 200, 250, 300, 400, 600, 800, 1000]
            chosen_ah = next((s for s in std_ah if s >= ah_12v), math.ceil(ah_12v / 100) * 100) if ah_12v else 0
            battery = {"type": "lead-acid", "capacity_ah_12v": chosen_ah,
                       "capacity_kwh": round(chosen_ah * 12 / 1000, 2),
                       "label": f"Tubular {chosen_ah}Ah (12V eq.)" if chosen_ah else "No battery",
                       "usable_kwh": round(chosen_ah * 12 / 1000 * 0.50, 2)}
    backup_hours = round(battery["usable_kwh"] / backup_load_kw, 1) if battery and backup_load_kw else 0
    return {
        "system_type": system_type, "panels": panels, "panel_watt": panel_watt,
        "array_kw": round(array_kw, 2), "inverter_kw": inverter_kw,
        "battery": battery, "backup_load_kw": round(backup_load_kw, 2),
        "estimated_backup_hours": backup_hours,
        "daily_generation_kwh": round(daily_generation, 1),
        "monthly_generation_units": round(daily_generation * 30),
        "roof_area_sqft": round(panels * 28),  # ~28 sq ft per 550W panel incl. spacing
        "roof_area_marla": round(panels * 28 / 272, 2),
    }

def cost_estimate(sizing: dict, monthly_bill: float = 0, monthly_units: float = 0,
                  prices: dict | None = None) -> dict:
    p = {**DEFAULT_PRICES, **(prices or {})}
    panels_cost = sizing["array_kw"] * 1000 * p["panel_per_watt"]
    inverter_cost = sizing["inverter_kw"] * p["inverter_per_kw"]
    battery_cost = 0
    b = sizing.get("battery")
    if b:
        battery_cost = (b["capacity_kwh"] * p["battery_lithium_per_kwh"] if b["type"] == "lithium"
                        else b.get("capacity_ah_12v", 0) * p["battery_lead_per_ah_12v"])
    structure_cost = sizing["panels"] * p["structure_per_panel"]
    total = panels_cost + inverter_cost + battery_cost + structure_cost \
        + p["installation_flat"] + p["wiring_accessories_flat"]
    gen_units = sizing["monthly_generation_units"]
    usable_units = min(gen_units, monthly_units) if monthly_units else gen_units
    monthly_savings = usable_units * p["grid_rate_per_unit"]
    if monthly_bill:
        monthly_savings = min(monthly_savings, monthly_bill * 0.95)
    payback_years = round(total / (monthly_savings * 12), 1) if monthly_savings else None
    return {
        "currency": "PKR", "is_estimate": True,
        "breakdown": {
            "panels": round(panels_cost), "inverter": round(inverter_cost),
            "battery": round(battery_cost), "structure": round(structure_cost),
            "installation": round(p["installation_flat"]),
            "wiring_accessories": round(p["wiring_accessories_flat"]),
        },
        "total_cost": round(total),
        "monthly_savings": round(monthly_savings),
        "yearly_savings": round(monthly_savings * 12),
        "payback_years": payback_years,
        "savings_25_years": round(monthly_savings * 12 * 25 - total),
        "price_assumptions": p,
        "note": "All prices are estimates — confirm current market/dealer rates before quoting.",
    }

def load_shedding_plan(sizing: dict, hours: float) -> dict:
    b = sizing.get("battery") or {}
    return {
        "load_shedding_hours": hours,
        "advice": ("On-grid system gives no backup during load shedding — choose hybrid with battery."
                   if sizing["system_type"] == "on-grid" else
                   f"Battery ({b.get('label','none')}) gives approx. {sizing['estimated_backup_hours']}h backup "
                   f"at {sizing['backup_load_kw']} kW essential load."),
        "day_plan": "Run heavy loads (AC, motor, washing machine, iron) between 10am–3pm on direct solar; charge battery to 100% before evening.",
        "night_plan": "During load shedding run only essential load: fans, lights, fridge, TV, router. Keep AC off or on eco mode to stretch backup.",
        "essential_load_kw": sizing["backup_load_kw"],
        "estimated_backup_hours": sizing["estimated_backup_hours"],
    }

def parse_bill_text(text: str) -> dict:
    """Extract units/amount from pasted bill text. Returns nulls when not found — never guesses."""
    t = text.replace(",", "")
    units = amount = None
    m = re.search(r"(?:units?\s*(?:consumed)?|consumption|kwh)\D{0,20}?(\d{2,6})\b", t, re.I)
    if m: units = float(m.group(1))
    m = re.search(r"(?:amount\s*(?:payable|due)?|total\s*(?:bill|amount)|payable|bill\s*amount)\D{0,20}?(\d{3,7})\b", t, re.I)
    if m: amount = float(m.group(1))
    if units is None:
        m = re.search(r"\b(\d{2,5})\s*(?:units?|kwh)\b", t, re.I)
        if m: units = float(m.group(1))
    if amount is None:
        m = re.search(r"(?:rs\.?|pkr)\s*(\d{3,7})\b", t, re.I)
        if m: amount = float(m.group(1))
    return {"units": units, "amount": amount,
            "found": units is not None or amount is not None,
            "note": "Parsed from pasted text — please verify before quoting." if (units or amount)
                    else "Could not find units/amount in the text. Enter them manually."}

# ---------------------------------------------------------------- schemas
class RegisterIn(BaseModel):
    name: str; company: str = ""; email: EmailStr; password: str = Field(min_length=6)
class LoginIn(BaseModel):
    email: EmailStr; password: str
class LoadIn(BaseModel):
    items: list[dict]
class PlanIn(BaseModel):
    items: list[dict] = []
    monthly_units: float = 0; monthly_bill: float = 0
    system_type: str = "hybrid"; battery_type: str = "lithium"
    load_shedding_hours: float = 4
    prices: dict | None = None
class BillTextIn(BaseModel):
    text: str
class LeadIn(BaseModel):
    name: str; phone: str = ""; city: str = ""; address: str = ""
    stage: str = "new"; monthly_units: float = 0; monthly_bill: float = 0; notes: str = ""
class QuoteIn(BaseModel):
    lead_id: int | None = None; title: str = "Solar System Quote"; plan: PlanIn

app = FastAPI(title="SolarAgent — AI Solar System Planner for Pakistan")

def user_out(u: User): return {"id": u.id, "name": u.name, "company": u.company, "email": u.email}
def lead_out(l: Lead):
    return {"id": l.id, "name": l.name, "phone": l.phone, "city": l.city, "address": l.address,
            "stage": l.stage, "monthly_units": l.monthly_units, "monthly_bill": l.monthly_bill,
            "notes": l.notes, "quotes_count": len(l.quotes),
            "created_at": l.created_at.isoformat() if l.created_at else None}
def quote_out(q: Quote):
    return {"id": q.id, "lead_id": q.lead_id, "title": q.title, "system_kw": q.system_kw,
            "total_cost": q.total_cost, "data": json.loads(q.data),
            "created_at": q.created_at.isoformat() if q.created_at else None}

def build_plan(plan: PlanIn) -> dict:
    load = calculate_load(plan.items) if plan.items else None
    daily_kwh = load["daily_kwh"] if load else (plan.monthly_units / 30 if plan.monthly_units else 0)
    peak_kw = load["total_load_kw"] if load else 0
    if daily_kwh <= 0:
        raise HTTPException(400, "Add appliances or enter monthly units first")
    sizing = size_system(daily_kwh, peak_kw, plan.system_type, plan.load_shedding_hours,
                         plan.battery_type, plan.prices)
    monthly_units = plan.monthly_units or (load["monthly_kwh"] if load else 0)
    cost = cost_estimate(sizing, plan.monthly_bill, monthly_units, plan.prices)
    return {"load": load, "daily_kwh": round(daily_kwh, 2), "monthly_units": monthly_units,
            "monthly_bill": plan.monthly_bill, "sizing": sizing, "cost": cost,
            "load_shedding": load_shedding_plan(sizing, plan.load_shedding_hours)}

# ---------------------------------------------------------------- routes
@app.get("/api/health")
def health(): return {"status": "ok", "app": "SolarAgent"}

@app.post("/api/auth/register")
def register(body: RegisterIn, db=Depends(get_db)):
    if db.query(User).filter_by(email=body.email.lower()).first():
        raise HTTPException(400, "Email already registered")
    salt = secrets.token_hex(16)
    u = User(name=body.name, company=body.company, email=body.email.lower(),
             salt=salt, password_hash=hash_pw(body.password, salt))
    db.add(u); db.commit(); db.refresh(u)
    return {"token": make_token(u), "user": user_out(u)}

@app.post("/api/auth/login")
def login(body: LoginIn, db=Depends(get_db)):
    u = db.query(User).filter_by(email=body.email.lower()).first()
    if not u or not hmac.compare_digest(u.password_hash, hash_pw(body.password, u.salt)):
        raise HTTPException(401, "Invalid email or password")
    return {"token": make_token(u), "user": user_out(u)}

@app.get("/api/me")
def me(user: User = Depends(current_user)): return user_out(user)

@app.get("/api/appliances")
def appliances(): return {"appliances": APPLIANCES, "default_prices": DEFAULT_PRICES, "stages": STAGES}

@app.post("/api/calculate-load")
def calc_load(body: LoadIn, user: User = Depends(current_user)):
    return calculate_load(body.items)

@app.post("/api/plan")
def plan(body: PlanIn, user: User = Depends(current_user)):
    return build_plan(body)

@app.post("/api/bill/parse-text")
def bill_text(body: BillTextIn, user: User = Depends(current_user)):
    return parse_bill_text(body.text)

@app.post("/api/bill/ocr")
async def bill_ocr(file: UploadFile = File(...), user: User = Depends(current_user)):
    """OCR only if tesseract is installed. Never fabricates results."""
    if not shutil.which("tesseract"):
        return JSONResponse({"ocr_available": False, "units": None, "amount": None,
                             "message": "OCR unavailable on this server (tesseract not installed). "
                                        "Enter units manually or paste the bill text."})
    data = await file.read()
    with tempfile.NamedTemporaryFile(suffix=Path(file.filename or "bill.png").suffix or ".png", delete=False) as f:
        f.write(data); path = f.name
    try:
        out = subprocess.run(["tesseract", path, "stdout"], capture_output=True, text=True, timeout=60)
        parsed = parse_bill_text(out.stdout)
        return {"ocr_available": True, **parsed, "raw_text": out.stdout[:2000]}
    except Exception as e:
        return JSONResponse({"ocr_available": False, "units": None, "amount": None,
                             "message": f"OCR failed ({e}). Enter units manually."})
    finally:
        os.unlink(path)

# ---- leads (dealer-isolated) ----
@app.get("/api/leads")
def list_leads(stage: str | None = None, user: User = Depends(current_user), db=Depends(get_db)):
    q = db.query(Lead).filter_by(owner_id=user.id)
    if stage: q = q.filter_by(stage=stage)
    return {"leads": [lead_out(l) for l in q.order_by(Lead.id.desc()).all()]}

@app.post("/api/leads")
def create_lead(body: LeadIn, user: User = Depends(current_user), db=Depends(get_db)):
    if body.stage not in STAGES: raise HTTPException(400, "Invalid stage")
    l = Lead(owner_id=user.id, **body.model_dump()); db.add(l); db.commit(); db.refresh(l)
    return lead_out(l)

def own_lead(lead_id: int, user: User, db) -> Lead:
    l = db.query(Lead).filter_by(id=lead_id, owner_id=user.id).first()
    if not l: raise HTTPException(404, "Lead not found")
    return l

@app.put("/api/leads/{lead_id}")
def update_lead(lead_id: int, body: LeadIn, user: User = Depends(current_user), db=Depends(get_db)):
    if body.stage not in STAGES: raise HTTPException(400, "Invalid stage")
    l = own_lead(lead_id, user, db)
    for k, v in body.model_dump().items(): setattr(l, k, v)
    db.commit(); db.refresh(l); return lead_out(l)

@app.delete("/api/leads/{lead_id}")
def delete_lead(lead_id: int, user: User = Depends(current_user), db=Depends(get_db)):
    db.delete(own_lead(lead_id, user, db)); db.commit(); return {"deleted": lead_id}

# ---- quotes ----
@app.post("/api/quotes")
def create_quote(body: QuoteIn, user: User = Depends(current_user), db=Depends(get_db)):
    if body.lead_id: own_lead(body.lead_id, user, db)
    result = build_plan(body.plan)
    q = Quote(owner_id=user.id, lead_id=body.lead_id, title=body.title,
              data=json.dumps(result), system_kw=result["sizing"]["array_kw"],
              total_cost=result["cost"]["total_cost"])
    db.add(q); db.commit(); db.refresh(q)
    if body.lead_id:
        lead = own_lead(body.lead_id, user, db)
        if lead.stage in ("new", "survey"): lead.stage = "quoted"; db.commit()
    return quote_out(q)

@app.get("/api/quotes")
def list_quotes(user: User = Depends(current_user), db=Depends(get_db)):
    qs = db.query(Quote).filter_by(owner_id=user.id).order_by(Quote.id.desc()).all()
    return {"quotes": [quote_out(q) for q in qs]}

@app.get("/api/quotes/{quote_id}")
def get_quote(quote_id: int, user: User = Depends(current_user), db=Depends(get_db)):
    q = db.query(Quote).filter_by(id=quote_id, owner_id=user.id).first()
    if not q: raise HTTPException(404, "Quote not found")
    out = quote_out(q)
    lead = db.get(Lead, q.lead_id) if q.lead_id else None
    out["lead"] = lead_out(lead) if lead else None
    out["dealer"] = {"name": user.name, "company": user.company}
    out["messages"] = ready_messages(out)
    return out

def ready_messages(quote: dict) -> dict:
    s, c = quote["data"]["sizing"], quote["data"]["cost"]
    name = (quote.get("lead") or {}).get("name", "Customer")
    batt = (s.get("battery") or {}).get("label", "No battery")
    en = (f"Assalam o Alaikum {name}, your solar quote is ready: {s['array_kw']} kW system "
          f"({s['panels']} x {s['panel_watt']}W panels), {s['inverter_kw']} kW {s['system_type']} inverter, "
          f"{batt}. Estimated total: PKR {c['total_cost']:,}. Estimated monthly saving: "
          f"PKR {c['monthly_savings']:,}, payback approx. {c['payback_years']} years. "
          f"Prices are estimates, final quote after site survey. Reply to book your free survey.")
    ur = (f"Assalam o Alaikum {name}, aap ki solar quote tayyar hai: {s['array_kw']} kW system "
          f"({s['panels']} x {s['panel_watt']}W panels), {s['inverter_kw']} kW {s['system_type']} inverter, "
          f"{batt}. Estimated total: PKR {c['total_cost']:,}. Mahana bachat takreeban "
          f"PKR {c['monthly_savings']:,}, paisa wapas takreeban {c['payback_years']} saal mein. "
          f"Prices estimate hain, final quote site survey ke baad. Free survey ke liye reply karein.")
    return {"english": en, "roman_urdu": ur, "note": "Copy-only text — WhatsApp sending is not live."}

@app.get("/api/analytics")
def analytics(user: User = Depends(current_user), db=Depends(get_db)):
    leads = db.query(Lead).filter_by(owner_id=user.id).all()
    quotes = db.query(Quote).filter_by(owner_id=user.id).all()
    by_stage = {s: sum(1 for l in leads if l.stage == s) for s in STAGES}
    return {"total_leads": len(leads), "leads_by_stage": by_stage,
            "total_quotes": len(quotes),
            "quotes_total_value": round(sum(q.total_cost for q in quotes)),
            "avg_system_kw": round(sum(q.system_kw for q in quotes) / len(quotes), 2) if quotes else 0,
            "installed": by_stage["installed"],
            "pipeline_value": round(sum(q.total_cost for q in quotes))}

# ---------------------------------------------------------------- demo seed
def seed_demo():
    if os.getenv("SEED_DEMO", "").lower() != "true":
        return
    db = SessionLocal()
    try:
        if db.query(User).filter_by(email="demo@solaragent.example").first():
            return
        salt = secrets.token_hex(16)
        u = User(name="DEMO Dealer", company="DEMO Solar Solutions (sample data)",
                 email="demo@solaragent.example", salt=salt,
                 password_hash=hash_pw("Demo1234!", salt))
        db.add(u); db.commit(); db.refresh(u)
        samples = [
            ("DEMO Ahmed Raza", "Lahore", "new", 650, 42000),
            ("DEMO Fatima Noor", "Bahawalpur", "survey", 420, 26000),
            ("DEMO Bilal Hussain", "Lahore", "quoted", 900, 58000),
            ("DEMO Maryam Aslam", "Multan", "quoted", 300, 17500),
            ("DEMO Usman Tariq", "Lahore", "installed", 1200, 76000),
            ("DEMO Zainab Ali", "Bahawalpur", "new", 250, 14000),
        ]
        for name, city, stage, units, bill in samples:
            lead = Lead(owner_id=u.id, name=name, city=city, stage=stage,
                        monthly_units=units, monthly_bill=bill,
                        notes="DEMO sample lead — not a real customer.")
            db.add(lead); db.commit(); db.refresh(lead)
            if stage in ("quoted", "installed"):
                result = build_plan(PlanIn(monthly_units=units, monthly_bill=bill,
                                           system_type="hybrid", load_shedding_hours=4))
                db.add(Quote(owner_id=u.id, lead_id=lead.id,
                             title=f"{result['sizing']['array_kw']} kW Hybrid System Quote",
                             data=json.dumps(result), system_kw=result["sizing"]["array_kw"],
                             total_cost=result["cost"]["total_cost"]))
                db.commit()
    finally:
        db.close()

seed_demo()

static_dir = BASE / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

@app.get("/")
def index():
    return FileResponse(static_dir / "index.html")
