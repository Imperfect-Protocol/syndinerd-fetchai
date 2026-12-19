ROOT := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))

.PHONY: help clean build deploy run_tests run watch_logs

.DEFAULT_GOAL := help

help:
	@echo "Targets:"
	@echo "  make clean      - remove dist/"
	@echo "  make build      - assemble dist/ from fetch-agent/ (build-agent.sh) + wasmer.toml/app.yaml"
	@echo "  make deploy     - build, then avctl hosting deploy from dist/"
	@echo "  make run_tests  - run fetch-agent smoke tests"
	@echo "  make run        - run the local agent (python agent.py)"
	@echo "  make watch_logs - follow the hosted agent's logs on Agentverse"

clean:
	rm -rf $(ROOT)dist

build:
	$(ROOT)build-agent.sh
	cp $(ROOT)wasmer.toml $(ROOT)app.yaml $(ROOT)dist/

deploy: build
	cd $(ROOT)dist && avctl hosting deploy

run_tests:
	$(ROOT)agent.sh smoke

run:
	$(ROOT)agent.sh run

watch_logs:
	cd $(ROOT)dist && avctl hosting logs -f
