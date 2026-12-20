# CloudForge AI — Build Brief

20 Dec 2026 · draft for approval · companion to `docs/BUILD_PROMPT.md`

## 1. What this adds

CloudForge turns a guided interview into a reviewed cloud design, an estimate and a generated
project. This brief adds the same journey for AI systems: the user describes a use case, and the
app proposes an AI system design (models, retrieval, agents, guardrails, evals), reviews it,
estimates it and generates a starter project.

It is a second design domain inside the same app, not a second app. Projects, sign-in, version
history, chat, canvas, review panel, priorities, library, blueprint, export, MCP server and the
eval harness are reused. A project is either a `cloud` design or an `ai` design.

The topic map comes from the open curriculum
[AI Engineering from Scratch](https://github.com/rohitg00/ai-engineering-from-scratch) (MIT,
Rohit Ghumare): 20 phases, 542 lessons. Its phases 11 to 18 (LLM engineering, multimodal, tools
and protocols, agents, autonomous systems, multi-agent, production, safety) define what the
catalog covers. Its phase 19 capstones define the reference patterns. Phases 0 to 10 (maths,
classical ML, training models from scratch) are learning material only; this product designs
systems that use models, and it does not design model training beyond a fine-tuning job.

Three corrections are built in, matching section 1 of the cloud brief. Do not undo them.

1. **Cost is a list-price estimate.** Token and GPU prices come from stored, sourced rows.
   Usage (requests, tokens per request, cache hit rate) is an assumption the user can see and
   change. The app shows the estimate, the assumptions and a low to high range.
2. **Quality is measured, never predicted.** The app does not state an accuracy, a hallucination
   rate or a benchmark score for a design. It generates the eval plan and harness that measure
   them, and it accepts results back as evidence. Latency is a budget computed from stated
   figures, and it is "unknown" when a figure has no source.
3. **The LLM designs; deterministic code generates.** The model edits a typed graph through
   tools. It never states a model price, context window, rate limit or SLA from memory, and it
   never writes the generated project's code.

## 2. Product definition

User journey, parallel to the cloud one:

1. **Priorities.** Rank up to three of: quality, safety, privacy, cost, latency, simplicity.
2. **Interview.** The architect agent asks about the use case (section 5) and stops when it can
   design.
3. **Proposal.** A design graph with decisions, alternatives and trade-offs.
4. **Canvas.** Same editor, with the AI palette. Chat and canvas edit the same graph.
5. **Hosting lens.** Switch between direct provider API, AWS, Azure and Google Cloud. Each lens
   shows that platform's services and models, monthly cost, composite SLA and findings. A compare
   view puts them side by side.
6. **Review.** Findings by lens: quality, safety, privacy, reliability, cost, operations. Each
   has a one-click fix.
7. **Generate.** A starter project for the chosen lens: pipeline wiring, config, prompt files,
   guardrail config, eval harness, local lab.
8. **Validate.** The generated project passes the pipeline in section 9 before export.
9. **Export.** Zip or GitHub push, with the blueprint, cost report and a learning path of
   curriculum lessons for the components in the design.

Non-goals for v1:

- No model training from scratch and no GPU cluster design. Fine-tuning is one component.
- No calls to the user's model accounts and no stored provider keys. The user runs the project.
- No generated prompts presented as finished. Prompt files are structured starters marked for
  the user to complete and evaluate.
- No claim that a design is safe, compliant or accurate. The app reports which checks passed.
- No image, video or music generation designs. Voice and document vision are in scope.

## 3. Architecture

One typed graph, the AI IR, is the source of truth for an AI project. It sits beside the
Architecture IR and shares its version store.

| Layer | Reused as is | New |
|---|---|---|
| Web | Shell, canvas, chat, inspector, compare, library, export | AI palette and node views, context and latency panels |
| API | Auth, projects, versions, `ir/ops` pattern, rate limits, audit | `cloudforge/ai/` package: models, validate, ops, engines, rules, generate |
| Agent | `LLMClient`, graph loop, guard, history | One tool set and one prompt for the AI architect |
| Catalog | Loader, schemas, version file, research review queue | `packages/catalog/ai/`: kinds, models, patterns, rules, profiles, library, curriculum index |
| Sandbox | Image, non-root, no network | Python lint, type and test steps for the generated project |

Rules:

- `projects.domain` is `cloud` or `ai`, set at creation, never changed.
- The two IRs do not share node kinds. A cloud design stays valid without knowing about AI.
- An AI design can link to one cloud design that hosts it (section 11). The link is a project
  id, not shared nodes.
