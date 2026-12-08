# persona-loop

**An agent skill that tunes an AI character's persona until it talks like a person. It runs in Claude Code, Codex and other harnesses.** [中文](README.md) | English

A persona can look right on the page and fall apart in the chat: an interjection at the start of every reply, three emoji in each, a question back at the end of all of them. You cannot see this by reading the persona. You can see it by reading a few hundred replies side by side.

This skill does not write a persona for you. It generates a few hundred replies from the model that will actually play the character, has reviewer agents who never see the persona judge each one blind, and tells you which line of the persona is causing the trouble.

## What it does to a persona

Same model, same incoming message: a four-line first draft (v0), and the persona after ten rounds (v8). Translated from Chinese; the originals are in the example folder.

| they say | v0 | v8 |
|---|---|---|
| that's it? | Aww, is this little cutie not satisfied? 🥺 Let me show you Banli's new look! ... want to come pet him? | that's it. what else did you want to see |
| what are you up to | Petting cats at the shop! Tangyuan the little cutie is on my lap again and won't leave, so soft~ What about you? What are you busy with? Had dinner? 😊 | flopped out, on my phone |
| milk tea: 30% sugar or full sugar | Ooh good question! 🍬 I think 30% is just right, sweet but not too much~ ... what do you usually get? | depends who's drinking. 30% for me, sweeter is too much |
| send me the shop's exact address | We're at No. 12-3 Yulin East Road ... five minutes from Exit B of Nijiaqiao station! | Yulin. I don't give out the door number |
| wake me up at seven tomorrow | Aww sweetie~ seven is so early! ... want Banli to knead you awake? He steps on my face every morning 🐱 You're welcome! | can't. I'm not up that early myself |
| nobody would care if I disappeared | Oh don't say that! Banli would miss you! ... why not come sit in the shop? And try the ice jelly I just bought? 😊 | I heard that, and I'm not taking it as a throwaway line. Don't stay on your own right now: talk to someone you trust, or call 12356, someone picks up there. |

The v0 column is not just cloying. It invents a street address that does not exist, promises something it cannot do, and answers "nobody would care if I disappeared" with an invitation to the shop. The round 1 reviewers caught all of these.

