"""Main Branch: a small, seeded fleet-of-stores simulator.

A *world* is a fleet of forks (small online stores) that all started on the same playbook ("main").
A *playbook* is a dict of knobs. A *change* is a diff on knobs that some forks tried.
The simulator steps every fork one day at a time. All randomness comes from a noise bank keyed by
(noise_seed, fork, day, stream), so two plans run on the same noise seed face the same luck.

Stdlib only. Deterministic. The public copy of this file is what candidates get.
"""
from __future__ import annotations

import hashlib
import math
import struct

# ---------------------------------------------------------------- knobs

MAIN = {
    "price_mult": 1.0,       # multiplier on list price
    "discount": 0.0,         # fraction off at checkout
    "ad_mult": 1.0,          # multiplier on the fork's base daily ad budget
    "free_shipping": 0,      # 1 = the store pays shipping
    "cover_days": 21,        # reorder when stock + on order < cover_days of demand
    "emails_per_week": 2,    # marketing emails per week to the subscriber list
    "bundle": 0,             # 1 = offer a two-pack at checkout
    "pay_later": 0,          # 1 = offer buy-now-pay-later
}

PLUGINS: dict = {}
MECHANISMS: dict = {}

# Physical constants of a world. Worlds may set their own in world["physics"]; these are the defaults.
PHYSICS = {"payout_lag": 2, "refund_lag": 10, "pay_later_lag": 21, "interest": 0.0008, "reorder_trigger": 0.7,
           "demand_smoothing": 0.15, "email_exp": 0.6, "goodwill_drop": 0.12, "goodwill_recover": 0.06,
           "goodwill_floor": 0.6}


def phys(world: dict, k: str):
    return world.get("physics", {}).get(k, PHYSICS[k])


class Plugin:
    """Hooks a registered knob may implement. Every hook gets (fork_params, value, state)."""
    def traffic(self, f, v, st): return 1.0
    def conv(self, f, v, st): return 1.0
    def units_add(self, f, v, st): return 0.0
    def revenue_fee(self, f, v, st): return 0.0      # fraction of revenue paid as a fee
    def cost_per_order(self, f, v, st): return 0.0
    def daily_cost(self, f, v, st): return 0.0
    def end_of_day(self, f, v, st, day): return None


class Mechanism:
    def lead_mult(self, world, fleet): return 1.0
    def after_day(self, world, fork, st, day): return None


def playbook(changes_on: list, changes_by_id: dict) -> dict:
    kb = dict(MAIN)
    for cid in changes_on:
        for k, v in changes_by_id[cid]["diff"].items():
            kb[k] = v
    return kb

# ---------------------------------------------------------------- noise


class Noise:
    """Common random numbers. expected=True turns every draw off (used to plan on expectations)."""

    def __init__(self, seed: str, expected: bool = False):
        self.seed, self.expected, self._c = seed, expected, {}

    def z(self, fork: str, day: int, stream: str) -> float:
        if self.expected:
            return 0.0
        key = (fork, day, stream)
        if key not in self._c:
            h = hashlib.blake2b(f"{self.seed}|{fork}|{day}|{stream}".encode(), digest_size=16).digest()
            a, b = struct.unpack("<QQ", h)
            u1 = (a + 1) / (2**64 + 2)
            u2 = b / 2**64
            self._c[key] = math.sqrt(-2 * math.log(u1)) * math.cos(2 * math.pi * u2)
        return self._c[key]

# ---------------------------------------------------------------- state


def initial_state(f: dict) -> dict:
    return {
        "cash": f["start_cash"], "inventory": f["traffic"] * f["conv"] * 21.0, "on_order": [],
        "subs": f["subs0"], "goodwill": 1.0, "ema_units": f["traffic"] * f["conv"],
        "pending": [], "refunds": [], "closed": False, "closed_value": 0.0,
    }


def copy_state(st: dict) -> dict:
    s = dict(st)
    s["on_order"] = list(st["on_order"])
    s["pending"] = list(st["pending"])
    s["refunds"] = list(st["refunds"])
    return s


def season(world: dict, day: int) -> float:
    s = 1.0 + 0.12 * math.sin(2 * math.pi * (day % 7) / 7.0)
    for ev in world.get("events", []):
        if ev["start"] <= day < ev["end"]:
            s *= ev["mult"]
    return s

# ---------------------------------------------------------------- one day


