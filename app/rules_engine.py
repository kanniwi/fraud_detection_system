from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta
from loguru import logger
from app.db.db import SessionLocal
from app.db.models import Rule, RuleType

class BaseRule:
    def __init__(self, rule_id: str, name: str, active: bool, params: dict):
        self.rule_id = rule_id
        self.name = name
        self.active = active
        self.params = params or {}

    def apply(self, tx: Dict[str, Any], history: Optional[List[Dict[str, Any]]] = None) -> Optional[dict]:
        raise NotImplementedError


class ThresholdRule(BaseRule):
    def apply(self, tx: dict, history=None) -> Optional[dict]:
        field = self.params.get("field", "amount")
        op = self.params.get("op", ">")
        threshold = self.params.get("threshold", 0)
        value = tx.get(field, 0)
        try:
            # Безопасное сравнение без eval
            if op == ">":
                triggered = float(value) > float(threshold)
            elif op == ">=":
                triggered = float(value) >= float(threshold)
            elif op == "<":
                triggered = float(value) < float(threshold)
            elif op == "<=":
                triggered = float(value) <= float(threshold)
            elif op == "==":
                triggered = float(value) == float(threshold)
            elif op == "!=":
                triggered = float(value) != float(threshold)
            else:
                triggered = False
            
            if triggered:
                return {"rule_id": self.rule_id, "rule_name": self.name, "reason": f"{field} {op} {threshold}"}
        except (ValueError, TypeError) as e:
            logger.warning(f"ThresholdRule error: {e}")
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
            now = datetime.fromisoformat(timestamp_str) if isinstance(timestamp_str, str) else timestamp_str

        recent = []
        for t in history:
            ts = t.get("timestamp")
            # normalize timestamp: parse ISO strings, skip None or invalid values
            if isinstance(ts, str):
                try:
                    ts = datetime.fromisoformat(ts)
                except Exception as e:
                    logger.warning(f"PatternRule: ignoring history item with invalid timestamp '{ts}': {e}")
                    continue
            if ts is None:
                # skip entries without timestamp
                continue
            if not isinstance(ts, datetime):
                try:
                    ts = datetime.fromtimestamp(float(ts))
                except Exception as e:
                    logger.warning(f"PatternRule: ignoring history item with unparseable timestamp '{ts}': {e}")
                    continue
            if ts >= now - timedelta(seconds=window_sec) and t.get(field, 0) <= threshold:
                recent.append(t)
        
        recent.append(tx)
        if len(recent) >= count:
            return {
                "rule_id": self.rule_id,
                "rule_name": self.name,
                "reason": f"{count} transactions <= {threshold} in {window_sec}s"
            }
        return None


class CompositeRule(BaseRule):
    def __init__(
        self,
        rule_id: str,
        name: str,
        active: bool,
        params: dict,
        rules_lookup: Optional[Dict[str, BaseRule]] = None
    ):
        super().__init__(rule_id, name, active, params)
        self.rules_lookup = rules_lookup or {}

    def apply(self, tx: dict, history=None) -> Optional[dict]:
        operator = self.params.get("operator", "AND")
        rule_ids = self.params.get("rules", [])
        results = []
        
        for rid in rule_ids:
            rule = self.rules_lookup.get(str(rid))
            if not rule:
                logger.warning(f"CompositeRule: rule {rid} not found in lookup")
                continue
            res = rule.apply(tx, history)
            results.append(bool(res))
        
        if operator == "AND" and all(results):
            return {"rule_id": self.rule_id, "rule_name": self.name, "reason": "Composite AND triggered"}
        if operator == "OR" and any(results):
            return {"rule_id": self.rule_id, "rule_name": self.name, "reason": "Composite OR triggered"}
        if operator == "NOT" and not any(results):
            return {"rule_id": self.rule_id, "rule_name": self.name, "reason": "Composite NOT triggered"}
        return None


class MLRule(BaseRule):
    def apply(self, tx: dict, history=None) -> Optional[dict]:
        # TODO: интеграция с реальной ML-моделью
        fake_score = 0.4
        threshold = float(self.params.get("threshold", 0.7))
        if fake_score > threshold:
            return {
                "rule_id": self.rule_id,
                "rule_name": self.name,
                "reason": f"ML score {fake_score:.2f} > {threshold}",
                "ml_score": fake_score
            }
        return None


class RulesEngine:
    def __init__(self, rules: Optional[List[BaseRule]] = None):
        self.rules: List[BaseRule] = rules or []
        self.rules_by_id: Dict[str, BaseRule] = {}
        if not rules:
            self.load_from_db()

    def load_from_db(self):
        """Загружает активные правила из PostgreSQL"""
        db = SessionLocal()
        try:
            db_rules = db.query(Rule).filter(Rule.active == True).order_by(Rule.created_at).all()
            logger.info(f"Loading {len(db_rules)} active rules from DB")
            
            # Сначала загружаем все простые правила
            temp_rules = {}
            for r in db_rules:
                if r.type == RuleType.THRESHOLD:
                    rule = ThresholdRule(str(r.id), r.name, r.active, r.params)
                elif r.type == RuleType.PATTERN:
                    rule = PatternRule(str(r.id), r.name, r.active, r.params)
                elif r.type == RuleType.ML:
                    rule = MLRule(str(r.id), r.name, r.active, r.params)
                elif r.type == RuleType.COMPOSITE:
                    # Composite создадим после загрузки всех остальных
                    continue
                else:
                    logger.warning(f"Unknown rule type: {r.type}")
                    continue
                temp_rules[str(r.id)] = rule
            
            # Теперь загружаем Composite правила с lookup
            for r in db_rules:
                if r.type == RuleType.COMPOSITE:
                    rule = CompositeRule(str(r.id), r.name, r.active, r.params, rules_lookup=temp_rules)
                    temp_rules[str(r.id)] = rule
            
            self.rules = list(temp_rules.values())
            self.rules_by_id = temp_rules
            logger.info(f"Loaded {len(self.rules)} rules: {[r.name for r in self.rules]}")
        except Exception as e:
            logger.exception(f"Error loading rules from DB: {e}")
        finally:
            db.close()

    def reload(self):
        """Hot-reload правил без перезапуска"""
        logger.info("Reloading rules from DB...")
        self.load_from_db()

    def apply_rules(self, tx: Dict[str, Any], history: Optional[List[Dict[str, Any]]] = None) -> List[dict]:
        """Применяет все активные правила к транзакции"""
        results = []
        for rule in self.rules:
            try:
                res = rule.apply(tx, history)
                if res:
                    logger.info(f"Rule triggered: {rule.name} (id={rule.rule_id})")
                    results.append(res)
            except Exception as e:
                logger.exception(f"Error applying rule {rule.name}: {e}")
        return results


# Глобальный экземпляр engine для использования в воркерах
engine = RulesEngine()