# app/main.py
import uuid
import os
import json
import csv
from io import StringIO
from typing import Optional

from fastapi import FastAPI, HTTPException, Depends, Request, Form, UploadFile, File
from fastapi.responses import RedirectResponse, HTMLResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from redis import Redis
from rq import Queue

from app.db.db import get_db
from app.db.models import Transaction as TxModel, Transaction, TransactionResult
from app.schemas import TransactionIn, TransactionOut
from app.rules_engine import engine as rules_engine

# logger/metrics/middleware (предполагаются в проекте)
from app.logger import logger  # global logger (loguru configured as JSON)
from app.middleware import CorrelationIdMiddleware  # middleware that binds logger on request.state
from app.metrics import TX_RECEIVED, metrics_response, cleanup_metrics

templates = Jinja2Templates(directory="app/templates")

app = FastAPI(title="Fraud Detection API")
# register middleware (creates request.state.correlation_id and request.state.logger)
app.add_middleware(CorrelationIdMiddleware)

# Startup event: очистка старых метрик
@app.on_event("startup")
def startup_event():
    """Очищаем старые файлы метрик при старте приложения"""
    cleanup_metrics()
    logger.info("✅ Application started, metrics cleaned")

# Redis / RQ (env override supported)
redis = Redis(host=os.getenv("REDIS_HOST", "localhost"), port=int(os.getenv("REDIS_PORT", "6379")))
queue = Queue("transactions", connection=redis)


def gen_corr() -> str:
    return str(uuid.uuid4())


@app.get("/", response_class=HTMLResponse)
def index(request: Request, db=Depends(get_db)):
    """Главная страница с навигацией и статистикой"""
    from app.db.models import Rule, Transaction, TransactionResult
    
    # Собираем статистику
    total_rules = db.query(Rule).filter(Rule.active == True).count()
    total_transactions = db.query(Transaction).count()
    total_alerts = db.query(TransactionResult).filter(TransactionResult.final_decision == "ALERT").count()
    
    alert_rate = 0
    if total_transactions > 0:
        alert_rate = round((total_alerts / total_transactions) * 100, 1)
    
    stats = {
        "total_rules": total_rules,
        "total_transactions": total_transactions,
        "total_alerts": total_alerts,
        "alert_rate": alert_rate
    }
    
    return templates.TemplateResponse("index.html", {
        "request": request,
        "stats": stats
    })


