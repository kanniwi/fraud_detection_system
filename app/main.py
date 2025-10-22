# app/main.py
import uuid, os
from fastapi import FastAPI, HTTPException, Depends, Request
from loguru import logger
from redis import Redis
from rq import Queue
from sqlalchemy import select
from app.db.db import get_db, SessionLocal
from app.db.models import Transaction as TxModel
from app.schemas import TransactionIn, TransactionOut

app = FastAPI(title="Fraud Detection API")

# Redis / RQ
redis = Redis(host=os.getenv("REDIS_HOST", "localhost"), port=int(os.getenv("REDIS_PORT", "6379")))
queue = Queue("transactions", connection=redis)


def gen_corr() -> str:
    return str(uuid.uuid4())

@app.post("/transactions", response_model=TransactionOut, status_code=202)
def create_transaction(payload: TransactionIn, request: Request, db=Depends(get_db)):
    # idempotency: external_id uniqueness
    if payload.external_id:
        existing = db.execute(select(TxModel).where(TxModel.external_id == payload.external_id)).scalar_one_or_none()
        if existing:
            raise HTTPException(status_code=409, detail="Duplicate external_id")

    corr = request.headers.get("X-Correlation-ID") or gen_corr()
    # create DB record
    tx = TxModel(
        correlation_id=corr,
        external_id=payload.external_id,
        amount=payload.amount,
        currency=payload.currency,
        from_account=payload.from_account,
        to_account=payload.to_account,
        type=payload.type,
        timestamp=payload.timestamp,
    )
    db.add(tx)
    db.commit()
    db.refresh(tx)

    # enqueue: pass tx.id and correlation id
    job = queue.enqueue("app.tasks.process_transaction", tx.id, corr, job_timeout=300)

    logger.info({"event":"ingest","correlation_id":corr,"tx_id":tx.id,"job_id":job.id})
    return {"transaction_id": tx.id, "correlation_id": corr, "job_id": job.id}

@app.middleware("http")
async def add_correlation(request: Request, call_next):
    corr = request.headers.get("X-Correlation-ID") or str(uuid.uuid4())
    request.state.correlation_id = corr
    # Loguru bind — returns new logger; use as context if needed
    response = await call_next(request)
    response.headers["X-Correlation-ID"] = corr
    return response

from app.metrics import metrics_response
@app.get("/metrics")
def metrics():
    return metrics_response()
