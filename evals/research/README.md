# research_extract dataset

The pages in `cases.yaml` are **made up** in the shape of provider SLA pages. They check the
harness, the code-side rules (quote on the page, one figure) and traps such as injected text.

The brief asks for 30 saved provider pages with hand-labelled facts. Those are still to be
collected: save a page the worker fetched (`.data/research-raw/`), add a case that names the file
under `file:`, and label the facts by reading the page yourself.

    python evals/research.py          replay the labelled answers (free)
    python evals/research.py --live   ask the configured model (costs money)
