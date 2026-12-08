# The person check

The reviewers in this loop are models. A person does not read the way they do: several models
can pass a reply a person hears as a machine, and can prefer a version a person likes less. The
person check asks a person directly, blind, in a form that takes them about ten minutes.

`scripts/human_check.py` does the work. This file is what to know around it.

## Getting the questions to the person

Pick the first that fits.

1. **They are at this machine.** `human_check.py serve r3 --against r1` prints an address on
   `127.0.0.1`. Run it in the background, give them the address (or pass `--open`), and wait:
   every answer is written to `r3/human-check/answers.jsonl` as it is given, and the command
   returns with the result when they finish. If they stop halfway, running the same command
   again lets them continue where they were.
2. **They are on a phone or another computer on the same network.** Add `--lan`. Anyone on that
   network who has the address can read the page, so say so before using it.
3. **They are somewhere else, or no port can be opened.** `human_check.py make r3 --against r1`
   writes one file, `r3/human-check/check.html`, with everything inside it. Send it to them.
   It works offline, remembers progress if closed, and at the end offers a results file to
   download and the same results as text to copy. Read either back with
   `human_check.py score r3 --answers <file>` (or `--answers -` and paste the text).
4. **Only a chat window.** Take the pairs from `r3/human-check/page.json`, show them five at a
   time as plain text with A and B, and collect answers like `1A 2B 3= 4A 5B`. Write them into
   a results file yourself in the page's format (`{"check": <id from key.json>, "answers":
   [{"id": "q01", "choice": "left"}, ...]}`, where A is `left`, B is `right`, = is `same`) and
   score that. Slower for them, so ask fewer: twelve pairs.

## What to say to the person

Say what it is, how long it takes and that there are no right answers. Do not say which side is
the newer version, what the reviewers scored, or what you changed. Do not show them the round's
report first. If they ask afterwards, tell them everything.

The best person is someone from the character's audience who has not followed the tuning. The
user is the next best, and the usual one. You cannot do it yourself, and neither can another
model: the point is a reader who is not a model.

## What they see

- **Pairs.** The message, then reply A and reply B side by side. One key: `1` or `←` for A, `2`
  or `→` for B, `0` or `↓` for "about the same". A line for a note, never required.
- **Singles.** The message and one reply. `1` yes, `2` no. After a no, eight reasons to tap (too
  written, customer service, too long, too eager, formula or repetition, not this character,
  misses the point, forced slang) and a line for a note; Enter goes on without either.
- `Z` goes back one. The brief sits behind a fold at the top, for a reader who does not know
  the character.

Defaults are 24 pairs and 16 singles (30 singles when there is no earlier round). Fewer is
quicker and shows less:

| decided pairs | one side needs | for p < 0.05 |
|---|---|---|
| 12 | 10 | |
| 16 | 13 | |
| 24 | 18 | |
| 40 | 27 | |

"About the same" answers are not decided pairs. A person who answers that to most pairs has
told you something: the two versions read alike to them.

## Reading `human-check/report.md`

The last section, "What this says", is written to be acted on. What stands behind each line:

- **Pairs: this round reads better / no difference shown / the earlier round reads better.**
  An exact sign test on the decided pairs. "No difference shown" with 14 to 10 is not "the
  same"; it is "forty answers cannot tell".
- **Where the reviewers passed one reply of a pair and not the other**, how often the person
  preferred the one they passed. Near all of them: the reviewers' pass and fail calls follow
  what this person hears. Near half: they are measuring something else.
- **Singles**, split by what the reviewers said. Half of the singles are replies the reviewers
  passed and half are ones they did not, so the two rows can be read apart. The line "weighted
  back to the whole round" combines them using the round's own share of passes; with sixteen
  replies it is rough, and it is there so that "reviewers say 91%, this person about 60%" can
  be seen at all.
- **The replies the person said no to**, quoted, with their reasons and notes, the ones the
  reviewers had passed first. This list is the most useful thing in the file.

## Turning the answers into the next round

- **Their reasons and notes are findings**, and they outrank the reviewers' patterns where the
  two disagree. Diagnose them like any finding (`references/patching.md`): which line of the
  persona produces this, what should she do instead.
- **Replies the reviewers passed and the person rejected** are the reviewers' blind spot. Write
  what the person objected to into `brief.md` as something a reviewer can check ("she is curt
  with strangers, not with someone who is upset": checkable; "sounds natural": not). That
  changes the ruler: say so in the CHANGELOG, and review the previous round again under the
  new brief before comparing (SKILL.md, step 7).
- **Do not paste the rejected replies, or better versions of them, into the persona.** The
  same rule as for reviewer findings: examples get repeated word for word.
- **Do not tune to one person's taste on small things.** One note is a lead. Three replies
  rejected for the same reason is a finding.

## Asking again

A check is tied to the samples it was made from. After the next patch, make a new one on the
new round (`serve r5 --against r3`). To ask a second person about the same round, or to ask the
same person a different set, pass `--again --seed 2`: the earlier check is kept as
`human-check-1/`. Two people who disagree with each other on the pairs is worth knowing before
you act on either.

## What it cannot tell you

- Whether the character's real audience will like her. It is one or two people and forty
  replies.
- Small differences. It sees what the first patches do, and whether the loop as a whole went
  somewhere; it will not rank v7 against v8.
- Anything about habits across many replies. A person looking at one reply cannot see that a
  fifth of the replies open the same way. That is still what the lint and the reviewers'
  pattern notes are for.
