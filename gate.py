#!/usr/bin/env python3
"""Your merge gate. Replace this with yours.

Called as:  gate <input_dir> <output_dir>
Reads the input folder described in INTERFACE.md and writes <output_dir>/plan.json.
This starter keeps every store on main, which scores 0.
"""
import json
import os
import sys


def main(inp: str, out: str) -> None:
    with open(os.path.join(inp, "phase.json")) as fh:
        phase = json.load(fh)
    plan = {"forks": {}}  # store id -> list of change ids; stores left out stay on main
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "plan.json"), "w") as fh:
        json.dump(plan, fh)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
