import traceback
from decimal import Decimal
from loguru import logger
from app.db.db import SessionLocal
from app.db.models import Transaction, TransactionResult, TxStatus
from app.rules_engine import engine  # Глобальный экземпляр

def process_transaction(tx_id: str, correlation_id: str):
    db = SessionLocal()
    try:
        tx = db.get(Transaction, tx_id)
        if not tx:
            logger.error({"event":"tx_not_found","correlation_id":correlation_id,"tx_id":tx_id})
            return
        
        tx.status = TxStatus.PROCESSING
        db.commit()

        # Получаем историю транзакций для Pattern-правил
        history = db.query(Transaction).filter(
            Transaction.from_account == tx.from_account,
            Transaction.timestamp < tx.timestamp
        ).order_by(Transaction.timestamp.desc()).limit(10).all()
        
        history_dicts = [
            {
                "id": str(h.id),
                "amount": float(h.amount),
                "timestamp": h.timestamp.isoformat()
            }
            for h in history
        ]
        
        tx_dict = {
            "id": str(tx.id),
            "amount": float(tx.amount),
            "timestamp": tx.timestamp.isoformat(),
            "from_account": tx.from_account,
            "to_account": tx.to_account
        }
        
        # Применяем правила
        triggered = engine.apply_rules(tx_dict, history_dicts)
        
        decision = "ALERT" if triggered else "OK"
        
        # Извлекаем ml_score если есть
        ml_score = None
        for t in triggered:
            if "ml_score" in t:
                ml_score = Decimal(str(t["ml_score"]))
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
        
        # Отправка уведомлений
        if decision == "ALERT":
            from app.notifications import AlertDispatcher
            dispatcher = AlertDispatcher()
            dispatcher.send({
                "tx_id": str(tx.id),
                "rules": triggered,
                "correlation_id": correlation_id,
                "amount": float(tx.amount)
            })
        
        logger.info({"event":"processed","correlation_id":correlation_id,"tx_id":str(tx.id),"decision":decision})
    except Exception:
        logger.exception(f"Worker error for tx {tx_id}")
        db.rollback()
    finally:
        db.close()