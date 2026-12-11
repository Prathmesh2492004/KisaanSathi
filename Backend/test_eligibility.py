"""
test_eligibility.py

Offline checks for the rule-based eligibility engine: every rule file loads,
and known farmer profiles get the expected yes/no with readable reasons.

Usage:
    python test_eligibility.py
"""
import eligibility_engine as e
from farmer_profile import FarmerProfile

SCHEMES = {s["scheme_id"]: s for s in e.load_scheme_rules()}


def check(profile, scheme_id):
    return e.check_scheme_eligibility(profile, SCHEMES[scheme_id])


def farmer(**overrides):
    base = dict(land_holding_hectares=1.5, farmer_type="owner_farmer", age=35, state="Maharashtra")
    return FarmerProfile(**{**base, **overrides})


# --- rule files
assert len(SCHEMES) == 12, sorted(SCHEMES)
for sid, s in SCHEMES.items():
    for key in ("name", "benefit_summary", "eligibility", "exclusions", "required_documents"):
        assert key in s, (sid, key)
    for exclusion in s["exclusions"]:
        assert exclusion in e.EXCLUSION_FIELD_MAP, (sid, exclusion)  # an unmapped key would never exclude anyone
print("rule files: ok")

# --- a typical small farmer qualifies for the basics
ok, reasons = check(farmer(), "pm_kisan")
assert ok and reasons == ["Meets all checked eligibility conditions"], reasons

# --- exclusions
ok, reasons = check(farmer(is_income_tax_payer=True), "pm_kisan")
assert not ok and any("income tax payer" in r for r in reasons), reasons
ok, reasons = check(farmer(is_government_employee_above_group_d=True), "pm_kisan")
assert not ok, reasons
print("exclusions: ok")

# --- land and age limits (PM Kisan Maandhan: up to 2 ha, age 18-40)
assert check(farmer(land_holding_hectares=2.0), "pm_kisan_maandhan")[0]            # exactly at the cap
ok, reasons = check(farmer(land_holding_hectares=3.0), "pm_kisan_maandhan")
assert not ok and "Land holding 3.0 ha exceeds the 2 ha cap" in reasons, reasons
ok, reasons = check(farmer(age=41), "pm_kisan_maandhan")
assert not ok and "Age 41 is above the maximum age of 40" in reasons, reasons
ok, reasons = check(farmer(age=17), "pm_kisan_maandhan")
assert not ok and any("below the minimum age" in r for r in reasons), reasons
ok, reasons = check(farmer(covered_by_other_pension_scheme=True), "pm_kisan_maandhan")
assert not ok, reasons
print("land and age limits: ok")

# --- cross-scheme dependency and state (Namo Shetkari needs PM-KISAN and Maharashtra)
ok, reasons = check(farmer(enrolled_in_pm_kisan=False), "namo_shetkari")
assert not ok and "Requires existing PM-KISAN enrollment" in reasons, reasons
assert check(farmer(enrolled_in_pm_kisan=True), "namo_shetkari")[0]
ok, reasons = check(farmer(enrolled_in_pm_kisan=True, state="Gujarat"), "namo_shetkari")
assert not ok and any("residency in Maharashtra" in r for r in reasons), reasons
print("dependencies and state: ok")

# --- several failures are all reported, not just the first
ok, reasons = check(farmer(age=50, land_holding_hectares=5, is_income_tax_payer=True), "pm_kisan_maandhan")
assert not ok and len(reasons) == 3, reasons

# --- match_all_schemes covers every scheme
results = e.match_all_schemes(farmer(enrolled_in_pm_kisan=True, has_kcc=True))
assert len(results) == len(SCHEMES)
print("match_all_schemes:", sum(1 for r in results if r["eligible"]), "of", len(results), "eligible")
print("all eligibility checks passed")
