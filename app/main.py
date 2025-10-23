# app/main.py
import uuid, os
from fastapi import FastAPI, HTTPException, Depends, Request
from loguru import logger
from redis import Redis
from rq import Queue
from fastapi import Form
from fastapi.responses import RedirectResponse
import json
from sqlalchemy import select
from app.db.db import get_db, SessionLocal
from app.db.models import Transaction as TxModel
from app.schemas import TransactionIn, TransactionOut
from app.rules_engine import engine as rules_engine
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from app.db.models import Transaction, TransactionResult
from fastapi.responses import StreamingResponse
import csv
from io import StringIO

templates = Jinja2Templates(directory="app/templates")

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

@app.post("/admin/rules/reload")
def reload_rules():
    """Hot-reload правил из БД без перезапуска"""
    rules_engine.reload()
    return {"status": "reloaded", "count": len(rules_engine.rules)}

@app.get("/admin/rules", response_class=HTMLResponse)
def admin_rules(request: Request, db=Depends(get_db)):
    from app.db.models import Rule
    rules = db.query(Rule).order_by(Rule.created_at.desc()).all()
    return templates.TemplateResponse("rules_list.html", {"request": request, "rules": rules})

@app.get("/admin/transactions", response_class=HTMLResponse)
def admin_transactions(request: Request, db=Depends(get_db)):
    transactions = db.query(Transaction).order_by(Transaction.created_at.desc()).limit(100).all()
    return templates.TemplateResponse("transactions.html", {"request": request, "transactions": transactions})

@app.get("/admin/results", response_class=HTMLResponse)
def admin_results(request: Request, db=Depends(get_db)):
    results = db.query(TransactionResult).order_by(TransactionResult.created_at.desc()).limit(100).all()
    return templates.TemplateResponse("results.html", {"request": request, "results": results})


@app.get("/admin/transactions/{tx_id}", response_class=HTMLResponse)
def admin_transaction_detail(tx_id: str, request: Request, db=Depends(get_db)):
    tx = db.query(Transaction).filter_by(id=tx_id).first()
    if not tx:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return templates.TemplateResponse("transaction_detail.html", {"request": request, "tx": tx})

# Функция для создания записи аудита
def create_audit_record(db, rule_id: str, change_type: str, payload_before=None, payload_after=None, changed_by="admin"):
    from app.db.models import RuleAudit
    audit = RuleAudit(
        rule_id=rule_id,
        changed_by=changed_by,
        change_type=change_type,
        payload_before=payload_before,
        payload_after=payload_after
    )
    db.add(audit)

# Создание правила
@app.get("/admin/rules/new", response_class=HTMLResponse)
def admin_rule_new(request: Request):
    return templates.TemplateResponse("rule_form.html", {"request": request, "rule": None})

@app.post("/admin/rules/new", response_class=HTMLResponse)
def admin_rule_create(
    request: Request,
    name: str = Form(...),
    type: str = Form(...),
    params: str = Form(...),
    active: bool = Form(False),
    db=Depends(get_db)
):
    from app.db.models import Rule, RuleType
    try:
        params_dict = json.loads(params)
        rule = Rule(
            name=name,
            type=RuleType[type.upper()],
            active=active,
            params=params_dict
        )
        db.add(rule)
        db.commit()
        db.refresh(rule)
        
        # Создаем аудит
        create_audit_record(db, rule.id, "CREATE", payload_after={
            "name": name, "type": type, "active": active, "params": params_dict
        })
        db.commit()
        
        return templates.TemplateResponse("rule_form.html", {
            "request": request, "rule": rule, "message": "Rule created successfully!"
        })
    except Exception as e:
        return templates.TemplateResponse("rule_form.html", {
            "request": request, "rule": None, "message": f"Error: {str(e)}"
        })
    
