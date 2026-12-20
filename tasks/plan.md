# Implementation Plan: CloudForge AI domain

Source spec: `docs/BUILD_PROMPT_AI.md` (draft, awaiting approval)

## Overview

Add AI system design to CloudForge as a second project domain. A user describes a use case; the
app proposes a design graph of models, retrieval, agents, guardrails and evals, then reviews,
estimates and generates a starter project. Everything that is not domain-specific is reused.

## Architecture decisions

- Second domain in the same app, in a new `apps/api/cloudforge/ai/` package and
  `packages/catalog/ai/` folder. Cloud code is not edited except where a project's domain has to
  be read (store, project API, web shell).
- A separate AI IR model, not new kinds in the cloud IR. Cloud requirements, placement and edge
  fields (zones, ports, protocols) do not fit AI designs.
- The catalog loader's field machinery (`FieldSpec`, props and usage models) is reused; the
  kind entry gets an AI variant because the per-cloud mapping differs.
- Quality figures are never computed. Latency and context are budgets from sourced figures.
- The curriculum is referenced by link and title; no lesson text is stored.

## Dependency order

```
projects.domain ─┬─ AI IR models ── AI validate/ops ─┬─ engines ── review rules ── agent tools
                 │                                   └─ generators ── pipeline
AI catalog loader ┘                                  
web: domain on create ── AI palette ── panels
```

## Task list

Tasks are in `tasks/todo.md`. Phase A0 is broken into tasks; later phases are listed with their
done-when check and are broken down when reached, as the cloud build did.

## Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Model ids, prices and limits change often | High | Model table rows with source and checked date, entered through the review queue; freshness test like NFR-09 |
| No published latency figures for most models | Medium | Path result is "unknown" until the user or the lab supplies a figure |
| Shared code changes break the cloud domain | High | ANFR-06: full cloud suite after every task; cloud modules are imported, not edited |
| Scope is as large as the cloud build | High | Open decision 2 can remove generation; each phase ships something usable |
| Store schema change for `domain` | Medium | Default `cloud` for existing rows; migration plus SQLite path; rehearsal task already exists |
| Generated starter code gives false confidence | Medium | Prompts marked as starters; pipeline proves wiring against a stub, and the README says so |

## Open questions

See section 14 of the spec. Work does not start until 1 to 3 are answered.

## Found while planning (not fixed)

- The main checkout at `cloudai/` has no commits and holds only a few stray test files; the
  built app is in `.claude/worktrees/phase-0` on branch `phase-0`.
- That worktree's `.git` file holds a Windows path, so plain `git` fails there from WSL. It
  works with `GIT_DIR=<repo>/.git/worktrees/phase-0 GIT_WORK_TREE=<worktree>`.
