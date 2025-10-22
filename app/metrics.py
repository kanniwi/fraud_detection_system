# app/metrics.py
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
from fastapi import Response

TX_RECEIVED = Counter("transactions_received_total", "Total received tx")
TX_PROCESSED = Counter("transactions_processed_total", "Total processed tx")
PROCESS_TIME = Histogram("transaction_processing_seconds", "Processing time seconds")

def metrics_response():
    data = generate_latest()
    return Response(data, media_type=CONTENT_TYPE_LATEST)
