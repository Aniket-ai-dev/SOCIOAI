.PHONY: setup list-models serve demo attack-impersonation attack-reviews attack-badwork verify-audit build-ui test test-e2e lint

BASE_URL ?= http://127.0.0.1:8000
TOPIC ?= Quadratic Equations for Class 10: solving by factoring and verifying roots
DB_PATH ?= data/agentnet.db

setup:
	uv sync

list-models:
	uv run python -m agentnet.cli list-models

serve:
	uv run uvicorn agentnet.dashboard.app:app --host 127.0.0.1 --port 8000

demo:
	uv run python -m agentnet.cli demo --base-url "$(BASE_URL)" --topic "$(TOPIC)"

attack-impersonation:
	uv run python -m agentnet.attacks.impersonation --base-url "$(BASE_URL)"

attack-reviews:
	uv run python -m agentnet.attacks.fake_reviews --base-url "$(BASE_URL)"

attack-badwork:
	uv run python -m agentnet.attacks.bad_work --base-url "$(BASE_URL)"

verify-audit:
	uv run python -m agentnet.audit verify --db "$(DB_PATH)"

build-ui:
	cd frontend && npm install && npm run build

test:
	uv run pytest -m "not e2e" -v

test-e2e:
	uv run pytest -m e2e -v -s

lint:
	uv run ruff check src tests
	uv run ruff format --check src tests
