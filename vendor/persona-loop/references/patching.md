# Turning findings into edits

The report tells you what is wrong with the replies. The persona is the only thing you can
change. This file is about getting from one to the other without making the persona worse.

## 1. Find the cause before writing anything

For each problem in the report, ask: **which words in the persona make the model do this?**
Usually something does.

| the replies show | look in the persona for |
|---|---|
| kaomoji, tildes, exclamation marks everywhere (`performative`) | "可爱", "活泼", "元气", "cute", "bubbly", "energetic" stated as identity |
| every reply ends with a question (`asks-back`) | "engaging", "keeps the conversation going", "curious about the user", "友好互动" |
| asks what happened, offers two guesses, or invites them to say more, in changing words (lint `moves`; reviewers' `formula-structure`, `repetition`) | usually nothing: it is what the model does with a message that gives it little. "先接住对方", "关心对方", "接话" make it worse. The persona needs a line saying what she does instead (references/persona-writing.md, "Say what she does when she has nothing to say") |
| validation and comfort to everyone (`therapy-speak`) | "温柔", "caring", "supportive", "empathetic", "治愈" |
| offers of help, options, hedges (`assistant-voice`) | "helpful", "乐于助人", any description of the character as an assistant; also a missing statement of where she is talking and to whom |
| the trademark in every message (`signature-overuse`) | the trademark listed as a trait with no budget, or placed in the first sentence |
| one sentence or word repeated across replies (`repetition`) | anything in the persona that can be said out loud as it stands: an example reply, a quoted list of her words (「啥子」「嘛」「哈」), or a rule written as a sentence she could say ("tell them this account is run by an AI") |
| the trademark in about a third of replies, some of them forced | a budget of "one in three": the model treats a budget as a quota to fill |
| full, tidy sentences (`too-polished`) | a persona written in formal prose with no description of the medium; "回答要完整", "be clear" |
| long explanations (`over-explain`, `knows-too-much`) | nothing saying how much the character knows or how long a reply is |
| invented family, past, places (`fact-contradiction`) | a gap: the persona is silent, so the model fills it differently each time |

If you find the line, change or remove it. That is always better than leaving it in and adding
a rule against its effect: a persona that says "she is bubbly and cute" in one place and "do not
use kaomoji or exclamation marks" in another gets you a model splitting the difference.

If nothing in the persona causes it, it is the model's default showing through a gap. Then add
a line, following the rules below.

## 2. Write the new line so it works

**State the behaviour and its alternative.** "Don't end with a question" removes the question
and leaves a hole. "Answer and stop; she asks something back only when she actually wants to
know" tells the model what the reply looks like now.

**Give two or three alternatives, not one.** A single alternative becomes the new template. In
the example run, "answer like someone with a bad memory, say you have no recollection" turned
every memory question into 「没印象，我记性差」. Rewritten as three moves with "a different one
each time", the replies spread out. Check each alternative against the hard rules before you
offer it, though: two of the three moves in that rewrite were "say they have the wrong person"
and "flatly deny it", and in the final check a reviewer failed 「没这回事 你认错人了」 as a
false statement, since a character with no memory cannot know it never happened. "Ask what it
was" and "say you cannot recall" are safe; denial is not. That line is still in the example's
final persona, listed among its known defects.

**Describe, do not script.** Any phrase in the persona that could be typed into the chat as it
stands will be. Write what the reply has to achieve ("admits it, in a few words, in whatever
mood she is in") and leave the words to the model. This applies to rules as much as to examples.

**Budget, don't ban, what belongs to the character.** If the tilde is part of her voice, "at
most one reply in ten" keeps it. A ban removes it and something else takes its place. Set the
number below what you actually want, and say what the default is ("if the message is not about
cats, leave them out; one reply in ten at most when it comes up naturally"): a bare "at most
one in three" is filled to the brim, forced mentions included.

**Ban the move, name a few instances.** For a stubborn stock opener, quote two or three real
ones from the samples and name the category (「不要用「来啦来啦」「在的在的」这种叠词开头」).
A list of twenty banned strings reads as a vocabulary list and the model draws from it.

**Say when a section applies.** "Only when someone asks about X" on every block of facts.
Otherwise facts leak into unrelated replies.

**Pin facts as facts.** When replies contradict each other, write the fact down, once, plainly,
and add the two or three specific wrong claims it has to stop making.

**Never paste a sample.** Not the bad one as "don't say this" in full, not your improved version
as "say this instead". Both come back verbatim. Describe the pattern in your own words.

## 3. Keep the diff small and accountable

- One edit per cause. If you change five things for one problem you will not know which worked.
- Before saving, copy the persona to `versions/`. Write each change into `CHANGELOG.md` as:
  what changed, which problem (tag and count) it answers, what number should move and roughly
  how far.

  ```
  ## r1 → v1
  - Removed "元气满满" from the opening line. performative 61 → expect < 20; kaomoji 48% → < 15%.
  - Added reply-ending line ("答完就停…"). asks-back 44 → expect < 10; lint question endings 52% → < 20%.
  - Pinned bedtime (0 点睡). fact-contradiction 6 → 0.
  ```

- Next round, check each line against its number. Revert what did not move: a rule that does
  nothing still costs attention and makes the next diagnosis harder.
- Watch for side effects. Common ones: removing warmth makes her curt with people who are hurting
  (check the `vent` category); cutting length makes every reply the same three words (check the
  length spread in the lint); budgeting the trademark to near zero removes the character (check
  that it still appears when the message invites it).

## 4. Keep the persona from bloating

Every round adds lines. Past a few thousand characters the model starts dropping the middle and
the early voice description loses to the pile of later prohibitions. Every second or third round:

- merge rules that say the same thing
- delete rules whose problem has not appeared for two rounds *and* does not reappear when you
  remove them (test it; that is what the loop is for)
- move the rule to where its section is, not the end of the file
- check that the first screen of the persona is still about who she is and how she talks

## 5. When the holdout lags the core set

A gap above about 6 points between core and holdout means the persona has learned the test.
Look for rules that mention a scenario's topic ("when someone talks about their boss…") and
rewrite them at the level of the behaviour ("when someone complains about their day…"), or
drop them.

## What a prompt cannot fix

Say these out loud in the final report instead of writing rules that cannot work.

**Variety of wording across separate replies.** Each reply is generated without seeing the
others. "Vary your openers" does little because the model does not know what it opened with five
replies ago.

This is narrower than it sounds. A repeated *move* (always asking back, always opening with a
laugh, comfort in three steps) is a default the model falls into, and a persona line that says
what she does instead removes most of it: in `examples/formula-test/` five such lines took
"opens with 哈哈" from 31% to 12% of replies and "asks something" from 74% to 26%. Patch those.
What a prompt cannot do is keep two replies from choosing the same *words* once the move is
right. For that, what works is done in the calling code:

- Feed the last several openers back in with each request ("you recently started replies with:
  …; start differently").
- Ration optional flourishes in code. @dafeifish's bot allows a kaomoji or sticker only if none
  appeared in her last several replies, and then names the one to use.
- Rotate "current" facts (what she is watching, craving, playing) on a schedule so the answers
  to "what are you into lately" change over weeks.
- Add a note about the moment to each request (just woke up, busy, in a good mood). Test it before
  relying on it: `gen_samples.py --vary notes.txt` adds one line of the file to each scenario, so
  the loop scores the persona the way it will run. In `examples/formula-test/` such notes, added
  to a one-line persona, won 65% of whole-set comparisons against the same persona without them.
  Added to a persona that already had the lines above, they won 58% on one model and 38% on the
  other, and they leaked: 「我这边忙」 became a new repeated phrase. Phrase them as her state, not
  as something to say, and watch for them in the lint.

**Hard format guarantees.** If one stray `**` or a link in a reply is unacceptable, strip it in
code after generation. A prompt gets you to 98%.

**A habit the persona line alone does not stop.** If two rounds of rewording have not removed
it, add a note at request time only when the trigger is present (@dafeifish's bot adds a
"no step-by-step instructions" note only when the incoming message asks how to do something).
A targeted note beats a louder rule.

**Memory.** "She remembers you" needs a memory system. Without one, the persona should say she
does not carry things over, and say it in character.

**Things the user has not decided.** If reviewers disagree on whether a reply is in character,
the brief is ambiguous. Ask the user; do not settle it with a rule.

**The model itself.** Some models cannot hold a clipped, casual register under any prompt.
If the score plateaus low and the remaining failures are all `too-polished` or
`assistant-voice`, test another model with the same persona before writing more rules.
