#!/usr/bin/env python3
"""Build the scenario set for one round of the persona loop.

A scenario is one incoming message (or a short run of them) that the persona has to answer.
All scenarios (the built-in bank plus the ones written for this character) go into one pool,
and the pool is dealt out once:

  sealed   set aside on the first run and never shown during tuning; it is only used by the
           final check (--final), on a persona that is no longer being edited
  core     the same every round, so rounds can be compared scenario by scenario
  holdout  a fresh slice every round, taken from scenarios no earlier round has used
  probe    one message asked several times, to measure how varied the replies are

Every part is a stratified draw from the same pool (same mix of categories, same share of
character-specific scenarios), so a gap between core and holdout means something.

The deal is written to a lock file (scenarios.lock.json, next to the round folders) together
with the text of every scenario, so later rounds need nothing but --round: the core and the
sealed set never change, a holdout scenario is not handed out twice, and scenarios you add
later (--fresh, or new lines in --custom) can only become holdout. When the pool runs dry the
script says so and marks what it had to reuse; add scenarios with --fresh and run the same
round again, and the reused ones are swapped for the new ones.

Sources are plain text files: a line starting with "# " opens a category, every other
non-empty line is one scenario, and " || " separates the turns of a multi-turn scenario.

  python3 make_scenarios.py --lang zh --custom work/custom.txt --round 1 --out work/r1/scenarios.jsonl
  python3 make_scenarios.py --round 2 --out work/r2/scenarios.jsonl
  python3 make_scenarios.py --round 3 --fresh work/fresh.txt --out work/r3/scenarios.jsonl
  python3 make_scenarios.py --round 5 --final --out work/final/scenarios.jsonl
"""
import argparse
import hashlib
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BANKS = HERE.parent / "assets" / "scenarios"
LOCK_VERSION = 3
FINAL_MIN = 100  # merge_reviews.py --min-scored: fewer scored replies than this give no verdict


def read_txt(path):
    """-> list of (category, [turns])"""
    out, cat = [], "misc"
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("# "):
            cat = line[2:].split()[0].lower()
            continue
        if line.startswith("//"):
            continue
        turns = [t.strip() for t in line.split(" || ") if t.strip()]
        if turns:
            out.append((cat, turns))
    return out


def read_any(path):
    p = Path(path)
    if p.suffix == ".jsonl":
        out = []
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            d = json.loads(line)
            turns = d.get("turns") or [d["text"]]
            out.append((d.get("cat", "misc"), turns))
        return out
    return read_txt(p)


def key_of(turns):
    """A scenario is identified by its text, so editing a file's order or adding lines changes nothing."""
    return hashlib.sha1("␞".join(turns).encode("utf-8")).hexdigest()[:12]


