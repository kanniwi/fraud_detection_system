from app.db.db import SessionLocal
from app.db.models import Rule, RuleType

db = SessionLocal()

# Threshold rule
r1 = Rule(
    name="Big Transaction",
    type=RuleType.THRESHOLD,
    active=True,
    params={"field": "amount", "op": ">", "threshold": 100000}
)

# Pattern rule
r2 = Rule(
    name="Rapid Small Transfers",
    type=RuleType.PATTERN,
    active=True,
    params={"field": "amount", "count": 3, "window_sec": 120, "threshold": 1000}
)

# ML rule
r3 = Rule(
    name="ML Fraud Detector",
    type=RuleType.ML,
    active=True,
    params={"threshold": 0.7}
)

db.add_all([r1, r2, r3])
db.commit()
print(f"Added rules: {r1.id}, {r2.id}, {r3.id}")
db.close()