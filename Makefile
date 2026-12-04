PY ?= python

.PHONY: dev test lint schemas db-test db-rehearsal trace sandbox-build golden lab-test journey converge snapshots evals infracost purge supabase-start supabase-stop supabase-test dev-supabase
dev test lint schemas db-test db-rehearsal trace sandbox-build golden lab-test journey converge snapshots evals infracost purge supabase-start supabase-stop supabase-test dev-supabase:
	$(PY) tasks.py $@
