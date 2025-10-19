def send_webhook(payload: dict, url: str):
    print(f"Webhook sent to {url}: {payload}")

def send_telegram(bot_token: str, chat_id: str, message: str):
    print(f"Telegram message to {chat_id}: {message}")

def send_email(to_email: str, subject: str, body: str):
    print(f"Email sent to {to_email}: {subject}\n{body}")
# пока заглушки