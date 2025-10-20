from fastapi import FastAPI
from pydantic import BaseModel
from app.rules_engine import ThresholdRule, PatternRule, CompositeRule, MLRule, RulesEngine

app = FastAPI(title="Fraud Detection Test API")

# --- Пример правил (локально, пока без базы) ---
rules = [
    ThresholdRule(1, "Big Tx", True, {"field": "amount", "op": ">", "threshold": 1000}),
    PatternRule(2, "Too Many Small", True, {"field": "amount", "count": 3, "window_sec": 60, "threshold": 100}),
    MLRule(3, "ML Check", True, {"threshold": 0.7}),
]

engine = RulesEngine(rules)

# --- Pydantic модель транзакции ---
class Transaction(BaseModel):
    id: int
    amount: float
    timestamp: str  # ISO 8601 формат, например "2025-10-20T12:00:00"

@app.post("/test_rules")
def test_rules(tx: Transaction):
    """
    Применяем правила к транзакции и возвращаем список сработавших правил
    """
    results = engine.apply_rules(tx.dict())
    return {"transaction_id": tx.id, "rules_triggered": results}
