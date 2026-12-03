# CloudForge

The full brief is docs/BUILD_PROMPT.md. Read the section for the phase you are on
before writing code. Requirement ids (FR-xx, NFR-xx) are in section 19.

## Layout
apps/web        Next.js + TypeScript (canvas, chat, reports)
apps/api        FastAPI, Python 3.12 (IR service, engines, agent, jobs)
apps/workers    price sync, research worker
packages/catalog  kinds, templates, recipes, rules, profiles, patterns (versioned together)
sandbox/        toolchain image
prompts/        versioned prompt files
config/llm.yaml the only place model settings live
evals/          datasets and graders

## Commands
make dev | make test | make lint | make evals | make golden | make sandbox-build

## Rules
- One phase at a time. Do not start the next phase until its done-when check passes.
- Tests first for engines, generators and validators.
- The model never produces prices, SLA figures, HCL or YAML. Engines and templates do.
- No model call outside the tasks in config/llm.yaml. Every call goes through LLMClient (the
  anthropic SDK, or llm/compat.py for NVIDIA and other OpenAI-compatible endpoints).
- Use Decimal for money. Every figure needs a source id.
- No secrets in code, tests, fixtures or prompts.
- Any change under prompts/, tool schemas or config/llm.yaml must run make evals.
- Any change under packages/catalog must run make golden and bump the catalog version.
- Record choices in DECISIONS.md and tool versions in VERSIONS.md.
- Each commit names the requirement ids it covers.
- Ask before adding a dependency, a new service or a new model task.

## Done means
Lint, types, unit tests, golden tests and evals pass in CI, and docs are updated.
