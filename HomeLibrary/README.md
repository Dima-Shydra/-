# Home Library Inventory Service

Сервис учёта домашней библиотеки на Python 3.12+, FastAPI и SQLAlchemy 2.0 с послойной архитектурой, асинхронным импортом из Open Library, идемпотентной выдачей книг, ответами в формате RFC 9457 (application/problem+json) и CLI на typer.

## Архитектура

- src/home_library/domain/ — доменные модели (Book, Author, Loan, User), статусы, бизнес-исключения и правила идемпотентности.
- src/home_library/sources/ — асинхронный клиент Open Library с повторными попытками и backoff.
- src/home_library/services/ — сценарии работы библиотеки (LibraryService) и протоколы репозиториев/источников.
- src/home_library/storage/ — асинхронные модели SQLAlchemy 2.0, таблицы связей many-to-many, репозитории и seed-наполнение (210 записей).
- src/home_library/api/ — приложение FastAPI, схемы запросов/ответов, обработчики RFC 9457 и correlation/request ID.
- src/home_library/cli.py и src/home_library/main.py — точки входа для CLI и ASGI-сервера.

## Быстрый старт

1. Активируйте виртуальное окружение и установите зависимости: .venv\Scripts\Activate.ps1 и pip install -e .[dev] aiosqlite
2. Примените миграции Alembic и заполните тестовые данные: python -m alembic upgrade head и python -m home_library.cli init-db
3. Запустите API-сервер: python -m uvicorn home_library.main:app --reload --host 127.0.0.1 --port 8000

## Проверки и тесты

Запуск проверок: ruff check ., ruff format --check ., mypy src tests, pytest -v tests