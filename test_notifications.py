#!/usr/bin/env python3
"""
Скрипт для тестирования уведомлений - создает ALERT транзакцию
"""
import requests
import time
from datetime import datetime, timezone

API_URL = "http://localhost:8000"

def send_alert_transaction():
    """Отправить транзакцию которая точно вызовет ALERT"""
    # Большая транзакция - триггер THRESHOLD правила
    payload = {
        "amount": 500000,  # Очень большая сумма - точно вызовет алерт
        "currency": "EUR",
        "from_account": "SUSPICIOUS_ACC_999",
        "to_account": "ACC_888",
        "type": "transfer",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }
    
    try:
        print("🚨 Отправка подозрительной транзакции...")
        print(f"   Сумма: {payload['amount']} {payload['currency']}")
        print(f"   От: {payload['from_account']}")
        print(f"   К: {payload['to_account']}")
        
        response = requests.post(f"{API_URL}/transactions", json=payload, timeout=5)
        if response.status_code in [200, 202]:
            result = response.json()
            print(f"\n✅ Транзакция отправлена!")
            print(f"   ID: {result.get('transaction_id')}")
            print(f"   Job ID: {result.get('job_id')}")
            return result.get('transaction_id')
        else:
            print(f"Ошибка: {response.status_code} - {response.text}")
            return None
    except Exception as e:
        print(f"Исключение: {e}")
        return None

def check_transaction_result(tx_id):
    """Проверить результат обработки транзакции"""
    try:
        response = requests.get(f"{API_URL}/admin/transactions/{tx_id}", timeout=5)
        if response.status_code == 200:
            return True
        return False
    except:
        return False

def main():
    print("=" * 70)
    print("Тест системы уведомлений Fraud Detection")
    print("=" * 70)
    
    # Проверка API
    print("\nПроверка API...")
    try:
        response = requests.get(f"{API_URL}/", timeout=5)
        if response.status_code == 200:
            print("API доступен")
        else:
            print(f"API код: {response.status_code}")
    except Exception as e:
        print(f"API недоступен: {e}")
        return
    
    # Отправка подозрительной транзакции
    print("\n Создание ALERT транзакции...")
    tx_id = send_alert_transaction()
    
    if not tx_id:
        print("Не удалось создать транзакцию")
        return
    
    # Ожидание обработки
    print("\nОжидание обработки worker'ом...")
    print("   Подождите 10 секунд...")
    for i in range(10, 0, -1):
        print(f"   {i}...", end='\r')
        time.sleep(1)
    print("   Готово!     ")
    
    # Проверка логов worker
    print("\n Проверьте логи worker:")
    print("   docker-compose logs --tail=50 worker")
    
    print("\nПроверьте результаты:")
    print(f"   Транзакция: {API_URL}/admin/transactions/{tx_id}")
    print(f"   Результаты: {API_URL}/admin/results")
    
    # Инструкции по проверке
    print("\n" + "=" * 70)
    print(" Проверка уведомлений:")
    print("=" * 70)
    print("1. Telegram: проверьте чат с ботом")
    print("2. Email: проверьте почту")
    print("3. Логи worker: docker-compose logs worker | findstr notification")
    print()
    print(" Если уведомления не пришли:")
    print("   - Проверьте переменные в .env файле:")
    print("     TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID")
    print("     SMTP_HOST, SMTP_USERNAME, SMTP_PASSWORD, etc.")
    print("   - Проверьте логи worker на ошибки")
    print("=" * 70)

if __name__ == "__main__":
    main()