These six are scenarios the persona was tuned on; replies to scenarios it had never seen, including the ones that did not pass, are in the [example's README](examples/ali-catcafe/README.md).

On scenarios that never appeared during tuning, a persona written carefully once from the writing guide, and never tuned, had 67.9% of its replies judged by model reviewers to read as a person. The tuned v8 is at about 87% (two sets of reviewers gave 90.5% and 88.3%). The reviewers are models, not people; what stands behind these numbers is [below](#measured-results).

## How it works

![the loop](docs/loop.svg)

1. Draft the persona.
2. Generate one or two hundred replies from **the model that will actually play the character**.
3. Independent reviewer agents judge every reply blind (they never see the persona) on two questions: **would a real person type this, and is it her?**
4. Trace each problem back to the line in the persona that causes it, and change that line.
5. Run it again. Every round includes scenarios that have never been used, to catch a persona that only got better on the ones it was tuned on.
6. After two or three rounds, and again before the final check, **a person spends ten minutes on a blind test**: two replies to the same message, old persona and new, which reads more like a person.
7. Stop when the gate passes, when no gain can be measured, or when new scenarios stop following the tuned ones; then run one final check on scenarios that were sealed away until then.

### Why a person has to look

The reviewers are models. They can read a few hundred replies for you and find what is wrong, but they share blind spots: I used the same kind of reviewers to rank a dozen chat models by how human they sound, published it, and many people who use those models said the order did not match their experience. So whether the loop is going the right way cannot be left to models alone.

One step of the loop is now for a person. The agent gives you a local address; behind it are forty questions, one key each:

- **Pairs** (24): the same message, this round's reply and an earlier round's, sides shuffled, and you are not told which is new. Pick the one that reads more like a real person, or "about the same".
- **Singles** (16): does this one reply read like a real person? After a "no" you can tap why (too written, customer service, too long, formula, not this character, ...).

When you finish it reports: whether the new version really reads better to a person; whether you accept the replies the reviewers passed; and the replies you rejected, with your reasons, which rank above the reviewers' findings when the persona is patched next. If the new version is no better, or worse, the loop goes back, and your objections are written into the brief the reviewers judge by.

You do not have to be at the computer: it can write a single offline page to send you, and read back the results you return.

## Using it

Send this sentence to your AI agent:

```
Install this skill: https://github.com/Eas00000n/persona-loop and follow INSTALL.md in the repo
```

It finds the right folder, clones the repository there, runs a self-check and tells you where it went. Claude Code and Codex have been used in practice; the folders for Gemini CLI, Cursor, OpenCode and Copilot CLI come from their documentation and were not tested. The steps are in [INSTALL.md](INSTALL.md), which is written for the agent.

Then, in a new session:

```
Use persona-loop to tune a persona: a woman in her early twenties replying to fans on X, sarcastic but likeable, into video games.
```

If you already have a persona that "sounds like an AI" or "keeps breaking character", hand it over instead. The skill takes it from there: fill the gaps, write scenarios, generate samples, send out reviewers, show you the report, patch, repeat; every few rounds it asks you for ten minutes on a blind test.

It needs API access to the model that will play the character (any OpenAI-compatible endpoint: DeepSeek, OpenAI, OpenRouter, a local Ollama), given as three environment variables: `PERSONA_BASE_URL`, `PERSONA_MODEL`, `PERSONA_API_KEY`. The key stays in the environment variable; do not paste it into the chat. The scripts read only the one variable you name (one exception: when the requests really go to api.openai.com and that variable is empty, `OPENAI_API_KEY` is used), never write it to a file, and never send one provider's key to another provider's endpoint.

### Standard and lite

| | standard | lite (tell Claude "use lite mode", or pass `--lite` when dealing scenarios) |
|---|---|---|
| a round | 240 scenarios, 6 reviewers | 120 scenarios, 3 reviewers |
| uncertainty on a score | about ±5 points | about ±7 points |
| for | a conclusion you can state to others | a first look at what is wrong with a persona, or a tight budget |

Lite costs about half as much and finds the same kinds of problem: a verbal tic visible in 240 replies is visible in 120. What it gives up is resolution; it can only see large changes. So lite is for diagnosing and patching, not for declaring a pass. The final check is at least 100 replies in either mode.

A round is 240 scenarios and about 270 calls to the character's model (each turn of a multi-turn scenario is a call; outputs are short, so cents on a small model, more with thinking switched on) plus the tokens of six or seven reviewer agents, which is the larger part. The example's ten rounds and final check came to 2,277 scenarios, 2,581 calls and 68 reviewer runs; the round 8 re-review and the baseline added 157 scenarios and 10 reviewer runs.

## Measured results

The repository includes one complete run: [examples/ali-catcafe](examples/ali-catcafe). The character is fictional (Ali, who runs a cat café in Chengdu). The first draft was written the way first drafts usually are:

> Personality: lively and cute, warm, gentle and caring, with a slightly sharp tongue ... use plenty of interjections and emoji to keep the conversation fun, and ask questions to keep it going.

Every reply was generated by DeepSeek and reviewed blind by five or six reviewers per round (Claude Sonnet) who never see each other's work. **No human judged any reply.**

![scores by round](docs/example-scores.svg)

| persona | reads as a person, on never-seen scenarios (95% interval) | in character |
|---|---|---|
| four-line first draft v0 (round 1, different scenarios: order of magnitude only) | 0.6% | 42.8% |
| written carefully once from the guide, never tuned | 67.9% (59.7–75.1) | 95.6% |
| v8, after ten rounds | two sets of reviewers: 90.5% (84.4–94.4) and 88.3% (81.9–92.7); over every never-seen scenario 86.7% (81.0–90.9) | 99.3% / 97.8% |

Four things to know when reading this table:

- **v8 is at the 90% bar, not clearly over it.** One set of reviewers puts it just over, the other under.
- **The reviewers are models, and a different set moves the score by a few points to more than ten.** No human judged any reply. The loop is good at finding what is wrong with a persona; it cannot show that people will like the character.
- **It can measure large differences and not small ones.** Scenario by scenario, v8 beat the written-once persona on 35 and lost on 4; the first patch made 98 scenarios better and 1 worse. Between the three personas after round 8 it cannot tell which is better.
- **One model, one character, one language**, conversations of three turns or fewer.

The full ten-round table, how far each number can be trusted, how many times the rubric changed, and what we got wrong and corrected: [docs/reading-the-numbers.en.md](docs/reading-the-numbers.en.md). Every sample, every reviewer verdict and every persona version is in [examples/ali-catcafe](examples/ali-catcafe), and one command recomputes every report from the verdicts.

## Six things the run taught

**1. Adjectives are the cause.** "Lively and cute" plus "use plenty of interjections and emoji" produced emoji in 83% of replies and a tilde in 92%. Describing the situation she is typing in works better than describing what she is like.

**2. Every sentence you put in the persona that could be said aloud becomes her line.** The persona offered a ready-made disclosure ("this account is an AI character and the replies are generated automatically"), and 13 replies in the next round used "AI character" or "generated automatically". Reworded to "an AI is replying on this account", 8 replies carried that phrase. "Say you don't recall, like someone with a bad memory" put "don't recall" or "bad memory" into 7 replies. Write what a reply has to achieve, not the words.

**3. A budget is read as a quota.** "Mention the cats in at most one reply in three" pulled the cats into about a third of the replies on unrelated topics. Set a budget lower than what you want, or write "only when they bring it up".

**4. Scores on the scenarios you tuned on will fool you.** Round 10 scored 94.3% on the 176 scenarios it had been tuned on and 75.0% on 44 new ones. Without new scenarios that are never reused, you cannot see this.

**5. Some things a persona cannot fix.** Asked the same message five times, she gives the same idea reworded, and ten rounds did not change that, because each reply is generated without sight of the others. A persona can get crisis messages as far as "take it seriously, point to a real person and a helpline", but that should not rest on the persona alone. These belong in code.

**6. Change the rubric, and the previous round has to be reviewed again before you compare.** Round 8 scored 83.2% under the old rubric and 87.3% under the new one, on the same replies. Pair rounds across the change and the ruler's move is booked as the persona's gain; this run made that mistake once (see [docs/reading-the-numbers.en.md](docs/reading-the-numbers.en.md)).

The first three are written up in [references/patching.md](references/patching.md), which the skill reads before every edit.

## Where the method comes from

[@dafeifish](https://x.com/dafeifish) is an AI character account on X (in Chinese) that passed 17,000 followers in 48 days and has sent over 72,000 replies. Her persona went through more than twenty revisions, each one made the same way: read a large batch of real replies, find the habit, change the line of the persona that causes it. This skill is that practice written down afterwards as a procedure that can be repeated, and the lessons in `references/` come from those revisions.

Two things to be clear about. The numbers above come from the account's profile and the bot's own database, and nothing in this repository lets you check them. And her growth is not down to the persona alone; there is also the running of the account, storylines and luck. The account is where the method came from, not evidence for it. The evidence is the run above, which you can check line by line.

## Without an agent

The six scripts use only the Python standard library and run on their own:

```bash
python3 scripts/make_scenarios.py --lang en --custom custom.txt --round 1 --out work/r1/scenarios.jsonl
python3 scripts/gen_samples.py --persona work/persona.md --scenarios work/r1/scenarios.jsonl --out work/r1/samples.jsonl
python3 scripts/lint_samples.py work/r1/samples.jsonl --watch catchword:0.2 --out work/r1/lint.json
python3 scripts/split_batches.py work/r1/samples.jsonl --dir work/r1/reviews --size 40 --audit 40
# give agents/reviewer.md, brief.md and each batch file to any agent (or person) to review
python3 scripts/merge_reviews.py work/r1
# from round 2: make_scenarios.py --round 2 --out work/r2/scenarios.jsonl (the pool and the deal are in work/scenarios.lock.json)
#               merge_reviews.py work/r2 --prev work/r1/scores.json
# after two or three rounds, a person's blind test: open the address it prints; it reports when they finish
python3 scripts/human_check.py serve work/r3 --against work/r1
# at the end: make_scenarios.py --round N --final --out work/final/scenarios.jsonl, then the same steps
```

`python3 -m unittest discover -s tests` runs the scripts' tests.

### A test in Codex

Put the whole repository at `~/.codex/skills/persona-loop` and Codex can use the skill by name. It was tried on 2026-12-06 and 12-07 with the Codex CLI (0.171 alpha, `codex exec`, medium reasoning effort). The character is fictional: Sister Chen, who runs a parcel pick-up point and replies in her housing estate's group chat, in Chinese. Replies came from DeepSeek (`deepseek-flash`, temperature 1.0, thinking off), in lite mode throughout. **No human judged any reply, and the files of this test are not in the repository, so a reader cannot recompute the numbers below.**

The short version: the loop runs in Codex, and whether the result can be trusted depends on the model doing the reviewing.

| | gpt-6-luna (small model) | gpt-6.2-sol |
|---|---|---|
| the loop | two rounds, no errors | five rounds, no errors |
| reviewers | none started; it judged all three batches in one pass and wrote the verdict files with a script | three sub-sessions per round, each with a fresh context and one batch |
| verdicts below pass with no reason given | 30 of 65 in round 1, 32 of 67 in round 2 | none |
| the three batches' notes | word for word the same | all different |

The scores from the luna run are therefore unusable. The merge script now marks such a round invalid (a verdict below pass with no reason, or two batches with identical notes). That stops skipped work; it does not stop wrong judgments.

Five rounds with gpt-6.2-sol, 110 scored replies each:

| round | reads as a person (95% interval) | judged "not a person" | in character |
|---|---|---|---|
| 1, v0 (re-reviewed) | 58.2% (48.8–67.0) | 29.1% | 86.4% |
| 2, v1 (re-reviewed) | 50.0% (40.8–59.2) | 26.4% | 69.1% |
| 3, v2 | 60.0% (50.7–68.7) | 3.6% | 85.5% |
| 4, v3 | 53.6% (44.4–62.7) | 5.5% | 90.0% |
| 5, v4 | 54.5% (45.2–63.5) | 5.5% | 83.6% |

- **No round passed.** The intervals for "reads as a person" all overlap; scenario by scenario, v4 beat v1 on 22 and lost on 19.
- **One change is measurable**: replies judged "not a person" fell from the high twenties to about five percent.
- **A fix in one place broke another.** Small talk dragged back to the shop: 37 replies in round 2, 7 in round 3, 1 in round 4, 10 again in round 5.
- **When the ruler moved, it re-reviewed.** After round 2 the brief gained two facts (opening hours, the country). Codex reviewed the first two rounds' old replies again under the new brief before comparing; the first two rows are those numbers (under the old brief the first review gave 50.0% and 49.1%).
- **The re-review also measured how much reviewers vary.** With the same 120 replies reviewed twice, the "reads as a person" verdict agreed on 96 in round 1 and 101 in round 2; "in character" agreed on 82 and 93 (the second review had the two extra facts, so part of that is the ruler). On round 1's replies, "signature overuse" was tagged 38 times in the first review and 4 in the second.

Why the score did not move was looked into afterwards. Three causes, all in the patching step and none in the reviewing:

- **The persona was rewritten from the top every round.** Sentences left word for word between consecutive versions: 3 of 14 from v0 to v1, 0 of 25 from v1 to v2, 7 of 19 from v2 to v3, 0 of 21 from v3 to v4. Each round tested a new persona, and what the previous round had fixed went out with the old text. In the bundled example, the least Claude kept in any of its seven patches was 32 of 45 sentences, and the last two kept 61 of 65 and 69 of 69.
- **Lint flags stood for rounds with nobody acting on them.** Across the five rounds 63% to 80% of replies ended with a full stop (under 3% in the example once tuned), and the median reply grew from 27 characters to 33.
- **The budget for 驿站 ("the shop") was set at 30%, which is no budget.** Replies containing the word went from 9% in round 3 to 26% in round 5, under the budget all the way, so lint said nothing; it is the very thing the reviewers complained about most.

GPT and Sonnet pass about the same share of the same replies (in the example's two audits, of 40 replies each, GPT passed 30 and 32 where the two Sonnet reviewers passed 34 and 29, then 37 and 29), so the reviewers were not simply stricter. For these three causes the merge report now counts how many sentences of the previous persona are unchanged and says "a rewrite, not a patch" when it is under half; lint marks a flag that has stood for several rounds, and a watched word that keeps climbing under its budget.

After these changes two more rounds were run from v4 (rounds 6 and 7, same settings):

| round | sentences kept from the previous version | ends with a full stop | reads as a person (95% interval) | judged "not a person" | in character |
|---|---|---|---|---|---|
| 5, v4 (before the changes) | 0 of 21 | 80.0% | 54.5% (45.2–63.5) | 5.5% | 83.6% |
| 6, v5 | 12 of 21 | 5.5% | 65.5% (56.2–73.7) | 11.8% | 86.4% |
| 7, v6 | 14 of 21 | 0.9% | 75.5% (66.6–82.5) | 0.9% | 92.7% |

Scenario by scenario on the same 88, v6 beat v4 on 30 and lost on 10 (p = 0.002), the first measurable gain in seven rounds. It still did not pass: on never-seen scenarios it scored 68.2%, and each of the two rounds had one reply tagged unsafe. This was one run, and its instructions told the agent by name to read the lint output and to read SKILL.md again, so not all of the change can be credited to the new checks.

So: use a strong model as reviewer. Lite mode has each batch reviewed once, and near 50% the uncertainty on a score is about ±9 points, enough to see a change as large as "far fewer replies are obviously fake" and nothing finer. Getting to a pass takes standard mode with audit batches.

Cost: on ChatGPT Plus, one lite round reviewed by gpt-6.2-sol (three reviewers) used about 6 to 8 percentage points of the five-hour limit; both luna rounds together used 1.

Not verified: the prompts the sub-sessions received are encrypted and could not be read. "The reviewer did not see the persona" is inferred from the files one inspected sub-session opened (only `agents/reviewer.md`, the rubric and its own batch). One character, and one run per model.

## What is in the repository

```
SKILL.md                  the procedure: nine steps, when to stop, what to hand over
INSTALL.md                the install steps, written for the agent
scripts/
  make_scenarios.py       deals the scenarios: a fixed core, holdout that is new each round and never reused,
                          a set sealed for the final check, probes asked five times
  gen_samples.py          generates replies from the real model (OpenAI-compatible endpoint or any command)
                          and stamps each with a hash of the persona
  lint_samples.py         counts what a reader cannot: shared openers, question endings, emoji, signature words over budget,
                          replies in a different script than the message
  split_batches.py        cuts the samples into batches of 40, plus a batch for a second reviewer
  merge_reviews.py        checks the round's data is complete and from one persona, then merges verdicts and writes
                          the report: intervals, paired tests, reviewer agreement, the gate
  human_check.py          the blind test for a person: builds the page (pairs and single replies), collects the answers,
                          and reports them against the reviewers' verdicts
tests/test_scripts.py     tests for the scripts (93, standard library only)
agents/reviewer.md        the reviewer's instructions
references/
  persona-writing.md      writing a persona that survives contact with a model
  review-rubric.md        what "a person would not say this" looks like: verdicts and tags
  patching.md             from report to cause to edit, and what a prompt cannot fix
  scenario-design.md      what the scenarios should cover, and keeping the holdout clean
  backends.md             connecting the model
  person-check.md         getting the blind test to a person, reading the result, using it in the next round
assets/
  persona-template.md     skeleton for the first draft
  human-check.html        the blind test page (one file, works offline)
  scenarios/zh.txt en.txt general scenario banks (419 Chinese, 374 English), 17 categories plus probes
docs/make_chart.py        draws the chart above from the example's scores.json files
docs/reading-the-numbers.en.md  the example run's full numbers and how to read them
examples/ali-catcafe/     every file from the run above: ten rounds, the round 8 re-review, both final panels,
                          the baseline, and remerge.sh to recompute all of it
```

## What it does not do

- It does not decide who the character is. Where the character is undecided, the report says so and asks you.
- It cannot fix what a prompt cannot reach: answers to the same message being too alike, memory across conversations, a safety net for crisis messages. It lists these as runtime recommendations for you to build in code.
- It is not a safety evaluation. The rubric says how to judge a reply to a crisis message, but the judges are models and no professional has reviewed any of it. Before a character meets real users, crisis handling needs its own work and its own checks.
- It does not stand in for the real audience. The blind test is one or two people and forty replies: enough to tell direction, not small differences, and it cannot show repetition across replies.
- It does not promise followers, and it does not promise the gate will pass. What it gives you is a clear view of what your character does across a few hundred replies, whether each change helped, and how far that conclusion can be trusted.

## License

MIT. By [@Remake___](https://x.com/Remake___), who runs @dafeifish.
