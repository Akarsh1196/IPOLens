# Handy commands. Run `make help` to list them.
PY = .venv/bin/python
.PHONY: help setup setup-embeddings run mcp mcp-config demo test lint eval eval-llm eval-real check-secrets audit docker

help:
	@grep -E '^[a-z-]+:.*##' Makefile | sed 's/:.*##/ -  /'

setup: ## create venv, install deps, create .env from template
	python3 -m venv .venv
	$(PY) -m pip install --upgrade pip
	$(PY) -m pip install -e ".[dev]"
	@test -f .env || cp .env.example .env
	@echo "Setup done. Run: make demo && make run"

setup-embeddings: ## OPTIONAL: install real semantic embeddings (large download)
	$(PY) -m pip install -e ".[embeddings]"
	$(PY) -c "from sentence_transformers import CrossEncoder; CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2')"

run: ## start the web app on http://127.0.0.1:8000
	$(PY) -m app.main

mcp: ## start the MCP server (stdio) for Claude Desktop
	$(PY) -m app.mcp_server.server

mcp-config: ## print the Claude Desktop config snippet for this machine
	$(PY) -m app.mcp_server.config_snippet

demo: ## load the FAKE demo company (no key needed)
	$(PY) -m sample_data.load_demo

test: ## run unit tests
	$(PY) -m pytest -q

lint: ## ruff lint + format check
	$(PY) -m ruff check . && $(PY) -m ruff format --check .

eval: ## deterministic evals (no LLM, no cost)
	$(PY) -m evals.run --suite all

eval-llm: ## also run LLM evals (costs money; asks to confirm)
	$(PY) -m evals.run --suite all --with-llm --max-cost 1.00

eval-real: ## evals on YOUR filings with YOUR questions (evals/datasets/real/qa.csv)
	$(PY) -m evals.run --suite all --with-llm --app-data --max-cost 1.00 -v

check-secrets: ## scan the repo for leaked secrets
	@git check-ignore -q .env && echo ".env is git-ignored: OK" || (echo "WARNING: .env is NOT ignored" && exit 1)
	$(PY) -m detect_secrets scan --all-files --exclude-files '(\.venv|\.git|data|\.pytest_cache|\.ruff_cache)/' | $(PY) -c "import json,sys; d=json.load(sys.stdin); r=d['results']; print('potential secrets:', sum(len(v) for v in r.values())); [print(' ', f) for f in r]; sys.exit(1 if r else 0)"

audit: ## check dependencies for known vulnerabilities
	$(PY) -m pip_audit

docker: ## build the Docker image
	docker build -t ipolens .
