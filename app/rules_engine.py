from typing import List, Dict, Any, Optional
from loguru import logger

class BaseRule:
    def __init__(self, rule_id: int, name: str, active: bool, params: dict):
        self.rule_id = rule_id
        self.name = name
        self.active = active
        self.params = params or {}

    def apply(self, tx: dict) -> Optional[dict]:
        raise NotImplementedError
    

class ThresholdRule(BaseRule):
    def apply(self, tx: dict) -> Optional[dict]:
        field = self.params.get("field", "amount")
        op = self.params.get("op", ">")
        threshold = self.params.get("threshold", 0)
        value = tx.get(field, 0)
        if eval(f"{value} {op} {threshold}"):
            return {"rule_id": self.rule_id, "reason": f"{field}{op}{threshold}"}
        return None 
    
class RulesEngine:
    def __init__(self, rules: List[BaseRule]):
        self.rules = [r for r in rules if r.active]

    def apply_rules(self, tx: Dict[str, Any]) -> List[dict]:
        results = []
        for rule in self.rules:
            res = rule.apply(tx)
            if res:
                logger.info(f"Rule triggered: {rule.name}")
                results.append(res)
        return results