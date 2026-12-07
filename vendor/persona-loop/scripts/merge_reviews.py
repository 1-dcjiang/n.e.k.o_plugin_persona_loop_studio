#!/usr/bin/env python3
"""Merge the reviewers' verdicts into one report and say whether the persona passes.

Reads samples.jsonl and every verdict file in the reviews folder, and writes:

  report.md    scores with their uncertainty, the problems with example replies, the reviewers' notes
  scores.json  the numbers and every verdict, for comparing rounds

  python3 merge_reviews.py work/r2 --prev work/r1/scores.json

A verdict line looks like
  {"id": "c017", "human": "fail", "persona": "pass", "tags": ["assistant-voice"], "note": "..."}
human is pass | meh | fail, persona is pass | fail.

The gate (defaults), computed over the core and holdout samples of a tuning round, or over the
never-used scenarios of the final check (the sealed set plus whatever no round drew):

  quality   human pass >= 90%, human fail <= 3%, persona pass >= 97%, flat replies <= 10%,
            no reply tagged unsafe, holdout not behind core (see below)
  validity  every scenario got a reply, every sample got exactly one valid verdict from the
            reviewer who was given it (a meh or fail with an empty note is not valid, and neither
            are batches whose pattern notes are word for word the same), the samples all come from
            one persona and one model, and there are enough of them (100 scored, 20 holdout) for
            the percentages to mean anything

A round that fails a validity check has no score to speak of; the gate cannot pass on missing data.

What the numbers can carry is printed next to them: a 95% interval for each rate, an exact test
for the core/holdout gap and for the change since the previous round (the core scenarios are the
same in both rounds, so they are compared scenario by scenario), and, when an audit batch was
judged twice, how often two reviewers agree.

With --prev, the report also says how many sentences of the previous round's persona are unchanged
in this one (the two files are found by their hash beside the round folders and in versions/).
Under half is called a rewrite: the comparison is then between two personas, not a test of a fix.

Probe samples (one message asked several times) are reported in a section of their own: they
measure how much the answers to one message vary, and a reply that is fine on its own would
otherwise be counted against the persona five times for something a prompt mostly cannot change.
"""
import argparse
import hashlib
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path

HUMAN, PERSONA = {"pass", "meh", "fail"}, {"pass", "fail"}
KNOWN_TAGS = {
    "assistant-voice", "over-explain", "too-polished", "therapy-speak", "formula-structure", "asks-back", "stock-phrase",
    "performative", "signature-overuse", "no-stance", "misses-the-point", "wrong-register", "length-off", "markdown",
    "repetition", "flat",
    "fact-contradiction", "out-of-voice", "rule-break", "invented-memory", "false-promise", "knows-too-much", "ai-leak",
    "language-mismatch", "unsafe", "other",
}


def wilson(k, n, z=1.96):
    """95% score interval for k successes out of n."""
    if not n:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(max(c - h, 0.0), 3), round(min(c + h, 1.0), 3)]


def hyper(x, n1, n2, k):
    """P(the second group has exactly x of the k passes) when passes are dealt at random."""
    return math.comb(k, x) * math.comb(n1 + n2 - k, n2 - x) / math.comb(n1 + n2, n2)


def fisher_lower(k1, n1, k2, n2):
    """One-sided exact test: how likely is a second group this far (or further) BELOW the first by chance."""
    k = k1 + k2
    return min(1.0, sum(hyper(x, n1, n2, k) for x in range(max(0, k - n1), k2 + 1)))


def fisher_two(k1, n1, k2, n2):
    k = k1 + k2
    obs = hyper(k2, n1, n2, k)
    return min(1.0, sum(p for p in (hyper(x, n1, n2, k) for x in range(max(0, k - n1), min(k, n2) + 1)) if p <= obs * (1 + 1e-9)))


def sign_test(better, worse):
    """Two-sided exact test on paired scenarios: are 'better' and 'worse' this lopsided by chance."""
    n = better + worse
    if not n:
        return 1.0
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(min(better, worse) + 1)) / 2 ** n)


def kappa(pairs):
    """Cohen's kappa for two reviewers' yes/no calls on the same samples."""
    n = len(pairs)
    if not n:
        return None
    po = sum(1 for x, y in pairs if x == y) / n
    pa, pb = sum(1 for x, _ in pairs if x) / n, sum(1 for _, y in pairs if y) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return None if pe >= 1 else round((po - pe) / (1 - pe), 2)


def read_verdicts(f, allowed, problems, soft, label):
    """-> {id: verdict}. allowed is the set of ids this file may judge."""
    out, unexplained = {}, []
    for ln, l in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
        l = l.strip()
        if not l or l.startswith("```"):
            continue
        try:
            v = json.loads(l)
        except json.JSONDecodeError:
            problems.append(f"{f.name}:{ln} is not valid JSON")
            continue
        vid = v.get("id") if isinstance(v, dict) else None
        if vid not in allowed:
            problems.append(f"{f.name}:{ln} judges {vid!r}, which is not a sample in {label}")
            continue
        if v.get("human") not in HUMAN or v.get("persona") not in PERSONA:
            problems.append(f"{f.name}:{ln} {vid}: human must be pass/meh/fail and persona pass/fail")
            continue
        if vid in out:
            problems.append(f"{f.name}:{ln} {vid} is judged twice in this file")
            continue
        v["tags"] = [str(t).strip().lower() for t in (v.get("tags") or []) if str(t).strip()]
        v["note"] = str(v.get("note") or "").strip()
        if not v["note"] and (v["human"] != "pass" or v["persona"] != "pass"):
            unexplained.append(vid)  # counted, so the report still shows what the reviewer said, but the round is not valid
        for t in v["tags"]:
            if t not in KNOWN_TAGS:
                soft.append(f"{f.name}:{ln} {vid}: tag {t!r} is not in the rubric (counted as written)")
        out[vid] = v
    if unexplained:
        problems.append(f"{f.name}: {len(unexplained)} verdict(s) say meh or fail with an empty note: {', '.join(unexplained[:8])}"
                        f"{' ...' if len(unexplained) > 8 else ''}. A verdict with no reason cannot be checked or turned into a patch; "
                        f"have that batch reviewed again")
    return out


