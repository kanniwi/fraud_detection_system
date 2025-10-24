# app/notifications.py
import time
import json
import smtplib
import requests
from email.mime.text import MIMEText
from loguru import logger
from redis import Redis
from tenacity import retry, stop_after_attempt, wait_fixed, retry_if_exception_type
from app.metrics import NOTIFICATIONS_SENT, NOTIFICATIONS_FAILED

# Redis для дедупликации
redis = Redis(host="localhost", port=6379, db=1)

class AlertDispatcher:
    def __init__(self, telegram_token=None, telegram_chat_id=None, webhook_url=None, email_config=None):
        """
        email_config = {
            "smtp_host": str,
            "smtp_port": int,
            "from_email": str,
            "username": str,
            "password": str
        }
        """
        self.telegram_token = telegram_token
        self.telegram_chat_id = telegram_chat_id
        self.webhook_url = webhook_url
        self.email_config = email_config

    def send(self, alert: dict):
        """
        Отправка alert на все активные каналы.
        Дедупликация по correlation_id + каналу.
        """
        corr_id = alert.get("correlation_id")
        if not corr_id:
            logger.warning("Alert missing correlation_id, cannot deduplicate")
            corr_id = str(time.time())

        channels = [
            ("telegram", self.send_telegram),
            ("webhook", self.send_webhook),
        ]
        if self.email_config:
            channels.append(("email", self.send_email))

        for name, func in channels:
            key = f"alert:{name}:{corr_id}"
            try:
                if redis.get(key):
                    logger.info(f"Skipping duplicate alert {name} for {corr_id}")
                    continue
            except Exception as e:
                logger.warning(f"Redis get failed, proceeding without dedup: {e}")

            try:
                if name == "email":
                    func(
                        alert.get("to_email"),
                        alert.get("subject", "ALERT"),
                        alert.get("body", json.dumps(alert))
                    )
                else:
                    func(alert)
                # отметка в Redis на 5 минут
                try:
                    redis.setex(key, 300, 1)
                except Exception as e:
                    logger.warning(f"Redis setex failed, dedup may not apply: {e}")
                NOTIFICATIONS_SENT.labels(channel=name).inc()
            except Exception as e:
                logger.exception(f"Failed to send alert via {name}: {e}")
                NOTIFICATIONS_FAILED.labels(channel=name).inc()

    @retry(stop=stop_after_attempt(3), wait=wait_fixed(2), retry=retry_if_exception_type(Exception))
    def send_telegram(self, alert: dict):
        if not self.telegram_token or not self.telegram_chat_id:
            logger.warning("Telegram not configured")
            return
        text = f"ALERT!\nTX: {alert.get('tx_id')}\nAmount: {alert.get('amount')}\nRules: {json.dumps(alert.get('rules'))}"
        url = f"https://api.telegram.org/bot{self.telegram_token}/sendMessage"
        resp = requests.post(url, json={"chat_id": self.telegram_chat_id, "text": text}, timeout=5)
        try:
            resp.raise_for_status()
        except Exception:
            try:
                logger.error(f"Telegram API error: {resp.status_code} {resp.text}")
            except Exception:
                pass
            raise
        logger.info(f"Telegram alert sent for {alert.get('tx_id')}")

    @retry(stop=stop_after_attempt(3), wait=wait_fixed(2), retry=retry_if_exception_type(Exception))
    def send_webhook(self, alert: dict):
        if not self.webhook_url:
            logger.warning("Webhook not configured")
            return
        resp = requests.post(self.webhook_url, json=alert, timeout=5)
        resp.raise_for_status()
        logger.info(f"Webhook alert sent for {alert.get('tx_id')}")

    @retry(stop=stop_after_attempt(3), wait=wait_fixed(2), retry=retry_if_exception_type(Exception))
    def send_email(self, to_email: str, subject: str, body: str):
        if not self.email_config or not to_email:
            logger.warning("Email not configured or missing to_email")
            return
        msg = MIMEText(body)
        msg["Subject"] = subject
        msg["From"] = self.email_config["from_email"]
        msg["To"] = to_email

        with smtplib.SMTP(self.email_config["smtp_host"], self.email_config["smtp_port"]) as smtp:
            if self.email_config.get("username"):
                smtp.starttls()
                smtp.login(self.email_config["username"], self.email_config["password"])
            smtp.sendmail(self.email_config["from_email"], [to_email], msg.as_string())
        logger.info(f"Email alert sent to {to_email}")
