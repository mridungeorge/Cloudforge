---
description: Load the brief section and requirement ids for a build phase
argument-hint: <phase number 0-13>
---

We are working on phase $ARGUMENTS of CloudForge.

1. Read section 22 of docs/BUILD_PROMPT.md and find the row for phase $ARGUMENTS: what to build
   and its "done when" check.
2. Read every other section of the brief that the row depends on.
3. Read section 19 and list the FR and NFR ids this phase covers.
4. Read DECISIONS.md and VERSIONS.md.
5. Confirm the previous phase's "done when" check passes. If it does not, stop and say so.

Then state the plan, the requirement ids and the done-when check before writing code.
