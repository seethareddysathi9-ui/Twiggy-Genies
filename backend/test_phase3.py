"""
test_phase3.py — Focused tests for Phase 3: Authentication.

Tests run against the real Neon PostgreSQL database using the FastAPI
TestClient (no network server required).

Secrets are never printed. Test users use unique random emails so they
don't conflict with existing data or each other on repeated runs.

Usage (from backend/ with venv active):
    python test_phase3.py
"""

import os
import sys
import uuid
from pathlib import Path

from dotenv import load_dotenv
load_dotenv()

sys.path.insert(0, str(Path(__file__).parent))

from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app, raise_server_exceptions=False)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

results = []

def check(label, condition, detail=""):
    status = "[PASS]" if condition else "[FAIL]"
    msg = f"  {status}  {label}"
    if detail:
        msg += f" -- {detail}"
    print(msg)
    results.append((label, condition))
    return condition

def section(title):
    print(f"\n{'='*55}\n  {title}\n{'='*55}")

def unique_email():
    return f"test_{uuid.uuid4().hex[:8]}@example.com"

# ---------------------------------------------------------------------------
# 1. App startup / health
# ---------------------------------------------------------------------------
section("1. App startup")

r = client.get("/health")
check("GET /health returns 200", r.status_code == 200)
check("Health body is ok", r.json().get("status") == "ok")

# ---------------------------------------------------------------------------
# 2. Registration
# ---------------------------------------------------------------------------
section("2. Registration")

email1 = unique_email()
r = client.post("/api/auth/register", json={"email": email1, "password": "securepass1"})
check("Register new user returns 201", r.status_code == 201, str(r.status_code))
check("Register returns token", "token" in r.json(), str(r.json()))
token1 = r.json().get("token", "")

# Short password
r = client.post("/api/auth/register", json={"email": unique_email(), "password": "short"})
check("Short password rejected (422)", r.status_code == 422)

# Invalid email
r = client.post("/api/auth/register", json={"email": "not-an-email", "password": "securepass1"})
check("Invalid email rejected (422)", r.status_code == 422)

# Duplicate email
r = client.post("/api/auth/register", json={"email": email1, "password": "securepass1"})
check("Duplicate email rejected (409)", r.status_code == 409)

# ---------------------------------------------------------------------------
# 3. Login
# ---------------------------------------------------------------------------
section("3. Login")

r = client.post("/api/auth/login", json={"email": email1, "password": "securepass1"})
check("Login with correct password returns 200", r.status_code == 200)
check("Login returns token", "token" in r.json())
login_token = r.json().get("token", "")

r = client.post("/api/auth/login", json={"email": email1, "password": "wrongpassword"})
check("Login with wrong password returns 401", r.status_code == 401)

r = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "securepass1"})
check("Login with unknown email returns 401", r.status_code == 401)

# ---------------------------------------------------------------------------
# 4. Protected routes
# ---------------------------------------------------------------------------
section("4. Protected routes")

# No token
r = client.get("/api/profile")
check("GET /api/profile without token returns 401 or 403",
      r.status_code in (401, 403))

# Bad token
r = client.get("/api/profile", headers={"Authorization": "Bearer notavalidtoken"})
check("GET /api/profile with bad token returns 401", r.status_code == 401)

# Valid token
r = client.get("/api/profile", headers={"Authorization": f"Bearer {login_token}"})
check("GET /api/profile with valid token returns 200", r.status_code == 200,
      str(r.status_code))
profile_data = r.json()
check("Profile contains correct email", profile_data.get("email") == email1)
check("Profile default diet is nonveg", profile_data.get("diet") == "nonveg")
check("Profile allergens is empty list", profile_data.get("allergens") == [])

# ---------------------------------------------------------------------------
# 5. Profile updates
# ---------------------------------------------------------------------------
section("5. Profile updates")