- Catalog version stays one number for both domains.

## 4. AI IR

Same shape as the Architecture IR: project, requirements, placement, nodes, edges, decisions.

```json
{
  "schema_version": "1.0",
  "domain": "ai",
  "project": {"name": "support-assistant", "environment": "prod", "owner": "team-x"},
  "requirements": {
    "use_case": "question_answering",
    "interaction": "chat",
    "modalities": ["text"],
    "autonomy": "answer_only",
    "requests_per_day": 20000,
    "peak_requests_per_second": 5,
    "corpus_documents": 40000,
    "corpus_refresh": "daily",
    "latency_first_token_ms_p95": 1500,
    "latency_total_ms_p95": 8000,
    "quality_metric": "answer_faithfulness",
    "quality_target": 0.9,
    "availability_target_pct": 99.9,
    "data_classification": "confidential",
    "personal_data": true,
    "data_residency": "AU",
    "compliance": ["privacy_act_au"],
    "budget_monthly_usd": 4000,
    "team_ai_maturity": "small_team",
    "priorities": ["quality_first", "privacy_first"]
  },
  "placement": {"hosting": "cloud_platform", "primary_region": "au_east", "fallback_region": null},
  "nodes": [
    {"id": "answer", "kind": "chat_model", "name": "Answer model",
     "props": {"tier": "balanced", "max_output_tokens": 800, "streaming": true},
     "usage": {"input_tokens_per_request": 6000, "output_tokens_per_request": 400,
               "cached_input_share": 0.6},
     "overrides": {"direct": {}, "aws": {}, "azure": {}, "gcp": {}}}
  ],
  "edges": [
    {"from": "retriever", "to": "answer", "carries": "context", "tokens_per_request": 4000}
  ],
  "decisions": []
}
```

Rules:

- `kind` must exist in the AI catalog. Each kind has typed props and usage with defaults and
  bounds, loaded the same way as cloud kinds.
- `chat_model.props.tier` is neutral: `fast`, `balanced` or `strongest`. The lens maps a tier to
  a model id from the model table. `overrides` can pin an exact id.
- `user` is the reserved edge source, the way `internet` is in the cloud IR.
- Edges say what they carry: `request`, `context`, `tool_call`, `documents`, `audio`, `events`.
  `tokens_per_request` on an edge feeds the context and cost engines.
- `usage` holds every assumption the engines need. Nothing about usage is hidden in code.
- The validator rejects unknown kinds, dangling edges, a tool with no agent or workflow calling
  it, a retriever with no index, and an action tool reachable when `autonomy` is `answer_only`.

## 5. The AI architect agent

Same loop, guard and limits as the cloud architect; a different prompt, questionnaire and tool
set. It needs one new model task, `ai_architect_turn`, with the same settings as
`architect_turn` (approval needed under the repo rule on new model tasks).

Questionnaire, at most three questions per turn, a default with each:

1. **Use case.** What the system does, for whom, and what a good result looks like.
2. **Interaction.** Chat, single request, batch, voice, or background agent.
3. **Knowledge.** Does it need private or current information; where it lives, how big, how
   often it changes.
4. **Actions.** Does it only answer, or does it act; which systems; who approves.
5. **Quality.** How a right answer is judged, what a wrong one costs, who can label examples.
6. **Scale and latency.** Requests per day, peak rate, time to first token, total time.
7. **Data and privacy.** Classification, personal data, residency, retention, what may leave the
   organisation.
8. **Safety and compliance.** Abuse and injection exposure, audience, frameworks in scope
   (Privacy Act, EU AI Act, ISO 42001, SOC 2).
9. **Operations and cost.** Team skill, hosted API versus self-hosting, budget.

Tools: the cloud set with AI names — `ir_set_requirements`, `ir_set_placement`, `ir_add_node`,
`ir_update_node`, `ir_remove_node`, `ir_connect`, `ir_disconnect`, `ir_record_decision`,
`ir_apply_pattern`, `engine_get_review`, `engine_get_cost`, `engine_get_latency`,
`engine_get_context_budget`, `engine_compare_lenses`, `catalog_search`.

Hard rules in the prompt:

- Start with the simplest design that can meet the target: one model call, then retrieval, then
  a fixed workflow, and an agent only when the model must choose its own steps. Record why each
  step up was needed.
- Quote only numbers returned by tools. Never name a model's price, window or score from memory.
- Every design that reaches "ready" has an eval suite with a dataset source and a metric.
- Any tool that changes something outside the system sits behind a human approval node unless
  the user sets `autonomy` to `act_autonomously`, and that choice is recorded as a decision.