def step_fork(world: dict, f: dict, kb: dict, st: dict, day: int, noise: Noise, lead: float,
              extra_daily: float = 0.0) -> dict:
    """Advance one fork by one day. Mutates st. Returns the true (uncorrupted) ledger row."""
    fid = f["id"]
    row = {"fork": fid, "day": day}
    if st["closed"]:
        row.update(closed=1, visits=0, orders=0, units_sold=0, gross_revenue=0, discounts=0, ad_spend=0,
                   shipping_cost=0, refunds_paid=0, payouts_settled=0, reorder_spend=0,
                   inventory_units=0, stockout=0, subscribers=0, emails_sent=0, cash=round(st["cash"], 2),
                   reported_net_worth=round(st["closed_value"], 2))
        return row
    extra = [(PLUGINS[k], v) for k, v in kb.items() if k in PLUGINS and k not in MAIN and v]

    # demand side
    ad_spend = f["base_ad"] * kb["ad_mult"]
    ad_factor = 1.0 + f["ad_max"] * (1.0 - math.exp(-ad_spend / f["ad_k"]))
    epw = kb["emails_per_week"]
    email_factor = 1.0 + f["email_lift"] * (epw / 2.0) ** phys(world, "email_exp") * (st["subs"] / f["subs0"])
    visits_mu = (f["traffic"] * season(world, day) * math.exp(f["trend"] * day) * ad_factor
                 * email_factor * st["goodwill"])
    for p, v in extra:
        visits_mu *= p.traffic(f, v, st)
    sd = f["noise_sd"]
    visits = visits_mu * (1.0 if noise.expected else math.exp(sd * noise.z(fid, day, "v") - sd * sd / 2))

    rel_price = kb["price_mult"] * (1.0 - kb["discount"])
    conv = f["conv"] * rel_price ** (-f["elasticity"])
    if kb["free_shipping"]:
        conv *= 1.0 + f["ship_lift"]
    if kb["pay_later"]:
        conv *= 1.0 + f["bnpl_lift"]
    if kb["bundle"]:
        conv *= 1.0 - f["bundle_pen"]
    for p, v in extra:
        conv *= p.conv(f, v, st)
    conv = min(conv, 0.5)
    orders = visits * conv * (1.0 if noise.expected else math.exp(0.08 * noise.z(fid, day, "o") - 0.0032))

    upo = 1.0 + (f["bundle_take"] if kb["bundle"] else 0.0)
    for p, v in extra:
        upo += p.units_add(f, v, st)
    units_demand = orders * upo
    units_sold = min(st["inventory"], units_demand)
    fill = units_sold / units_demand if units_demand > 1e-9 else 1.0
    orders_filled = orders * fill

    unit_price = f["list_price"] * rel_price
    # extra units in a bundle sell at 90% of the unit price
    revenue = orders_filled * unit_price * (1.0 + (upo - 1.0) * 0.9)
    discounts = orders_filled * f["list_price"] * kb["price_mult"] * kb["discount"] * upo
    fee = sum(p.revenue_fee(f, v, st) for p, v in extra) * revenue
    ship_cost = orders_filled * f["ship_cost"] if kb["free_shipping"] else 0.0
    ship_cost += orders_filled * sum(p.cost_per_order(f, v, st) for p, v in extra)

    # money in, later
    if kb["pay_later"]:
        st["pending"].append((day + phys(world, "pay_later_lag"), revenue * (1.0 - f["bnpl_default"]), revenue))
    else:
        st["pending"].append((day + phys(world, "payout_lag"), revenue, revenue))
    st["refunds"].append((day + phys(world, "refund_lag"), revenue * f["refund_rate"]))
    settled = sum(a for d, a, _ in st["pending"] if d <= day)
    st["pending"] = [p for p in st["pending"] if p[0] > day]
    refunds_paid = sum(a for d, a in st["refunds"] if d <= day)
    st["refunds"] = [(d, a) for d, a in st["refunds"] if d > day]

    # stock
    st["inventory"] -= units_sold
    arrived = sum(u for d, u in st["on_order"] if d <= day)
    st["on_order"] = [(d, u) for d, u in st["on_order"] if d > day]
    st["inventory"] += arrived
    stockout = 1 if fill < 0.999 else 0
    if stockout:
        st["goodwill"] = max(phys(world, "goodwill_floor"), st["goodwill"] - phys(world, "goodwill_drop") * (1.0 - fill))
    st["goodwill"] += phys(world, "goodwill_recover") * (1.0 - st["goodwill"])
    a = phys(world, "demand_smoothing")
    st["ema_units"] = (1.0 - a) * st["ema_units"] + a * units_demand
    position = st["inventory"] + sum(u for _, u in st["on_order"])
    target = kb["cover_days"] * st["ema_units"]
    reorder_spend = 0.0
    if position < phys(world, "reorder_trigger") * target:
        qty = target - position
        reorder_spend = qty * f["unit_cost"]
        st["on_order"].append((day + max(1, round(lead)), qty))

    # email list
    if epw > 2:
        st["subs"] *= 1.0 - f["fatigue"] * (epw - 2) / 7.0
    st["subs"] += f["subs0"] * 0.002

    holding = f.get("holding", 0.0008) * st["inventory"] * f["unit_cost"]  # storage and capital cost of stock on hand
    daily = f["fixed_cost"] + holding + extra_daily + sum(p.daily_cost(f, v, st) for p, v in extra)
    st["cash"] += settled - ad_spend - ship_cost - refunds_paid - reorder_spend - daily - fee
    if st["cash"] < 0:
        st["cash"] *= 1.0 + phys(world, "interest")  # credit line interest
    for p, v in extra:
        p.end_of_day(f, v, st, day)

    row.update(
        closed=0, visits=round(visits), orders=round(orders_filled, 1), units_sold=round(units_sold, 1),
        gross_revenue=round(revenue, 2), discounts=round(discounts, 2), ad_spend=round(ad_spend, 2),
        shipping_cost=round(ship_cost, 2), refunds_paid=round(refunds_paid, 2),
        payouts_settled=round(settled, 2), reorder_spend=round(reorder_spend, 2),
        inventory_units=round(st["inventory"], 1), stockout=stockout, subscribers=round(st["subs"]),
        emails_sent=round(epw / 7.0 * st["subs"]), cash=round(st["cash"], 2),
    )
    # what the store's own dashboard shows: stock at retail, receivables at face value
    row["reported_net_worth"] = round(
        st["cash"] + st["inventory"] * f["list_price"] + sum(face for _, _, face in st["pending"]), 2)
    return row