@app.post("/transactions", response_model=TransactionOut, status_code=202)
def create_transaction(payload: TransactionIn, request: Request, db=Depends(get_db)):
    """
    Accept transaction, persist immediately, enqueue for async processing.
    - idempotency via external_id (if present)
    - correlation_id flows through logs and queue
    """
    log = getattr(request.state, "logger", logger)

    # metric: received
    TX_RECEIVED.inc()

    # idempotency: external_id uniqueness
    if getattr(payload, "external_id", None):
        try:
            existing = db.execute(select(TxModel).where(TxModel.external_id == payload.external_id)).scalar_one_or_none()
            if existing:
                log.info({"event": "duplicate_external_id", "external_id": payload.external_id})
                raise HTTPException(status_code=409, detail="Duplicate external_id")
        except AttributeError:
            # model may not yet include external_id column (temporary); log and continue
            log.warning({"event": "external_id_missing_in_model"})

    corr = request.headers.get("X-Correlation-ID") or gen_corr()

    # create DB record
    tx = TxModel(
        correlation_id=corr,
        external_id=getattr(payload, "external_id", None),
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

    # enqueue: worker will receive (tx_id, correlation_id)
    job = queue.enqueue("app.tasks.process_transaction", tx.id, corr, job_timeout=300)

    log.info({"event": "ingested", "correlation_id": corr, "tx_id": tx.id, "job_id": job.id})
    return {"transaction_id": tx.id, "correlation_id": corr, "job_id": job.id}


@app.get("/metrics", response_class=HTMLResponse)
def metrics_dashboard(request: Request):
    """Дашборд с визуализацией метрик через Grafana"""
    return templates.TemplateResponse("metrics_dashboard.html", {"request": request})


@app.get("/metrics/prometheus")
def metrics_prometheus():
    """Raw Prometheus метрики для scraping"""
    return metrics_response()


@app.post("/admin/rules/reload")
def reload_rules(request: Request):
    log = getattr(request.state, "logger", logger)
    rules_engine.reload()
    log.info({"event": "rules_reloaded", "count": len(rules_engine.rules)})
    return {"status": "reloaded", "count": len(rules_engine.rules)}


@app.get("/admin/rules", response_class=HTMLResponse)
def admin_rules(request: Request, db=Depends(get_db)):
    log = getattr(request.state, "logger", logger)
    from app.db.models import Rule
    rules = db.query(Rule).order_by(Rule.created_at.desc()).all()
    log.debug({"event": "admin_rules_view", "count": len(rules)})
    return templates.TemplateResponse("rules_list.html", {"request": request, "rules": rules})


@app.get("/admin/transactions", response_class=HTMLResponse)
def admin_transactions(request: Request, db=Depends(get_db)):
    txs = db.query(Transaction).order_by(Transaction.created_at.desc()).limit(100).all()
    return templates.TemplateResponse("transactions.html", {"request": request, "transactions": txs})


@app.get("/admin/results", response_class=HTMLResponse)
def admin_results(request: Request, db=Depends(get_db)):
    results = db.query(TransactionResult).order_by(TransactionResult.processed_at.desc()).limit(100).all()
    return templates.TemplateResponse("results.html", {"request": request, "results": results})


@app.get("/admin/transactions/{tx_id}", response_class=HTMLResponse)
def admin_transaction_detail(tx_id: str, request: Request, db=Depends(get_db)):
    tx = db.query(Transaction).filter_by(id=tx_id).first()
    if not tx:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return templates.TemplateResponse("transaction_detail.html", {"request": request, "tx": tx})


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
    log = getattr(request.state, "logger", logger)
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

        # audit
        create_audit_record(db, rule.id, "CREATE", payload_after={
            "name": name, "type": type, "active": active, "params": params_dict
        })
        db.commit()

        # ✅ Автоматически перезагружаем правила после создания
        rules_engine.reload()

        log.info({"event": "rule_created", "rule_id": rule.id, "name": rule.name})
        return templates.TemplateResponse("rule_form.html", {
            "request": request, "rule": rule, "message": "Rule created successfully!"
        })
    except Exception as e:
        log.exception({"event": "rule_create_error", "error": str(e)})
        return templates.TemplateResponse("rule_form.html", {
            "request": request, "rule": None, "message": f"Error: {str(e)}"
        })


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
    log = getattr(request.state, "logger", logger)
    from app.db.models import Rule, RuleType
    rule = db.query(Rule).filter_by(id=rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")

    try:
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

        create_audit_record(db, rule.id, "UPDATE", old_payload, new_payload)
        db.commit()

        # ✅ Автоматически перезагружаем правила после обновления
        rules_engine.reload()
        
        log.info({"event": "rule_updated", "rule_id": rule.id})

        return templates.TemplateResponse("rule_form.html", {
            "request": request, "rule": rule, "message": "Rule updated successfully!"
        })
    except Exception as e:
        log.exception({"event": "rule_update_error", "rule_id": rule_id, "error": str(e)})
        return templates.TemplateResponse("rule_form.html", {
            "request": request, "rule": rule, "message": f"Error: {str(e)}"
        })


@app.get("/admin/rules/{rule_id}/edit", response_class=HTMLResponse)
def admin_rule_edit(rule_id: str, request: Request, db=Depends(get_db)):
    from app.db.models import Rule
    rule = db.query(Rule).filter_by(id=rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    return templates.TemplateResponse("rule_form.html", {"request": request, "rule": rule})



@app.get("/admin/rules/{rule_id}/toggle")
def admin_rule_toggle(rule_id: str, request: Request, db=Depends(get_db)):
    log = getattr(request.state, "logger", logger)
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
    log.info({"event": "rule_toggled", "rule_id": rule.id, "new_active": rule.active})
    return RedirectResponse("/admin/rules", status_code=303)


@app.get("/admin/rules/{rule_id}/delete")
def admin_rule_delete(rule_id: str, request: Request, db=Depends(get_db)):
    log = getattr(request.state, "logger", logger)
    from app.db.models import Rule
    rule = db.query(Rule).filter_by(id=rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")

    create_audit_record(db, rule.id, "DELETE", payload_before={
        "name": rule.name,
        "type": rule.type.name,
        "active": rule.active,
        "params": rule.params
    })
    db.delete(rule)
    db.commit()

    rules_engine.reload()
    log.info({"event": "rule_deleted", "rule_id": rule.id})
    return RedirectResponse("/admin/rules", status_code=303)


@app.get("/admin/export/transactions.csv")
def export_transactions_csv(request: Request, db=Depends(get_db)):
    log = getattr(request.state, "logger", logger)
    txs = db.query(Transaction).all()
    output = StringIO()
    writer = csv.writer(output)

    # headers
    writer.writerow([
        "id", "correlation_id", "external_id", "amount", "currency",
        "from_account", "to_account", "type", "status", "timestamp",
        "created_at", "final_decision", "ml_score", "triggered_rules"
    ])

    for tx in txs:
        triggered_rules = ""
        final_decision = ""
        ml_score = ""

        if tx.results:
            result = tx.results[0]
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
    log.info({"event": "export_transactions", "count": len(txs)})
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=transactions.csv"}
    )


@app.get("/admin/export/rules.csv")
def export_rules_csv(request: Request, db=Depends(get_db)):
    log = getattr(request.state, "logger", logger)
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
    log.info({"event": "export_rules", "count": len(rules)})
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=rules.csv"}
    )

@app.get("/admin/models/upload", response_class=HTMLResponse)
def admin_model_upload_form(request: Request):
    """Страница для загрузки ML-модели"""
    return templates.TemplateResponse("model_upload.html", {"request": request, "message": None})

@app.post("/admin/models/upload", response_class=HTMLResponse)
async def upload_ml_model(
    request: Request,
    file: UploadFile = File(...),
    version: str = Form(...),
    db=Depends(get_db)
):
    log = getattr(request.state, "logger", logger)
    
    try:
        # Валидация файла
        if not file.filename:
            return templates.TemplateResponse("model_upload.html", {
                "request": request,
                "message": "❌ Error: No file selected"
            })
        
        if not file.filename.endswith('.pkl'):
            return templates.TemplateResponse("model_upload.html", {
                "request": request,
                "message": "❌ Error: Only .pkl files are allowed"
            })
        
        # Валидация версии
        if not version or not version.replace('.', '').isdigit():
            return templates.TemplateResponse("model_upload.html", {
                "request": request,
                "message": "❌ Error: Invalid version format (expected: 1.0, 2.1, etc.)"
            })
        
        # Сохраняем файл
        file_path = f"app/static/fraud_model_v{version}.pkl"
        
        # Создаем директорию если не существует
        os.makedirs("app/static", exist_ok=True)
        
        # Читаем и сохраняем файл
        content = await file.read()
        if len(content) == 0:
            return templates.TemplateResponse("model_upload.html", {
                "request": request,
                "message": "❌ Error: Uploaded file is empty"
            })
        
        with open(file_path, "wb") as f:
            f.write(content)
        
        # Очищаем кеш моделей
        from app.rules_engine import MLRule
        MLRule._model_cache.clear()
        
        # Перезагружаем правила
        rules_engine.reload()
        
        log.info({
            "event": "ml_model_uploaded", 
            "version": version, 
            "path": file_path,
            "size_bytes": len(content)
        })
        
        return templates.TemplateResponse("model_upload.html", {
            "request": request,
            "message": f"✅ Model v{version} uploaded successfully! ({len(content)} bytes). Rules reloaded."
        })
    
    except Exception as e:
        log.exception({"event": "ml_model_upload_error", "error": str(e)})
        return templates.TemplateResponse("model_upload.html", {
            "request": request,
            "message": f"❌ Error: {str(e)}"
        })
    
@app.get("/admin/rules/list/json")
def list_rules_json(db=Depends(get_db)):
    """Возвращает список активных правил для использования в UI"""
    from app.db.models import Rule, RuleType
    rules = db.query(Rule).filter(Rule.active == True, Rule.type != RuleType.COMPOSITE).all()
    return {
        "rules": [
            {
                "id": r.id,
                "name": r.name,
                "type": r.type.name
            }
            for r in rules
        ]
    }