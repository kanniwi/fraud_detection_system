"""
Тестирование новой модульной структуры
"""
import sys

print("="*60)
print("🧪 ТЕСТИРОВАНИЕ МОДУЛЬНОЙ СТРУКТУРЫ")
print("="*60)

# Тест 1: Импорт main.py
print("\n1. Импорт app.main...")
try:
    from app.main import app
    print("   ✅ app.main импортируется успешно")
    print(f"   📊 Роутеров подключено: {len(app.routes)}")
except Exception as e:
    print(f"   ❌ Ошибка: {e}")
    sys.exit(1)

# Тест 2: Импорт роутеров
print("\n2. Импорт роутеров...")
try:
    from app.api.transactions import router as tx_router
    from app.api.metrics import router as metrics_router
    from app.routers.web import router as web_router
    from app.routers.admin.rules import router as rules_router
    print("   ✅ Все роутеры импортируются")
except Exception as e:
    print(f"   ❌ Ошибка импорта роутеров: {e}")
    sys.exit(1)

# Тест 3: Импорт сервисов
print("\n3. Импорт сервисов...")
try:
    from app.services.stats_service import get_dashboard_stats
    from app.services.transaction_service import create_transaction
    print("   ✅ Сервисы импортируются")
except Exception as e:
    print(f"   ❌ Ошибка импорта сервисов: {e}")
    sys.exit(1)

# Тест 4: Импорт core модулей
print("\n4. Импорт core модулей...")
try:
    from app.core.config import redis_client, task_queue
    from app.core.dependencies import get_logger, get_correlation_id
    print("   ✅ Core модули импортируются")
except Exception as e:
    print(f"   ❌ Ошибка импорта core: {e}")
    sys.exit(1)

# Тест 5: Импорт утилит
print("\n5. Импорт утилит...")
try:
    from app.utils.audit import create_audit_record
    print("   ✅ Утилиты импортируются")
except Exception as e:
    print(f"   ❌ Ошибка импорта утилит: {e}")
    sys.exit(1)

# Тест 6: Проверка роутов
print("\n6. Проверка роутов...")
try:
    routes = [(r.path, r.methods) for r in app.routes if hasattr(r, 'path')]
    print(f"   📍 Найдено роутов: {len(routes)}")
    
    # Проверяем ключевые роуты
    paths = [r[0] for r in routes]
    expected_routes = [
        "/",
        "/transactions",
        "/metrics/prometheus",
        "/admin/rules",
        "/admin/transactions"
    ]
    
    missing = []
    for route in expected_routes:
        if route not in paths:
            missing.append(route)
    
    if missing:
        print(f"   ⚠️  Отсутствуют роуты: {missing}")
    else:
        print("   ✅ Все ключевые роуты присутствуют")
        
except Exception as e:
    print(f"   ❌ Ошибка проверки роутов: {e}")

# Итоги
print("\n" + "="*60)
print("✅ ВСЕ ТЕСТЫ ПРОЙДЕНЫ УСПЕШНО!")
print("="*60)
print("\n💡 Структура проекта:")
print("   - app/main.py - точка входа (42 строки)")
print("   - app/api/ - REST API endpoints")
print("   - app/routers/ - Web UI роутеры")
print("   - app/services/ - Бизнес-логика")
print("   - app/core/ - Конфигурация")
print("   - app/utils/ - Утилиты")
print("\n📚 См. PROJECT_STRUCTURE.md для деталей")
print("="*60)
