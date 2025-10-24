# app/tasks.py
import traceback
from decimal import Decimal
from loguru import logger
from app.db.db import SessionLocal
from app.db.models import Transaction, TransactionResult, TxStatus
from app.rules_engine import engine  # engine.reload() is used below
from app.metrics import PROCESS_TIME, TX_PROCESSED, TX_ERRORS

def process_transaction(tx_id: str, correlation_id: str):
    """
    RQ worker task: load transaction, apply rules, persist result, send notifications.
    Arguments:
        tx_id: UUID/str of transaction
        correlation_id: propagated correlation id for tracing/logging
    Returns:
        True on success, False on error / not found
    """
    # create bound logger with correlation_id so all logs include it
    log = logger.bind(correlation_id=correlation_id, tx_id=tx_id)

    # reload rules (hot reload) so worker sees latest rules from DB
    try:
        engine.reload()
    except Exception as e:
        # don't fail hard — log and continue (rules may be unchanged)
        log.warning({"event": "rules_reload_failed", "error": str(e)})

    db = SessionLocal()
    try:
        tx = db.get(Transaction, tx_id)
        if not tx:
            log.error({"event": "tx_not_found"})
            return False

        tx.status = TxStatus.PROCESSING
        db.commit()

        # Получаем историю транзакций для Pattern-правил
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

        # Применяем правила и измеряем время
        with PROCESS_TIME.time():
            triggered = engine.apply_rules(tx_dict, history_dicts)

        decision = "ALERT" if triggered else "OK"

        # Извлекаем ml_score если есть
        ml_score = None
        for t in triggered:
            if isinstance(t, dict) and "ml_score" in t:
                try:
                    ml_score = Decimal(str(t["ml_score"]))
                except Exception:
                    ml_score = None
                break

        res = TransactionResult(
            transaction_id=tx.id,
            triggered_rules=triggered,
            ml_score=ml_score,
            final_decision=decision,
        )
        db.add(res)
        tx.status = TxStatus.ALERTED if decision == "ALERT" else TxStatus.PROCESSED
        db.commit()

        # Отправка уведомлений (в отдельном try, чтобы ошибки уведомлений не ломали результат)
        if decision == "ALERT":
            try:
                from app.notifications import AlertDispatcher

                dispatcher = AlertDispatcher()
                dispatcher.send(
                    {
                        "tx_id": str(tx.id),
                        "rules": triggered,
                        "correlation_id": correlation_id,
                        "amount": float(tx.amount) if tx.amount is not None else 0.0,
                    }
                )
            except Exception as e:
                # логируем, но не создаём rollback транзакции результата
                log.exception({"event": "notification_error", "error": str(e)})

        # инкремент успешной обработки
        TX_PROCESSED.inc()

        # логирование details
        log.info({"event": "processed", "decision": decision, "triggered_count": len(triggered)})
        if triggered:
            # логируем причины/имена правил для удобства
            try:
                reasons = []
                for hit in triggered:
                    if isinstance(hit, dict):
                        if "reason" in hit:
                            reasons.append(hit["reason"])
                        elif "rule_name" in hit:
                            reasons.append(hit["rule_name"])
                if reasons:
                    log.info({"event": "trigger_reasons", "reasons": reasons})
            except Exception:
                log.debug({"event": "could_not_extract_trigger_reasons"})

        return True

    except Exception as exc:
        # общая ошибка — откатываем и считаем метрику ошибок
        TX_ERRORS.inc()
        db.rollback()
        log.exception({"event": "worker_error", "error": str(exc), "trace": traceback.format_exc()})
        return False

    finally:
        db.close()
