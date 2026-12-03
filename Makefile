PY ?= python

.PHONY: dev test lint schemas db-test sandbox-build golden lab-test snapshots evals supabase-start supabase-stop supabase-test dev-supabase
dev test lint schemas db-test sandbox-build golden lab-test snapshots evals supabase-start supabase-stop supabase-test dev-supabase:
	$(PY) tasks.py $@
