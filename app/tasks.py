# app/tasks.py
import traceback
from decimal import Decimal
from loguru import logger
from app.db.db import SessionLocal
from app.db.models import Transaction, TransactionResult, TxStatus

def process_transaction(tx_id: str, correlation_id: str):
    db = SessionLocal()
    try:
        tx = db.get(Transaction, tx_id)
        if not tx:
            logger.error({"event":"tx_not_found","correlation_id":correlation_id,"tx_id":tx_id})
            return
        tx.status = TxStatus.PROCESSING
        db.commit()

        # Здесь вызываеися RulesEngine 
        triggered = []
        if tx.amount is not None and Decimal(tx.amount) > Decimal("100000"):
            triggered.append({"rule_id": "threshold_big", "reason": f"amount>{100000}"})
        decision = "ALERT" if triggered else "OK"

        # Запись результата
        res = TransactionResult(
            transaction_id=tx.id,
            triggered_rules=triggered,
            ml_score=None,
            final_decision=decision,
        )
        db.add(res)
        tx.status = TxStatus.ALERTED if decision == "ALERT" else TxStatus.PROCESSED
        db.commit()
        logger.info({"event":"processed","correlation_id":correlation_id,"tx_id":tx.id,"decision":decision})
    except Exception:
        logger.exception(f"Worker error for tx {tx_id}")
        db.rollback()
    finally:
        db.close()
