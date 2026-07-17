.DEFAULT_GOAL := help
COMPOSE := docker compose
LIMIT ?= 20

.PHONY: help up down down-v build restart-worker stop-worker kill-worker ps \
        logs logs-worker logs-source logs-stats stats errors \
        venv-source venv-worker test test-source test-worker clean

help: ## Show this command palette
	@echo ""
	@echo "Data ingestion pipeline — available commands:"
	@echo ""
	@awk 'BEGIN {FS = ":.*##"} /^[a-zA-Z_-]+:.*##/ { printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2 }' $(MAKEFILE_LIST)
	@echo ""

## --- run the stack -----------------------------------------------------

up: ## Build (if needed) and start the full stack in the background
	$(COMPOSE) up --build -d

down: ## Stop the stack, keep the Postgres volume
	$(COMPOSE) down

down-v: ## Stop the stack and wipe the Postgres volume (fresh dataset next time)
	$(COMPOSE) down -v

build: ## Rebuild all images without starting anything
	$(COMPOSE) build

ps: ## Show container status
	$(COMPOSE) ps

restart-worker: ## Rebuild and restart just etl-worker (e.g. after a code change)
	$(COMPOSE) up -d --build etl-worker

stop-worker: ## Gracefully stop etl-worker (SIGTERM) — exercises clean shutdown
	$(COMPOSE) stop etl-worker

kill-worker: ## Force-kill etl-worker (SIGKILL) — exercises crash/resume
	$(COMPOSE) kill -s SIGKILL etl-worker

## --- observe -------------------------------------------------------------

logs: ## Tail logs for every service
	$(COMPOSE) logs -f

logs-worker: ## Tail etl-worker logs
	$(COMPOSE) logs -f etl-worker

logs-source: ## Tail source-api logs
	$(COMPOSE) logs -f source-api

logs-stats: ## Tail stats-api logs
	$(COMPOSE) logs -f stats-api

stats: ## Query GET /stats on stats-api
	curl -s http://localhost:8001/stats | python3 -m json.tool

errors: ## Query GET /errors on stats-api (make errors LIMIT=50)
	curl -s "http://localhost:8001/errors?limit=$(LIMIT)" | python3 -m json.tool

## --- tests (run outside docker, against local venvs) ----------------------

venv-source: ## Create/refresh the source-api virtualenv
	cd source-api && python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt

venv-worker: ## Create/refresh the etl-worker virtualenv
	cd etl-worker && python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt

test-source: venv-source ## Run source-api's test suite
	cd source-api && .venv/bin/pytest -q

test-worker: venv-worker ## Run etl-worker's test suite
	cd etl-worker && .venv/bin/pytest -q

test: test-source test-worker ## Run every service's test suite

## --- cleanup ---------------------------------------------------------------

clean: ## Remove local venvs and caches (does not touch docker volumes)
	rm -rf source-api/.venv etl-worker/.venv
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .pytest_cache -exec rm -rf {} + 2>/dev/null || true
