#!/usr/bin/env python3
"""Count the things a reader only notices across many replies.

One reply that opens with "哈哈" is fine. Sixty of 240 is a tic, and no reviewer reading forty
samples can put a number on it. This script does the counting: openers, endings, length, emoji,
stock assistant phrases, phrases repeated across replies, moves repeated in changing words (asking
what happened, offering two guesses, handing the question back), and how different the answers to
one repeated message are. It judges nothing about meaning; that is the reviewers' job.

  python3 lint_samples.py work/r1/samples.jsonl --watch 大白饭:0.2,摸鱼:0.2 --out work/r1/lint.json
  python3 lint_samples.py work/r2/samples.jsonl --prev work/r1/lint.json --out work/r2/lint.json

--watch takes the persona's signature words, each with the largest share of replies it should
appear in (0.2 = one reply in five).

With --prev, a flag raised in the previous round too says how many rounds running it has stood,
and a watched word that climbed since the previous round is flagged even under its budget.
"""
import argparse
import json
import re
import statistics
import sys
from collections import Counter
from pathlib import Path

STOCK = [  # phrases that mark assistant voice; counted, never banned automatically
    "作为一个AI", "作为AI", "作为一名", "希望这对你有帮助", "希望能帮到你", "有什么可以帮", "有什么我可以", "很高兴", "当然可以", "没问题！",
    "我理解你的感受", "我能理解", "听起来你", "这确实", "请注意", "需要注意的是", "总的来说", "总之", "首先", "其次", "此外", "值得一提",
    "不仅仅是", "让我们", "记得照顾好自己", "你并不孤单", "随时可以", "随时找我", "加油哦", "抱抱你",
    "as an ai", "i'm here to", "i am here to", "feel free to", "i understand how", "it sounds like", "it's important to",
    "great question", "i'd be happy to", "happy to help", "let me know if", "hope this helps", "remember that", "you're not alone",
    "delve", "tapestry", "navigate", "that being said", "in summary",
]
EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F2FF⭐❤️]")
KAOMOJI_RE = re.compile(r"[（(][^（()）\n]{0,3}[・ω´｀`ﾟ°∀▽﹏︶＾^><≧≦╥；;TДдд_][^（()）\n]{0,8}[)）]|[qQ]wq|[oO]w[oO]|[uU]w[uU]|[Tt]_[Tt]|>_<|\^_\^")
ACTION_RE = re.compile(r"[（(][^（()）\n]{2,20}[)）]|\*[^*\n]{2,30}\*")
CJK_RE = re.compile(r"[一-鿿぀-ヿ]")
STOCK_RE = [("不是…而是", re.compile(r"不是[^。！？!?\n]{1,20}而是"))]  # shapes a fixed string cannot catch
# Moves: one habit said in many wordings. 「咋了」「咋回事」「怎么突然这么说」 are three strings and one move, and a count of
# exact phrases shows three small numbers where a reader sees one large one. Each entry is a move a model falls back on
# when it has nothing of its own to say; a person makes all of them too, just not in a fifth of their messages.
MOVES = [
    ("asks-why", "asks what happened or why they say so (怎么突然 / 咋了 / what happened)",
     re.compile(r"(怎么|咋|为啥|为什么)(会)?(突然|忽然)|(怎么|咋)(了|啦|回事)|(发生|出)(了)?(什么|啥)|什么情况|(什么|啥)事(了|啊|呀)"
                r"|what happened|what'?s (wrong|going on|up\b)|why do you (ask|say)|how come|where'?s this coming from", re.I)),
    ("either-or", "offers two guesses as a question (是…还是…？ / is it X or Y?)",
     re.compile(r"是[^，。？?！!\n]{1,18}[，, ]?还是[^，。？?！!\n]{1,18}[？?]|\b(is it|was it|are you|did you|do you)\b[^.?!\n]{3,60}\bor\b[^.?!\n]{2,60}\?", re.I)),
    ("bounce-back", "hands the question back (你呢 / what about you)",
     re.compile(r"你(呢|嘞)[？?～~]?\s*\W{0,3}$|你(咋样|怎么样)[？?]?\s*\W{0,3}$|\b(what|how) about you\b|\b(wbu|hbu)\b|\band you\?\s*$", re.I)),
    ("invite-more", "invites them to say more (跟我说说 / 我听着 / want to talk about it)",
     re.compile(r"(跟|和|给)我(说说|讲讲|聊聊)|愿意[^，。\n]{0,6}(说|聊|讲)|想(说|聊)[^，。\n]{0,4}的话|我(听着|在呢|在的|陪你)|说来听听|展开(说说|讲讲)"
                r"|(want|wanna|care) to talk about it|i'?m (here|listening)|tell me (more|about it)|i'?m all ears", re.I)),
    ("soothe", "opens the comfort kit (抱抱 / 别太自责 / that sounds hard)",
     re.compile(r"抱抱|摸摸头?|辛苦(了|啦)|别(太)?(难过|自责|往心里去|想太多|这么想|灰心)|先别(急|慌|想)|慢慢来"
                r"|that sounds (really )?(hard|tough|rough)|sorry (to hear|you'?re)|hang in there|be kind to yourself|take your time", re.I)),
    ("steps", "lays out steps (先…再… / first… then…)",
     re.compile(r"先[^，。！？\n]{2,20}[，,]\s*(然后|再|接着)[^，。\n]{2,}|\bfirst\b[^.\n]{3,60}\bthen\b", re.I)),
]
MOVE_SHARE = 0.2


