"""Ask the system one thing from the command line: python -m app "your question"."""

import sys

from app.pipeline import Runtime


def main() -> int:
    runtime = Runtime()
    entries = runtime.design.entries()
    if not entries or len(sys.argv) < 2:
        print('usage: python -m app "your question"  (the design needs an entry point)')
        return 2
    result = runtime.run(entries[0].id, " ".join(sys.argv[1:]))
    print(result.text)
    for source in result.sources:
        print(f"  source: {source}")
    if result.stopped:
        print(f"  stopped: {result.stopped}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
