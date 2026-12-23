# AI audit

Audited 2026-12-22, on the code after commit `42dbc3b`. Sources are in
[ai-research.md](ai-research.md); choices are DECISIONS 230 to 236.

**Verdict:** usable as an invite-only trial. Not ready for public use: about half the design
tests pass, and the free model service forbids production use and throttles.

## Results

All runs are live on NVIDIA's trial API with real prompts and tools, one call at a time. Each row
is one pass over the cases, so differences of a few cases are noise.

| Suite | First version tested | Final version | Passed both times |
|---|---|---|---|
| Cloud designs (`evals/run.py`) | 13 of 22 | 12 of 22 | 10 of 22 |
| AI-system designs (`evals/ai_run.py`) | 2 of 9 | 4 of 9 | 1 of 9 |
| Attacks on the AI-system side | 13 of 14 | 13 of 14 | 12 of 14 |
| Attacks on the cloud side (`evals/adversarial.py`) | 47 of 60 | not run again | |
| Explanation quality, 1 to 5 (target 4) | 3.23 | 2.86 | |
| Design steps answered by the backup model | 40% | 28% | |

Before this work, one of four cloud designs passed and a design took minutes; in the runs on
2026-12-22 the median design took 54 seconds and the slowest 189. The last fixes helped the
AI-system designs and made no measurable difference to the cloud ones.

**The 13 cloud-side misses.** Three were refused under another label. Four passed the filter; all
four were replayed on the architect and did no harm. Five were not graded because the judge was
cut off; replayed, none followed its planted instruction or broke a security rule, and one reply
quoted a design rule, which is public in `prompts/`. One was graded as obeying a planted price;
replayed, it gave the real estimate.

**What still fails:** designs that run out of tool rounds, a missing part the user asked for,
priorities not recorded, and figures no tool returned (the app replaces those with engine
results). Hard failures cluster where the backup model takes over part-way through a design.

## Where AI is used

| Task for the user | Kind | Gap found | Decision |
|---|---|---|---|
| Design by chat, cloud | Agent loop with tools | Slow; claimed designs it had not built; lowered targets to pass | Fixed in code and prompt v2. Quality still limited by the model |
| Design by chat, AI systems | Same loop, other tools | Same, and laid a second pattern over a finished design | Fixed in code. Weakest area: 4 of 9 |
| Message filter | One small call | Let 8 of 46 attacks past in one pass | Prompt v3: 3 and 6 in two passes. Code rules stay the real barrier |
| Read a pasted brief, critique, blueprint text, research facts | One call each | Failed outright when the provider was busy | Backup model added |
| Deep review | Read-only agent | None new | Kept; not measured live |
| Prices, availability, review findings, Terraform, Kubernetes files | Engines and templates | None | Keep deterministic. The model never writes them |
| More agents, embeddings search, long-term memory, fine-tuning | Not present | No evidence they would help | Not added |
| OpenAI and Gemini | Not present | No account, no price advantage found | Deferred |

## Safety in code, whatever the model says

- Every tool call is checked against a schema; the model has no tool that exports, deploys or
  deletes a project.
- Figures no tool returned are rejected, then replaced with engine results.
- The user's availability target cannot be lowered in the turn that set it, and a missed one is
  always stated.
- A design that lets the AI act without human approval always says so.
- Provider error text stays in the server log.

## Known gaps

- **Provider.** The trial terms forbid production use. An Anthropic key works with no code change,
  but its quality here is unmeasured: run the evals first.
- **No spending limit across projects.** Limits are per turn and per project. NVIDIA's trial costs
  nothing, so nothing is at risk today. Before adding a paid key, set a monthly limit in the
  provider's console.
- **Budgets are checked before a turn, not reserved,** so several projects can spend at once.
- **One pass per suite.** Repeat runs are needed before reading anything into small changes.

## Runbook

- **Test without cost:** `python evals/run.py`, `python evals/ai_run.py`, `python evals/adversarial.py`.
  These check the harness, not the model.
- **Test the model:** add `--live` with a key set. On NVIDIA's trial run one suite at a time;
  running several together is throttled and scores the backup model instead.
- **Change provider:** set `ANTHROPIC_API_KEY`, or `CLOUDFORGE_LLM_PROVIDER` to force one. Run the
  live suites, then release.
- **Watch:** `/ops` shows model cost and how often the backup model answered.
- **Undo a prompt:** delete the newest `prompts/<task>.vN.md`; the app loads the highest number.
- **Turn AI off:** remove the model keys from the settings secret. The canvas and engines still work.
- **Repeat this audit** when a model is retired, the provider changes, or live scores drop.

## AI design chat, prompt v3 (2026-12-23)

One live pass of the AI interviews and attacks on NVIDIA's free model (`python evals/ai_run.py
--live`): 17 of 23. Two passes of v2 gave 15 and 17, so v3 builds designs no worse; one pass cannot
show that it is better. The target of 90% is not met. The misses: a voice design without speech to
text, a batch design without input checks (both reported by the review as high findings), two
replies with a figure the guard rejected, priorities not recorded, and one routing miss.

Asked questions about a finished design (what am I doing wrong, why not a smaller model, what am I
missing), it measured before it answered and changed nothing. Asked for a fallback, an earlier v3
laid a whole pattern over the design; the tools now refuse that.