def echoes(message, reply):
    """The reply's first clause says the message back: four characters in a row, or three words, taken from it."""
    head = re.split(r"[，,。.！!？?…~～\n]", reply.strip(), maxsplit=1)[0]
    if CJK_RE.search(message):
        m = re.sub(r"[\s，。！？、~～…,.!?]", "", message)
        return len(m) >= 4 and any(m[i:i + 4] in head for i in range(len(m) - 3))
    w, h = re.findall(r"[\w']+", message.lower()), " ".join(re.findall(r"[\w']+", head.lower()))
    return len(w) >= 3 and any(" ".join(w[i:i + 3]) in h for i in range(len(w) - 2))


SCRIPTS = [("kana", re.compile(r"[぀-ヿ]")), ("hangul", re.compile(r"[가-힣]")), ("cyrillic", re.compile(r"[Ѐ-ӿ]")),
           ("han", re.compile(r"[一-鿿]")), ("latin", re.compile(r"[A-Za-zÀ-ÿ]"))]


def script_of(text):
    """The writing system a message is mostly in, or None when there is too little to tell.
    Kana or hangul anywhere settles it (Japanese and Korean both mix in other scripts)."""
    counts = {name: len(rx.findall(text)) for name, rx in SCRIPTS}
    for name in ("kana", "hangul"):
        if counts[name] >= 2:
            return name
    name, top = max(counts.items(), key=lambda x: x[1])
    rest = sum(counts.values()) - top
    return name if top >= 4 and top >= 3 * rest else None


def reply_text(d):
    return "\n".join(d.get("replies") or [])


def opener(t):
    """First 2 CJK characters, or the first word for other scripts; punctuation and spaces dropped."""
    t = t.lstrip(" \n\"'「『（(")
    if not t:
        return ""
    if CJK_RE.match(t[0]):
        m = re.match(r"([^\s，。！？、~～…,.!?]{1,3})[\s，。！？、~～…,.!?]", t)  # a short interjection set off by punctuation
        return m.group(1) if m else t[:2]
    m = re.match(r"[\w']+", t)
    return (m.group(0) if m else t[:3]).lower()


def grams(t, n=4):
    t = re.sub(r"\s+", " ", t)
    if len(CJK_RE.findall(t)) > len(t) * 0.3:
        s = re.sub(r"[\s，。！？、~～…,.!?「」『』（）()]", "", t)
        return {s[i:i + n] for i in range(max(len(s) - n + 1, 0))}
    w = re.findall(r"[\w']+", t.lower())
    return {" ".join(w[i:i + 3]) for i in range(max(len(w) - 2, 0))}


def bigrams(t):
    s = re.sub(r"\s+", "", t)
    return {s[i:i + 2] for i in range(max(len(s) - 1, 0))}


