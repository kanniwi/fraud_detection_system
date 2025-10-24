# app/metrics.py
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
from fastapi import Response

# Метрики
TX_RECEIVED = Counter("transactions_received_total", "Total received transactions")
TX_PROCESSED = Counter("transactions_processed_total", "Total processed transactions")
TX_ERRORS = Counter("transactions_errors_total", "Total transaction processing errors")
PROCESS_TIME = Histogram("transaction_processing_seconds", "Transaction processing time seconds")

def metrics_response():
    data = generate_latest()
    return Response(data, media_type=CONTENT_TYPE_LATEST)
