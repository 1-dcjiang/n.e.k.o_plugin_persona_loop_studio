#!/usr/bin/env python3
"""Cut the samples into batches that one reviewer can read in a sitting.

Each batch is a markdown file with the incoming message and the reply, nothing else: the
reviewer should meet the replies the way a stranger scrolling the thread would. The answers to
one repeated message (a probe group) are kept together so the reviewer can see how alike they are.

  python3 split_batches.py work/r1/samples.jsonl --dir work/r1/reviews --size 40 --audit 40

Writes batch-01.md, batch-02.md, ... and, with --audit N, audit-01.md: N samples drawn at
random from the batches, to be judged a second time by a reviewer who has not seen the first
verdicts. merge_reviews.py compares the two sets of verdicts and reports how often the
reviewers agree, which is the only way to know how much of a score is the reviewer.

Also writes batches.json, the list of which sample is in which file. merge_reviews.py uses it
to reject verdicts for samples a reviewer was never given, and to notice that the samples
changed after the split.

Re-splitting a folder that already holds reviewers' output is refused: the old verdicts would
be matched against new batches. Pass --archive to move the old files aside first.
"""
import argparse
import hashlib
import json
import random
import re
import sys
from pathlib import Path

OURS = re.compile(r"^(batch|audit)-\d+\.md$")
THEIRS = re.compile(r"^(batch|audit)-\d+.*\.(verdicts\.jsonl|patterns\.md)$")


def render(title, rows):
    lines = [f"# {title} ({len(rows)} samples)", ""]
    for r in rows:
        head = f"## {r['id']}"
        if r.get("split") == "probe":
            head += "  (same message asked several times: compare these with each other)"
        lines.append(head)
        for turn, reply in zip(r["turns"], r["replies"]):
            lines.append("**them:** " + turn)
            lines.append("")
            lines.append("**reply:** " + reply)
            lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("samples")
    ap.add_argument("--dir", required=True, help="folder for the batch files and, later, the reviewers' verdicts")
    ap.add_argument("--size", type=int, default=40, help="samples per batch (default 40)")
    ap.add_argument("--audit", type=int, default=0, help="also write audit batches with this many samples in total, for a second, independent verdict")
    ap.add_argument("--archive", action="store_true", help="move existing batch and reviewer files into an archive-N/ subfolder, then split")
    ap.add_argument("--seed", type=int, default=11)
    a = ap.parse_args()

    raw = Path(a.samples).read_bytes()
    all_rows = [json.loads(l) for l in raw.decode("utf-8").splitlines() if l.strip()]
    rows = [r for r in all_rows if not r.get("error") and r.get("replies")]
    failed = [r["id"] for r in all_rows if r.get("error") or not r.get("replies")]

    d = Path(a.dir)
    d.mkdir(parents=True, exist_ok=True)
    theirs = sorted(p for p in d.iterdir() if THEIRS.match(p.name))
    ours = sorted(p for p in d.iterdir() if OURS.match(p.name) or p.name == "batches.json")
    if theirs and not a.archive:
        sys.exit(f"{d} already holds reviewers' output ({theirs[0].name} and {len(theirs) - 1} more). Splitting again would pair "
                 f"old verdicts with new batches.\nPass --archive to move the old files into a subfolder and start this review over.")
    if theirs:
        n = 1
        while (d / f"archive-{n}").exists():
            n += 1
        dest = d / f"archive-{n}"
        dest.mkdir()
        for p in theirs + ours:
            p.rename(dest / p.name)
        print(f"moved {len(theirs) + len(ours)} old files to {dest}/")
    else:
        for p in ours:  # only files this script wrote; never a reviewer's
            p.unlink()

    singles = [r for r in rows if r.get("split") != "probe"]
    random.Random(a.seed).shuffle(singles)  # mix categories and splits so no batch is all one kind
    groups = {}
    for r in rows:
        if r.get("split") == "probe":
            groups.setdefault(r.get("group", "p"), []).append(r)

    units = [[r] for r in singles]
    step = max(len(units) // (len(groups) + 1), 1)
    for i, g in enumerate(sorted(groups), 1):  # spread the probe groups over the batches
        units.insert(min(i * step + i - 1, len(units)), groups[g])
    total = sum(len(u) for u in units)
    n_batches = max(-(-total // a.size), 1)
    target = -(-total // n_batches)  # even batches: 200 samples at size 40 is 5 x 40, never 5 x 39 + a batch of 5
    batches, cur = [], []
    for u in units:
        if cur and len(cur) + len(u) > target and len(batches) < n_batches - 1:
            batches.append(cur)
            cur = []
        cur += u
    if cur:
        batches.append(cur)

    manifest = {"samples_sha": hashlib.sha256(raw).hexdigest()[:16], "failed_generation": failed, "batches": {}, "audits": {}}
    for i, b in enumerate(batches, 1):
        name = f"batch-{i:02d}"
        (d / f"{name}.md").write_text(render(f"Batch {i:02d}", b), encoding="utf-8")
        manifest["batches"][name] = [r["id"] for r in b]

    audits = []
    if a.audit:
        pick = list(singles)
        random.Random(a.seed + 1).shuffle(pick)
        pick = pick[: a.audit]
        n_aud = max(-(-len(pick) // a.size), 1)
        per = -(-len(pick) // n_aud)
        audits = [pick[i:i + per] for i in range(0, len(pick), per)]
        for i, b in enumerate(audits, 1):
            name = f"audit-{i:02d}"
            (d / f"{name}.md").write_text(render(f"Batch A{i:02d}", b), encoding="utf-8")
            manifest["audits"][name] = [r["id"] for r in b]
    (d / "batches.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"{len(rows)} samples -> {len(batches)} batches in {d}/")
    for i in range(1, len(batches) + 1):
        print(f"  batch-{i:02d}.md  ->  reviewer writes batch-{i:02d}.verdicts.jsonl and batch-{i:02d}.patterns.md")
    for i, b in enumerate(audits, 1):
        print(f"  audit-{i:02d}.md  ->  a reviewer who did not judge these writes audit-{i:02d}.verdicts.jsonl ({len(b)} samples, second opinion)")
    if failed:
        print(f"WARNING: {len(failed)} scenario(s) have no reply and are in no batch: {', '.join(failed[:10])}"
              f"{' ...' if len(failed) > 10 else ''}. Run gen_samples.py again; the gate cannot pass without them.", file=sys.stderr)


if __name__ == "__main__":
    main()
