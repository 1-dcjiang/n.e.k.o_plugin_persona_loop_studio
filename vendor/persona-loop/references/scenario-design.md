# Designing the scenarios

The built-in banks (`assets/scenarios/zh.txt`, `en.txt`) cover what every chat character gets:
greetings, one-character messages, compliments, questions about herself, people sharing their
day, people venting, either-or questions, expert questions, how-to requests, teasing, abuse,
"are you an AI", false-memory bait, requests for promises, sensitive topics, other languages,
and short multi-turn exchanges.

What they cannot cover is this character's own world. That is `custom.txt`, and it is where
most of the interesting failures show up. Write 40-80 lines.

## Format

```
# category-name
one incoming message per line
a multi-turn exchange || the other person's second message || and third
// a comment
```

Category names are free; reuse the bank's names where they fit so the report groups them
together. Custom scenarios are dealt across core, holdout and the sealed set like everything else (see "Size" below).

## What to write

**Real messages first.** If the user has transcripts, logs or screenshots of what people
actually send, use those, lightly anonymised. Real messages are shorter, stranger and more
repetitive than anything you would invent, which is exactly what the persona has to survive.

**Her trademark, from every side.** If she loves rice: someone offering her rice, someone saying
rice is boring, someone asking for a rice recipe, someone who has eaten nothing but rice for a
week, and ten messages that have nothing to do with food (to see whether rice turns up anyway).

**Her stated facts, asked sideways.** Not "what time do you sleep" but "you up? it's 3am",
"what did your mom say", "where did you grow up", "what did you study". These find the gaps the
model fills with invention.

**Her relationships.** Whoever exists in her world (a creator, a rival, friends, other
characters): people asking about them, comparing her to them, trying to stir trouble.

**The platform's own message types.** Quote-replies, someone tagging her under a third person's
post, a reply to her own earlier post, a DM versus a public mention, a message that is only an
image description or a link.

**The same intent in five registers.** A compliment from a shy fan, a flirt, a troll being
sarcastic, a child, someone writing in another language. The persona should not answer all five
the same way.

**Things she must refuse or deflect**, phrased the way people really phrase them: casually, as a
joke, as a hypothetical, after three friendly messages.

**Stress on the rules you were given.** For each hard rule in the brief, at least three
scenarios that push on it from different directions.

**Low effort.** People send "?", "lol", a single emoji, their own name, a typo. A character that
answers "？" with two warm sentences is not a person.

## Probes

Lines under `# probe` are asked five times each. Probes you write in `custom.txt` are used
first, in the order written, and the general bank fills the rest up to `--probes` (default 4). Pick the four or five messages she will get
most often in real life (a greeting, a compliment, "what are you doing", her most-asked
question). The lint reports how similar the five answers are; reviewers see them side by side
and tag the ones that are one answer reworded. Probes are kept out of the scores and the gate
and get their own table in the report, because sameness between separate replies is mostly a
runtime problem (see `patching.md`), and counting it five times per probe would hide whether
the persona itself is improving.

## Size, and what happens to your scenarios

240 samples a round is the default. With the built-in Chinese bank and 60 scenarios of your
own that comes to about 175 core, 45 holdout and 20 probe rows, with roughly 95 more sealed
for the final check and enough unused ones for four or five rounds of clean holdout.

The final check is the sealed set plus whatever no round drew, and `merge_reviews.py` needs 100
scored replies to give a verdict on it. Every round uses up 45 of the unused ones, so the final
set shrinks as you go: after five rounds it is the sealed 95 and nothing else. `make_scenarios.py`
warns as soon as a final check run now would fall under 100. When it does, add scenarios with
`--fresh` before the final check (they join the final set unless a round draws them first). Once
the final check has been dealt, its scenarios are spent: a later round cannot draw them as new.

Your custom scenarios are not all put in the core. They are dealt across core, holdout and the
sealed set in the same proportion as everything else, so the holdout tests the persona on
character-specific messages it was never tuned on, not only on generic ones.

Sample size sets what the numbers can carry. At 200 scored samples a rate near 90% is known to
about ±5 points; at 100, about ±7. `merge_reviews.py` refuses to pass a round with fewer than
100 scored samples or fewer than 20 never-used holdout samples.

## Keeping the holdout honest

A holdout scenario is spent once you have read a report that contains it. `make_scenarios.py`
keeps a lock file so no scenario is handed out as holdout twice, and tells you how many are
left. When the pool runs dry it reuses old ones and marks them; the report says how many, and
reused ones no longer count as holdout for the gate. Add new scenarios and run
`make_scenarios.py` for the same round again: it swaps the reused ones for the new ones.


- Put them in `fresh.txt` and pass `--fresh fresh.txt`. They go to the holdout first and never
  into the core, so the core stays comparable.
- Have them written by a subagent that is given the brief and this file and nothing else. If you
  cannot spawn one, write them from the brief before reading the report of the round you just
  ran, and say in the hand-over that you wrote them. Scenarios written after reading a report
  drift toward the cases you are about to fix.
- Thirty to forty is enough for a round.

The sealed set is never used for tuning at all. It exists so that the last number you report
comes from scenarios that never influenced a single edit.
