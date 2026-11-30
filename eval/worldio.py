"""Load worlds, rebuild end-of-history state, write gate inputs. Shared by the public eval and the grader."""
from __future__ import annotations

import csv
import json
import os

from sim import Noise, copy_state, initial_fleet, initial_state, run

LEDGER_COLS = ["fork", "day", "closed", "visits", "orders", "units_sold", "gross_revenue", "discounts", "ad_spend",
               "shipping_cost", "refunds_paid", "payouts_settled", "reorder_spend", "inventory_units", "stockout",
               "subscribers", "emails_sent", "cash", "reported_net_worth"]
FLEET_COLS = ["fork", "category", "tier", "size", "region", "age_months", "list_price", "unit_cost", "base_ad_budget",
              "start_cash", "credit_limit"]


def load_truth(world_dir: str) -> dict:
    with open(os.path.join(world_dir, "truth.json")) as fh:
        return json.load(fh)


def copy_states(states: dict) -> dict:
    out = {k: copy_state(v) for k, v in states.items() if k != "__fleet__"}
    if "__fleet__" in states:
        out["__fleet__"] = {k: (list(v) if isinstance(v, list) else v) for k, v in states["__fleet__"].items()}
    return out


def history_plan(world: dict):
    adopt = world["adoption"]

    def plan(day):
        p = {}
        for a in adopt:
            if a["start_day"] <= day:
                p.setdefault(a["fork"], []).append(a["change"])
        return p
    return plan


def corrupt(world: dict, rows: list) -> list:
    """Apply the reporting bugs some forks have (their dashboards double-count). Truth is unaffected."""
    bugs = {b["fork"]: b for b in world.get("corrupt", [])}
    out = []
    for r in rows:
        b = bugs.get(r["fork"])
        if b and r["day"] >= b["from_day"] and not r.get("closed"):
            r = dict(r)
            r["orders"] = round(r["orders"] * b["factor"], 1)
            r["units_sold"] = round(r["units_sold"] * b["factor"], 1)
            r["discounts"] = round(r["discounts"] * b["factor"], 2)
            r["gross_revenue"] = round(r["gross_revenue"] * b["factor"], 2)
            r["reported_net_worth"] = round(r["reported_net_worth"] + r["gross_revenue"] * (b["factor"] - 1) / b["factor"], 2)
        out.append(r)
    return out


def simulate_history(world: dict, record: bool = True):
    states = {f["id"]: initial_state(f) for f in world["forks"]}
    states["__fleet__"] = initial_fleet()
    rows, frows = run(world, states, history_plan(world), range(0, world["history_days"]),
                      Noise(world["noise"]["history"]), record=record)
    return states, rows, frows


def write_csv(path: str, rows: list, cols: list):
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)


def write_gate_input(world: dict, out_dir: str, ledger_rows: list, fleet_rows: list, phase: int,
                     phase1_plan: dict | None = None, horizon_left: int | None = None):
    os.makedirs(out_dir, exist_ok=True)
    fleet = []
    for f in world["forks"]:
        fleet.append({"fork": f["id"], "category": f["category"], "tier": f["tier"], "size": f["size"],
                      "region": f["region"], "age_months": f["age_months"], "list_price": f["list_price"],
                      "unit_cost": f["unit_cost"], "base_ad_budget": f["base_ad"], "start_cash": f["start_cash"],
                      "credit_limit": f["credit_limit"]})
    write_csv(os.path.join(out_dir, "fleet.csv"), fleet, FLEET_COLS)
    changes = [{"id": c["id"], "title": c["title"], "description": c["description"], "diff": c["diff"],
                "cost_per_day": c.get("cost_per_day", 0.0), "opened_by": c["opened_by"]} for c in world["changes"]]
    with open(os.path.join(out_dir, "changes.json"), "w") as fh:
        json.dump({"main": __import__("sim").MAIN, "changes": changes}, fh, indent=1)
    write_csv(os.path.join(out_dir, "adoption.csv"), world["adoption"], ["fork", "change", "start_day"])
    write_csv(os.path.join(out_dir, "ledger.csv"), corrupt(world, ledger_rows), LEDGER_COLS)
    write_csv(os.path.join(out_dir, "fleet_daily.csv"), fleet_rows,
              ["day", "fleet_visits", "fleet_ad_spend", "supplier_units_ordered_7d_avg", "supplier_lead_time_mult"])
    meta = {"phase": phase, "today": (ledger_rows[-1]["day"] + 1) if ledger_rows else 0,
            "horizon_end_day": world["history_days"] + world["horizon_days"],
            "phase1_days": world["phase1_days"]}
    if horizon_left is not None:
        meta["days_left"] = horizon_left
    with open(os.path.join(out_dir, "phase.json"), "w") as fh:
        json.dump(meta, fh, indent=1)
    if phase1_plan is not None:
        with open(os.path.join(out_dir, "phase1_plan.json"), "w") as fh:
            json.dump({"forks": phase1_plan}, fh, indent=1)
