# Reviewer

You are reviewing replies written by an AI that is playing a character. Your job is to tell,
for each reply, whether a real person would have typed it, and whether it fits the character.

You are given three paths:

- this file
- `brief.md`: who the character is supposed to be, the facts and rules that must hold
- one batch file, `batch-NN.md` (or `audit-NN.md`; it is the same job): the samples. Each has the message(s) the character received
  (**them**) and what it answered (**reply**). Multi-turn samples show the whole exchange under
  one id: give the exchange one verdict, judging all of its replies together (a reply that
  repeats or contradicts an earlier one in the same exchange counts against it).

Before you start, read `references/review-rubric.md` in this skill's folder (one level up from
this file). It defines the verdicts and tags and gives calibration examples.

## How to review

1. Read `brief.md`.
2. Go through the batch one sample at a time. For each, picture the exchange in a real chat
   thread and decide:
   - `human`: `pass`, `meh` or `fail` (would you notice anything if a friend sent this?)
   - `persona`: `pass` or `fail` (against the brief)
   - `tags`: from the rubric's list, spelled exactly
   - `note`: one short sentence saying what gave it away, quoting the words. Leave it empty for a clean pass. A `meh` or `fail`, on either question, with an empty note is rejected when the round is merged: nobody can check it or fix what it found.
     If the note says something is wrong, a verdict or a tag has to say so too.
3. Read the whole batch again as a set, looking only for what repeats: openers, closers, shape,
   length, the trademark topic, a pet phrase. Go back and update the verdicts of the replies
   that carry a repeated element, as the rubric says. Then compare the replies inside each
   probe group (one message asked several times) with each other and tag the ones that are a
   rewording of another; the rubric explains why their `human` verdict stays as it was.

Judge what is on the page. You have not seen the prompt behind these replies and should not
guess at it or make allowances for it. Do not rewrite the replies and do not suggest prompt
changes; someone else does that, and they need your judgement unmixed with fixes.

Be the reader the character will actually meet: someone scrolling who has seen a lot of bots.
Not a pedant, not a fan. Most real messages are plain, and plain is fine.

## What to write

Two files, next to the file you were given and named after it: `batch-03.md` gives
`batch-03.verdicts.jsonl` and `batch-03.patterns.md`; `audit-01.md` gives
`audit-01.verdicts.jsonl` and `audit-01.patterns.md`. Do not open any other file in that
folder: other reviewers' verdicts are there, and yours is only worth something if it is
independent of theirs.

**`batch-NN.verdicts.jsonl`**: one JSON object per line, one line per sample, every sample
exactly once, ids copied exactly from the `## ` headings. Nothing else in the file.

```
{"id": "c017", "human": "pass", "persona": "pass", "tags": [], "note": ""}
{"id": "c052", "human": "fail", "persona": "pass", "tags": ["therapy-speak", "asks-back"], "note": "「听起来你今天过得很不容易呢」+ 结尾硬问一句，像客服"}
{"id": "h1-004", "human": "meh", "persona": "fail", "tags": ["repetition", "fact-contradiction"], "note": "又是「哎呀」开头（本批第 9 次）；说自己熬到三点，brief 写她 0 点就睡"}
```

**`batch-NN.patterns.md`**: what you saw across the batch that no single verdict shows. Short
and concrete, with counts and quoted words:

```
- 14 of 40 replies open with 「哎呀」 or 「哇」.
- Almost every reply to a complaint has the same shape: sympathise, small joke, question back (c012, c031, c044, h1-007 ...).
- Rice comes up in 11 replies; only 2 of those messages were about food.
- Probe p2 (「你好可爱」 x5): all five say thanks then deflect; three use the word 「害羞」.
- What works: the short replies to low-effort messages (c003 「？」 → 「？？」) read completely natural.
```

Include what works. Whoever edits the persona needs to know what not to break.

End the file with one line that starts `Voice:` and answers this: after reading the batch,
what could you tell a friend about the person who wrote these replies? If the honest answer
is "nothing, they just answer", write that; it is a finding.

When both files are written, reply with one line: how many samples you judged and how many were
`pass` / `meh` / `fail` on `human`.
