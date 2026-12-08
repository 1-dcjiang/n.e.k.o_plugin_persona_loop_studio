#!/usr/bin/env python3
"""Put a round's replies in front of a person, blind, and read back what they chose.

The reviewers in this loop are models. They find habits well; whether a person hears the
difference they report is a separate question, and only a person can answer it. This script
makes that cheap: a page of forty quick choices, ten minutes, no setup on their side.

Two kinds of question, both blind:

  pair     the same message with the reply from this round and the reply from an earlier round,
           sides shuffled. "Which reads more like a real person?" A, B, or about the same.
  single   one reply from this round. "Does this read like a real person?" Yes or no, and if no,
           a tap on why. Half are replies the reviewers passed and half are ones they did not,
           so the answers show whether the reviewers and the person hear the same thing.

  python3 human_check.py serve r3 --against r1     open the printed address; answers are saved as they are given
  python3 human_check.py make  r3 --against r1     only write r3/human-check/check.html, to send to someone
  python3 human_check.py score r3 --answers FILE   read back a results file they downloaded (or - for pasted text)

`serve` waits until the person finishes, then scores. Without --against (round 1) every question
is a single. The page never contains which reply came from which round; that is in key.json,
next to it. Do not tell the person which side is new before they finish.

Writes ROUND/human-check/: check.html, key.json, answers.jsonl, result.json, report.md.
Standard library only.
"""
import argparse
import datetime
import hashlib
import http.server
import json
import math
import random
import re
import secrets
import sys
import threading
import webbrowser
from pathlib import Path

ASSET = Path(__file__).resolve().parent.parent / "assets" / "human-check.html"
REASONS = {"formal": "too written", "service": "customer-service tone", "long": "too long", "eager": "too eager",
           "formula": "formula or repetition", "ooc": "not this character", "off": "misses the point", "fake": "forced slang"}


def jl(path):
    return [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]


def samples(folder):
    """id -> row, for replies that are complete and scored (probes are the same message five times: not for this)."""
    f = Path(folder)
    f = f if f.is_file() else f / "samples.jsonl"
    if not f.exists():
        sys.exit(f"{f} not found")
    return {r["id"]: r for r in jl(f) if not r.get("error") and r.get("split") != "probe"
            and r.get("replies") and len(r["replies"]) == len(r.get("turns") or [])}


def verdicts(folder):
    """id -> 'pass' / 'meh' / 'fail' as the reviewers judged "reads as a person". Empty if the round was not reviewed."""
    d = Path(folder)
    d = (d.parent if d.is_file() else d) / "reviews"
    out = {}
    for f in sorted(d.glob("batch-*.verdicts.jsonl")) if d.exists() else []:
        for r in jl(f):
            if r.get("human") in ("pass", "meh", "fail"):
                out[r["id"]] = r["human"]
    return out


def spread(rows, n, rng):
    """n rows taken round-robin across categories, so no category crowds out the rest."""
    by = {}
    for r in rows:
        by.setdefault(r.get("cat") or "", []).append(r)
    for v in by.values():
        rng.shuffle(v)
    cats = sorted(by)
    rng.shuffle(cats)
    out = []
    while len(out) < n and any(by.values()):
        for c in cats:
            if by[c] and len(out) < n:
                out.append(by[c].pop())
    return out


def sign_p(a, b):
    n = a + b
    if not n:
        return 1.0
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(0, min(a, b) + 1)) / 2 ** n)