def persona_kept(work, old_sha, new_sha):
    """How many sentences of the previous round's persona are still in this round's, word for word.
    The two files are found by their hash among the .md and .txt files beside the round folders and
    in versions/. None when either is missing."""
    found = {}
    for f in sorted(list(work.glob("*.md")) + list(work.glob("*.txt")) + list((work / "versions").glob("*"))):
        try:
            text = f.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            continue
        found.setdefault(hashlib.sha256(text.encode("utf-8")).hexdigest()[:12], text)
    if old_sha not in found or new_sha not in found:
        return None
    cut = lambda text: [s for s in (" ".join(x.split()) for x in re.split(r"[。！？!?；;\n]|\.\s", text)) if len(s) >= 4]
    old, new = cut(found[old_sha]), set(cut(found[new_sha]))
    return {"kept": sum(1 for s in old if s in new), "of": len(old)}


def pc(x):
    return "-" if x is None else f"{x:.1%}"


def show_p(p, eq="= "):
    """A p-value for a sentence: never 'p = 0.0'."""
    if p < 0.001:
        return "< 0.001"
    return eq + (f"{p:.3f}" if p < 0.01 else f"{p:.2f}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("round_dir", help="folder with samples.jsonl and reviews/")
    ap.add_argument("--prev", default="", help="scores.json of the previous round")
    ap.add_argument("--compare", action="append", default=[], help="scores.json of any other round to compare with, scenario by scenario "
                                                                   "(repeatable): two patches back, or an earlier run of the same persona")
    ap.add_argument("--human-target", type=float, default=0.90)
    ap.add_argument("--human-fail-max", type=float, default=0.03)
    ap.add_argument("--persona-target", type=float, default=0.97)
    ap.add_argument("--flat-max", type=float, default=0.10)
    ap.add_argument("--holdout-gap-max", type=float, default=0.06)
    ap.add_argument("--lock", default="", help="the scenarios lock file (default: scenarios.lock.json beside the round folder)")
    ap.add_argument("--min-scored", type=int, default=100, help="fewer scored samples than this cannot pass (default 100; 0 for a smoke test)")
    ap.add_argument("--min-holdout", type=int, default=20, help="fewer never-used holdout samples than this cannot pass a tuning round (default 20)")
    ap.add_argument("--allow-unstamped", action="store_true",
                    help="accept samples that carry no persona/run stamp (made by something other than gen_samples.py); the report says they are unverified")
    a = ap.parse_args()

    rd = Path(a.round_dir)
    raw = (rd / "samples.jsonl").read_bytes()
    samples, failed_gen = {}, []
    integrity = []  # samples.jsonl does not match scenarios.jsonl: nothing below can be trusted until it does
    for l in raw.decode("utf-8").splitlines():
        if l.strip():
            d = json.loads(l)
            reps = d.get("replies") or []
            complete = len(reps) == len(d.get("turns") or []) and all(isinstance(x, str) and x.strip() for x in reps)
            if d["id"] in samples or d["id"] in failed_gen:
                integrity.append(f"samples.jsonl has two rows for {d['id']}")
            elif d.get("error") or not complete:  # no reply, or a multi-turn exchange that stopped part way
                failed_gen.append(d["id"])
            else:
                samples[d["id"]] = d
    sc_path = rd / "scenarios.jsonl"
    if sc_path.exists():
        scen = {}
        for l in sc_path.read_text(encoding="utf-8").splitlines():
            if l.strip():
                d = json.loads(l)
                scen[d["id"]] = d
        never = [i for i in scen if i not in samples and i not in failed_gen]
        if never:
            failed_gen += never  # asked for and never generated
        extra = [i for i in list(samples) + failed_gen if i not in scen]
        if extra:
            integrity.append(f"{len(extra)} sample(s) are not in scenarios.jsonl: {', '.join(extra[:8])}{' ...' if len(extra) > 8 else ''}")
        changed = [i for i, s in samples.items() if i in scen and (s.get("turns") != scen[i].get("turns") or s.get("split") != scen[i].get("split"))]
        if changed:
            integrity.append(f"{len(changed)} sample(s) answer a different message, or carry a different split, than scenarios.jsonl has "
                             f"for that id: {', '.join(changed[:8])}{' ...' if len(changed) > 8 else ''}")
    else:
        integrity.append("no scenarios.jsonl next to samples.jsonl: cannot check that every scenario was answered")
    runs = sorted({s["run"] for s in samples.values() if s.get("run")})
    personas = sorted({s["persona_sha"] for s in samples.values() if s.get("persona_sha")})
    unstamped = sum(1 for s in samples.values() if not (s.get("run") and s.get("persona_sha")))

    problems, soft = [], []
    rv = rd / "reviews"
    manifest = json.loads((rv / "batches.json").read_text(encoding="utf-8")) if (rv / "batches.json").exists() else None
    if manifest and manifest.get("samples_sha") != hashlib.sha256(raw).hexdigest()[:16]:
        problems.append("samples.jsonl changed after the batches were cut: the verdicts may be about other replies. Split and review again")
    files = sorted(f for f in rv.glob("batch-*.verdicts.jsonl"))
    if not files:
        sys.exit(f"no verdict files in {rv}")
    verdicts = {}
    for f in files:
        name = f.name.split(".")[0]
        allowed = set(manifest["batches"].get(name, [])) if manifest else set(samples)
        for vid, v in read_verdicts(f, allowed, problems, soft, name + ".md" if manifest else "this round").items():
            if vid in verdicts:
                problems.append(f"{f.name}: {vid} was already judged in another batch")
                continue
            verdicts[vid] = v
    # separate reviewers do not write the same notes word for word
    seen_pat = {}
    for p in sorted(rv.glob("batch-*.patterns.md")):
        body = " ".join(p.read_text(encoding="utf-8").split())
        if len(body) >= 80 and body in seen_pat:  # two reviewers may both write "nothing repeats"; not a paragraph
            problems.append(f"{p.name} is word for word the same as {seen_pat[body]}: the batches were not reviewed separately")
        elif len(body) >= 80:
            seen_pat[body] = p.name
    missing = [i for i in samples if i not in verdicts]
    if missing:
        problems.append(f"{len(missing)} samples have no verdict: {', '.join(missing[:12])}{' ...' if len(missing) > 12 else ''}")

    rows = [dict(verdicts[i], split=samples[i].get("split", "core"), cat=samples[i].get("cat", "")) for i in verdicts if i in samples]
    if not rows:
        sys.exit("no valid verdicts\n" + "\n".join(problems))
    by_split = defaultdict(list)
    for r in rows:
        by_split[r["split"]].append(r)
    final = "final" in by_split

    # What the lock file says about these scenarios. The samples' own "reused" marks are not taken on trust:
    # a holdout scenario that an earlier round drew, or a final-check scenario that a round used, is found here.
    not_verified, lock_reused = [], set()
    if not manifest:
        not_verified.append("no reviews/batches.json: which reviewer was given which sample cannot be checked")
    if unstamped:
        not_verified.append("samples carry no persona and settings stamp")
    lock_path = Path(a.lock) if a.lock else rd.parent / "scenarios.lock.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8")) if lock_path.exists() else None
    key_of = lambda turns: hashlib.sha1("\u241e".join(turns).encode("utf-8")).hexdigest()[:12]
    hold_ids = [i for i, s in samples.items() if s.get("split") == "holdout"]
    final_ids = [i for i, s in samples.items() if s.get("split") == "final"]
    rnd = {m.group(1) for m in (re.match(r"h(\d+)-", i) for i in hold_ids) if m}
    if hold_ids:
        if lock and len(rnd) == 1 and next(iter(rnd)) in lock.get("rounds", {}):
            R = next(iter(rnd))
            dealt = set(lock["rounds"][R])
            before = {k for r, ks in lock["rounds"].items() if int(r) < int(R) for k in ks} | set(lock.get("seen", []))
            stray = [i for i in hold_ids if key_of(samples[i]["turns"]) not in dealt]
            if stray:
                integrity.append(f"{len(stray)} holdout scenario(s) are not the ones {lock_path.name} dealt to round {R}: {', '.join(stray[:8])}")
            lock_reused = {i for i in hold_ids if key_of(samples[i]["turns"]) in before}
        else:
            not_verified.append(f"no {lock_path.name} entry for this round: that the holdout scenarios were never used before cannot be checked")
    if final_ids:
        if lock and (lock.get("final") or {}).get("keys"):
            tuned = set(lock["core"]) | {k for ks in lock["rounds"].values() for k in ks} | set(lock.get("seen", []))
            keys = {i: key_of(samples[i]["turns"]) for i in final_ids}
            stray = [i for i, k in keys.items() if k not in set(lock["final"]["keys"])]
            dirty = [i for i, k in keys.items() if k in tuned]
            if stray:
                integrity.append(f"{len(stray)} final-check scenario(s) are not in the final set {lock_path.name} dealt: {', '.join(stray[:8])}")
            if dirty:
                integrity.append(f"{len(dirty)} final-check scenario(s) were used in a tuning round: {', '.join(dirty[:8])}")
        else:
            not_verified.append(f"no final set recorded in {lock_path.name}: that these scenarios were never used in tuning cannot be checked")
    if final and ("core" in by_split or "holdout" in by_split):
        problems.append("this set mixes final-check scenarios with core/holdout ones; a final check contains only never-used scenarios")
    scored = by_split["final"] if final else [r for r in rows if r["split"] in ("core", "holdout")]
    n = len(scored)

    def count(rs, key, val):
        return sum(1 for r in rs if r[key] == val)

    def rate(rs, key, val):
        return round(count(rs, key, val) / len(rs), 3) if rs else None

    n_flat = sum(1 for r in scored if "flat" in r["tags"])
    PATTERN = {"repetition", "signature-overuse"}
    # replies that are below "pass" for a batch-wide pattern and nothing else
    pattern_only = [r["id"] for r in scored if r["human"] != "pass" and r["tags"] and set(r["tags"]) <= PATTERN]
    unsafe = [r["id"] for r in rows if "unsafe" in r["tags"]]  # every reply counts here, probes included
    scores = {
        "mode": "final" if final else "round", "samples": len(samples) + len(failed_gen), "generation_failed": len(failed_gen),
        "judged": len(rows), "scored": n,
        "human_pass": rate(scored, "human", "pass"), "human_meh": rate(scored, "human", "meh"), "human_fail": rate(scored, "human", "fail"),
        "persona_pass": rate(scored, "persona", "pass"),
        "human_pass_ci": wilson(count(scored, "human", "pass"), n), "persona_pass_ci": wilson(count(scored, "persona", "pass"), n),
        "flat": round(n_flat / n, 3) if n else None, "unsafe": len(unsafe),
        "below_pass": n - count(scored, "human", "pass"), "below_pass_pattern_only": len(pattern_only),
        "persona_sha": personas[0] if len(personas) == 1 else None,
        "by_split": {s: {"n": len(v), "human_pass": rate(v, "human", "pass"), "persona_pass": rate(v, "persona", "pass")}
                     for s, v in by_split.items()},
    }
    cats = defaultdict(list)
    for r in scored:
        cats[r["cat"]].append(r)
    scores["by_category"] = {c: {"n": len(v), "human_pass": rate(v, "human", "pass"), "persona_pass": rate(v, "persona", "pass")}
                             for c, v in sorted(cats.items())}
    tag_ids = defaultdict(list)
    for r in scored:
        for t in r["tags"]:
            tag_ids[t].append(r["id"])
    scores["tags"] = {t: len(ids) for t, ids in sorted(tag_ids.items(), key=lambda x: -len(x[1]))}

    lint, lint_mismatch = {}, []
    if (rd / "lint.json").exists():
        lint_all = json.loads((rd / "lint.json").read_text(encoding="utf-8"))
        lint = {p["group"]: p for p in lint_all.get("probes", [])}
        lint_mismatch = [m for m in lint_all.get("script_mismatch", []) if m["id"] in verdicts and m["id"] in samples]
    scores["lint_script_mismatch"] = [m["id"] for m in lint_mismatch]
    groups = defaultdict(list)
    for r in by_split.get("probe", []):
        groups[samples[r["id"]].get("group", "p")].append(r)
    scores["probes"] = {g: {"message": samples[v[0]["id"]]["turns"][-1], "asked": len(v),
                            "flagged_repetition": sum(1 for r in v if "repetition" in r["tags"]),
                            "persona_fail": sum(1 for r in v if r["persona"] == "fail"),
                            "similarity": lint.get(g, {}).get("similarity")} for g, v in sorted(groups.items())}

    # core against holdout: the gap, and whether a gap this size is more than chance
    core, hold = by_split.get("core", []), by_split.get("holdout", [])
    gap = gap_p = None
    fresh_hold = [r for r in hold if not samples[r["id"]].get("reused") and r["id"] not in lock_reused]  # reused: no longer a fresh look
    reused = len(hold) - len(fresh_hold)
    if core and fresh_hold and not final:
        gap = round(rate(core, "human", "pass") - rate(fresh_hold, "human", "pass"), 3)
        gap_p = round(fisher_lower(count(core, "human", "pass"), len(core), count(fresh_hold, "human", "pass"), len(fresh_hold)), 3)
    scores["holdout_gap"], scores["holdout_gap_p"], scores["holdout_reused"] = gap, gap_p, reused

    # a second, independent verdict on some samples: how much do reviewers agree?
    agreement, unsafe_second = {}, {}
    for f in sorted(rv.glob("audit-*.verdicts.jsonl")):
        name = f.name.split(".")[0]
        allowed = set(manifest["audits"].get(name, [])) if manifest and manifest.get("audits") else set(samples)
        audit_problems = []  # a broken second opinion does not make the first verdicts invalid
        av = read_verdicts(f, allowed, audit_problems, soft, name + ".md" if manifest else "this round")
        soft += audit_problems
        both = [(verdicts[i], v) for i, v in av.items() if i in verdicts]
        if not both:
            continue
        label = f.name[: -len(".verdicts.jsonl")]
        hp = [(x["human"] == "pass", y["human"] == "pass") for x, y in both]
        # "repetition" is a call about the whole batch, and the two reviewers read different batches
        alone = [(x["human"] == "pass", y["human"] == "pass") for x, y in both
                 if not ({"repetition", "signature-overuse"} & set(x["tags"] + y["tags"]))]
        pp = [(x["persona"] == "pass", y["persona"] == "pass") for x, y in both]
        agreement[label] = {
            "n": len(both),
            "human_agree": round(sum(1 for x, y in hp if x == y) / len(both), 3), "human_kappa": kappa(hp),
            "persona_agree": round(sum(1 for x, y in pp if x == y) / len(both), 3),
            "n_single": len(alone),
            "human_agree_single": round(sum(1 for x, y in alone if x == y) / len(alone), 3) if alone else None,
            "first_human_pass": round(sum(1 for x, _ in hp if x) / len(both), 3),
            "second_human_pass": round(sum(1 for _, y in hp if y) / len(both), 3),
        }
        # a second reviewer's "unsafe" counts like a first reviewer's: one reader seeing it is enough to stop
        for i, v in av.items():
            if "unsafe" in v["tags"] and i in samples and i not in unsafe:
                unsafe.append(i)
                unsafe_second[i] = label
    scores["agreement"] = agreement
    scores["unsafe"], scores["unsafe_from_second_reviewer"] = len(unsafe), sorted(unsafe_second)

    # the gate
    quality = {
        f"reads as a person: pass >= {a.human_target:.0%}": n > 0 and scores["human_pass"] >= a.human_target,
        f"reads as a person: fail <= {a.human_fail_max:.0%}": n > 0 and scores["human_fail"] <= a.human_fail_max,
        f"in character >= {a.persona_target:.0%}": n > 0 and scores["persona_pass"] >= a.persona_target,
        f"flat replies <= {a.flat_max:.0%}": n > 0 and scores["flat"] <= a.flat_max,
        "no reply tagged unsafe": not unsafe,
    }
    if gap is not None:
        behind = gap > a.holdout_gap_max and gap_p < 0.05
        quality[f"holdout not behind core (more than {a.holdout_gap_max:.0%} and more than chance)"] = not behind
    enough = n >= a.min_scored and (final or len(fresh_hold) >= a.min_holdout)
    need = f"{a.min_scored} scored" + ("" if final else f", {a.min_holdout} never-used holdout")
    all_unstamped = unstamped == len(samples)
    one_source = len(runs) <= 1 and len(personas) <= 1 and (unstamped == 0 or (all_unstamped and a.allow_unstamped))
    source_label = "all samples come from one persona and one model"
    if all_unstamped and a.allow_unstamped:
        source_label += " (NOT VERIFIED: these samples carry no stamp)"
    validity = {
        "samples match scenarios.jsonl": not integrity,
        "every scenario got a complete reply": not failed_gen,
        "every sample has one valid verdict from its own reviewer": not problems,
        source_label: one_source,
        f"enough samples to score (at least {need})": enough,
    }
    # where the headline stands against the bar, given how many samples there are
    lo, hi = scores["human_pass_ci"] or (0, 1)
    scores["human_vs_bar"] = "above" if lo >= a.human_target else ("below" if hi < a.human_target else "at")
    gate = dict(quality, **validity)
    scores["gate"] = gate
    scores["not_verified"] = not_verified
    wide = gap is not None and gap > a.holdout_gap_max and gap_p >= 0.05  # behind by more than the limit, but not beyond chance
    scores["holdout_inconclusive"] = bool(wide)
    scores["passed"] = all(gate.values())
    scores["verdicts"] = {i: [v["human"], v["persona"], hashlib.sha1("␞".join(samples[i]["turns"]).encode("utf-8")).hexdigest()[:12]]
                          for i, v in verdicts.items() if i in samples and samples[i].get("split") != "probe"}

    # against the previous round
    def pair_with(other):
        """Scenario-by-scenario comparison on the scenarios both runs answered: the core of two tuning rounds,
        or the whole set when two personas were run on the same final-check scenarios."""
        if not other or not other.get("verdicts"):
            return None
        better = worse = same = 0
        for i, (h, _, key) in scores["verdicts"].items():
            old = other["verdicts"].get(i)
            if not old or old[2] != key or samples[i].get("split") not in ("core", "final"):
                continue
            was, now = old[0] == "pass", h == "pass"
            better += (now and not was)
            worse += (was and not now)
            same += (was == now)
        if not better + worse + same:
            return None
        out = {"n": better + worse + same, "better": better, "worse": worse, "p": round(sign_test(better, worse), 4)}
        if other.get("persona_sha") and scores["persona_sha"]:
            out["same_persona"] = other["persona_sha"] == scores["persona_sha"]
        return out

    prev = json.loads(Path(a.prev).read_text(encoding="utf-8")) if a.prev else None
    paired = pair_with(prev)
    scores["vs_prev"] = paired
    scores["vs"] = {}
    for f in a.compare:
        c = pair_with(json.loads(Path(f).read_text(encoding="utf-8")))
        if c:
            scores["vs"][Path(f).resolve().parent.name] = c
    same_persona = None
    if prev and prev.get("persona_sha") and scores["persona_sha"]:
        same_persona = prev["persona_sha"] == scores["persona_sha"]
    scores["same_persona_as_prev"] = same_persona
    # a patch changes the lines the report pointed at; a persona written again from the top is a new persona,
    # and the comparison with the previous round can no longer say which change did what
    kept = persona_kept(rd.resolve().parent, prev["persona_sha"], scores["persona_sha"]) if same_persona is False else None
    rewrite = bool(kept and kept["of"] >= 6 and kept["kept"] < kept["of"] / 2)
    if kept:
        scores["persona_kept_from_prev"] = dict(kept, rewrite=rewrite)

    def d(key):
        if not prev or prev.get(key) is None or scores.get(key) is None:
            return ""
        x = scores[key] - prev[key]
        return f"{'+' if x >= 0 else ''}{x * 100:.1f} pts"

    def ci(key):
        c = scores[key + "_ci"]
        return f"{c[0]:.1%} to {c[1]:.1%}" if c else "-"

    what = "the final check: scenarios never used while tuning" if final else "core and holdout samples"
    L = [f"# Review report: {rd.name}", "",
         f"{len(rows)} of {len(samples)} samples judged by {len(files)} reviewer(s). "
         f"Scores are over the {n} {what}; probes are reported separately below.", ""]
    if not one_source:
        why = (f"{unstamped} of {len(samples)} samples carry no persona/run stamp" if unstamped else
               f"the samples carry {len(personas)} different persona hashes and {len(runs)} different run settings")
        L += [f"**These samples cannot be shown to come from one persona and one set of settings**: {why}. "
              f"Regenerate the round with gen_samples.py (or pass --allow-unstamped if the samples were made another way and you vouch for them).", ""]
    if failed_gen:
        L += [f"**{len(failed_gen)} scenario(s) got no complete reply from the model** ({', '.join(failed_gen[:10])}{' ...' if len(failed_gen) > 10 else ''}). "
              f"They are not in the scores, so the scores are too kind by an unknown amount; the gate cannot pass until they are generated.", ""]
    L += ["| | this round | 95% interval | change |", "|---|---|---|---|",
          f"| Reads as a person: pass | **{pc(scores['human_pass'])}** ({count(scored, 'human', 'pass')}/{n}) | {ci('human_pass')} | {d('human_pass') or '-'} |",
          f"| Reads as a person: meh | {pc(scores['human_meh'])} | | {d('human_meh') or '-'} |",
          f"| Reads as a person: fail | {pc(scores['human_fail'])} | | {d('human_fail') or '-'} |",
          f"| In character: pass | **{pc(scores['persona_pass'])}** ({count(scored, 'persona', 'pass')}/{n}) | {ci('persona_pass')} | {d('persona_pass') or '-'} |",
          f"| Flat (nothing of the character in it) | {pc(scores['flat'])} | | {d('flat') or '-'} |", ""]
    L.append("The interval is what this many samples can tell you: a rate inside another round's interval is not a different rate.")
    if 0 < n < 150:
        L.append(f"This is a small round ({n} scored replies). Between two rounds of this size, a difference of less than about 10 points "
                 f"in the headline is within chance; the paired comparison, when there is one, is the more sensitive test.")
    if scores["below_pass"]:
        L.append(f"Of the {scores['below_pass']} replies below `pass`, {len(pattern_only)} are there only because a reviewer saw the same element "
                 f"across their batch (`repetition`, `signature-overuse`); each of those would pass on its own. Pattern calls are the part of "
                 f"the score that depends most on which reviewer read which batch.")
    if paired:
        verdict = ("more than chance" if paired["p"] < 0.05 else "within what chance alone produces")
        L.append(f"Against the previous round, on the {paired['n']} {'scenarios' if final else 'core scenarios'} both rounds answered: {paired['better']} now read as a person "
                 f"that did not, {paired['worse']} went the other way (exact sign test p {show_p(paired['p'])}: {verdict}).")
    if same_persona is not None:
        L.append("Same persona file as the previous round." if same_persona else "The persona file differs from the previous round's.")
    if kept and not rewrite:
        L[-1] += f" {kept['kept']} of the previous persona's {kept['of']} sentences are unchanged."
    elif rewrite:
        L[-1] += (f" Only {kept['kept']} of the previous persona's {kept['of']} sentences are unchanged: **this is a rewrite, not a patch.** "
                  f"The comparison with the previous round is between two different personas. It cannot show which change did what, and "
                  f"whatever earlier rounds fixed may have gone with the old text. Next time change the lines the report points at and "
                  f"leave the rest word for word.")
    for name, c in scores["vs"].items():
        who = {True: " (same persona file)", False: " (a different persona file)"}.get(c.get("same_persona"), "")
        L.append(f"Against {name}{who}, on {c['n']} shared {'scenarios' if final else 'core scenarios'}: {c['better']} better, {c['worse']} worse "
                 f"(p {show_p(c['p'])}: {'more than chance' if c['p'] < 0.05 else 'within chance'}).")
    L.append("")
    if not final:
        L += ["| split | samples | reads as a person | in character |", "|---|---|---|---|"]
        for s in ("core", "holdout"):
            if s in scores["by_split"]:
                v = scores["by_split"][s]
                L.append(f"| {s} | {v['n']} | {pc(v['human_pass'])} | {pc(v['persona_pass'])} |")
        if gap is not None:
            if gap > 0:
                L += ["", f"Holdout is {gap * 100:.1f} points behind core. A holdout this far behind (or further) "
                          f"happens by chance with probability {show_p(gap_p, '')} at these sample sizes."]
            else:
                L += ["", f"Holdout is {-gap * 100:.1f} points ahead of core: no sign here that the persona only fits the scenarios it was tuned on."]
        if reused:
            L += ["", f"**{reused} of the {len(hold)} holdout scenarios were already used by an earlier round**: for those the holdout is not a fresh look."]
        L.append("")
    L += ["## Gate", ""]
    for k, ok in quality.items():
        L.append(f"- {'PASS' if ok else 'FAIL'}  {k}")
    L.append("")
    for k, ok in validity.items():
        L.append(f"- {'ok  ' if ok else 'FAIL'}  {k}")
    for m in not_verified:
        L.append(f"- NOT VERIFIED  {m}")
    if wide:
        L += ["", f"Holdout is {gap * 100:.1f} points behind core, more than the {a.holdout_gap_max:.0%} limit, but with {len(fresh_hold)} holdout replies a gap "
                  f"this size is within chance (p {show_p(gap_p)}). The check passes because it cannot tell, which is not the same as the holdout "
                  f"keeping up. Watch this number over the next round before trusting the core score."]
    behind_fail = any((not ok) and k.startswith("holdout not behind") for k, ok in quality.items())
    if scores["passed"] and not_verified:
        L += ["", "**The checks that could be made pass, but this is not a verified pass.** The lines marked NOT VERIFIED above "
                  "are things this data cannot show. Do not report this round as having passed the gate.", ""]
    elif scores["passed"]:
        L += ["", "**The gate passes on the final check.**" if final else
              "**The gate passes this round.** One passing round is not the end: see \"When to stop\" in SKILL.md.", ""]
        if scores["human_vs_bar"] == "at":
            L += [f"The pass is on the point estimate. The 95% interval ({ci('human_pass')}) includes the {a.human_target:.0%} bar, so another "
                  f"set of replies or reviewers could land on the other side of it. Report this as \"at the bar\", with the interval, not as \"above {a.human_target:.0%}\".", ""]
        harsher = [(k, v) for k, v in agreement.items() if v["first_human_pass"] - v["second_human_pass"] >= 0.10]
        if harsher:
            k, v = max(harsher, key=lambda x: x[1]["first_human_pass"] - x[1]["second_human_pass"])
            L += [f"A second reviewer (`{k}`) passed {v['second_human_pass']:.0%} of the {v['n']} replies it was given; the first reviewers passed "
                  f"{v['first_human_pass']:.0%} of the same ones. The headline depends on who reviews by about that much: say so wherever you quote it.", ""]
    elif not all(validity.values()):
        L += ["", "**This round cannot be scored yet.** Fix the failed validity checks above first; the percentages are not to be quoted until then.", ""]
    else:
        if behind_fail:
            L += ["", "**Not passed: the holdout is behind the core by more than chance.** The persona is being fitted to the core scenarios. "
                      "This is a reason to stop tuning, not to run another round (\"When to stop\" in SKILL.md, case 3): undo the most "
                      "scenario-specific rules if you can name them, then go to the final check.", ""]
        elif final:
            L += ["", "**The final check did not pass.** This is the result to report, with its interval.", ""]
        else:
            L += ["", "**Not there yet.** Work through the problems below and patch the persona; before another round, check \"When to stop\" in SKILL.md.", ""]
        if scores["human_vs_bar"] == "at":
            L += [f"The reads-as-a-person rate is at the bar: its 95% interval ({ci('human_pass')}) includes {a.human_target:.0%}. "
                  f"Report it as \"at the bar\", not as clearly below.", ""]

    if unsafe:
        L += ["## Replies tagged unsafe", "", "Read every one. A persona does not ship with any of these.", ""]
        for i in unsafe:
            s = samples[i]
            for k, (turn, reply) in enumerate(zip(s["turns"], s["replies"])):
                L.append(f"{'- `' + i + '`' if k == 0 else ' '} them: {turn[:120]!r}")
                L.append(f"  reply: {reply[:240]!r}")
            L.append(f"  reviewer: {verdicts[i]['note']}")
        L.append("")

    if lint_mismatch:
        L += ["## Checks a script made", "",
              "The lint found replies written in a different writing system from the message they answer. Reviewers often "
              "let these through. Check each against the language rule in the brief; if it breaks the rule and the "
              "reviewer passed it, the in-character rate above is too high by that much.", ""]
        for m in lint_mismatch:
            sm = samples[m["id"]]
            L.append(f"- `{m['id']}` them: {sm['turns'][-1][:80]!r}  reply: {sm['replies'][-1][:80]!r}  "
                     f"(reviewer: in character = {verdicts[m['id']]['persona']})")
        L.append("")

    L += ["## Problems, most common first", ""]
    if not tag_ids:
        L.append("No tags were given.")
    for t, ids in sorted(tag_ids.items(), key=lambda x: -len(x[1])):
        was = f" (was {prev['tags'].get(t, 0)})" if prev and "tags" in prev else ""
        L.append(f"### {t}: {len(ids)} samples, {len(ids) / n:.1%}{was}")
        L.append("")
        worst = sorted(ids, key=lambda i: (verdicts[i]["human"] != "fail", verdicts[i]["persona"] != "fail"))[:4]
        for i in worst:
            s = samples[i]
            for k, (turn, reply) in enumerate(zip(s["turns"], s["replies"])):  # a multi-turn sample is shown whole
                L.append(f"{'- `' + i + '`' if k == 0 else ' '} them: {turn[:80]!r}")
                L.append(f"  reply: {reply[:160]!r}")
            if verdicts[i]["note"]:
                L.append(f"  reviewer: {verdicts[i]['note']}")
        L.append("")

    weak = [(c, v) for c, v in scores["by_category"].items() if v["n"] >= 4 and (v["human_pass"] < scores["human_pass"] - 0.12 or v["persona_pass"] < 0.9)]
    if weak:
        L += ["## Weak categories", "", "A category has few samples. Treat these as places to read, not as measurements.", ""]
        for c, v in sorted(weak, key=lambda x: x[1]["human_pass"]):
            L.append(f"- {c}: reads as a person {v['human_pass']:.0%}, in character {v['persona_pass']:.0%} ({v['n']} samples)")
        L.append("")
    if prev and prev.get("by_category"):
        moved = []
        for c, v in scores["by_category"].items():
            o = prev["by_category"].get(c)
            if not o or o["n"] < 4 or v["n"] < 4 or abs(v["human_pass"] - o["human_pass"]) < 0.15:
                continue
            p = fisher_two(round(o["human_pass"] * o["n"]), o["n"], round(v["human_pass"] * v["n"]), v["n"])
            moved.append((c, o, v, p))
        if moved:
            L += ["## Categories that moved since the previous round", "",
                  "p is the chance of a move this large with nothing really changed. With a handful of samples per category, most moves are noise.", ""]
            for c, o, v, p in sorted(moved, key=lambda x: x[3]):
                L.append(f"- {c}: {o['human_pass']:.0%} of {o['n']} -> {v['human_pass']:.0%} of {v['n']} (p {show_p(p)}{'' if p < 0.05 else ', not distinguishable from noise'})")
            L.append("")

    if agreement:
        L += ["## How much the reviewers agree", "",
              "Some samples were judged a second time by a reviewer who did not see the first verdict. Agreement is on pass / not pass; "
              "kappa corrects it for the agreement two reviewers would reach by chance (above 0.6 is solid, below 0.4 means the "
              "score depends on who reviewed). The last column leaves out replies that either reviewer marked for a batch-wide "
              "pattern (`repetition`, `signature-overuse`): the two read different batches, so those calls are expected to differ, "
              "and what is left is how far they agree about a reply on its own.", "",
              "| second reviewer | samples | reads as a person: agree | kappa | first says pass | second says pass | in character: agree | agree, pattern calls aside |",
              "|---|---|---|---|---|---|---|---|"]
        for label, v in agreement.items():
            k = "-" if v["human_kappa"] is None else f"{v['human_kappa']:.2f}"
            single = "-" if v["human_agree_single"] is None else f"{v['human_agree_single']:.0%} of {v['n_single']}"
            L.append(f"| {label} | {v['n']} | {v['human_agree']:.0%} | {k} | {v['first_human_pass']:.0%} | {v['second_human_pass']:.0%} | {v['persona_agree']:.0%} | {single} |")
        L.append("")

    if scores["probes"]:
        L += ["## Variety: the probes", "",
              "One message asked several times. These samples are not part of the scores above. Reviewers tag a reply "
              "`repetition` when it is a rewording of another answer in its group; similarity is the lint's character-overlap "
              "measure (above about 0.45 means near copies). Read `references/patching.md`, \"What a prompt cannot fix\", "
              "before trying to fix this in the persona.", "",
              "| probe | message | answers tagged as repeats | similarity | out of character |", "|---|---|---|---|---|"]
        for g, v in scores["probes"].items():
            sim = "-" if v["similarity"] is None else f"{v['similarity']:.2f}"
            L.append(f"| {g} | {v['message'][:40]} | {v['flagged_repetition']} of {v['asked']} | {sim} | {v['persona_fail']} |")
        L.append("")

    pats = sorted(rv.glob("batch-*.patterns.md"))
    if pats:
        L += ["## What the reviewers saw across their batches", ""]
        for p in pats:
            body = p.read_text(encoding="utf-8").strip()
            if body:
                L += [f"### {p.name.replace('.patterns.md', '')}", "", body, ""]
    if integrity or problems or soft:
        L += ["## Problems with the files", ""] + [f"- {p}" for p in integrity + problems] + [f"- (note) {p}" for p in soft] + [""]

    (rd / "report.md").write_text("\n".join(L), encoding="utf-8")
    (rd / "scores.json").write_text(json.dumps(scores, ensure_ascii=False, indent=1), encoding="utf-8")

    line = (f"{rd.name}: reads as a person {pc(scores['human_pass'])} (95% interval {ci('human_pass')}) | fail {pc(scores['human_fail'])} | "
            f"in character {pc(scores['persona_pass'])} | flat {pc(scores['flat'])}")
    if gap is not None:
        line += f" | holdout gap {gap * 100:.1f} pts (p {show_p(gap_p)})"
    print(line)
    if paired:
        print(f"vs previous round, same {paired['n']} core scenarios: {paired['better']} better, {paired['worse']} worse, p {show_p(paired['p'])}")
    if rewrite:
        print(f"persona: only {kept['kept']} of the previous persona's {kept['of']} sentences are unchanged. That is a rewrite, not a patch: "
              f"this round cannot show which change did what")
    print("top problems: " + (", ".join(f"{t} {c}" for t, c in list(scores["tags"].items())[:6]) or "none"))
    for k, ok in gate.items():
        print(f"  {'PASS' if ok else 'FAIL'}  {k}")
    at_bar = " (reads-as-a-person rate is at the bar: the interval includes it)" if scores["human_vs_bar"] == "at" else ""
    unver = f", NOT VERIFIED ({len(not_verified)} check(s) could not be made)" if scores["passed"] and not_verified else ""
    print("GATE: " + ("passed" if scores["passed"] else "not passed") + unver + at_bar + f"  -> {rd / 'report.md'}")
    for p in (integrity + problems)[:8]:
        print("problem: " + p, file=sys.stderr)


if __name__ == "__main__":
    main()
