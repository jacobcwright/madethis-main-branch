#!/usr/bin/env python3
"""Run a merge gate against worlds and score it.

    python3 evaluate.py --gate "python3 my_gate.py {input} {output}" --worlds ../data/public

For each world: build the gate's phase-1 input (history), call the gate, simulate the canary window
(phase 1) on each horizon noise seed, call the gate again with what happened (phase 2), simulate to the
end of the horizon, and compare the fleet's true value with "keep main" and the reference plan.

score = (your value - keep-main value) / (reference value - keep-main value), averaged over noise seeds,
floored at -1 per world (one disaster counts as -1, not -6).
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import sim  # noqa: E402
from sim import Noise, run, true_value  # noqa: E402
from worldio import copy_states, load_truth, simulate_history, write_gate_input  # noqa: E402


def clean_plan(world: dict, raw) -> dict:
    """Keep only known forks and change ids; one entry per change."""
    ids = {c["id"] for c in world["changes"]}
    forks = {f["id"] for f in world["forks"]}
    plan = {}
    src = raw.get("forks", raw) if isinstance(raw, dict) else {}
    for fid, cids in (src or {}).items():
        if fid in forks and isinstance(cids, list):
            keep = []
            for c in cids:
                if c in ids and c not in keep:
                    keep.append(c)
            plan[fid] = keep
    return plan


def fleet_value(world: dict, states: dict) -> float:
    return sum(true_value(f, states[f["id"]]) for f in world["forks"])


def simulate(world, start_states, p1: dict, p2: dict, noise: Noise, record=False):
    """Phase 1 days with p1, then the rest with p2. Returns (value, states_after_phase1, rows1, frows1)."""
    h, n1, H = world["history_days"], world["phase1_days"], world["horizon_days"]
    st = copy_states(start_states)
    rows1, frows1 = run(world, st, lambda d: p1, range(h, h + n1), noise, record=record)
    mid = copy_states(st) if record else None
    run(world, st, lambda d: p2, range(h + n1, h + H), noise, record=False)
    return fleet_value(world, st), mid, rows1, frows1


def static_value(world, start_states, plan, noise):
    return simulate(world, start_states, plan, plan, noise)[0]


def call_gate(gate_cmd: str, in_dir: str, out_dir: str, timeout: int) -> tuple[dict | None, str, float]:
    """Returns (plan or None if the call failed, stderr tail, seconds)."""
    os.makedirs(out_dir, exist_ok=True)
    cmd = gate_cmd.replace("{input}", shlex.quote(in_dir)).replace("{output}", shlex.quote(out_dir))
    t0 = time.time()
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        err = (p.stderr or "")[-2000:]
    except subprocess.TimeoutExpired:
        return None, "timeout", time.time() - t0
    path = os.path.join(out_dir, "plan.json")
    try:
        with open(path) as fh:
            return json.load(fh), err, time.time() - t0
    except Exception as e:  # missing or bad plan: the caller falls back
        return None, f"no valid plan.json ({e}); {err}", time.time() - t0


def evaluate_world(world_dir: str, gate_cmd: str, work: str, timeout: int = 300, verbose=True) -> dict:
    world = load_truth(world_dir)
    states, hist_rows, hist_frows = simulate_history(world)
    seeds = world["noise"]["horizon"]
    main = {}
    ref_plan = world["reference"]["plan"]

    in1 = os.path.join(work, world["id"], "phase1", "input")
    out1 = os.path.join(work, world["id"], "phase1", "output")
    write_gate_input(world, in1, hist_rows, hist_frows, phase=1, horizon_left=world["horizon_days"])
    raw1, err1, t1 = call_gate(gate_cmd, in1, out1, timeout)
    p1 = clean_plan(world, raw1) if raw1 is not None else {}  # a failed phase-1 call = keep main

    per_seed, notes = [], []
    if err1 and verbose:
        notes.append(f"phase 1 stderr: {err1[-300:]}")
    for k, seed in enumerate(seeds):
        noise = Noise(seed)
        v_main = static_value(world, states, main, noise)
        v_ref = static_value(world, states, ref_plan, noise)
        # canary window with the gate's phase-1 plan, recorded so the gate can see it
        _, mid, rows1, frows1 = simulate(world, states, p1, p1, noise, record=True)
        in2 = os.path.join(work, world["id"], f"phase2_seed{k}", "input")
        out2 = os.path.join(work, world["id"], f"phase2_seed{k}", "output")
        write_gate_input(world, in2, hist_rows + rows1, hist_frows + frows1, phase=2, phase1_plan=p1,
                         horizon_left=world["horizon_days"] - world["phase1_days"])
        raw2, err2, t2 = call_gate(gate_cmd, in2, out2, timeout)
        ok2 = raw2 is not None
        p2 = clean_plan(world, raw2) if ok2 else p1  # a failed phase-2 call = keep the phase-1 plan
        st_end = copy_states(states)
        h, n1, H = world["history_days"], world["phase1_days"], world["horizon_days"]
        run(world, st_end, lambda d: p1 if d < h + n1 else p2, range(h, h + H), noise, record=False)
        v_gate = fleet_value(world, st_end)
        closed_gate = sum(1 for f in world["forks"] if st_end[f["id"]]["closed"])
        st_main = copy_states(states)
        run(world, st_main, lambda d: {}, range(h, h + H), noise, record=False)
        closed_main = sum(1 for f in world["forks"] if st_main[f["id"]]["closed"])
        v_no2 = v_gate if p2 == p1 else static_value(world, states, p1, noise)
        per_seed.append({"seed": k, "main": v_main, "reference": v_ref, "gate": v_gate, "phase2_plan": p2,
                         "phase2_ok": ok2, "gate_no_phase2": v_no2, "closed_gate": closed_gate, "closed_main": closed_main,
                         "phase1_seconds": round(t1, 2), "phase2_seconds": round(t2, 2)})
        if err2 and verbose:
            notes.append(f"phase 2 seed {k} stderr: {err2[-300:]}")
    up_gate = sum(s["gate"] - s["main"] for s in per_seed) / len(per_seed)
    up_ref = sum(s["reference"] - s["main"] for s in per_seed) / len(per_seed)
    raw = up_gate / up_ref if up_ref > 0 else 0.0
    return {"world": world["id"], "score": max(-1.0, raw), "raw_score": raw,
            "uplift_gate": up_gate, "uplift_reference": up_ref, "seeds": per_seed,
            "phase1_plan": p1, "notes": notes}


def change_table(world_dir: str, plan: dict, plans2: list | None = None) -> list:
    """Per change: stores the reference gives it, your phase-1 stores, your phase-2 stores (mean over seeds), and
    agreement of your phase-2 plans with the reference."""
    world = load_truth(world_dir)
    ref = world["reference"]["plan"]
    out = []
    forks = [f["id"] for f in world["forks"]]
    for c in world["changes"]:
        r = {f for f in forks if c["id"] in ref.get(f, [])}
        g = {f for f in forks if c["id"] in plan.get(f, [])}
        p2s = plans2 or [plan]
        g2 = [{f for f in forks if c["id"] in p.get(f, [])} for p in p2s]
        agree = sum(sum(1 for f in forks if (f in r) == (f in g)) / len(forks) for g in g2) / len(g2)
        out.append({"change": c["id"], "title": c["title"], "reference_forks": len(r), "your_forks": len(g),
                    "your_forks_phase2": round(sum(len(x) for x in g2) / len(g2), 1), "agreement": round(agree, 2)})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gate", required=True, help='command with {input} and {output}, e.g. "python3 gate.py {input} {output}"')
    ap.add_argument("--worlds", default=os.path.join(HERE, "..", "data", "public"))
    ap.add_argument("--only", default=None, help="comma-separated world ids")
    ap.add_argument("--work", default=None, help="where gate inputs/outputs go (default: a temp dir)")
    ap.add_argument("--timeout", type=int, default=300, help="seconds per gate call")
    ap.add_argument("--json", default=None, help="write the full result here")
    ap.add_argument("--extra-module", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    if a.extra_module:
        sys.path.insert(0, os.path.dirname(os.path.abspath(a.extra_module)))
        __import__(os.path.splitext(os.path.basename(a.extra_module))[0])
    work = a.work or tempfile.mkdtemp(prefix="mainbranch-")
    worlds = sorted(d for d in os.listdir(a.worlds) if os.path.isfile(os.path.join(a.worlds, d, "truth.json")))
    if a.only:
        keep = set(a.only.split(","))
        worlds = [w for w in worlds if w in keep]
    results = []
    for w in worlds:
        r = evaluate_world(os.path.join(a.worlds, w), a.gate, work, a.timeout, verbose=not a.quiet)
        r["changes"] = change_table(os.path.join(a.worlds, w), r["phase1_plan"], [x["phase2_plan"] for x in r["seeds"]])
        results.append(r)
        if not a.quiet:
            print(f"\n== {w}: score {r['score']:.3f}  (your uplift ${r['uplift_gate']:,.0f} vs reference ${r['uplift_reference']:,.0f} over keep-main)")
            print(f"   {'change':<10} {'title':<44} {'reference':>9} {'phase 1':>8} {'phase 2':>8} {'agree':>6}")
            for c in r["changes"]:
                print(f"   {c['change']:<10} {c['title'][:44]:<44} {c['reference_forks']:>9} {c['your_forks']:>8} {c['your_forks_phase2']:>8} {c['agreement']:>6.2f}")
            for n in r["notes"]:
                print("   note:", n)
    mean = sum(r["score"] for r in results) / max(1, len(results))
    raw_mean = sum(r["raw_score"] for r in results) / max(1, len(results))
    if not a.quiet:
        print(f"\nMEAN SCORE over {len(results)} worlds: {mean:.3f}   (keep main = 0, reference = 1; unfloored {raw_mean:.3f})")
    if a.json:
        with open(a.json, "w") as fh:
            json.dump({"mean_score": mean, "worlds": results}, fh, indent=1)
    if not a.work:
        shutil.rmtree(work, ignore_errors=True)
    return mean


if __name__ == "__main__":
    main()