- Untrusted content (documents, web pages, tool results) never flows into a model that can call
  action tools without a guardrail on the path. Refuse and explain if asked to remove it.
- No personal data to a model endpoint outside the residency setting.

## 6. Component catalog

27 kinds are listed for v1. The curriculum column says where the topic is taught; lesson links go in the
catalog file, not here.

| Group | Kind | What it is | Curriculum |
|---|---|---|---|
| interface | `api_endpoint` | Request entry for apps and services | P11, P17 |
| interface | `chat_interface` | Streaming chat entry | P11 |
| interface | `voice_gateway` | Real-time audio in and out, turn-taking | P6, P14 |
| model | `chat_model` | Text or multimodal generation, by tier | P11 |
| model | `embedding_model` | Vectors for retrieval | P5, P11 |
| model | `reranker` | Re-scores retrieved passages | P11 |
| model | `speech_to_text` | Transcription | P6 |
| model | `text_to_speech` | Synthesis | P6 |
| model | `fine_tune_job` | Adapter or full fine-tune of an open or hosted model | P10, P11 |
| model | `self_hosted_inference` | Open-weights model on the user's GPUs | P17 |
| knowledge | `document_source` | Where content comes from | P11 |
| knowledge | `ingestion_pipeline` | Parse, chunk, embed, index | P5, P11 |
| knowledge | `vector_index` | Dense retrieval store | P11 |
| knowledge | `keyword_index` | Lexical (BM25) retrieval store | P5 |
| knowledge | `retriever` | Query rewrite, hybrid merge, filters | P11 |
| knowledge | `memory_store` | Conversation and long-term memory | P14 |
| agent | `workflow` | Fixed steps: chain, route, parallel, evaluate | P14 |
| agent | `agent_loop` | Model-directed tool use with limits | P14 |
| agent | `tool` | One function the model can call; read or action | P13 |
| agent | `mcp_server` | Tools and resources over MCP | P13 |
| agent | `human_approval` | Propose, then commit after a person agrees | P15 |
| agent | `code_sandbox` | Isolated execution for generated code | P14, P15 |
| safety | `input_guardrail` | Injection, abuse and scope checks; PII redaction | P11, P18 |
| safety | `output_guardrail` | Grounding, policy and leak checks | P11, P18 |
| platform | `ai_gateway` | Routing, fallback, rate limits, keys, caching | P17 |
| quality | `eval_suite` | Dataset, graders, thresholds, CI gate | P11, P14 |
| operations | `tracing` | Per-call traces, tokens, cost, feedback | P13, P17 |

`chat_interface` and `api_endpoint` merge into one kind with a `streaming` prop if Phase A0
shows no rule needs to tell them apart, which leaves 26.

Each kind file has props, usage, allowed connections, per-lens mapping (service, docs URL, SLA
key, generator template) and its curriculum lessons. Service and model names per lens are
verified against the provider's current documentation when the entry is written, as in the
cloud catalog. They are not listed here because they were not checked for this draft.

**Model table.** `packages/catalog/ai/models/<lens>.yaml`: model id, tier, context window, max
output, modalities, tool and structured-output support, regions, prices per million tokens
(input, output, cache write, cache read, batch), source URL and checked date. Rows enter through
the research worker's review queue with a quoted source sentence and a human approval. Cloud
lenses read token prices from the three price feeds the cloud pricing engine already syncs,
where the feed carries them.

## 7. Engines

All deterministic, all computed from the IR.

**Cost.** Per node: requests × tokens × price, with cached and batch shares priced at their own
rates; embedding tokens for ingestion and for queries; index storage and queries; speech minutes;
GPU hours for self-hosted inference and fine-tuning. Decimal, 730 hours a month, three figures
where commitments exist, a 0.5x to 2x usage range, and every line linked to its price row. A
missing price fails loudly as "price unavailable". Also reports cost per request and per 1,000
requests, because that is the number an AI team budgets with.

**Context budget.** For each model node, add system prompt, tool definitions, retrieved context,
history and expected output, and compare with the model's window and output limit from the
model table. Reports headroom and the largest contributor.

**Latency budget.** Walk each request path. Each hop contributes a stated figure: model time to
first token and tokens per second, retrieval time, guardrail time. Figures come from provider
documentation, from the user, or from lab evidence, each stored with its source. A hop with no
figure makes the path "unknown". The result is compared with the latency targets and labelled a
budget, not a measurement.

**Availability.** The existing engine and SLA table, extended with model endpoint SLA rows. A
fallback model on a different provider or region counts as a parallel path; a second model on
the same endpoint does not.

