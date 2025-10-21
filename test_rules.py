from app.rules_engine import ThresholdRule, PatternRule, MLRule, RulesEngine, CompositeRule
from app.notifications import AlertDispatcher

rules = [
    ThresholdRule(1, "Big Tx", True, {"field": "amount", "op": ">", "threshold": 1000}),
    PatternRule(2, "Too Many Small", True, {"field": "amount", "count": 3, "window_sec": 60, "threshold": 100}),
    MLRule(3, "ML Check", True, {"threshold": 0.7}),
]

engine = RulesEngine(rules)

def test_rules_engine():
    tx = {"id": 1, "amount": 1200, "timestamp": "2025-10-20T12:00:00"}
    history = [
        {"id": 2, "amount": 50, "timestamp": "2025-10-20T11:59:20"},
        {"id": 3, "amount": 60, "timestamp": "2025-10-20T11:59:40"},
    ]
    res = engine.apply_rules(tx, history)
    assert isinstance(res, list)
    assert any(r['rule_id'] == 1 for r in res)  # Проверяем, что сработало первое правило

def test_pattern_rule():
    tx = {"id": 4, "amount": 80, "timestamp": "2025-10-20T12:01:00"}
    history = [
        {"id": 2, "amount": 50, "timestamp": "2025-10-20T11:59:20"},
        {"id": 3, "amount": 60, "timestamp": "2025-10-20T11:59:40"},
    ]
    pattern_rule = PatternRule(2, "Too Many Small", True, {"field": "amount", "count": 3, "window_sec": 120, "threshold": 100})
    engine = RulesEngine([pattern_rule])
    res = engine.apply_rules(tx, history)
    assert res, "PatternRule должен сработать"

def test_composite_rule():
    threshold_rule = ThresholdRule(1, "Big Tx", True, {"field": "amount", "op": ">", "threshold": 1000})
    pattern_rule = PatternRule(2, "Too Many Small", True, {"field": "amount", "count": 3, "window_sec": 120, "threshold": 100})
    composite = CompositeRule(10, "Composite AND", True, {"operator": "AND", "rules": [1,2]}, rules_lookup={1: threshold_rule, 2: pattern_rule})
    
    engine = RulesEngine([threshold_rule, pattern_rule, composite])
    
    tx = {"id": 5, "amount": 1200, "timestamp": "2025-10-20T12:01:00"}
    history = [
        {"id": 2, "amount": 50, "timestamp": "2025-10-20T11:59:20"},
        {"id": 3, "amount": 60, "timestamp": "2025-10-20T11:59:40"},
    ]
    
    res = engine.apply_rules(tx, history)
    assert any(r['rule_id'] == 10 for r in res), "CompositeRule должен сработать"


#проверка уведомлений потом можно в другой файл перенести
def test_dispatcher_logs(monkeypatch):
    sent = []

    def fake_logger(msg):
        sent.append(msg)

    dispatcher = AlertDispatcher(telegram_chat_id="123")
    monkeypatch.setattr("app.notifications.logger.info", lambda m: sent.append(m))

    dispatcher.send({"rule": "Test", "reason": "Example"})
    assert any("Dispatching" in m for m in sent)