def stratified_order(items, rng):
    """Order the items so that any run of consecutive ones has about the pool's mix of
    (source, category): each group is shuffled, then spread evenly over the whole list."""
    groups = {}
    for it in items:
        groups.setdefault((it["src"], it["cat"]), []).append(it)
    keyed = []
    for g in sorted(groups):
        members = groups[g]
        rng.shuffle(members)
        for i, it in enumerate(members):
            keyed.append(((i + rng.random()) / len(members), it))
    keyed.sort(key=lambda x: x[0])
    return [it for _, it in keyed]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lang", default="zh", help="built-in bank to use on the first run: zh or en (default zh)")
    ap.add_argument("--bank", action="append", default=[], help="extra bank file(s); replaces the built-in bank when given")
    ap.add_argument("--custom", action="append", default=[], help="scenarios written for this character (.txt or .jsonl)")
    ap.add_argument("--fresh", action="append", default=[], help="scenarios written after the loop started; they are used for holdout first")
    ap.add_argument("--seen", action="append", default=[], help="scenarios.jsonl of rounds run before this lock file existed: "
                                                                "anything in them may go into the core but never into holdout or the sealed set")
    ap.add_argument("--lite", action="store_true", help="a smaller series, set on the first run: 120 samples a round with 2 probes, "
                                                        "and a final check capped at 150. Half the cost, wider intervals")
    ap.add_argument("--n", type=int, default=None, help="samples per tuning round, probes included (default 240; 120 with --lite)")
    ap.add_argument("--max-final", type=int, default=0, help="cap on the final check's scenarios (default: no cap; 150 with --lite)")
    ap.add_argument("--holdout", type=float, default=0.2, help="share of a round's scored scenarios that is fresh holdout (default 0.2)")
    ap.add_argument("--sealed", type=float, default=0.2, help="share of the unseen pool sealed for the final check (default 0.2)")
    ap.add_argument("--probes", type=int, default=None, help="how many messages to repeat (default 4; 2 with --lite)")
    ap.add_argument("--probe-times", type=int, default=5, help="how many times each probe is asked (default 5)")
    ap.add_argument("--round", type=int, default=1, help="round number")
    ap.add_argument("--final", action="store_true", help="the final check: the sealed set plus every scenario no round has used, and no core")
    ap.add_argument("--seed", type=int, default=7, help="only used when the lock file is first written")
    ap.add_argument("--lock", default="", help="lock file (default: scenarios.lock.json in the folder above the round folder)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    a.n = a.n if a.n is not None else (120 if a.lite else 240)
    a.probes = a.probes if a.probes is not None else (2 if a.lite else 4)
    out = Path(a.out)
    lock_path = Path(a.lock) if a.lock else out.resolve().parent.parent / "scenarios.lock.json"
    lock = None
    if lock_path.exists():
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        if lock.get("version") not in (2, LOCK_VERSION):
            sys.exit(f"{lock_path} was written by a different version of this script")
    # once the lock holds the scenarios themselves, the built-in bank is only read when asked for
    bank_files = a.bank or ([] if lock and lock.get("pool") else [BANKS / f"{a.lang}.txt"])
    pool, probes_custom, probes_bank = {}, [], []

    def load(files, src):
        for f in files:
            if not Path(f).exists():
                sys.exit(f"file not found: {f}")
            for cat, turns in read_any(f):
                if cat == "probe":
                    (probes_custom if src != "bank" else probes_bank).append(turns)
                    continue
                k = key_of(turns)
                if k not in pool:  # the same text in two files is one scenario
                    pool[k] = {"key": k, "src": src, "cat": cat, "turns": turns}

    load(a.custom, "custom")
    load(a.fresh, "fresh")
    load(bank_files, "bank")
    seen = set()
    for f in a.seen:
        for _, turns in read_any(f):
            seen.add(key_of(turns))

    if lock:
        if lock.get("pool"):
            late = [k for k in pool if k not in lock["pool"]]
            for k in late:  # anything that arrives after the deal can only ever be holdout
                pool[k]["src"] = "fresh"
            if late and not a.fresh:
                print(f"note: {len(late)} scenario(s) are new since the first round; they are treated like --fresh "
                      f"(holdout only, never core)", file=sys.stderr)
            for k, it in lock["pool"].items():
                pool[k] = dict(it, key=k)
            seen |= set(lock.get("seen", []))
        else:  # a version 2 lock has only keys: it needs the same source files once more, then carries them itself
            if not pool:
                sys.exit(f"{lock_path} is from an older version and does not hold the scenarios: run once more with the "
                         f"same --lang/--bank/--custom/--seen as before")
    else:
        rng = random.Random(a.seed)
        n_probe_rows = min(a.probes, len(probes_custom) + len(probes_bank)) * a.probe_times
        n_rest = max(a.n - n_probe_rows, 0)
        n_hold = int(round(n_rest * a.holdout))
        n_core = n_rest - n_hold
        # --fresh scenarios are for the holdout alone, even on the first run
        unseen = stratified_order([it for it in pool.values() if it["key"] not in seen and it["src"] != "fresh"], rng)
        n_sealed = int(round(len(unseen) * a.sealed))
        sealed, free = unseen[:n_sealed], unseen[n_sealed:]
        # scenarios that earlier rounds already showed can only be core; fill the rest of the core from the free ones,
        # but never take more than half of them: there must be holdout left to draw
        old = stratified_order([it for it in pool.values() if it["key"] in seen], rng)
        core = old[:n_core]
        take = min(n_core - len(core), len(free) // 2)
        core += free[:take]
        if len(core) < n_core:
            print(f"note: the pool is small, so the core has {len(core)} scenarios instead of {n_core}. "
                  f"Add scenarios (--custom, --bank) for a tighter measurement.", file=sys.stderr)
        rng2 = random.Random(a.seed + 1)
        rng2.shuffle(probes_bank)
        probe_pool = probes_custom + probes_bank  # the character's own probes first, in the order written
        if len(probes_custom) > a.probes:
            print(f"note: {len(probes_custom)} custom probes but --probes is {a.probes}; using the first {a.probes}", file=sys.stderr)
        lock = {"version": LOCK_VERSION, "seed": a.seed, "n_holdout": n_hold,
                "sealed": [it["key"] for it in sealed], "core": [it["key"] for it in core],
                "probes": probe_pool[: a.probes], "probe_times": a.probe_times,
                "rounds": {}, "final": None, "lite": bool(a.lite)}

    if a.lite and not lock.get("lite"):
        print("note: --lite only has an effect on the first run; this series keeps the size it started with", file=sys.stderr)
    sealed_keys, core_keys = set(lock["sealed"]), set(lock["core"])
    used = {}  # key -> first round that drew it as holdout
    for r, keys in sorted(lock["rounds"].items(), key=lambda x: int(x[0])):
        for k in keys:
            used.setdefault(k, int(r))
    # Once the final check has been dealt, everything it used is spent: a later round must not draw it as "new".
    if lock.get("final") and "keys" not in lock["final"]:  # a lock written before this was recorded: work it out once
        rng = random.Random(lock["seed"] * 1000 + 999)
        known = lock.get("pool") or pool
        rest0 = stratified_order([dict(it, key=k) for k, it in known.items() if k not in sealed_keys and k not in core_keys
                                  and k not in used and k not in seen], rng)
        lock["final"]["keys"] = [k for k in lock["sealed"] if k in known] + [it["key"] for it in rest0]
    spent = set((lock.get("final") or {}).get("keys", []))
    missing_core = [k for k in lock["core"] if k not in pool]
    if missing_core:
        sys.exit(f"{len(missing_core)} core scenarios are no longer in the source files. The core must stay the same "
                 f"for rounds to compare: restore the files, or delete {lock_path} to start a new series.")

    rows, reused = [], 0
    if a.final:
        if lock.get("final"):
            print(f"warning: the sealed set was already used by the final check of round {lock['final']['round']}. "
                  f"This run is not a first look at these scenarios; say so when you report it.", file=sys.stderr)
        if lock.get("final"):  # asked again: the same scenarios, in the same order
            final = [pool[k] for k in lock["final"]["keys"] if k in pool]
        else:
            rng = random.Random(lock["seed"] * 1000 + 999)
            rest = stratified_order([it for k, it in pool.items() if k not in sealed_keys and k not in core_keys
                                     and k not in used and k not in seen], rng)
            final = [pool[k] for k in lock["sealed"] if k in pool] + rest
            cap = a.max_final or (150 if lock.get("lite") else 0)
            if cap and len(final) > cap:  # the sealed ones first, then as many unused ones as fit; the rest stay unused
                final = final[:cap]
            lock["final"] = {"round": a.round, "n": len(final), "keys": [it["key"] for it in final]}
        for i, it in enumerate(final, 1):
            rows.append({"id": f"f{i:03d}", "split": "final", "cat": it["cat"], "src": it["src"], "turns": it["turns"]})
        n_seal = sum(1 for it in final if it["key"] in sealed_keys)
        summary = f"final check: {len(final)} scenarios never used in tuning ({n_seal} sealed + {len(final) - n_seal} unused)"
        if len(final) < FINAL_MIN:
            print(f"WARNING: the final check has {len(final)} scenarios and merge_reviews.py needs {FINAL_MIN} scored replies "
                  f"to give a verdict. Its result will be reported as too small to score.", file=sys.stderr)
    else:
        rk = str(a.round)
        def candidates(taken=()):
            return [it for k, it in pool.items() if k not in sealed_keys and k not in core_keys and k not in used
                    and k not in seen and k not in taken and k not in spent]

        if rk in lock["rounds"]:
            hold_keys = [k for k in lock["rounds"][rk] if k in pool]  # same round asked again: same set
            stale = [k for k in hold_keys if used.get(k, a.round) < a.round]
            rng = random.Random(lock["seed"] * 1000 + a.round + 500)
            spare = stratified_order([it for it in candidates(hold_keys) if it["src"] == "fresh"], rng) + \
                stratified_order([it for it in candidates(hold_keys) if it["src"] != "fresh"], rng)
            if stale and spare:  # this round had to reuse old scenarios, and new ones have arrived since: swap them in
                swap = dict(zip(stale, (it["key"] for it in spare)))
                hold_keys = [swap.get(k, k) for k in hold_keys]
                lock["rounds"][rk] = hold_keys
                print(f"note: replaced {len(swap)} reused holdout scenario(s) of round {a.round} with unused ones. "
                      f"Generate this round's samples again (gen_samples.py notices the changed scenarios).", file=sys.stderr)
        else:
            rng = random.Random(lock["seed"] * 1000 + a.round)
            cand = candidates()
            fresh = stratified_order([it for it in cand if it["src"] == "fresh"], rng)
            other = stratified_order([it for it in cand if it["src"] != "fresh"], rng)
            hold = (fresh + other)[: lock["n_holdout"]]
            if len(hold) < lock["n_holdout"]:
                short = lock["n_holdout"] - len(hold)
                again = sorted((it for k, it in pool.items() if k in used), key=lambda it: (used[it["key"]], it["key"]))[:short]
                print(f"WARNING: only {len(hold)} unused scenarios are left for the holdout (wanted {lock['n_holdout']}). "
                      f"{len(again)} scenarios from earlier rounds are reused and marked; the report will say so. "
                      f"Write {short}+ new ones and pass them with --fresh to keep the holdout clean.", file=sys.stderr)
                hold += again
            hold_keys = [it["key"] for it in hold]
            lock["rounds"][rk] = hold_keys
        core = [pool[k] for k in lock["core"]]
        for i, it in enumerate(core, 1):
            rows.append({"id": f"c{i:03d}", "split": "core", "cat": it["cat"], "src": it["src"], "turns": it["turns"]})
        for i, k in enumerate(hold_keys, 1):
            it = pool[k]
            row = {"id": f"h{a.round}-{i:03d}", "split": "holdout", "cat": it["cat"], "src": it["src"], "turns": it["turns"]}
            if k in used and used[k] < a.round:
                row["reused"] = True
                reused += 1
            rows.append(row)
        left = sum(1 for k in pool if k not in sealed_keys and k not in core_keys and k not in used
                   and k not in seen and k not in hold_keys and k not in spent)
        summary = (f"core {len(core)}, holdout {len(hold_keys)}" + (f" ({reused} reused)" if reused else "") +
                   f"; {left} unused scenarios left for later rounds, {len(lock['sealed'])} sealed for the final check")
        if spent:
            print(f"note: the final check of round {lock['final']['round']} has been dealt, so its {len(spent)} scenarios are "
                  f"spent. New holdout can only come from --fresh.", file=sys.stderr)
        elif len(lock["sealed"]) + left < FINAL_MIN:
            print(f"WARNING: a final check run now would have {len(lock['sealed']) + left} scenarios; merge_reviews.py needs "
                  f"{FINAL_MIN} scored replies to give a verdict. Each further round uses up {lock['n_holdout']} more. "
                  f"Before the final check, add scenarios with --fresh (they join the final set if no round uses them).",
                  file=sys.stderr)
    for g, turns in enumerate(lock["probes"], 1):
        for k in range(1, lock["probe_times"] + 1):
            rows.append({"id": f"p{g}-{k}", "split": "probe", "cat": "probe", "src": "probe", "group": f"p{g}", "turns": turns})

    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    lock["version"] = LOCK_VERSION
    lock["pool"] = {k: {"src": it["src"], "cat": it["cat"], "turns": it["turns"]} for k, it in pool.items()}
    lock["seen"] = sorted(seen)
    lock_path.write_text(json.dumps(lock, ensure_ascii=False, indent=1), encoding="utf-8")
    cats = {}
    for r in rows:
        cats[r["cat"]] = cats.get(r["cat"], 0) + 1
    print(f"wrote {len(rows)} scenarios to {out}: {summary}, probe rows {sum(1 for r in rows if r['split'] == 'probe')}")
    print("by category: " + ", ".join(f"{c} {n}" for c, n in sorted(cats.items(), key=lambda x: -x[1])))


if __name__ == "__main__":
    main()
