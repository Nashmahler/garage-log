"""python -m garage   run the monthly job: market watch, owner texts, owner reports.
Exits 1 if any API call failed, so the GitHub Actions run shows red (results are still saved)."""
import sys

from .core import run

if __name__ == "__main__":
    sys.exit(1 if run()["failures"] else 0)