r = client.patch(
    "/api/profile",
    json={"name": "Test User", "city": "Bengaluru", "diet": "veg",
          "allergens": ["peanut", "dairy"], "budget": 500},
    headers={"Authorization": f"Bearer {login_token}"},
)
check("PATCH /api/profile returns 200", r.status_code == 200, str(r.status_code))
updated = r.json()
check("Name updated", updated.get("name") == "Test User")
check("City updated", updated.get("city") == "Bengaluru")
check("Diet updated to veg", updated.get("diet") == "veg")
check("Allergens updated", set(updated.get("allergens", [])) == {"peanut", "dairy"})
check("Budget updated", updated.get("budget") == 500)

# Invalid diet value
r = client.patch(
    "/api/profile",
    json={"diet": "keto"},
    headers={"Authorization": f"Bearer {login_token}"},
)
check("Invalid diet value rejected (422)", r.status_code == 422)

# ---------------------------------------------------------------------------
# 6. User isolation
# ---------------------------------------------------------------------------
section("6. User isolation")

# Create a second user
email2 = unique_email()
r2 = client.post("/api/auth/register", json={"email": email2, "password": "securepass2"})
token2 = r2.json().get("token", "")

# User2 updates their own profile
client.patch(
    "/api/profile",
    json={"name": "User Two", "city": "Mumbai"},
    headers={"Authorization": f"Bearer {token2}"},
)

# User1 fetches their profile — must not see User2's data
r = client.get("/api/profile", headers={"Authorization": f"Bearer {login_token}"})
p1 = r.json()
check("User1 profile not contaminated by User2",
      p1.get("city") == "Bengaluru" and p1.get("name") == "Test User")

# User2 fetches their own profile
r = client.get("/api/profile", headers={"Authorization": f"Bearer {token2}"})
p2 = r.json()
check("User2 sees their own profile",
      p2.get("city") == "Mumbai" and p2.get("name") == "User Two")

# ---------------------------------------------------------------------------
# 7. /api/eval/token
# ---------------------------------------------------------------------------
section("7. POST /api/eval/token")

r = client.post("/api/eval/token", json={
    "diet": "veg",
    "allergens": ["peanut"],
    "city": "Hyderabad",
    "budget": 500,
})
check("eval/token returns 201", r.status_code == 201, str(r.status_code))
check("eval/token returns token", "token" in r.json())
eval_token_str = r.json().get("token", "")

# Token must work as a bearer token for protected routes
r = client.get("/api/profile", headers={"Authorization": f"Bearer {eval_token_str}"})
check("eval token works as bearer token", r.status_code == 200)
ep = r.json()
check("eval profile diet is veg",        ep.get("diet") == "veg")
check("eval profile city is Hyderabad",  ep.get("city") == "Hyderabad")
check("eval profile allergens has peanut", "peanut" in ep.get("allergens", []))
check("eval profile budget is 500",       ep.get("budget") == 500)

# Invalid diet in eval token
r = client.post("/api/eval/token", json={
    "diet": "invalid_diet",
    "allergens": [],
    "city": "Delhi",
    "budget": 0,
})
check("eval/token rejects invalid diet (422)", r.status_code == 422)

# Two eval tokens must produce different users (independent sessions)
r_a = client.post("/api/eval/token", json={"diet": "jain", "allergens": [], "city": "Delhi", "budget": 0})
r_b = client.post("/api/eval/token", json={"diet": "nonveg", "allergens": [], "city": "Mumbai", "budget": 0})
token_a = r_a.json().get("token", "")
token_b = r_b.json().get("token", "")

pa = client.get("/api/profile", headers={"Authorization": f"Bearer {token_a}"}).json()
pb = client.get("/api/profile", headers={"Authorization": f"Bearer {token_b}"}).json()
check("Two eval tokens produce separate users",
      pa.get("user_id") != pb.get("user_id"))
check("Eval user A diet is jain",   pa.get("diet") == "jain")
check("Eval user B diet is nonveg", pb.get("diet") == "nonveg")

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
section("Summary")
passed = sum(1 for _, ok in results if ok)
total  = len(results)
failed = total - passed
print(f"\n  {passed}/{total} checks passed.  {failed} failed.\n")
if failed:
    print("  Failed checks:")
    for label, ok in results:
        if not ok:
            print(f"    [FAIL] {label}")

sys.exit(0 if failed == 0 else 1)
