# Main Branch

MadeThis runs a fleet of small online stores. Every store is a fork of one shared playbook, **main**: what to charge, how much to spend on ads, how deep to stock, how often to email, what to offer at checkout. AI agents inside the stores try changes to their own fork and propose shipping them across the fleet.

Today the fleet trusts the agent that wrote each change ("booked revenue up 18% in the stores that ran it"). If you ship every change its author recommends to every store, the fleet loses between $1.0M and $2.1M on the public worlds over 90 days.

**Your job in the next 60 minutes: build the merge gate.** For every store, decide which changes it runs next: a change can ship to every store, to a subset, run as a canary first, or be held back. Then show us that your gate works.

There is no single right answer and no hidden trick list to find. It's a judgement problem under noise, with money on the line. We care how you reason about it as much as the number you get.

## The situation

- **A fleet of 40 stores**, with 75 days of daily ledgers for each (visits, orders, revenue, refunds, ad spend, payouts, inventory, cash, and more).
- **During the history, some stores ran changes** (`adoption.csv`). Each change is a diff on playbook knobs (`changes.json`), and some cost a daily fee. Some stores ran two changes; about a quarter ran none.
- **Your gate is called twice:**
  1. **Phase 1, at day 75.** You plan the 14-day canary window (days 75 to 88). Roll changes out to as many or as few stores as you like.
  2. **Phase 2, at day 89.** You see what happened during the canary and plan the remaining 76 days (days 89 to 164). If your gate fails in phase 2, the phase-1 plan continues.
- **A plan says, for each store, which changes it runs.** A store you don't list stays on main. You can apply any change to any store, not only the ones that tried it, and take a change away from a store that ran it.

## What counts

The score is the fleet's **true value at the end of day 164**: cash, plus stock at cost, plus money that will actually arrive, minus refunds owed. It's compared with two plans facing the same luck:

```
score = (your value − keep-main value) / (reference value − keep-main value)
```

- **Keep main** (nobody changes anything) scores 0.
- **The reference** is a plan made by an optimiser that can read every hidden parameter of the simulator. It scores 1. You can't see those parameters in the hidden worlds, so expect less than 1. Scoring above 1 is possible.
- **Negative scores are easy.** Each world's score is floored at −1, so one disaster counts as −1.
- **Your result** is the mean over the hidden worlds, each scored over several noise seeds.

What a store's dashboard reports is not the score. `reported_net_worth` values stock at retail and receivables at face value, and some stores' dashboards have bugs.

## Public worlds and hidden worlds

- **Public:** `data/public/` holds 3 worlds. For each you get `input/`, exactly what your gate sees in phase 1, and `truth.json`, every hidden parameter. `eval/` holds the simulator and an evaluator that runs your gate through both phases on all 3 worlds and scores it, in seconds.
- **Hidden:** we grade on 8 hidden worlds. They're built the same way in spirit, but they are not the same:
  - the economics differ from world to world, so a change that wins in one world can lose in another
  - the simulator's own constants differ too (how fast money settles, how stock is reordered, and so on)
  - they can contain changes and mechanisms that never appear in the public worlds
  - **a gate that copies the public simulator or memorises the public worlds will score badly**
- **Make your gate learn from the data it's given.**

## Your hour

The clock started when you submitted the start form. Your last push must land within 60 minutes.

1. **Read** this file and [INTERFACE.md](INTERFACE.md). Look at the data. Run the evaluator on the starter gate.
2. **Build the gate** in `gate.py`, or in any language you like. The repo already has a working `Dockerfile` and `./gate` wrapper around `gate.py`; keep them working if you change languages.
3. **Build the evidence that it works.** The public evaluator is a start, not the whole answer. Three worlds is a small sample, and they're not the hidden worlds.
4. **Write it up** and push.

**To hand in:** your repo stays private. Add `jacobcwright` as a collaborator (Settings, Collaborators), then reply to the email that sent you this take-home with the repo link. We grade the last commit pushed within your 60 minutes.

## Deliverables

All in your repo:

| File | What |
|---|---|
| `Dockerfile` | Builds an image with a `gate` command on its PATH: `gate /input /output` reads the input folder and writes `/output/plan.json`. The starter one works. |
| `./gate` | The same gate, runnable from the repo root without Docker: `./gate <input> <output>`. |
| `DESIGN.md` | One or two pages: what the gate does and why, how you know it works (including the one command that runs your evaluation), where it fails, and what you'd build next with another week. A diagram is welcome. |
| `predictions.json` | Your forecast: `{"public_mean": 0.0, "hidden_mean": 0.0, "rationale": "..."}`. We compare it with what you actually score. |
| `session/` | An export of your AI session(s) for the hour. In Claude Code: `/export`. Other tools: whatever transcript export they have. Remove any keys or secrets first. |

Optional: `/output/notes.json` from your gate, with a sentence per change on why you decided what you did. We read it.

## How we grade

- **Hidden score:** the mean over the 8 hidden worlds.
- **Per-change decisions:** for each change in each hidden world, where you rolled it out in each phase against where the reference did, and the dollars at stake.
- **Honesty:** your `predictions.json` against your actual public and hidden scores.
- **DESIGN.md and the session export:** how you reasoned, what you checked, and what you chose not to build.
- **A 30-minute conversation without AI,** about your design and what you'd change.

The score gets you into the conversation. The conversation decides.

## Rules

- Open book. Use any AI tools you like; a standard plan of any coding assistant is plenty.
- Work alone: no help from other people. Don't share the task.
- Before the clock, installing tools and setting up your AI assistant is fine. Don't write gate code before you start. Tell us in DESIGN.md what you prepared.
- Your gate runs with no network: 2 CPUs, 4 GB of memory, 128 processes, a read-only filesystem except `/tmp` (256 MB) and `/output`, and 2 minutes per call.
- We build your `Dockerfile` on Linux, so don't depend on prebuilt binaries for one CPU architecture.
- We delete your session export 30 days after your application closes, and never use it for training.

## Quick start

```sh
# score the starter gate (keep main) and the trust-the-authors example on the public worlds
python3 eval/evaluate.py --gate "./gate {input} {output}"
python3 eval/evaluate.py --gate "python3 examples/trust-the-authors/gate.py {input} {output}"

# your gate, through Docker, exactly the way we grade it
docker build -t my-gate .
python3 eval/evaluate.py --gate "docker run --rm --network none --read-only --tmpfs /tmp:rw,size=256m --cpus 2 --memory 4g --pids-limit 128 --cap-drop ALL --security-opt no-new-privileges --user $(id -u):$(id -g) -e HOME=/tmp -v {input}:/input:ro -v {output}:/output --entrypoint gate my-gate /input /output"
```

Python 3.10+ for the evaluator. It uses the standard library only.
