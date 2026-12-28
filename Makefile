.PHONY: install install-all lint format typecheck test eval eval-live hygiene tf-validate web cli check

install:
	uv sync --extra dev

install-all:
	uv sync --all-extras

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff check --fix .
	uv run ruff format .

typecheck:
	uv run mypy

test:
	uv run pytest -m "not live" --cov=math_mystery_agent --cov-report=term-missing

eval:
	uv run starlight-eval --min-pass-rate 1.0

eval-live:
	uv run adk eval math_mystery_agent evals/starlight_mystery.evalset.json \
		--config_file_path evals/test_config.json \
		--print_detailed_results

hygiene:
	uv run python scripts/check_repo_hygiene.py

tf-validate:
	terraform -chdir=terraform fmt -check -recursive
	terraform -chdir=terraform init -backend=false -input=false
	terraform -chdir=terraform validate

web:
	mkdir -p data
	uv run adk web --port 8000 --session_service_uri sqlite+aiosqlite:///./data/starlight_sessions.db .

cli:
	uv run starlight-mystery

check: lint typecheck test eval hygiene tf-validate
