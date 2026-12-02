PY ?= python

.PHONY: dev test lint schemas db-test sandbox-build golden snapshots evals
dev test lint schemas db-test sandbox-build golden snapshots evals:
	$(PY) tasks.py $@