def need(n):
    """How many of n decided pairs one side must take for p < 0.05."""
    return next((k for k in range(n // 2 + 1, n + 1) if sign_p(k, n - k) < 0.05), None)


def guess_lang(rows):
    text = "".join(t for r in rows[:40] for t in r["turns"])
    return "zh" if len(re.findall(r"[一-鿿]", text)) > len(text) * 0.2 else "en"


def build(a):
    new = samples(a.round)
    old = samples(a.against) if a.against else {}
    v_new, v_old = verdicts(a.round), verdicts(a.against) if a.against else {}
    rng = random.Random(a.seed)
    items, used = [], set()
    if old:
        both = [new[i] for i in new if i in old and [x.strip() for x in new[i]["replies"]] != [x.strip() for x in old[i]["replies"]]]
        for r in spread(both, a.pairs, rng):
            left_new = rng.random() < 0.5
            used.add(r["id"])
            items.append({"kind": "pair", "sid": r["id"], "cat": r.get("cat"), "left": "new" if left_new else "old",
                          "verdict_new": v_new.get(r["id"]), "verdict_old": v_old.get(r["id"])})
        if not items:
            print(f"note: {a.round} and {a.against} share no scenario with different replies; asking singles only", file=sys.stderr)
    rest = [r for r in new.values() if r["id"] not in used] or list(new.values())
    n_single = a.singles if a.singles is not None else (16 if items else 30)
    if v_new:  # half the reviewers passed, half they did not, as far as the round has them
        no = spread([r for r in rest if v_new.get(r["id"]) in ("meh", "fail")], n_single // 2, rng)
        yes = spread([r for r in rest if v_new.get(r["id"]) == "pass"], n_single - len(no), rng)
        chosen = no + yes
    else:
        chosen = spread(rest, n_single, rng)
    rng.shuffle(chosen)
    items += [{"kind": "single", "sid": r["id"], "cat": r.get("cat"), "verdict_new": v_new.get(r["id"])} for r in chosen]
    for k, it in enumerate(items, 1):
        it["id"] = f"q{k:02d}"
    if not items:
        sys.exit("nothing to ask: no complete replies in " + str(a.round))
    brief = Path(a.brief) if a.brief else Path(a.round).resolve().parent / "brief.md"
    page_items = []
    for it in items:
        r = new[it["sid"]]
        if it["kind"] == "pair":
            o = old[it["sid"]]
            l, rr = (r, o) if it["left"] == "new" else (o, r)
            page_items.append({"id": it["id"], "kind": "pair", "turns": r["turns"], "left": l["replies"], "right": rr["replies"]})
        else:
            page_items.append({"id": it["id"], "kind": "single", "turns": r["turns"], "replies": r["replies"]})
    lang = a.lang or guess_lang(list(new.values()))
    cid = hashlib.sha256(json.dumps(page_items, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:10]
    reviewed = sum(1 for i in new if i in v_new)
    key = {"id": cid, "round": str(a.round), "against": str(a.against or ""), "seed": a.seed, "lang": lang,
           "made": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "reviewer_pass_share": (sum(1 for i in new if v_new.get(i) == "pass") / reviewed) if reviewed else None,
           "items": items}
    page = {"id": cid, "lang": lang, "brief": brief.read_text(encoding="utf-8").strip() if brief.exists() and not a.no_brief else "", "post": "", "items": page_items}
    return key, page


def html(page):
    t = ASSET.read_text(encoding="utf-8")
    start, end = t.index("/*CHECK*/"), t.index("/*END*/") + len("/*END*/")
    data = json.dumps(page, ensure_ascii=False).replace("</", "<\\/")
    return t[:start] + data + t[end:]


def folder(a):
    return (Path(a.round).parent if Path(a.round).is_file() else Path(a.round)) / "human-check"


def make(a):
    d = folder(a)
    if (d / "answers.jsonl").exists() and not a.again:
        sys.exit(f"{d} already holds answers. `score` reads them; pass --again to set them aside and ask a new set.")
    if d.exists() and a.again:
        k = 1
        while d.with_name(f"human-check-{k}").exists():
            k += 1
        d.rename(d.with_name(f"human-check-{k}"))
        print(f"the earlier check was moved to {d.with_name(f'human-check-{k}')}")
    key, page = build(a)
    d.mkdir(parents=True, exist_ok=True)
    (d / "key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
    (d / "page.json").write_text(json.dumps(page, ensure_ascii=False), encoding="utf-8")
    (d / "check.html").write_text(html(page), encoding="utf-8")
    n_pair = sum(1 for i in key["items"] if i["kind"] == "pair")
    print(f"{n_pair} pairs and {len(key['items']) - n_pair} singles -> {d / 'check.html'}")
    return d, key, page


# ---- reading the answers back

def load_answers(d, key, source=None):
    """The last answer given to each question. From answers.jsonl, or from a results file the page produced."""
    if source:
        text = sys.stdin.read() if source == "-" else Path(source).expanduser().read_text(encoding="utf-8")
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            sys.exit("no results found in that input: it should be the text or file the page gave at the end")
        got = json.loads(m.group(0))
        if got.get("check") != key["id"]:
            sys.exit(f"these answers are for check {got.get('check')}, but {d} holds check {key['id']}: wrong file, or the check was made again since")
        (d / "answers.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in got.get("answers") or []) + "\n", encoding="utf-8")
    f = d / "answers.jsonl"
    if not f.exists():
        sys.exit(f"no answers yet in {d}. Run `serve`, or pass --answers with the file the page downloaded.")
    out = {}
    for x in jl(f):
        if isinstance(x, dict) and x.get("id"):
            out[x["id"]] = x
    return out


def score(a, d=None):
    d = d or folder(a)
    if not (d / "key.json").exists():
        sys.exit(f"{d / 'key.json'} not found: run `make` or `serve` first")
    key = json.loads((d / "key.json").read_text(encoding="utf-8"))
    ans = load_answers(d, key, getattr(a, "answers", None))
    new = samples(key["round"])
    old = samples(key["against"]) if key["against"] else {}
    P = [i for i in key["items"] if i["kind"] == "pair" and ans.get(i["id"], {}).get("choice") in ("left", "right", "same")]
    S = [i for i in key["items"] if i["kind"] == "single" and ans.get(i["id"], {}).get("choice") in ("pass", "fail")]
    asked = len(key["items"])
    res = {"check": key["id"], "round": key["round"], "against": key["against"], "asked": asked, "answered": len(P) + len(S)}
    L = [f"# Person check: {key['round']}" + (f" against {key['against']}" if key["against"] else ""), "",
         f"{len(P) + len(S)} of {asked} questions answered. The person did not know which reply came from which round, or what the reviewers said.", ""]
    say = []

    if P:
        other = {"new": "old", "old": "new"}
        side = {i["id"]: {"same": "same", "left": i["left"], "right": other[i["left"]]}[ans[i["id"]]["choice"]] for i in P}  # which round the chosen side was
        n_new, n_old, n_same = (sum(1 for v in side.values() if v == k) for k in ("new", "old", "same"))
        p = sign_p(n_new, n_old)
        res["pairs"] = {"new": n_new, "old": n_old, "same": n_same, "p": round(p, 4)}
        L += ["## Pairs: this round against the earlier one", "",
              f"- preferred this round's reply: **{n_new}**", f"- preferred the earlier round's: **{n_old}**", f"- about the same: {n_same}",
              f"- exact sign test on the {n_new + n_old} decided: p = {p:.3f}" + (f" (a difference shows at {need(n_new + n_old)} of {n_new + n_old})" if need(n_new + n_old) else " (too few decided pairs to show anything)"), ""]
        if n_new + n_old < 8:
            verdict = "undecided"
            say.append(f"Pairs: only {n_new + n_old} decided, too few to read. Ask more pairs (--pairs) or accept that the two rounds read alike to this person.")
        elif p < 0.05 and n_new > n_old:
            verdict = "newer"
            say.append(f"Pairs: this round reads better to the person ({n_new} to {n_old}, p = {p:.3f}). The patches since {key['against']} moved something a person hears.")
        elif p < 0.05:
            verdict = "older"
            say.append(f"Pairs: the EARLIER round reads better to the person ({n_old} to {n_new}, p = {p:.3f}). Go back to that round's persona (versions/) and read the notes below before patching again.")
        else:
            verdict = "no difference"
            say.append(f"Pairs: no difference shown ({n_new} to {n_old}, p = {p:.3f}). Whatever the reviewers' scores did between these rounds, this person does not hear it.")
        res["pairs"]["verdict"] = verdict
        flip = [i for i in P if i.get("verdict_new") and i.get("verdict_old") and (i["verdict_new"] == "pass") != (i["verdict_old"] == "pass") and side[i["id"]] != "same"]
        if flip:
            agree = sum(1 for i in flip if side[i["id"]] == ("new" if i["verdict_new"] == "pass" else "old"))
            res["pairs"]["with_reviewers"] = [agree, len(flip)]
            L += [f"Where the reviewers passed one of the two replies and not the other ({len(flip)} decided pairs), the person preferred the one they passed in **{agree}**.", ""]
            if len(flip) >= 6 and agree / len(flip) < 0.6:
                say.append(f"Pairs: the person sided with the reviewers in only {agree} of {len(flip)} pairs where the reviewers saw a difference. Their pass and fail calls do not track what this person prefers.")
        noted = [i for i in P if ans[i["id"]].get("note")]
        if noted:
            L += ["Notes on pairs:", ""]
            for i in noted:
                pick = side[i["id"]]
                L += [f"- {i['sid']} (preferred {'this round' if pick == 'new' else 'the earlier round' if pick == 'old' else 'neither'}; on the page A was {'this round' if i['left'] == 'new' else 'the earlier round'}): {ans[i['id']]['note']}",
                      f"  - message: {' / '.join(new[i['sid']]['turns'])}", f"  - this round: {' / '.join(new[i['sid']]['replies'])}",
                      f"  - earlier: {' / '.join(old[i['sid']]['replies'])}"]
            L.append("")

    if S:
        ok = [i for i in S if ans[i["id"]]["choice"] == "pass"]
        res["singles"] = {"pass": len(ok), "fail": len(S) - len(ok)}
        L += ["## Singles: does this reply read like a real person", "", f"- yes: **{len(ok)}** of {len(S)}"]
        rp = [i for i in S if i.get("verdict_new") == "pass"]
        rn = [i for i in S if i.get("verdict_new") in ("meh", "fail")]
        if rp or rn:
            a_, c_ = sum(1 for i in rp if i in ok), sum(1 for i in rn if i in ok)
            res["singles"].update({"reviewers_passed": [a_, len(rp)], "reviewers_not_passed": [c_, len(rn)]})
            L += [f"- of the {len(rp)} the reviewers passed, the person said yes to **{a_}**" if rp else "- none of the replies asked about were passed by the reviewers",
                  f"- of the {len(rn)} the reviewers did not pass, the person said yes to **{c_}**" if rn else "- none of the replies asked about were failed by the reviewers"]
            share = key.get("reviewer_pass_share")
            if share is not None and rp and rn:
                est = share * a_ / len(rp) + (1 - share) * c_ / len(rn)
                res["singles"]["estimated_pass_rate"] = round(est, 3)
                res["singles"]["reviewer_pass_rate"] = round(share, 3)
                L.append(f"- weighted back to the whole round, that is roughly **{est:.0%}** reading as a person to this person, where the reviewers said {share:.0%}. "
                         f"With {len(S)} replies this is a rough figure: read it as high, middling or low.")
            if len(rp) >= 6 and (len(rp) - a_) / len(rp) >= 0.3:
                say.append(f"Singles: the person rejected {len(rp) - a_} of {len(rp)} replies the reviewers passed. The reviewers' pass rate overstates how this persona reads; "
                           "turn the reasons below into lines the brief can be checked against, and say in the hand-over that the gate was not confirmed by a person.")
            elif len(rp) >= 6:
                say.append(f"Singles: the person accepted {a_} of {len(rp)} replies the reviewers passed. On passes, the reviewers and the person hear the same thing.")
            if len(rn) >= 6 and c_ / len(rn) >= 0.6:
                say.append(f"Singles: the person accepted {c_} of {len(rn)} replies the reviewers did not pass. The reviewers are stricter than this person, or strict about things this person does not mind; "
                           "do not spend rounds on findings the person cannot hear.")
        tally = {}
        for i in S:
            for r in ans[i["id"]].get("reasons") or []:
                tally[r] = tally.get(r, 0) + 1
        res["singles"]["reasons"] = tally
        if tally:
            L.append("- why not, as tapped: " + ", ".join(f"{REASONS.get(k, k)} {v}" for k, v in sorted(tally.items(), key=lambda x: -x[1])))
        L.append("")
        bad = [i for i in S if i not in ok]
        if bad:
            L += ["Replies the person said no to (first the ones the reviewers had passed):", ""]
            for i in sorted(bad, key=lambda i: i.get("verdict_new") != "pass"):
                x = ans[i["id"]]
                why = ", ".join(REASONS.get(k, k) for k in x.get("reasons") or [])
                L += [f"- {i['sid']} (reviewers: {i.get('verdict_new') or 'not reviewed'})" + (f": {why}" if why else "") + (f" — {x['note']}" if x.get("note") else ""),
                      f"  - message: {' / '.join(new[i['sid']]['turns'])}", f"  - reply: {' / '.join(new[i['sid']]['replies'])}"]
            L.append("")

    if not say:
        say.append("Too few answers to say anything. Ask the person to finish, or make a new check.")
    L += ["## What this says", ""] + [f"- {x}" for x in say] + [
        "", "A person's forty answers decide direction; they do not replace reading every reply. Their notes and reasons outrank the reviewers' patterns when the two disagree."]
    res["says"] = say
    (d / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    (d / "report.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"person check, {res['answered']} of {asked} answered -> {d / 'report.md'}")
    for x in say:
        print("  " + x)
    return res


# ---- serving the page and collecting answers as they come

def serve(a):
    d = folder(a)
    if (d / "key.json").exists() and (d / "page.json").exists() and not a.again and not (d / "result.json").exists():
        key = json.loads((d / "key.json").read_text(encoding="utf-8"))
        page = json.loads((d / "page.json").read_text(encoding="utf-8"))
        print(f"continuing the check already in {d}")
    else:
        d, key, page = make(a)
    token = secrets.token_urlsafe(8)
    body = html(dict(page, post="/{path}?t=" + token)).encode("utf-8")
    done = threading.Event()
    lock = threading.Lock()

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code, data=b"", kind="text/plain; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path.split("?")[0] == "/" and f"t={token}" in self.path:
                return self.send(200, body, "text/html; charset=utf-8")
            self.send(404, b"not found")

        def do_POST(self):
            path = self.path.split("?")[0]
            if f"t={token}" not in self.path or path not in ("/answer", "/done"):
                return self.send(403, b"no")
            try:
                data = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 2_000_000)) or b"{}")
            except ValueError:
                return self.send(400, b"bad json")
            with lock:
                if path == "/answer" and isinstance(data, dict) and data.get("id"):
                    with (d / "answers.jsonl").open("a", encoding="utf-8") as f:
                        f.write(json.dumps(data, ensure_ascii=False) + "\n")
                elif path == "/done":
                    rows = [x for x in data.get("answers") or [] if isinstance(x, dict) and x.get("id")]
                    if rows:  # the page's own full list: the last word on every question
                        (d / "answers.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in rows) + "\n", encoding="utf-8")
                    done.set()
            self.send(200, b"ok")

    host = "0.0.0.0" if a.lan else "127.0.0.1"
    srv = http.server.ThreadingHTTPServer((host, a.port), H)
    url = f"http://{'127.0.0.1' if not a.lan else '<this machine’s address>'}:{srv.server_address[1]}/?t={token}"
    print(f"open this address and answer the questions:\n\n  {url}\n\nwaiting for the last answer (up to {a.wait} minutes) ...", flush=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    if a.open:
        webbrowser.open(url)
    finished = done.wait(a.wait * 60)
    srv.shutdown()
    if not finished and not (d / "answers.jsonl").exists():
        sys.exit(f"nobody answered within {a.wait} minutes. Run the same command again to keep waiting.")
    if not finished:
        print(f"the person stopped before the end; scoring what was answered. Run `serve` again to let them continue.")
    a.answers = None
    return score(a, d)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["make", "serve", "score"])
    ap.add_argument("round", help="the round folder (or its samples.jsonl) the person should judge")
    ap.add_argument("--against", help="an earlier round's folder: adds blind pairs, this round against that one")
    ap.add_argument("--pairs", type=int, default=24, help="how many pairs (default 24; 18 of 24 one way is the least that shows a difference)")
    ap.add_argument("--singles", type=int, default=None, help="how many single replies (default 16 with --against, 30 without)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--brief", help="shown to the person behind a fold (default: brief.md next to the round folder)")
    ap.add_argument("--no-brief", action="store_true", help="do not show the brief")
    ap.add_argument("--lang", choices=["zh", "en"], help="language of the page (default: guessed from the messages)")
    ap.add_argument("--again", action="store_true", help="set an earlier check of this round aside and make a new one")
    ap.add_argument("--answers", help="score: the results file the page downloaded, or - to read pasted text from stdin")
    ap.add_argument("--port", type=int, default=0, help="serve: port (default: any free one)")
    ap.add_argument("--wait", type=int, default=120, help="serve: minutes to wait for the person")
    ap.add_argument("--open", action="store_true", help="serve: open the address in this machine's browser")
    ap.add_argument("--lan", action="store_true", help="serve: let other devices on the network reach the page (a phone, say); anyone with the address can read it")
    a = ap.parse_args()
    if a.command == "make":
        make(a)
    elif a.command == "serve":
        serve(a)
    else:
        score(a)


if __name__ == "__main__":
    main()
