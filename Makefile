# ══════════════════════════════════════════════════════════════════════════════
# Sales Automation Agents — Makefile
#
# Common commands:
#   make build    build the Docker image
#   make up       start all services (builds if needed)
#   make down     stop and remove containers
#   make logs     follow API logs
#   make test     run the full test suite (pytest, no Docker needed)
#   make shell    open a bash shell inside the running api container
#   make health   ping the /health endpoint
# ══════════════════════════════════════════════════════════════════════════════

.PHONY: build up down restart logs logs-db test test-v shell health clean fmt lint

# ── Docker ────────────────────────────────────────────────────────────────────

build:                          ## Build the api Docker image
	docker compose build

up:                             ## Start all services in the background
	docker compose up --build -d
	@echo "API running at http://localhost:8000"
	@echo "Docs at    http://localhost:8000/docs"

up-fg:                          ## Start all services in the foreground (shows logs)
	docker compose up --build

down:                           ## Stop and remove all containers
	docker compose down

restart:                        ## Restart the api service only
	docker compose restart api

pull-model:                     ## Pull the default Ollama model (llama3.1)
	docker compose exec ollama ollama pull llama3.1

pull-model-fast:                ## Pull a smaller/faster model (mistral ~4 GB)
	docker compose exec ollama ollama pull mistral

pull-model-tiny:                ## Pull the smallest model (phi3:mini ~2.3 GB)
	docker compose exec ollama ollama pull phi3:mini

list-models:                    ## List models pulled into Ollama
	docker compose exec ollama ollama list

ollama-shell:                   ## Open a shell inside the Ollama container
	docker compose exec ollama bash

logs:                           ## Follow api logs (Ctrl-C to stop)
	docker compose logs -f api

logs-db:                        ## Follow chromadb logs
	docker compose logs -f chromadb

shell:                          ## Open a bash shell inside the running api container
	docker compose exec api bash

health:                         ## Ping the /health endpoint
	curl -s http://localhost:8000/health | python3 -m json.tool

clean:                          ## Remove stopped containers, unused images and volumes
	docker compose down -v --remove-orphans
	docker image prune -f

# ── Local Development (no Docker) ─────────────────────────────────────────────

dev:                            ## Start dev server locally with hot reload
	uvicorn api.main:app --reload --host 0.0.0.0 --port 8000

# ── Tests ─────────────────────────────────────────────────────────────────────

test:                           ## Run full test suite
	CHECKPOINT_ENABLED=false pytest tests/ -x -q

test-v:                         ## Run tests with verbose output
	CHECKPOINT_ENABLED=false pytest tests/ -v

test-phase3:
	CHECKPOINT_ENABLED=false pytest tests/test_agents.py -v

test-phase4:
	CHECKPOINT_ENABLED=false pytest tests/test_phase4.py -v

test-phase5:
	CHECKPOINT_ENABLED=false pytest tests/test_phase5.py -v

test-phase6:
	pytest tests/test_phase6.py -v

test-cov:                       ## Run tests with coverage report
	CHECKPOINT_ENABLED=false pytest tests/ --cov=. --cov-report=term-missing -q

# ── Code Quality ──────────────────────────────────────────────────────────────

fmt:                            ## Format code with ruff
	ruff format .

lint:                           ## Lint with ruff
	ruff check .

# ── GCP Deployment ───────────────────────────────────────────────────────────

GCP_PROJECT ?= sales-agents-prod
GCP_REGION  ?= us-central1
GCP_REPO    ?= sales-agents

gcp-setup:                      ## Provision all GCP infrastructure (run once)
	bash gcp/setup.sh

gcp-auth:                       ## Configure Docker to push to Artifact Registry
	gcloud auth configure-docker $(GCP_REGION)-docker.pkg.dev

gcp-build:                      ## Build + push API image to Artifact Registry
	docker build --target runtime \
		-t $(GCP_REGION)-docker.pkg.dev/$(GCP_PROJECT)/$(GCP_REPO)/api:latest . && \
	docker push $(GCP_REGION)-docker.pkg.dev/$(GCP_PROJECT)/$(GCP_REPO)/api:latest

gcp-build-frontend:             ## Build + push frontend image
	docker build \
		-t $(GCP_REGION)-docker.pkg.dev/$(GCP_PROJECT)/$(GCP_REPO)/frontend:latest ./frontend && \
	docker push $(GCP_REGION)-docker.pkg.dev/$(GCP_PROJECT)/$(GCP_REPO)/frontend:latest

gcp-deploy:                     ## Deploy API to Cloud Run
	gcloud run deploy sales-agents-api \
		--image=$(GCP_REGION)-docker.pkg.dev/$(GCP_PROJECT)/$(GCP_REPO)/api:latest \
		--region=$(GCP_REGION) --platform=managed --quiet

gcp-deploy-frontend:            ## Deploy frontend to Cloud Run
	gcloud run deploy sales-agents-frontend \
		--image=$(GCP_REGION)-docker.pkg.dev/$(GCP_PROJECT)/$(GCP_REPO)/frontend:latest \
		--region=$(GCP_REGION) --platform=managed --quiet

gcp-migrate:                    ## Run Alembic migrations against Cloud SQL
	alembic -c db/alembic.ini upgrade head

gcp-logs:                       ## Tail Cloud Run API logs
	gcloud run services logs tail sales-agents-api --region=$(GCP_REGION)

gcp-health:                     ## Check deployed API health
	curl -s $$(gcloud run services describe sales-agents-api \
		--region=$(GCP_REGION) --format='value(status.url)')/health | python3 -m json.tool

gcp-set-secret:                 ## Set a secret: make gcp-set-secret NAME=OPENAI_API_KEY
	@echo "Enter value for $(NAME) (Ctrl-D to finish):"; \
	gcloud secrets versions add $(NAME) --data-file=-

# ── Help ─────────────────────────────────────────────────────────────────────

help:                           ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2}'

.DEFAULT_GOAL := help
