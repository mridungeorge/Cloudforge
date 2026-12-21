# Three-minute demo script

For a screen recording or a live interview. Times are a guide; about 400 spoken words in all.
Open beforehand: the CloudForge app signed in, the repository on GitHub, and
`docs/architecture/README.md`.

## 0:00 to 0:20. The problem

**Show:** the landing page.

**Say:** "Architects spend days turning a requirement into a design, a price, an availability
figure and the Terraform to build it, and an AI assistant that guesses any of those numbers can't
be trusted. CloudForge lets a model run the conversation, but every price, SLA figure and line of
Terraform comes from deterministic engines and templates."

## 0:20 to 1:10. A design in the app

**Show:** a new project; type a short brief, such as a web shop for Australian customers with a
budget. Let the assistant propose the design, then open the cost, availability and review panels.

**Say:** "The model proposes changes through strict tools; the engines check every change. The
cost comes from the provider's price list with its date, availability from published SLAs, and the
review from rules I can show you. If a figure has no source, the app says so instead of guessing."

**Show:** export. Point at the generated Terraform and the blueprint.

**Say:** "Export runs Terraform validate, TFLint, Checkov, Trivy and policy tests in a
locked-down container with no network before anyone can download it."

## 1:10 to 1:40. The AI side

**Show:** the AI systems domain: a RAG chatbot design with its model costs and findings.

**Say:** "The same approach works for AI systems: model, retrieval and guardrail parts, priced per
token, reviewed against 55 rules, with the parts that have no list price named, not hidden."

## 1:40 to 2:40. CloudForge reviewing itself

**Show:** `docs/architecture/README.md`, then `self-design.json`.

**Say:** "To deploy CloudForge on Google Cloud I described my own deployment to it, and it rejected
it: my VM faced the internet, and my logs were kept 30 days, both against its rules. It also found
I had no backup. So I changed the real Terraform: a year of logs and daily disk snapshots, and a
test now fails if the Terraform and the design disagree."

**Show:** the table "Where the trial differs from the design".

**Say:** "Where I deliberately kept the cheaper setup for the trial, the reason and how to close the
gap are written down. The threat model and an architecture review against Google's Well-Architected
Framework sit beside it."

## 2:40 to 3:00. How it ships

**Show:** GitHub Actions: CI, then the Terraform and deploy workflows.

**Say:** "Everything ships through GitHub. Google Cloud trusts only this repository's main branch
through workload identity federation, with no keys stored anywhere. Thanks for watching."

## Before recording

- Use a test account and made-up project names; show no real email address or API key.
- Check the figures you say aloud against `docs/architecture/figures.json` on the day.
