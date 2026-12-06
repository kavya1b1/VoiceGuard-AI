.PHONY: run test seed reset-dev-db benchmark build up down

PYTHON ?= .venv/bin/python
PYTEST ?= .venv/bin/pytest

run:
	@echo "Starting VoiceGuard AI local dev (SQLite + Eager Worker + Vite)..."
	DATABASE_URL=sqlite:///./voiceguard.db CELERY_TASK_ALWAYS_EAGER=true $(PYTHON) scripts/seed.py
	DATABASE_URL=sqlite:///./voiceguard.db CELERY_TASK_ALWAYS_EAGER=true $(PYTHON) -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000 &
	npm --prefix frontend run dev

test:
	$(PYTEST) -v

reset-dev-db:
	rm -f voiceguard.db voiceguard.db-wal voiceguard.db-shm

seed:
	DATABASE_URL=sqlite:///./voiceguard.db CELERY_TASK_ALWAYS_EAGER=true $(PYTHON) scripts/seed.py

benchmark:
	$(PYTHON) scripts/benchmark.py

up:
	docker compose up --build

down:
	docker compose down -v
