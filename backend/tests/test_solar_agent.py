import os, sys, tempfile
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"
os.environ["SEED_DEMO"] = "true"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi.testclient import TestClient
from app import app, calculate_load, size_system, cost_estimate, parse_bill_text

client = TestClient(app)

def auth(email="dealer1@test.example"):
    r = client.post("/api/auth/register", json={
        "name": "Dealer One", "company": "Test Solar", "email": email, "password": "secret123"})
    if r.status_code != 200:
        r = client.post("/api/auth/login", json={"email": email, "password": "secret123"})
    return {"Authorization": f"Bearer {r.json()['token']}"}

def test_health_and_demo_login():
    assert client.get("/api/health").json()["app"] == "SolarAgent"
    r = client.post("/api/auth/login", json={"email": "demo@solaragent.example", "password": "Demo1234!"})
    assert r.status_code == 200 and r.json()["user"]["company"].startswith("DEMO")

def test_auth_required_and_bad_login():
    assert client.get("/api/leads").status_code == 401
    assert client.post("/api/auth/login", json={
        "email": "demo@solaragent.example", "password": "wrong"}).status_code == 401

def test_load_calculation():
    out = calculate_load([{"key": "ac_15", "qty": 2, "hours": 8},
                          {"key": "ceiling_fan", "qty": 4, "hours": 12}])
    assert out["total_load_w"] == 1650 * 2 + 75 * 4
    assert out["daily_kwh"] == round((3300 * 8 + 300 * 12) / 1000, 2)

def test_sizing_hybrid_lithium():
    s = size_system(daily_kwh=20, peak_load_kw=4, system_type="hybrid",
                    load_shedding_hours=4, battery_type="lithium")
    assert s["panels"] >= 8 and s["panel_watt"] == 550
    assert s["inverter_kw"] >= 5
    assert s["battery"]["type"] == "lithium" and s["battery"]["capacity_kwh"] > 0
    assert s["estimated_backup_hours"] > 0 and s["roof_area_sqft"] == s["panels"] * 28

def test_sizing_ongrid_no_battery_and_lead_acid():
    s = size_system(15, 3, "on-grid", 6, "lithium")
    assert s["battery"] is None and s["estimated_backup_hours"] == 0
    s2 = size_system(15, 3, "hybrid", 6, "lead-acid")
    assert s2["battery"]["type"] == "lead-acid" and s2["battery"]["capacity_ah_12v"] > 0

def test_cost_and_payback():
    s = size_system(20, 4, "hybrid", 4, "lithium")
    c = cost_estimate(s, monthly_bill=42000, monthly_units=650)
    assert c["is_estimate"] and c["total_cost"] > 500_000
    assert 0 < c["monthly_savings"] <= 42000
    assert c["payback_years"] and 1 < c["payback_years"] < 15
    assert c["savings_25_years"] > 0

def test_bill_text_parsing():
    out = parse_bill_text("MEPCO Bill\nUnits Consumed: 650\nAmount Payable: Rs 42,000")
    assert out["units"] == 650 and out["amount"] == 42000
    out2 = parse_bill_text("hello world, no numbers here")
    assert out2["found"] is False and out2["units"] is None  # never guesses

def test_plan_endpoint():
    h = auth()
    r = client.post("/api/plan", headers=h, json={
        "items": [{"key": "ac_15", "qty": 2, "hours": 8}, {"key": "fridge", "qty": 1, "hours": 24}],
        "monthly_units": 650, "monthly_bill": 42000, "system_type": "hybrid",
        "load_shedding_hours": 4})
    assert r.status_code == 200
    d = r.json()
    assert d["sizing"]["panels"] > 0 and d["cost"]["total_cost"] > 0
    assert "night_plan" in d["load_shedding"]

def test_leads_pipeline_and_isolation():
    h1, h2 = auth("dealer1@test.example"), auth("dealer2@test.example")
    r = client.post("/api/leads", headers=h1, json={
        "name": "Customer A", "city": "Lahore", "monthly_units": 500, "monthly_bill": 30000})
    assert r.status_code == 200
    lead_id = r.json()["id"]
    # dealer 2 must not see or touch dealer 1's lead
    assert all(l["id"] != lead_id for l in client.get("/api/leads", headers=h2).json()["leads"])
    assert client.put(f"/api/leads/{lead_id}", headers=h2, json={"name": "Hacked"}).status_code == 404
    # stage move
    r = client.put(f"/api/leads/{lead_id}", headers=h1, json={
        "name": "Customer A", "city": "Lahore", "stage": "survey",
        "monthly_units": 500, "monthly_bill": 30000})
    assert r.json()["stage"] == "survey"
    assert client.put(f"/api/leads/{lead_id}", headers=h1,
                      json={"name": "X", "stage": "bogus"}).status_code == 400

def test_quote_attaches_to_lead_and_messages():
    h = auth("dealer1@test.example")
    lead = client.post("/api/leads", headers=h, json={
        "name": "Quote Customer", "city": "Bahawalpur",
        "monthly_units": 420, "monthly_bill": 26000}).json()
    r = client.post("/api/quotes", headers=h, json={
        "lead_id": lead["id"], "title": "Test Quote",
        "plan": {"monthly_units": 420, "monthly_bill": 26000, "system_type": "hybrid"}})
    assert r.status_code == 200
    q = client.get(f"/api/quotes/{r.json()['id']}", headers=h).json()
    assert q["lead"]["name"] == "Quote Customer"
    assert "PKR" in q["messages"]["english"] and "quote tayyar" in q["messages"]["roman_urdu"]
    leads = client.get("/api/leads", headers=h).json()["leads"]
    assert next(l for l in leads if l["id"] == lead["id"])["stage"] == "quoted"

def test_analytics_and_ocr_honesty():
    h = auth("dealer1@test.example")
    a = client.get("/api/analytics", headers=h).json()
    assert a["total_leads"] >= 2 and a["total_quotes"] >= 1 and a["avg_system_kw"] > 0
    r = client.post("/api/bill/ocr", headers=h,
                    files={"file": ("bill.png", b"not-an-image", "image/png")})
    d = r.json()
    # either OCR truly ran or it honestly says unavailable — never fake numbers
    if not d.get("ocr_available"):
        assert d["units"] is None and "manually" in d["message"]
