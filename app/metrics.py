# app/metrics.py
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST

TX_RECEIVED = Counter("tx_received_total", "Total transactions received")
TX_PROCESSED = Counter("tx_processed_total", "Total transactions processed")
TX_ERRORS = Counter("tx_errors_total", "Total transaction processing errors")
PROCESS_TIME = Histogram("tx_process_seconds", "Time spent processing transaction")

# метрики уведомлений
NOTIFICATIONS_SENT = Counter("notifications_sent_total", "Successful alerts sent", ["channel"])
NOTIFICATIONS_FAILED = Counter("notifications_failed_total", "Failed alerts", ["channel"])

def metrics_response():
    return generate_latest(), 200, {"Content-Type": CONTENT_TYPE_LATEST}
