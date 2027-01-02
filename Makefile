COMPOSE := docker compose -f deploy/docker-compose.yml
UV := uv run --locked
FUTURE := test-int e2e chaos-test chaos-demo sandbox-test label eval-checker gate promote rollback

.PHONY: up down andy-help lean-hello lint test test-lean $(FUTURE)

up:
	$(COMPOSE) up --build --wait

down:
	$(COMPOSE) --profile lean down

andy-help:
	$(COMPOSE) run --rm --build andy andy --help

lean-hello:
	$(COMPOSE) run --rm --build lean lake env lean Hello.lean
	@echo "Lean OK"

lint:
	cd atlas && $(UV) ruff check . && $(UV) ruff format --check .

test:
	cd atlas && $(UV) --extra lean-checker --extra formalizer pytest -q

test-lean:
	$(COMPOSE) run --rm --build -T \
		-v "$(CURDIR)/contracts/lean_check.cases.json:/tmp/cases.json:ro" \
		-v "$(CURDIR)/contracts/lean_check.commands.lean:/tmp/commands.lean:ro" \
		-v "$(CURDIR)/atlas/lean_checker/tests/run_cases.py:/tmp/run_cases.py:ro" \
		-v "$(CURDIR)/atlas/__init__.py:/tmp/client/atlas/__init__.py:ro" \
		-v "$(CURDIR)/atlas/common:/tmp/client/atlas/common:ro" \
		-v "$(CURDIR)/atlas/formalizer:/tmp/client/atlas/formalizer:ro" \
		-v "$(CURDIR)/atlas/prompts/formalizer:/tmp/client/atlas/prompts/formalizer:ro" \
		-v "$(CURDIR)/contracts/lean_check.schema.json:/tmp/client/contracts/lean_check.schema.json:ro" \
		lean sh -ec 'python -u /tmp/run_cases.py && cd /tmp/client && python -m atlas.formalizer.tests.run_lemma'

test-int: task = CX-05
e2e: task = CX-07
chaos-test chaos-demo: task = CX-08
sandbox-test: task = CX-09
label eval-checker: task = CX-10
gate promote rollback: task = CX-12

$(FUTURE):
	@echo "not implemented yet ($(task))"
	@exit 1
