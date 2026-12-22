# NOCA: common tasks. Everything uses tools that ship with macOS.
PY      ?= /usr/bin/python3
CONSOLE := noca-console

.PHONY: help test lint check replay eval app install demo

help:            ## Show this list
	@grep -E '^[a-z]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-8s %s\n", $$1, $$2}'

test:            ## Run the Python test suite
	cd $(CONSOLE) && $(PY) -m unittest discover -s tests -t . -v

lint:            ## Syntax-check Python, JavaScript and Swift
	$(PY) -m compileall -q $(CONSOLE)/noca_console $(CONSOLE)/tests
	mkdir -p build && swiftc -swift-version 5 -o build/jscheck tools/jscheck.swift && build/jscheck $(CONSOLE)/web/app.js
	swiftc -swift-version 5 -target $$(uname -m)-apple-macos13.0 -typecheck noca-app/NOCA.swift

replay:          ## Check the eval scorer offline, on made-up replies
	$(PY) $(CONSOLE)/evals/offline_replay.py

check: lint test replay ## Everything CI runs

app:             ## Build NOCA.app into noca-app/build without installing it
	NO_INSTALL=1 noca-app/build.sh

install:         ## Install the service, login item and app on this Mac
	scripts/install.sh

demo:            ## Try the interface with canned data on http://127.0.0.1:8766
	OPENAI_API_KEY= NOCA_CONFIG_DIR=$$(mktemp -d) NOCA_DATA_DIR=$$(mktemp -d) $(PY) $(CONSOLE)/server.py --demo --port 8766

eval:            ## Score live answers from the real model (uses your OpenAI key, about 2 min)
	$(PY) $(CONSOLE)/evals/conversation.py