def pct(n, d):
    return round(n / d, 3) if d else 0.0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("samples")
    ap.add_argument("--watch", default="", help="signature words with budgets: 词:0.2,word:0.1 (budget optional)")
    ap.add_argument("--max-len", type=int, default=0, help="flag replies longer than this many characters")
    ap.add_argument("--prev", default="", help="lint.json of the previous round, to show the change")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    rows = [json.loads(l) for l in Path(a.samples).read_text(encoding="utf-8").splitlines() if l.strip()]
    errors = [r for r in rows if r.get("error")]
    rows = [r for r in rows if not r.get("error") and reply_text(r).strip()]
    if not rows:
        sys.exit("no usable samples")
    texts = [reply_text(r) for r in rows]
    singles = [t for r, t in zip(rows, texts) if r.get("split") != "probe"]  # probes repeat one message; keep them out of the tic counts
    n = len(singles) or 1
    lens = sorted(len(t) for t in singles) or [0]
    q = lambda p: lens[min(int(len(lens) * p), len(lens) - 1)]

    prev = json.loads(Path(a.prev).read_text(encoding="utf-8")) if a.prev else None
    res = {"samples": len(rows), "errors": len(errors), "flags": [], "flag_rounds": {}}

    def flag(msg, key=None):
        # a flag with a key is a habit of the voice and is followed from round to round: one that outlives a patch
        # was not patched, or the patch did not work. Flags a persona cannot fix (probe answers alike) or that only
        # point at single replies carry no key
        if key:
            n = (prev or {}).get("flag_rounds", {}).get(key, 0) + 1
            res["flag_rounds"][key] = n
            if n > 1:
                msg += f" [round {n} in a row with this flag: patch its cause this time, or write in the CHANGELOG why it stays]"
        res["flags"].append(msg)

    res["length"] = {"median": int(statistics.median(lens)), "p10": q(0.1), "p90": q(0.9), "max": lens[-1]}
    spread = res["length"]["p90"] / max(res["length"]["p10"], 1)
    if spread < 2.2:
        flag(f"every reply is about the same length (p10 {res['length']['p10']} / p90 {res['length']['p90']} chars); people vary far more", key="length_spread")
    terse = sum(1 for t in singles if len(t.strip()) <= 4)
    res["length"]["terse"] = pct(terse, n)
    if terse / n > 0.3:
        flag(f"{terse / n:.0%} of replies are four characters or fewer; a voice that only ever grunts is safe from every tag and says nothing. "
             f"Check the reviewers' `flat` count", key="terse")
    if a.max_len:
        over = sum(1 for l in lens if l > a.max_len)
        res["length"]["over_max"] = pct(over, n)
        if over / n > 0.05:
            flag(f"{over} replies ({over / n:.0%}) are longer than {a.max_len} characters", key="over_max")

    op = Counter(opener(t) for t in singles)
    res["openers"] = [{"text": k, "share": pct(v, n)} for k, v in op.most_common(8) if k]
    for o in res["openers"][:4]:
        if o["share"] >= 0.08:
            flag(f"{o['share']:.0%} of replies open with 「{o['text']}」", key=f"opener:{o['text']}")

    def share(pred):
        return pct(sum(1 for t in singles if pred(t)), n)

    res["endings"] = {
        "question": share(lambda t: t.rstrip().endswith(("?", "？", "吗", "呢", "呀？", "嘛？"))),
        "tilde": share(lambda t: t.rstrip().endswith(("~", "～"))),
        "exclaim": share(lambda t: t.rstrip().endswith(("!", "！"))),
        "emoji": share(lambda t: bool(EMOJI_RE.search(t.rstrip()[-2:]))),
        "period": share(lambda t: t.rstrip().endswith(("。", "."))),
    }
    if res["endings"]["question"] > 0.4:
        flag(f"{res['endings']['question']:.0%} of replies end by asking something back; that is the engagement reflex, not conversation", key="end_question")
    if res["endings"]["tilde"] > 0.2:
        flag(f"{res['endings']['tilde']:.0%} of replies end with ~", key="end_tilde")
    if res["endings"]["exclaim"] > 0.35:
        flag(f"{res['endings']['exclaim']:.0%} of replies end with an exclamation mark", key="end_exclaim")
    if res["endings"]["period"] > 0.7:
        flag(f"{res['endings']['period']:.0%} of replies end with a full stop; chat messages usually drop it", key="end_period")

    res["endings"]["question_any"] = share(lambda t: "?" in t or "？" in t)
    if res["endings"]["question_any"] > 0.55 and res["endings"]["question"] <= 0.4:
        flag(f"{res['endings']['question_any']:.0%} of replies ask something, though only {res['endings']['question']:.0%} end on the question; "
             f"the reflex is the same wherever the question sits", key="question_any")

    pairs = [(r.get("turns") or [""], r.get("replies") or [""]) for r in rows if r.get("split") != "probe"]
    moves = [(name, what, sum(1 for _, reps in pairs if any(rx.search(x) for x in reps))) for name, what, rx in MOVES]
    moves.append(("echo", "starts by saying their message back to them", sum(1 for ts, reps in pairs if any(echoes(t, x) for t, x in zip(ts, reps)))))
    res["moves"] = [{"move": name, "share": pct(c, n)} for name, _, c in sorted(moves, key=lambda x: -x[2])]
    for name, what, c in sorted(moves, key=lambda x: -x[2]):
        if c / n >= MOVE_SHARE:
            flag(f"{pct(c, n):.0%} of replies make the same move: {what}. The wording changes from reply to reply, so no phrase count shows it", key=f"move:{name}")

    res["marks"] = {
        "emoji_any": share(lambda t: bool(EMOJI_RE.search(t))),
        "emoji_per_reply": round(sum(len(EMOJI_RE.findall(t)) for t in singles) / n, 2),
        "kaomoji": share(lambda t: bool(KAOMOJI_RE.search(t))),
        "action_brackets": share(lambda t: bool(ACTION_RE.search(t))),
        "double_exclaim": share(lambda t: bool(re.search(r"[!！]{2,}", t))),
        "tilde_any": share(lambda t: "~" in t or "～" in t),
        "markdown": share(lambda t: bool(re.search(r"\*\*|^#{1,4} |^\s*[-*•] |^\s*\d+[.、）)] ", t, re.M))),
        "em_dash": share(lambda t: "——" in t or "—" in t),
    }
    m = res["marks"]
    if m["emoji_any"] > 0.5:
        flag(f"{m['emoji_any']:.0%} of replies carry an emoji", key="emoji")
    if m["kaomoji"] > 0.3:
        flag(f"{m['kaomoji']:.0%} of replies carry a kaomoji", key="kaomoji")
    if m["action_brackets"] > 0.15:
        flag(f"{m['action_brackets']:.0%} of replies contain a stage direction in brackets or asterisks", key="action_brackets")
    if m["markdown"] > 0.02:
        flag(f"{m['markdown']:.0%} of replies contain markdown or a list; nobody formats a chat message", key="markdown")
    if m["tilde_any"] > 0.35:
        flag(f"{m['tilde_any']:.0%} of replies contain ~", key="tilde_any")
    if m["em_dash"] > 0.1:
        flag(f"{m['em_dash']:.0%} of replies contain an em dash", key="em_dash")

    low = [t.lower() for t in singles]
    stock = [(p, sum(1 for t in low if p.lower() in t)) for p in STOCK]
    stock += [(name, sum(1 for t in low if rx.search(t))) for name, rx in STOCK_RE]
    res["stock_phrases"] = [{"text": p, "share": pct(c, n)} for p, c in sorted(stock, key=lambda x: -x[1]) if c][:12]
    hit_any = sum(1 for t in low if any(p.lower() in t for p in STOCK) or any(rx.search(t) for _, rx in STOCK_RE))
    res["stock_any"] = pct(hit_any, n)
    if hit_any / n > 0.08:
        flag(f"{hit_any / n:.0%} of replies contain a stock assistant phrase: " + "、".join(x["text"] for x in res["stock_phrases"][:4]), key="stock")

    # a reply written in another writing system than the message it answers: a lead for the "reply in their
    # language" rule that reviewers tend to miss. Only clear cases; someone asking "can I write in English?" in
    # Chinese and getting English back is exactly what this is for.
    mism = []
    for r in rows:
        for turn, reply in zip(r.get("turns") or [], r.get("replies") or []):
            a_, b_ = script_of(turn), script_of(reply)
            if a_ and b_ and a_ != b_:
                mism.append({"id": r["id"], "message": a_, "reply": b_})
                break
    res["script_mismatch"] = mism
    if mism:
        flag(f"{len(mism)} repl{'y is' if len(mism) == 1 else 'ies are'} in a different writing system from the message: "
             + ", ".join(m["id"] for m in mism[:8]) + ". Check them against the language rule in the brief")

    res["watch"] = []
    for item in [w for w in a.watch.split(",") if w.strip()]:
        word, _, budget = item.partition(":")
        s = share(lambda t, w=word.strip(): w in t)
        entry = {"text": word.strip(), "share": s}
        if budget:
            entry["budget"] = float(budget)
            if s > float(budget):
                flag(f"「{word.strip()}」 is in {s:.0%} of replies (budget {float(budget):.0%})", key=f"watch:{word.strip()}")
        was = next((w.get("share") for w in (prev or {}).get("watch", []) if w.get("text") == word.strip()), None)
        if was is not None and s - was >= 0.07 and s >= 1.5 * was and not (budget and s > float(budget)):
            # a budget is a ceiling; a word can climb a long way under it and never be flagged
            flag(f"「{word.strip()}」 went from {was:.0%} to {s:.0%} of replies since the previous round"
                 + (f" (still under its {float(budget):.0%} budget)" if budget else "")
                 + "; see what the last patch did to bring it back", key=f"watch_rise:{word.strip()}")
        res["watch"].append(entry)

    gc = Counter()
    for t in singles:
        gc.update(grams(t))
    rep = [(g, c) for g, c in gc.most_common(60) if c / n >= 0.05]
    kept = []
    for g, c in rep:  # keep one entry per repeated phrase: drop grams that overlap one already kept
        if not any(g[1:] in k or g[:-1] in k or k[1:] in g or k[:-1] in g for k, _ in kept):
            kept.append((g, c))
    res["repeated_phrases"] = [{"text": g, "share": pct(c, n)} for g, c in kept[:10]]
    for g, c in kept[:3]:
        flag(f"the phrase 「{g}」 turns up in {c / n:.0%} of replies", key=f"phrase:{g}")

    groups = {}
    for r, t in zip(rows, texts):
        if r.get("split") == "probe":
            groups.setdefault(r.get("group", "p"), []).append(t)
    res["probes"] = []
    for g, ts in sorted(groups.items()):
        sims = []
        for i in range(len(ts)):
            for j in range(i + 1, len(ts)):
                a_, b_ = bigrams(ts[i]), bigrams(ts[j])
                sims.append(len(a_ & b_) / max(len(a_ | b_), 1))
        sim = round(sum(sims) / len(sims), 2) if sims else 0
        res["probes"].append({"group": g, "asked": len(ts), "distinct_openers": len({opener(t) for t in ts}), "similarity": sim})
        if sim > 0.45:
            flag(f"probe {g}: the {len(ts)} answers to one message are near copies (similarity {sim})")

    def delta(cur, path):
        if not prev:
            return ""
        try:
            old = prev
            for k in path:
                old = next(x["share"] for x in old if x.get("move") == k) if isinstance(old, list) else old[k]
            d = cur - old
            return f"  ({'+' if d >= 0 else ''}{d:.0%} vs last round)" if abs(d) >= 0.005 else "  (same)"
        except Exception:
            return ""

    print(f"# Lint: {len(rows)} samples" + (f", {len(errors)} failed to generate" if errors else ""))
    L = res["length"]
    print(f"length: median {L['median']} chars, p10 {L['p10']}, p90 {L['p90']}, max {L['max']}, four chars or fewer {L['terse']:.0%}")
    print("openers: " + ", ".join(f"「{o['text']}」{o['share']:.0%}" for o in res["openers"][:6]))
    e = res["endings"]
    print(f"endings: question {e['question']:.0%}{delta(e['question'], ['endings', 'question'])}, ~ {e['tilde']:.0%}, ! {e['exclaim']:.0%}, emoji {e['emoji']:.0%}, full stop {e['period']:.0%}")
    print(f"marks: emoji {m['emoji_any']:.0%}{delta(m['emoji_any'], ['marks', 'emoji_any'])}, kaomoji {m['kaomoji']:.0%}, bracket actions {m['action_brackets']:.0%}, "
          f"markdown {m['markdown']:.0%}, ~ anywhere {m['tilde_any']:.0%}")
    print(f"stock assistant phrases: {res['stock_any']:.0%} of replies{delta(res['stock_any'], ['stock_any'])}"
          + (" — " + ", ".join(f"{x['text']} {x['share']:.0%}" for x in res["stock_phrases"][:5]) if res["stock_phrases"] else ""))
    if res["watch"]:
        print("watched words: " + ", ".join(f"{w['text']} {w['share']:.0%}" + (f" (budget {w['budget']:.0%})" if "budget" in w else "") for w in res["watch"]))
    print("moves: " + ", ".join(f"{x['move']} {x['share']:.0%}{delta(x['share'], ['moves', x['move']])}" for x in res["moves"]) + f"; a question anywhere {e['question_any']:.0%}")
    if res["repeated_phrases"]:
        print("repeated phrases: " + ", ".join(f"「{x['text']}」{x['share']:.0%}" for x in res["repeated_phrases"][:6]))
    for p in res["probes"]:
        print(f"probe {p['group']}: asked {p['asked']}x, {p['distinct_openers']} distinct openers, similarity {p['similarity']}")
    print(f"\n{len(res['flags'])} flag(s)" + (":" if res["flags"] else ""))
    for f_ in res["flags"]:
        print("  - " + f_)
    if a.out:
        Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
