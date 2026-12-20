# Tasks: CloudForge AI domain

Spec: `docs/BUILD_PROMPT_AI.md`. Plan: `tasks/plan.md`. Tests first for every task.
Every task also runs `python tasks.py test` and `python tasks.py lint` (ANFR-06).

## Checkpoint: before any code
- [x] Owner answers open decisions 1 to 3 in the spec (2026-12-20: one app, generation in
      scope, new model task allowed; DECISIONS.md rows 209, 215 and 213)
- [x] Spec approved

## Phases

- [x] A0 Skeleton: AI IR, catalog loader, graph validation, project domain, schemas.
      The domain is stored in the project document, so no migration (decision 209).
- [x] A1 Canvas: `/ai/<id>` editor with palette, canvas, inspector, undo and redo
- [x] A2 Catalog and engines: cost, context, latency, availability on four lenses
- [x] A3 Review and patterns: 55 rules with fixes, eight patterns
- [x] A4 Agent: `ai_architect_turn`, offline evals 23/23
- [x] A5 Generate and validate: starter project, sandbox pipeline, export job
- [x] A6 Lenses: golden designs price and generate on four lenses
- [x] A7 Priorities, library, learning path, blueprint
- [x] A8 Hosting and lab evidence
- [x] A9 Hardening: every AFR and ANFR has a test or a sign-off record

## Still to do (cannot run in this session)

- [ ] Build the sandbox image and run `sandbox/ai_pipeline.sh` on the three golden AI designs
      (Docker); includes gitleaks and the Archify diagram step
- [ ] Web tests under the project's Vitest, `next build` and Playwright (CI)
- [ ] Live AI evals with credentials; sign off ANFR-04, ANFR-05, ANFR-06 (`docs/signoff.yaml`)
- [ ] `python tasks.py db-test` against Supabase for AI projects
- [ ] Owner review
