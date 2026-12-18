# env
VENV := .venv
VENV_ACTIVATE := $(VENV)/bin/activate
VENV_SENTINEL := $(VENV)/.sentinel
VENV_PIP := $(VENV)/bin/pip $(PIP_EXTRA_OPTS)
VENV_AWS := $(VENV)/bin/aws
VENV_PRECOMMIT := $(VENV)/bin/pre-commit
VENV_PYTEST := $(VENV)/bin/pytest

STAGE ?= debug
PORT := 5003
HOST := 0.0.0.0
QUART_ENV := $(STAGE)
QUART_APP := webapp.app

DK_NAME ?= shopasource-psql
DB_PASS ?= admin
DB_USER ?= admin
DB_PORT ?= 5432
DB_NAME ?= shopasource
DB_DOMAIN ?= localhost
# Keep in step with the postgres service image in .github/workflows/ci.yml.
PG_IMAGE ?= postgres:17

SAVE_TO_DB ?= 1
SEARCH_KEYWORD ?= wallet

# Without this pip tries to build the newest cryptography (pulled in via Scrapy,
# pyOpenSSL and mcp) from Rust source on older macOS releases that have no wheel for
# it, which fails without Rust + OpenSSL headers; with it, pip uses the newest wheel.
PIP_INSTALL_OPTS ?= --only-binary cryptography
# Quart>=0.23 needs Python 3.13+ (runtime.txt pins 3.13), and the system python3 is
# often older, so prefer an explicit 3.13 - including one uv manages but hasn't put on
# PATH - before falling back to anything newer.
PYTHON ?= $(firstword $(shell command -v python3.13 2>/dev/null) $(shell uv python find 3.13 2>/dev/null) $(foreach v,15 14,$(shell command -v python3.$(v) 2>/dev/null)) python3)

# mcp 2.x needs Python 3.10+, newer than the system python3 on some machines, so it
# gets its own venv instead of sharing $(VENV).
MCP_VENV := mcp/.venv
MCP_VENV_SENTINEL := $(MCP_VENV)/.sentinel
MCP_PYTHON ?= $(PYTHON)
SHOPASOURCE_URL ?= http://localhost:$(PORT)
SHOPASOURCE_API_KEY ?=
# "user" makes the server show up in every Claude Code session, not just ones opened
# in this directory (Claude Code's default "local" scope).
MCP_SCOPE ?= user


.PHONY: ensure_git_clean
ensure_git_clean:
	@echo This target requires a clean git state, please stash or commit your changes if this fails on the next line
	test -z "$$(git status --porcelain)"


.PHONY: ensure_no_venv
ensure_no_venv:
ifdef VIRTUAL_ENV
	$(error Please deactivate your current virtual env)
endif


.PHONY: $(VENV)
$(VENV):
	$(MAKE) $(VENV_SENTINEL)


$(VENV_SENTINEL): requirements.txt .pre-commit-config.yaml
	$(MAKE) ensure_no_venv
	@$(PYTHON) -c 'import sys; sys.exit(sys.version_info < (3, 13))' || \
		{ echo "shopasource needs Python 3.13+; $(PYTHON) is too old. Pass PYTHON=/path/to/python3.13"; exit 1; }
	rm -rf $(VENV)
	$(PYTHON) -m venv $(VENV)
	$(VENV_PIP) install --upgrade pip wheel
	$(VENV_PIP) install $(PIP_INSTALL_OPTS) -r requirements.txt
	$(VENV_PRECOMMIT) install
	touch $(VENV_SENTINEL)


.PHONY: pre-commit
pre-commit: $(VENV_SENTINEL)
	$(VENV_PRECOMMIT) run -a


# configs/debug.json is gitignored (it tends to collect real API keys), so a fresh
# clone starts from the committed, secret-free template.
configs/debug.json:
	cp configs/debug.json.template $@


.PHONY: run
run: $(if $(filter debug,$(STAGE)),configs/debug.json)
	. $(VENV_ACTIVATE) ;\
	QUART_ENV=$(QUART_ENV) \
	QUART_APP=$(QUART_APP) \
	ENV_CONFIGURATION=$(STAGE) \
	SKIP_SENTRY=1 \
	STAGE=$(STAGE) \
	DB_USER=$(DB_USER) \
	DB_PASS=$(DB_PASS) \
	DB_PORT=$(DB_PORT) \
	DB_NAME=$(DB_NAME) \
	DB_DOMAIN=$(DB_DOMAIN) \
	SAVE_TO_DB=$(SAVE_TO_DB) \
	hypercorn --reload -b $(HOST):$(PORT) webapp.app:app


