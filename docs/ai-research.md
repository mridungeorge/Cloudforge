# AI research log

What was checked online for CloudForge's AI features, when, and what it changed. Newest check
first; earlier checks stay. This is the first entry, so every item is a baseline. Decisions are
in `DECISIONS.md`, the audit and results in [ai-audit.md](ai-audit.md).

## 2026-12-22 (baseline, partial coverage)

Not checked: current Gemini guidance on tool calling, OpenAI's evaluation guide, and what Eraser,
Brainboard and Google's Application Design Center offer today.

| Claim | Source | Confidence | What it changed |
|---|---|---|---|
| Claude prices per million tokens, input / 5-minute cache write / cache read / output: Haiku 5.5 $0.10 / $0.125 / $0.01 / $0.50 up to 100,000 tokens and five times that above; Sonnet 5.5 $2 / $2.50 / $0.10 / $10; Opus 5.5 $4 / $5 / $0.20 / $20 | [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing) | High | Haiku's cache-read price in `config/llm.yaml` was $0.10; now $0.01. Our Haiku tasks stay far below 100,000 tokens |
| None of the Claude models in our config is deprecated; the earliest possible retirement is September 2027 | [Anthropic deprecations](https://platform.claude.com/docs/en/about-claude/model-deprecations) | High | Nothing to change |
| GPT prices per million tokens, input / output: gpt-6.3-astra $8 / $40, gpt-6.2-sol $2 / $10, gpt-6-luna $0.10 / $0.50 | [OpenAI pricing](https://developers.openai.com/api/docs/pricing) | High | No price advantage over the Claude models already supported, so no OpenAI provider was added |
| Google's free-trial credit does not pay for Gemini platform services on trials that started on or after 2026-11-16, for AI Studio, or for partner models such as Claude | [Google free trial](https://docs.cloud.google.com/free/docs/free-cloud-features) | High | A production model needs its own payment; the credit cannot cover it |
| Gemini Flash (3.6 to 3.8) $0.75 / $3.75 until 2026-12-31, then $1.50 / $7.50; an OpenAI-compatible endpoint exists, signed in with hourly tokens | [Google pricing](https://cloud.google.com/vertex-ai/generative-ai/pricing), [compatibility](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/migrate/openai/overview) | High on price; Sydney availability not confirmed | Deferred: it needs new sign-in code and a paid account |
| NVIDIA's hosted API allows about 40 requests a minute; limits differ by model and are not published | [NVIDIA forum](https://forums.developer.nvidia.com/t/request-higher-build-nvidia-com-api-rate-limit-40-200-rpm-for-internal-agent-fallback/391271) | Medium: forum posts, not documentation. Our own runs were throttled at well under 40 a minute | A failed model is rested for a minute, every task has a backup model, live evals are paced |
| NVIDIA's API trial terms allow testing, not production | Terms of 2025-09-19, read 2026-12-21 (`deploy/gcp/README.md`) | High | Sign-up stays invite-only |
| Rate limiting was the most damaging fault for agents in ReliabilityBench; success fell from 96.9% to 88.1% under small changes to the task | [arXiv 2601.06112](https://arxiv.org/abs/2601.06112), preprint, one author | Medium | Supports fixing throttling before adding more agents |
| The strongest of 18 agent setups finished 77.8% of infrastructure tasks perfectly | [InfraBench, arXiv 2608.11234](https://arxiv.org/abs/2608.11234), preprint, 12 tasks | Medium | A yardstick only: its tasks differ from ours |
| The best model solved 34% of real infrastructure-code edits | [SWE-InfraBench, arXiv 2606.05249](https://arxiv.org/abs/2606.05249), preprint | Medium | Supports keeping Terraform in templates, never written by the model |
| The AI Engineering from Scratch course added a lesson on turning agent failures into regression tests on 2026-12-19 | [Commits](https://github.com/rohitg00/ai-engineering-from-scratch/commits) | High that it exists; the lesson was not read | Matches what was done here: each live failure became a test |
| Comparable tools (CloudPilot AI, ArchGenie, Cloud Sketcher) also turn a description into a diagram, code and a cost estimate | [AWS Builder Center](https://builder.aws.com/content/3G8Kp4YfvAB6aBQUAckH305HGrL/cloud-pilot-ai-automating-aws-architecture-design-with-amazon-bedrock), [GetApp](https://www.getapp.com.au/software/2095016/archgenie) | Low: search summaries, not tried | None. CloudForge's difference is that engines, not the model, produce figures and code |

Tried on our own key on 2026-12-22: Nemotron 3 Ultra was out of service; Kimi K3.1 Pro and MiniMax
M3.1 Flash did not answer in 45 seconds; both listed Gemma models answered 404.
