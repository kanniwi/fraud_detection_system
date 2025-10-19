from typing import List, Dict, Any, Optional
from loguru import logger

# Простая реализация движка правил для транзакций.
# Файл содержит базовый класс правила, конкретную реализацию порогового правила
# и движок, который применяет активные правила к входной транзакции.


class BaseRule:
    """Базовый класс для правила.
    Каждый объект правила содержит идентификатор, имя, флаг активности и параметры.
    Подклассы должны реализовать метод apply.
    """
    def __init__(self, rule_id: int, name: str, active: bool, params: dict):
        self.rule_id = rule_id
        self.name = name
        self.active = active
        # params хранит конфигурацию правила (например поле, операция, порог и т.д.)
        self.params = params or {}

    def apply(self, tx: dict) -> Optional[dict]:
        """Применить правило к транзакции tx.
        Возвращает словарь с информацией о trigger'е правила или None, если правило не сработало.
        Должен быть переопределён в подклассах.
        """
        raise NotImplementedError


class TresholdRule(BaseRule):
    """Простое пороговое правило.
    Ожидает в params:
      - field: имя поля в транзакции (по умолчанию "amount")
      - op: операция сравнения как строка (например ">", "<=", "==")
      - threshold: пороговое значение для сравнения
    Применяет eval для выполнения сравнения: value <op> threshold.
    """
    def apply(self, tx: dict) -> Optional[dict]:
        # Берём конфигурацию с разумными значениями по умолчанию
        field = self.params.get("field", "amount")
        op = self.params.get("op", ">")
        threshold = self.params.get("threshold", 0)
        # Получаем значение из транзакции (если поля нет — 0)
        value = tx.get(field, 0)
        # Выполняем проверку. Если срабатывает — возвращаем информацию о правиле.
        if eval(f"{value} {op} {threshold}"):
            return {"rule_id": self.rule_id, "reason": f"{field}{op}{threshold}"}
        return None


class RulesEngine:
    """Движок правил: хранит список правил и применяет их к транзакции."""
    def __init__(self, rules: List[BaseRule]):
        # Храним только активные правила
        self.rules = [r for r in rules if r.active]

    def apply_rules(self, tx: Dict[str, Any]) -> List[dict]:
        """Применить все активные правила к транзакции tx.
        Возвращает список результатов (каждый — словарь с информацией о сработавшем правиле).
        """
        results = []
        for rule in self.rules:
            res = rule.apply(tx)
            if res:
                # Логируем факт срабатывания правила и добавляем результат в список
                logger.info(f"Rule triggered: {rule.name}")
                results.append(res)
        return results