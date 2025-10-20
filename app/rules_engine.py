from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta
from loguru import logger

class BaseRule:
    def __init__(self, rule_id: int, name: str, active: bool, params: dict):
        self.rule_id = rule_id
        self.name = name
        self.active = active
        self.params = params or {}

    # Добавляем history = None, чтобы сигнатура была одинаковой
    def apply(self, tx: Dict[str, Any], history: Optional[List[Dict[str, Any]]] = None) -> Optional[dict]:
        raise NotImplementedError
    

class ThresholdRule(BaseRule):
    def apply(self, tx: dict, history=None) -> Optional[dict]:
        field = self.params.get("field", "amount")
        op = self.params.get("op", ">")
        threshold = self.params.get("threshold", 0)
        value = tx.get(field, 0)
        if eval(f"{value} {op} {threshold}"):
            return {"rule_id": self.rule_id, "reason": f"{field}{op}{threshold}"}
        return None 
    
class PatternRule(BaseRule):
    def apply(self, tx: dict, history: Optional[List[dict]] = None) -> Optional[dict]:
        if not history:
            history = []
        field = self.params.get("field", "amount")
        count = self.params.get("count", 3)
        window_sec = self.params.get("window_sec", 60)
        threshold = self.params.get("threshold", 1000)
        timestamp_str = tx.get("timestamp")
        if not timestamp_str:
            now = datetime.now()
        else:
            now = datetime.fromisoformat(timestamp_str)


        recent = [t for t in history if datetime.fromisoformat(t["timestamp"]) >= now - timedelta(seconds=window_sec) and t.get(field, 0) <= threshold]
        recent.append(tx)
        if len(recent) >= count:
            return {"rule_id": self.rule_id, "reason": f"{count} transactions <= {threshold} in {window_sec}s"}
        return None


class CompositeRule(BaseRule):
    def __init__(
        self,
        rule_id: int,
        name: str,
        active: bool,
        params: dict,
        rules_lookup: Optional[Dict[int, BaseRule]] = None
    ):
        super().__init__(rule_id, name, active, params)
        self.rules_lookup = rules_lookup or {}

    def apply(self, tx: dict, history=None) -> Optional[dict]:
        operator = self.params.get("operator", "AND")
        rule_ids = self.params.get("rules", [])
        results = []
        for rid in rule_ids:
            rule = self.rules_lookup.get(rid)
            if not rule:
                continue
            res = rule.apply(tx, history)
            results.append(bool(res))
        if operator == "AND" and all(results):
            return {"rule_id": self.rule_id, "reason": "Composite AND triggered"}
        if operator == "OR" and any(results):
            return {"rule_id": self.rule_id, "reason": "Composite OR triggered"}
        if operator == "NOT" and not any(results):
            return {"rule_id": self.rule_id, "reason": "Composite NOT triggered"}
        return None
    
# --- MLRule (заглушка) ---
class MLRule(BaseRule):
    def apply(self, tx: dict, history=None) -> Optional[dict]:
        fake_score = 0.8  # пример оценки модели
        threshold = self.params.get("threshold", 0.7)
        if fake_score > threshold:
            return {"rule_id": self.rule_id, "reason": f"ML score {fake_score} > {threshold}"}
        return None
    

class RulesEngine:
    def __init__(self, rules: List[BaseRule]):
        self.rules = [r for r in rules if r.active]

    def apply_rules(self, tx: Dict[str, Any], history: Optional[List[Dict[str, Any]]] = None) -> List[dict]:

        results = []
        for rule in self.rules:
            res = rule.apply(tx, history)
            if res:
                logger.info(f"Rule triggered: {rule.name}")
                results.append(res)
        return results