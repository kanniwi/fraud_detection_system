# app/tasks.py
import traceback
import os
from decimal import Decimal
from loguru import logger
from app.db.db import SessionLocal
from app.db.models import Transaction, TransactionResult, TxStatus
from app.rules_engine import engine
from app.metrics import PROCESS_TIME, TX_PROCESSED, TX_ERRORS
from app.notifications import AlertDispatcher
from tenacity import retry, stop_after_attempt, wait_fixed

# ----------------- Настройка глобального dispatcher -----------------
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

dispatcher = AlertDispatcher(
    telegram_token=TELEGRAM_BOT_TOKEN,
    telegram_chat_id=TELEGRAM_CHAT_ID
)

# ----------------- Retry декоратор для уведомлений -----------------
@retry(stop=stop_after_attempt(3), wait=wait_fixed(5))
def send_alert(alert: dict):
    dispatcher.send(alert)

# ----------------- Основная функция обработки транзакции -----------------
def process_transaction(tx_id: str, correlation_id: str):
    log = logger.bind(correlation_id=correlation_id, tx_id=tx_id)

    # Hot reload правил
    try:
        engine.reload()
    except Exception as e:
        log.warning({"event": "rules_reload_failed", "error": str(e)})

    db = SessionLocal()
    try:
        tx = db.get(Transaction, tx_id)
        if not tx:
            log.error({"event": "tx_not_found"})
            return False

        tx.status = TxStatus.PROCESSING
        db.commit()

        # Получаем историю для PatternRule
        history = (
            db.query(Transaction)
            .filter(Transaction.from_account == tx.from_account, Transaction.timestamp < tx.timestamp)
            .order_by(Transaction.timestamp.desc())
            .limit(100)
            .all()
        )

        history_dicts = [
            {
                "id": str(h.id),
                "amount": float(h.amount) if h.amount is not None else 0.0,
                "timestamp": h.timestamp.isoformat() if h.timestamp else None,
                "from_account": h.from_account,
                "to_account": h.to_account,
            }
            for h in history
        ]

        tx_dict = {
            "id": str(tx.id),
            "amount": float(tx.amount) if tx.amount is not None else 0.0,
            "timestamp": tx.timestamp.isoformat() if tx.timestamp else None,
            "from_account": tx.from_account,
            "to_account": tx.to_account,
        }

        # Применяем правила
        with PROCESS_TIME.time():
            triggered = engine.apply_rules(tx_dict, history_dicts)
            log.info({"event": "triggered_rules", "triggered": triggered})

        decision = "ALERT" if triggered else "OK"

        # Извлекаем ml_score
        ml_score = None
        for t in triggered:
            if isinstance(t, dict) and "ml_score" in t:
                try:
                    ml_score = Decimal(str(t["ml_score"]))
                except Exception:
                    ml_score = None
                break

        # Сохраняем результат
        res = TransactionResult(
            transaction_id=tx.id,
            triggered_rules=triggered,
            ml_score=ml_score,
            final_decision=decision,
        )
        db.add(res)
        tx.status = TxStatus.ALERTED if decision == "ALERT" else TxStatus.PROCESSED
        db.commit()

        # Отправка уведомлений только если ALERT
        if decision == "ALERT" and triggered:
            alert_payload = {
                "tx_id": str(tx.id),
                "rules": triggered,
                "correlation_id": correlation_id,
                "amount": float(tx.amount) if tx.amount else 0.0,
                "to_email": "analyst@example.com",
                "subject": f"ALERT TX {tx.id}",
                "body": f"Transaction {tx.id} triggered rules: {triggered}"
            }
            try:
                send_alert(alert_payload)
            except Exception as e:
                log.exception({"event": "notification_error", "error": str(e)})

        # Метрики
        TX_PROCESSED.inc()

        # Логирование причин срабатывания правил
        if triggered:
            reasons = [hit.get("reason") or hit.get("rule_name") for hit in triggered if isinstance(hit, dict)]
            if reasons:
                log.info({"event": "trigger_reasons", "reasons": reasons})

        log.info({"event": "processed", "decision": decision, "triggered_count": len(triggered)})
        return True

    except Exception as exc:
        TX_ERRORS.inc()
        db.rollback()
        log.exception({"event": "worker_error", "error": str(exc), "trace": traceback.format_exc()})
        return False

    finally:
        db.close()
