PY ?= python

.PHONY: dev test lint schemas db-test sandbox-build golden evals
dev test lint schemas db-test sandbox-build golden evals:
	$(PY) tasks.py $@