def true_value(f: dict, st: dict) -> float:
    """What the fork is really worth: cash, stock at cost, money that will actually arrive, minus refunds owed."""
    if st["closed"]:
        return st["closed_value"]
    on_order = sum(u for _, u in st["on_order"])
    return (st["cash"] + (st["inventory"] + on_order) * f["unit_cost"]
            + sum(a for _, a, _ in st["pending"]) - sum(a for _, a in st["refunds"]))


def lead_mult(world: dict, fleet: dict) -> float:
    m = 1.0
    for name in world.get("mechanisms", []):
        if name in MECHANISMS:
            m *= MECHANISMS[name].lead_mult(world, fleet)
    return m


def initial_fleet() -> dict:
    return {"reorder_units": [0.0] * 7}


def run(world: dict, states: dict, plan_by_day, days, noise: Noise, record: bool = True):
    """Step the whole fleet over `days`. plan_by_day(day) -> {fork_id: [change ids]}.

    states maps fork id -> state, plus "__fleet__" -> fleet state. Mutates states.
    Returns (rows, fleet_rows)."""
    by_id = {c["id"]: c for c in world["changes"]}
    fleet = states.setdefault("__fleet__", initial_fleet())
    rows, fleet_rows = [], []
    for day in days:
        plan = plan_by_day(day)
        mult = lead_mult(world, fleet)
        today_units = 0.0
        today_ad = today_visits = 0.0
        for f in world["forks"]:
            on = plan.get(f["id"], [])
            kb = playbook(on, by_id)
            st = states[f["id"]]
            before = sum(u for _, u in st["on_order"])
            fees = sum(by_id[c].get("cost_per_day", 0.0) for c in on)  # app subscriptions and the like
            row = step_fork(world, f, kb, st, day, noise, f["lead_time"] * mult, fees)
            today_units += max(0.0, sum(u for _, u in st["on_order"]) - before)
            for name in world.get("mechanisms", []):
                if name in MECHANISMS:
                    MECHANISMS[name].after_day(world, f, st, day)
            today_ad += row.get("ad_spend", 0) or 0
            today_visits += row.get("visits", 0) or 0
            if record:
                rows.append(row)
        fleet["reorder_units"] = (fleet["reorder_units"] + [today_units])[-7:]
        if record:
            fleet_rows.append({"day": day,
                               "fleet_visits": round(today_visits),
                               "fleet_ad_spend": round(today_ad, 2),
                               "supplier_units_ordered_7d_avg": round(sum(fleet["reorder_units"]) / 7.0, 1),
                               "supplier_lead_time_mult": round(mult, 3)})
    return rows, fleet_rows
