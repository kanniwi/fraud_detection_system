from app.rules_engine import RulesEngine, ThresholdRule

# Тестовое правило
rule = ThresholdRule(rule_id=1, name="BigTx", active=True, params={"field": "amount", "op": ">", "threshold": 100000})
engine = RulesEngine([rule])

# Тестовая транзакция
tx = {"amount": 200000, "from": "user1", "to": "user2"}
alerts = engine.apply_rules(tx)
print(alerts)