# Редактирование правила
@app.get("/admin/rules/{rule_id}/edit", response_class=HTMLResponse)
def admin_rule_edit(rule_id: str, request: Request, db=Depends(get_db)):
    from app.db.models import Rule
    rule = db.query(Rule).filter_by(id=rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    return templates.TemplateResponse("rule_form.html", {"request": request, "rule": rule})

@app.post("/admin/rules/{rule_id}/edit", response_class=HTMLResponse)
def admin_rule_update(
    rule_id: str,
    request: Request,
    name: str = Form(...),
    type: str = Form(...),
    params: str = Form(...),
    active: bool = Form(False),
    db=Depends(get_db)
):
    from app.db.models import Rule, RuleType
    rule = db.query(Rule).filter_by(id=rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    
    try:
        # Сохраняем старые значения для аудита
        old_payload = {
            "name": rule.name,
            "type": rule.type.name,
            "active": rule.active,
            "params": rule.params
        }

        params_dict = json.loads(params)
        rule.name = name
        rule.type = RuleType[type.upper()]
        rule.active = active
        rule.params = params_dict
        
        new_payload = {
            "name": name,
            "type": type,
            "active": active,
            "params": params_dict
        }
        
        # Создаем аудит
        create_audit_record(db, rule.id, "UPDATE", old_payload, new_payload)
        db.commit()
        
        # Перезагружаем правила в движке
        rules_engine.reload()

        return templates.TemplateResponse("rule_form.html", {
            "request": request, "rule": rule, "message": "Rule updated successfully!"
        })
    except Exception as e:
        return templates.TemplateResponse("rule_form.html", {
            "request": request, "rule": rule, "message": f"Error: {str(e)}"
        })
    

@app.get("/admin/rules/{rule_id}/toggle")
def admin_rule_toggle(rule_id: str, db=Depends(get_db)):
    from app.db.models import Rule
    rule = db.query(Rule).filter_by(id=rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    
    old_status = rule.active
    rule.active = not rule.active
    
    create_audit_record(db, rule.id, "TOGGLE", 
                       {"active": old_status}, 
                       {"active": rule.active})
    db.commit()
    
    rules_engine.reload()
    # ✅ Перенаправляем на список правил
    return RedirectResponse("/admin/rules", status_code=303)


@app.get("/admin/rules/{rule_id}/delete")
def admin_rule_delete(rule_id: str, db=Depends(get_db)):
    from app.db.models import Rule
    rule = db.query(Rule).filter_by(id=rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    
    # Создаем аудит перед удалением
    create_audit_record(db, rule.id, "DELETE", payload_before={
        "name": rule.name,
        "type": rule.type.name,
        "active": rule.active,
        "params": rule.params
    })
    db.delete(rule)
    db.commit()
    
    rules_engine.reload()
    # ✅ Перенаправляем на список правил
    return RedirectResponse("/admin/rules", status_code=303)

@app.get("/admin/export/transactions.csv")
def export_transactions_csv(db=Depends(get_db)):
    txs = db.query(Transaction).all()
    output = StringIO()
    writer = csv.writer(output)
    
    # Заголовки
    writer.writerow([
        "id", "correlation_id", "external_id", "amount", "currency", 
        "from_account", "to_account", "type", "status", "timestamp", 
        "created_at", "final_decision", "ml_score", "triggered_rules"
    ])
    
    # Данные
    for tx in txs:
        triggered_rules = ""
        final_decision = ""
        ml_score = ""
        
        if tx.results:
            result = tx.results[0]  # Берем первый результат
            final_decision = result.final_decision or ""
            ml_score = str(result.ml_score) if result.ml_score else ""
            if result.triggered_rules:
                triggered_rules = "; ".join([r.get("rule_name", "") for r in result.triggered_rules])
        
        writer.writerow([
            tx.id, tx.correlation_id, tx.external_id or "", tx.amount, tx.currency,
            tx.from_account, tx.to_account, tx.type, tx.status.name, tx.timestamp,
            tx.created_at, final_decision, ml_score, triggered_rules
        ])
    
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]), 
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=transactions.csv"}
    )

@app.get("/admin/export/rules.csv")
def export_rules_csv(db=Depends(get_db)):
    from app.db.models import Rule
    rules = db.query(Rule).all()
    output = StringIO()
    writer = csv.writer(output)
    
    writer.writerow(["id", "name", "type", "active", "params", "created_at", "updated_at"])
    
    for rule in rules:
        writer.writerow([
            rule.id, rule.name, rule.type.name, rule.active, 
            json.dumps(rule.params), rule.created_at, rule.updated_at
        ])
    
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]), 
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=rules.csv"}
    )