.PHONY: run_db
run_db:
	docker run --name $(DK_NAME) \
    -e POSTGRES_PASSWORD=$(DB_PASS) \
    -e POSTGRES_USER=$(DB_USER) \
    -e POSTGRES_DB=$(DB_NAME) \
    -p $(DB_PORT):5432 \
    -d $(PG_IMAGE)

.PHONY: stop_db
stop_db:
	docker stop $(DK_NAME)

.PHONY: clean_db
clean_db: stop_db
	docker rm $(DK_NAME)


.PHONY: load_db
load_db:
	psql postgresql://$(DB_USER):$(DB_PASS)@localhost:$(DB_PORT)/$(DB_NAME)


.PHONY: run_spider
run_spider:
	. $(VENV_ACTIVATE) ;\
	SAVE_TO_DB=0 \
	ENV_CONFIGURATION=$(STAGE) \
	SKIP_SENTRY=1 \
	STAGE=$(STAGE) \
	DB_USER=$(DB_USER) \
	DB_PASS=$(DB_PASS) \
	DB_PORT=$(DB_PORT) \
	DB_NAME=$(DB_NAME) \
	DB_DOMAIN=$(DB_DOMAIN) \
	$(VENV)/bin/scrapy crawl $(SPIDER) -a search_keyword=$(SEARCH_KEYWORD) -o json_shop_results/$(SPIDER)_RESULTS.json


.PHONY: docker_build
docker_build: docker_build
	docker build -t shopasource . \

.PHONY: run_docker
run_docker: docker_build
	docker run -it --net=host \
	  -e QUART_ENV=$(QUART_ENV) \
		-e QUART_APP=$(QUART_APP) \
		-e ENV_CONFIGURATION=$(STAGE) \
		-e SKIP_SENTRY=1 \
		-e STAGE=$(STAGE) \
		-e DB_USER=$(DB_USER) \
		-e DB_PASS=$(DB_PASS) \
		-e DB_PORT=$(DB_PORT) \
		-e DB_NAME=$(DB_NAME) \
		-e DB_DOMAIN=$(DB_DOMAIN) \
		-e SAVE_TO_DB=$(SAVE_TO_DB) \
		-p $(PORT):$(PORT) \
		shopasource


clean:
	rm -rf $(VENV)
	docker rm $(DK_NAME)
	docker image prune -f
	docker container prune


.PHONY: generate_key
generate_key: $(VENV)
	. $(VENV_ACTIVATE) ;\
	python -c 'from support import generate_key; print(generate_key())'


$(MCP_VENV_SENTINEL): mcp/requirements.txt
	@$(MCP_PYTHON) -c 'import sys; sys.exit(sys.version_info < (3, 10))' || \
		{ echo "mcp needs Python 3.10+; $(MCP_PYTHON) is too old. Pass MCP_PYTHON=/path/to/python3.1x"; exit 1; }
	rm -rf $(MCP_VENV)
	$(MCP_PYTHON) -m venv $(MCP_VENV)
	$(MCP_VENV)/bin/pip install --upgrade pip
	$(MCP_VENV)/bin/pip install $(PIP_INSTALL_OPTS) -r mcp/requirements.txt pytest pytest-asyncio
	touch $(MCP_VENV_SENTINEL)


.PHONY: mcp_venv
mcp_venv: $(MCP_VENV_SENTINEL)


# Speaks MCP over stdin/stdout, so this is mostly for piping to a client by hand;
# use mcp_inspect to poke at it interactively.
.PHONY: run_mcp
run_mcp: $(MCP_VENV_SENTINEL)
	SHOPASOURCE_URL=$(SHOPASOURCE_URL) \
	SHOPASOURCE_API_KEY=$(SHOPASOURCE_API_KEY) \
	$(MCP_VENV)/bin/python mcp/server.py


.PHONY: mcp_inspect
mcp_inspect: $(MCP_VENV_SENTINEL)
	npx -y @modelcontextprotocol/inspector \
		-e SHOPASOURCE_URL=$(SHOPASOURCE_URL) \
		-e SHOPASOURCE_API_KEY=$(SHOPASOURCE_API_KEY) \
		$(CURDIR)/$(MCP_VENV)/bin/python $(CURDIR)/mcp/server.py


.PHONY: test_mcp
test_mcp: $(MCP_VENV_SENTINEL)
	$(MCP_VENV)/bin/pytest -q tests/test_mcp_server.py


.PHONY: add_mcp_claude
add_mcp_claude: $(MCP_VENV_SENTINEL)
	claude mcp add -s $(MCP_SCOPE) shopasource \
		-e SHOPASOURCE_URL=$(SHOPASOURCE_URL) \
		$(if $(SHOPASOURCE_API_KEY),-e SHOPASOURCE_API_KEY=$(SHOPASOURCE_API_KEY)) \
		-- $(CURDIR)/$(MCP_VENV)/bin/python $(CURDIR)/mcp/server.py
