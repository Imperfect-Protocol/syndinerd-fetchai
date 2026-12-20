ROOT := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))

.PHONY: help clean build deploy run_tests run watch_logs

.DEFAULT_GOAL := help

help:
	@echo "Targets:"
	@echo "  make clean         - remove dist/ and wasmer-bundle/"
	@echo "  make build         - assemble dist/ (Agentverse) from fetch-agent/"
	@echo "  make deploy        - build, then avctl hosting deploy from dist/"
	@echo "  make build-wasmer  - assemble wasmer-bundle/ (Wasmer Edge)"
	@echo "  make deploy-wasmer - build-wasmer, then wasmer deploy"
	@echo "  make run_tests  - run fetch-agent smoke tests"
	@echo "  make run        - run the local agent (python agent.py)"
	@echo "  make watch_logs - follow the hosted agent's logs on Agentverse"

clean:
	rm -rf $(ROOT)dist $(ROOT)wasmer-bundle

build:
	$(ROOT)build-agent.sh

build-wasmer:
	$(ROOT)build-wasmer.sh


deploy: build
	cd $(ROOT)dist && avctl hosting deploy

deploy-wasmer: build-wasmer
	cd $(ROOT)wasmer-bundle && wasmer deploy --non-interactive --publish-package

run_tests:
	$(ROOT)agent.sh smoke

run:
	$(ROOT)agent.sh run

watch_logs:
	cd $(ROOT)dist && avctl hosting logs -f
