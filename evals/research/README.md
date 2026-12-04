# research_extract dataset

The 30 pages in `cases.yaml` are **made up** in the shape of provider SLA pages: sentences,
credit tables, definition lists, per-tier and per-region figures, nested markup and noise. They
check the harness, the code-side rules (quote on the page, exactly one figure from 90 to 100) and
traps such as injected text, discounts and ranges.

`wrong_answer` is an answer code must drop, replayed offline. Traps that only the model can
refuse (an injected table row, a 99% discount) have no `wrong_answer`: the live run measures them.

The brief asks for pages saved from providers with hand-labelled facts. Those are still to be
collected: save a page the worker fetched (`.data/research-raw/`), add a case that names the file
under `file:`, and label the facts by reading the page yourself.

    python evals/research.py          replay the labelled answers (free)
    python evals/research.py --live   ask the configured model (costs money)
