COMPOSE := docker compose -f deploy/docker-compose.yml
UV := uv run --locked
FUTURE := test-lean test-int e2e chaos-test chaos-demo sandbox-test label eval-checker gate promote rollback

.PHONY: up down andy-help lean-hello lint test $(FUTURE)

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
	cd atlas && $(UV) pytest -q

test-lean: task = CX-02
test-int: task = CX-05
e2e: task = CX-07
chaos-test chaos-demo: task = CX-08
sandbox-test: task = CX-09
label eval-checker: task = CX-10
gate promote rollback: task = CX-12

$(FUTURE):
	@echo "not implemented yet ($(task))"
	@exit 1
