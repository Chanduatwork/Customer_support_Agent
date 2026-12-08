import sys

from evals.cases import HELDOUT, HELDOUT2, TUNED
from evals.harness import run_eval

SETS = {"tuned": TUNED, "heldout": HELDOUT, "heldout2": HELDOUT2}

if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "tuned"
    run_eval(SETS[name], name)