**Review rules.** About 40 to start, same engine and YAML format as the cloud rules.

| Lens | Example rules |
|---|---|
| Quality | No eval suite; eval suite has no dataset source; retrieval with no reranker while the quality target is high; agent loop where a fixed workflow fits; no feedback capture |
| Safety | Untrusted content reaches a model with action tools and no guardrail; action tool with no approval; agent loop with no step or spend limit; public entry with no input guardrail; generated code runs outside a sandbox |
| Privacy | Personal data sent outside the residency region; no redaction before a third-party model; traces store prompt bodies with personal data and no retention; training on customer data not recorded as a decision |
| Reliability | One model endpoint and no fallback; no timeout or retry policy; context budget exceeded; latency target not met or unknown; index refresh slower than the stated freshness |
| Cost | Over budget; strongest tier used where the fast tier is routed nowhere; no prompt caching on a large static prefix; batch-suitable work priced at interactive rates |
| Operations | No tracing; prompts not versioned; no gateway with more than one provider; no rollback path for a prompt or model change |

Each rule cites the curriculum lesson and a primary source, and none claims compliance.

## 8. Reference patterns

Eight, stored as IR fragments like the cloud patterns. The first seven come from the
curriculum's capstone list:

1. Grounded question answering over documents (RAG chatbot).
2. Document extraction and question answering with vision.
3. Tool-using assistant with approvals (support or operations).
4. Coding agent on a repository, sandboxed.
5. Real-time voice assistant.
6. Batch classification and routing pipeline.
7. Fine-tuned small model behind a gateway with a larger fallback.
8. Agent team workspace: a lead agent and specialist agents sharing a message board and a
   folder, with approval before acting on the computer. Informed by the shape of OpenBot
   (https://github.com/openbot-hub/openbot), credited as a design reference; its licence is
   noncommercial, so no code or text is taken from it.

Golden designs used through the build: patterns 1, 3 and 6.

## 9. Generation and validation

The generator renders a Python project from fixed templates. The model writes none of it.

```
app/
  README.md            how to configure, run, evaluate; assumptions; cost and budgets
  pyproject.toml       pinned dependencies
  config/models.yaml   the only place model ids and settings live
  prompts/             versioned starter files, each marked TODO for the owner
  src/<name>/          pipeline wiring per node: clients, retrieval, tools, guardrails
  evals/               dataset format, graders, thresholds, runner, CI gate
  guardrails/          rule files for input and output checks
  lab/                 docker compose: index store, stub model server, tracing
  tests/               wiring tests that run against the stub model
  .github/workflows/   lint, types, tests, offline evals
```

Rules: provider SDKs called directly behind one client class; no secrets in files; every
generated file carries its IR node id; tool schemas are strict; limits (steps, spend, timeout)
come from node props, never constants.

Pipeline, each failure shown against its node: IR validation → review rules → render → ruff and
mypy → pytest against the stub model → offline eval run completes → compose and schema checks →
Gitleaks → blueprint diagrams. Export stays disabled until all pass.

## 10. Priorities, library and learning path

Profiles: `quality_first`, `safety_first`, `privacy_first`, `cost_first`, `latency_first`,
`simplicity_first`. Same YAML format and ranking rules as the cloud profiles; a profile never
lowers a hard rule from section 5.

Library: 30 entries to start, in original wording, each with the problem, when not to use it,
cost and complexity impact, the IR change it applies and links to its curriculum lesson and a
primary source. Groups: retrieval, prompting and context, workflows and agents, tools and
protocols, evaluation, safety, serving and cost.

Learning path: `packages/catalog/ai/curriculum.yaml` holds phase, lesson number, title and URL
for the lessons the catalog references. For any design, the app lists the lessons behind its
components in curriculum order. Lesson text is linked, never copied. The repo is credited in
the library, the blueprint and the README.

## 11. Hosting hand-off, lab and blueprint

- **Hosting.** On a cloud lens, "Design the hosting" creates a linked cloud project from a
  pattern sized by the AI design's usage (compute for the app, database with a vector extension
  or the lens's managed index, secrets, observability). Terraform comes from the existing
  generators.
- **Lab.** `lab/` runs the wiring locally with a stub model server, or a local open-weights
  model if the user has one. Eval results and measured latency can be pasted back and attached
  as evidence, using the existing lab evidence feature.
- **Blueprint.** The ten sections of the cloud blueprint, with the eval plan, context budget and
  safety model in place of the SLA and network sections. Diagrams through Archify.

## 12. Requirements

| Id | Requirement | Section |
|---|---|---|
| AFR-01 | A project is created as a cloud or an AI design | 3 |
| AFR-02 | AI IR validates, versions, undoes and diffs like the cloud IR | 4 |
| AFR-03 | Architect runs the nine-part use-case interview and proposes a design | 5 |
| AFR-04 | Canvas edits AI designs with the AI palette | 2, 6 |
| AFR-05 | Cost per month and per request, with range, assumptions and sources | 7 |
| AFR-06 | Context budget per model node | 7 |
| AFR-07 | Latency budget per request path, "unknown" when unsourced | 7 |
| AFR-08 | Review findings in six lenses with one-click fixes | 7 |
| AFR-09 | Eight reference patterns applied in one step | 8 |
| AFR-10 | Hosting lens switch and compare view | 2, 6 |
| AFR-11 | Starter project generated and passing the pipeline | 9 |
| AFR-12 | Priority profiles, library and learning path | 10 |
| AFR-13 | Linked hosting design on a cloud lens | 11 |
| AFR-14 | Lab bundle and evidence | 11 |
| AFR-15 | Blueprint export | 11 |
| AFR-16 | MCP read tools cover AI projects | 3 |
| ANFR-01 | No model price, window, limit or score appears without a source row | 1, 6 |
| ANFR-02 | Cost within 1% of hand calculation on golden designs | 7 |
| ANFR-03 | Engine recompute p95 under 500 ms for 100 nodes | 7 |
| ANFR-04 | Golden interviews: 18 of 20 produce an IR with the expected properties | 5 |
| ANFR-05 | Hard-rule violations in final designs: 0 | 5 |
| ANFR-06 | Every cloud test still passes after each phase | 3 |

## 13. Build phases

One phase at a time; the cloud suite must stay green after each.

| Phase | Build | Done when |
|---|---|---|
| A0 Skeleton | `projects.domain`, AI IR models, AI catalog loader with 5 kinds (`api_endpoint`, `chat_model`, `retriever`, `vector_index`, `eval_suite`), schemas, graph validation | An AI IR round-trips through the API and JSON Schema; unit tests green; cloud tests unchanged |
| A1 Canvas | Domain choice on create, AI palette, node views, inspector | Golden design 1 can be drawn by hand and reloads identically |
| A2 Catalog and engines | Remaining kinds, model table for the direct lens, cost, context, latency, availability rows | Three golden designs match hand-calculated cost within 1%; unsourced figures show "unknown" |
| A3 Review and patterns | 40 rules with fixes, eight patterns | Each golden design's expected findings appear, and each fix clears its finding |
| A4 Agent | `ai_architect_turn`, tools, prompt, 20 golden interviews, adversarial set | 18 of 20 interviews meet their expected properties; zero hard-rule violations |
| A5 Generate and validate | Templates, stub model server, pipeline steps | Three golden designs generate and pass the pipeline with zero errors |
| A6 Lenses | AWS, Azure, Google Cloud model tables and mappings, compare view | The golden designs price and generate on all four lenses |
| A7 Priorities, library, learning path, blueprint | Six profiles, 30 entries, curriculum index, blueprint sections | Re-ranking changes each golden design as its profile says; diagrams pass `archify validate` |
| A8 Hosting and lab | Linked cloud design, lab bundle, evidence | Golden design 1 creates a valid cloud design that passes the cloud pipeline; its lab answers a probe |
| A9 Hardening | MCP coverage, traceability, docs, landing page | Every AI-FR and AI-NFR has a passing test or a sign-off record |

## 14. Open decisions

These need the owner's answer before Phase A0 starts.

1. **One app or two.** This brief assumes a second domain inside CloudForge. A separate app
   would duplicate sign-in, projects, canvas and export.
2. **Generated code in scope.** This brief includes a generated starter project (section 9). The
   smaller option is design, review, estimate and blueprint only, which drops phases A5 and
   most of A8.
3. **New model task.** `ai_architect_turn` is a new entry in `config/llm.yaml`.
4. **Lenses.** Direct API first, then the three clouds. Self-hosting is a component, not a lens.
5. **Direct-lens providers.** Which model providers the direct lens covers at launch.

## 15. Sources

- AI Engineering from Scratch, README and licence, read 20 December 2026. Lesson titles and
  phase structure only; no lesson text was read for this draft.
- `docs/BUILD_PROMPT.md` and the code in this repository at commit `f5f0506`.
- Provider service names, model ids, prices and SLA figures were not checked for this draft and
  none are stated here.
