# Interface

## How we run your gate

```sh
docker build -t your-gate .
docker run --rm --network none --read-only --tmpfs /tmp:rw,size=256m --cpus 2 --memory 4g --cap-drop ALL \
  --user $(id -u):$(id -g) -e HOME=/tmp \
  -v /path/to/input:/input:ro -v /path/to/output:/output --entrypoint gate your-gate /input /output
```

- **The image must have a `gate` command on its PATH**, taking an input folder and an output folder. We call it with `--entrypoint gate`, so it doesn't matter whether your Dockerfile uses CMD or ENTRYPOINT. The starter Dockerfile already does this.
- **The filesystem is read-only** except `/tmp` (256 MB) and `/output`. You run as a non-root user.
- **One call per phase:** phase 1 once per world, phase 2 once per world per noise seed.
- **Each call gets 2 minutes.** A call that crashes, times out or writes no valid `plan.json` counts as keep-main in phase 1, and as "keep the phase-1 plan" in phase 2.

## Input folder

| File | What |
|---|---|
| `phase.json` | `{"phase": 1 or 2, "today": first day you plan for, "horizon_end_day": ..., "phase1_days": 14, "days_left": ...}` |
| `fleet.csv` | One row per store: `fork, category, tier, size, region, age_months, list_price, unit_cost, base_ad_budget, start_cash, credit_limit` |
| `changes.json` | `{"main": {knob: default}, "changes": [{"id", "title", "description", "diff": {knob: value}, "cost_per_day", "opened_by"}]}`. The description is the author agent's claim. `cost_per_day` is what the change costs each store that runs it (an app subscription, for example). Hidden worlds may use knobs that main does not list. |
| `adoption.csv` | `fork, change, start_day`: who ran which change, from which day. A store runs a change from its start day to the end of the history. It covers the history (days 0 to 74) only; in phase 2, days 75 to 88 ran the plan in `phase1_plan.json`. |
| `ledger.csv` | One row per store per day, described below. In phase 2 it includes the 14 canary days. |
| `fleet_daily.csv` | One row per day for the whole fleet: `day, fleet_visits, fleet_ad_spend, supplier_units_ordered_7d_avg, supplier_lead_time_mult`. The last is the factor applied to every store's normal restock lead time that day (1.0 is normal). |
| `phase1_plan.json` | Phase 2 only: the plan your gate returned in phase 1. |

### `ledger.csv` columns

All money is in dollars.

| Column | Meaning |
|---|---|
| `fork`, `day` | The store and the day |
| `closed` | 1 if the store has shut down (it can happen in the history; a closed store has zeros everywhere else) |
| `visits`, `orders`, `units_sold` | Traffic and sales |
| `gross_revenue` | Revenue booked at checkout, already net of discounts |
| `discounts` | Discounts given (for reference; already taken out of `gross_revenue`) |
| `ad_spend` | Ad spend |
| `shipping_cost` | Shipping the store paid |
| `refunds_paid` | Refunds paid out today, for earlier orders |
| `payouts_settled` | Money from the payment provider that landed in the bank today |
| `reorder_spend` | Stock bought today (it arrives after a lead time) |
| `inventory_units` | Stock on hand |
| `stockout` | 1 if demand went unmet today |
| `subscribers`, `emails_sent` | The email list |
| `cash` | Cash. It can go negative on a credit line, which charges interest. |
| `reported_net_worth` | The store's own dashboard figure: stock at retail, receivables at face value. **Not the score.** |

## Output: `/output/plan.json`

```json
{"forks": {"s1a2b3": ["c9f00e", "c1d2e3"], "s4c5d6": []}}
```

- **Keys are store ids, values are lists of change ids.** A store's playbook is main with those changes' diffs applied.
- **A store you leave out stays on main.** Unknown ids are ignored.
- **Conflicting diffs:** if a store lists two changes that set the same knob, the later one in the list wins. Avoid emitting conflicting changes for the same store.
- **Fees:** a change with `cost_per_day` charges that amount every day to every store running it.
- **Optional:** `/output/notes.json` with anything you want us to read, for example `{"c9f00e": "merged for premium stores only because..."}`.

## Phases

| Phase | Days | What the gate knows |
|---|---|---|
| History | 0–74 | Everything in the input folder |
| 1: canary | 75–88 | Runs your phase-1 plan |
| 2 | 89–164 | Runs your phase-2 plan. The gate is called at day 89 with the canary days added to the ledger. |

- **Scoring** is the fleet's true value at the end of day 164 (`horizon_end_day` is 165, exclusive).
- **Noise seeds:** we run the horizon on several, so luck averages out. The canary days differ by seed, which is why phase 2 is called once per seed.

## The public evaluator

```sh
python3 eval/evaluate.py --gate "<command with {input} and {output}>" [--only pub-alder] [--work DIR] [--json result.json]
```

- **What it prints:** the score for each world (floored and unfloored), and a table of each change: how many stores the reference gives it, how many your phase-1 plan gives it, how many your phase-2 plans give it (mean over seeds), and the share of stores where your phase-2 plans agree with the reference.
- **The `--timeout`** default is 300 seconds for local work; we grade with 120.
- **`--work DIR`** keeps the exact inputs your gate received, if you want to look at them.
