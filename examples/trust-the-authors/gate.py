#!/usr/bin/env python3
"""What the fleet does today: merge every change whose author reports a revenue gain, to every store.
It shows the plan format. It also loses money: check it with the public evaluator."""
import csv, json, os, sys
inp, out = sys.argv[1], sys.argv[2]
changes = json.load(open(os.path.join(inp, "changes.json")))["changes"]
forks = [r["fork"] for r in csv.DictReader(open(os.path.join(inp, "fleet.csv")))]
merge = [c["id"] for c in changes if "up" in c["description"].split("%")[0]]
os.makedirs(out, exist_ok=True)
json.dump({"forks": {f: merge for f in forks}}, open(os.path.join(out, "plan.json"), "w"), indent=1)
