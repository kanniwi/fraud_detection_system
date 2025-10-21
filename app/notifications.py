# app/notifications.py
from loguru import logger

class AlertDispatcher:
    def __init__(self, telegram_token=None, telegram_chat_id=None, webhook_url=None):
        self.telegram_token = telegram_token
        self.telegram_chat_id = telegram_chat_id
        self.webhook_url = webhook_url

    def send(self, alert: dict):
        """Отправляет оповещение по всем активным каналам"""
        logger.info(f"Dispatching alert: {alert}")
        self.send_telegram(alert)
        self.send_webhook(alert)

    def send_telegram(self, alert: dict):
        logger.info(f"[TELEGRAM] To {self.telegram_chat_id}: {alert}")

    def send_webhook(self, alert: dict):
        logger.info(f"[WEBHOOK] To {self.webhook_url}: {alert}")

    def send_email(self, to_email: str, subject: str, body: str):
        logger.info(f"[EMAIL] To {to_email}: {subject}")
