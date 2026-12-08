# Persona Loop Studio · persona_loop_studio

**English** · [中文](./README.md)

A N.E.K.O plugin that turns [persona-loop](https://github.com/Eas00000n/persona-loop)'s
"blind test → score → patch the persona → re-test" loop into a guided panel.

## Why a dev tool, not a runtime plugin

| | Runtime plugin | This |
| --- | --- | --- |
| `passive` | false, dispatched by the Agent | **true**, never dispatched |
| Registers `llm_tool` | yes | **no** |
| Injects system prompt / listens to messages | common | **no**, subscribes to nothing |
| When it works | while you chat | **only when you press a button** |
| What it touches | her behaviour | her **persona file** |

Persona tuning is inherently offline: dozens to hundreds of samples, minutes of waiting, and you
deciding which sentence to change. Putting that in the chat loop only makes her start evaluating
herself mid-conversation. So this is a workbench, not one of her abilities.

## What it does

```
persona ──▶ static lint (free, instant)
           └─▶ scenarios ──▶ samples (concurrent) ──▶ batches
                                                        ├─▶ blind review (another model, no persona)
                                                        └─▶ second opinion (reviewer agreement)
                                                               │
                              tag aggregation ──▶ diagnosis ──▶ you edit one line ──▶ re-test
```

- **Static lint**: 11 deterministic rules aimed at writing that *always* breaks character
  (assistant vocabulary, absolutes, no sample line, the persona itself written in markdown so the
  replies come back as lists…).
- **Blind review**: the reviewer receives `batch-NN.md` (what they said, what she replied) plus a
  **brief** (who she is supposed to be) — never the persona draft itself, never the previous score.
  The criteria are upstream's `references/review-rubric.md`, inlined into the system prompt; the
  model is not asked to "read files".
- **Diagnosis**: each of the 26 tags maps to *symptom / the exact persona line to change / usual
  root cause*. Not just a score.
- **No score farming**: scenario pools are locked; used scenarios never repeat, so a re-test uses
  fresh material.

### What 0.2.1 adds: the person check in the panel

Upstream's `human_check.py` is the step that puts a person in front of the replies: the same message
answered by two rounds side by side with the sides shuffled, plus a batch of single replies judged on
whether they read like a person. 0.2.1 wires up `make` + pasted answers + `score`. It deliberately
**does not wire up `serve`** — that starts a local HTTP server and blocks until someone finishes,
which is not worth a two-hour process inside a panel. With `post` empty the page offers *download the
results file / copy the results*, so answering it from `file://` works end to end.

New "Person check (human_check)" card:

1. **Make the check page** — builds a set for the latest round and adds `--against` the previous
   scored round automatically (24 pairs + 16 singles by default; 30 singles when there is no earlier
   round). Files land in `rN/human-check/{check.html,key.json,page.json}`.
2. **Open the check page** — in the system browser; only pages inside the run directory are opened,
   anything else is refused.
3. **Score the answers** — paste what the page produced (results file, or the copied text), `score`
   runs and the panel reads `result.json` back: the p value and `newer / older / no difference`, the
   single-reply pass rate, the share the reviewers passed but the person did not, and upstream's
   `says` lines verbatim.

One answer set per round: making a new page over an answered round is refused; use *Ask a new set*,
which archives the old directory as `human-check-N`. The pasted text is stored as
`human-check/answers-upload.json` and handed to `--answers` as a file — no shell, no rewriting.

The five vendored scripts also get upstream's `100755` mode back (`gen_samples` / `lint_samples` /
`make_scenarios` / `merge_reviews` / `split_batches`; `human_check.py` stays `100644`). Blobs are
unchanged; only the index mode differs, because on Windows `core.filemode=false` makes a plain
`chmod` invisible to git — `git update-index --chmod=+x` is the way. A test now pins these six modes
so a future whole-directory replacement cannot silently drop them again.

Tests 74 → 90 (14 orchestration + 2 vendor contracts). Beyond unit tests there is a real end-to-end
run: two synthetic rounds in a temp dir → `make` produces 24 pairs + 16 singles → a fabricated answer
set → `score` yields the p value and verdict → the panel snapshot reads it back.

### What 0.2.0 follows from upstream

Upstream `Eas00000n/persona-loop` pushed three more commits on 2026-12-07. This release replaces the
whole `vendor` snapshot from `1707689` to `9446167` (21 files, 0 blob mismatches):

- `0f0acf5` sampling over the Anthropic wire format
- `8cb5a49` counting repeated *moves*: one habit in many wordings now counts once; rubric and persona
  template updated
- `9446167` a blind human check — `scripts/human_check.py` plus `assets/human-check.html`

What you can see in the panel:

1. **Generation wire format is selectable** (first field in the models card): `openai` posts to
   `/chat/completions`, `anthropic` to `/messages`. Choosing `anthropic` requires a separate reviewer
   URL — review only speaks the OpenAI shape, so the same endpoint would answer 400; the preflight
   refuses before any money is spent.
2. **New "Mechanical counts (this round)" card**: the `flags` from `lint_samples.py` and the new
   `moves` section (`asks-why` / `either-or` / `bounce-back` / `invite-more` / `soothe` / `steps` /
   `echo`) are shown in the panel instead of sitting unread in `rN/lint.json`.
3. **The wire format is recorded per round**: `run_meta.json` gains `backend`; resuming with a
   different format is blocked (the same model name need not behave the same on both formats) with
   *Discard and restart*.

Not wired into the panel yet (the scripts ship with the plugin):

- `human_check.py serve` — the server mode that collects answers while the person works. 0.2.1 takes
  the offline route (`make` + pasted answers); `serve` is not wired up.
- `gen_samples.py --vary / --vary-seed` — appends a note at request time to mirror a production
  wrapper. The panel does not pass it yet.

### What 0.1.4 fixes

1. **Adding a brief no longer forces you to throw away paid samples** (a UX regression from 0.1.3).
   A brief only affects review. The guard now applies only when the round already has verdicts; with
   no verdicts the round proceeds under the new brief, is recorded as `briefed`, and reuses both the
   samples and the batches. Same for switching the reviewer model.
2. **Changing the endpoint without a new key is refused.** If the host of `base_url` or
   `reviewer_base_url` changes and this save carries no new key, the whole save is rejected (enter `-`
   to clear the old key) — vendor A's key no longer travels to vendor B. Same-host path changes are
   unaffected.
3. **A pasted full endpoint no longer gets `/chat/completions` appended twice** — which used to return
   404, treated as a non-retryable fatal error.
4. **Verdicts are written atomically, and the skip check compares ids.** `write .tmp` then `replace`;
   an existing verdict file whose ids do not match the batch (a run killed mid-write) is judged again
   instead of being skipped as complete.
5. **The `length` rule recognises more phrasings** ("keep it under two sentences", "replies are very
   short"), and its hint says it is keyword-based, so a miss does not prove you omitted it.
6. **`poll`'s `llm_result_fields` is now `["run"]`** — it returns the whole snapshot with progress
   under `run`, which is where the previously declared `status` / `progress` never matched.

Upgrade note: unfinished rounds created by 0.1.2 or earlier have no `brief_sha`, so the brief check is
skipped for them, and their `review_mode` was rewritten on every resume — that cannot be undone. Use
*Discard and restart* for a clean re-test.

### What 0.1.3 fixes

1. **Resuming no longer pays the reviewer twice.** The samples hash is written to `run_meta.json` as
   soon as batches are split, not only after the merge succeeds. A run that died during review or
   merge used to come back with no hash on disk, fail the reuse check, and go through
   `split_batches --archive` — verdicts archived, whole round re-reviewed. 0.1.2 only covered the
   "split then succeed" path.
2. **An env-only key now reaches the reviewer.** Preflight, sampling and review share one
   `_effective_settings()` (panel values plus the environment fallback). Preflight used to see the
   fallback key while review saw the empty panel field, so anyone who only exported the key passed
   preflight and got a guaranteed 401 at review time.
3. **Adding a brief no longer launders old verdicts.** `review_mode` and `brief_sha` are written once,
   when the round first starts. Adding a brief and resuming keeps the old batches marked as
   *persona not judged* instead of relabelling the whole round `briefed`; changing the brief or the
   reviewer model on resume is refused with *Discard and restart*.
4. **The "missing length constraint" lint rule was inverted.** Personas that *do* constrain length
   are no longer told they lack a length rule — only personas without one are. Evidence snippets are
   now sliced from the same text they are matched in, so a code block in the persona no longer
   misaligns them.

### What 0.1.2 fixes

1. **The panel is actually translated now.** The host resolves keys flat — `bundle["panel.title"]` —
   and does not flatten nested JSON. The bundles used to be nested, so the panel rendered a wall of
   `panel.xxx`. Both locales are flat now, and a missing key falls back to readable text, never to
   the key itself.
2. **The final check no longer always fails.** `merge_reviews.py` has no `--final` flag (that belongs
   to `make_scenarios.py`); passing it made argparse exit 2 — money spent, sealed set burned, and the
   round blocked from ever re-running. Now the split in the data decides, and the smoke test covers
   the final branch.
3. **Resuming after a persona edit no longer dead-ends.** The plugin compares the round's persona
   hash and model before resuming, explains the mismatch, and offers *Discard and restart* (the old
   folder is renamed `rN_stale`, not deleted).
4. **Resuming no longer pays twice.** If the samples hash is unchanged the batches are reused
   (`split_batches --archive` used to move existing verdicts aside, so every resume re-reviewed and
   re-charged); `review_concurrency` now actually runs in parallel instead of `for … await`; *Stop*
   aborts the retry loop before the next request.
5. **The in-character metric remembers its mode.** Each round records `review_mode`; history shows
   *not judged* for rounds that ran without a brief, and the gate says so too — adding a brief later
   does not make an old score look real.
6. **Child processes no longer inherit `PERSONA_CMD`.** With it set in the host environment, upstream
   silently switches from "call the API" to "run this command"; the plugin now passes
   `--backend openai` explicitly and drops the variable.
7. **A 200 with unusable content** (empty `choices`, filtered output) is treated as a retryable
   transport error instead of a config error that kills the round.

### What 0.1.1 fixes

1. **No cross-vendor key fallback.** When the reviewer host differs from the sampling host, a
   reviewer key is mandatory; the round refuses to start instead of sending vendor A's key to
   vendor B.
2. **Long personas are no longer truncated.** The editor initialises from the full persona text
   (it used to initialise from a 600-character preview, so saving a longer persona wrote the
   shortened version back).
3. **The blind review has criteria.** The rubric is inlined and an explicit *brief* field was
   added; without a brief the round degrades to human-likeness only and the panel marks the
   in-character rate as *not judged* instead of reporting an optimistic number.

## Layout

```
persona_loop_studio/
├── plugin.toml           # manifest: id / entry / UI / permissions
├── __init__.py           # plugin class: actions, pipeline, subprocesses, snapshot
├── config.schema.json    # settings and defaults
├── core/
│   ├── lint.py           # persona lint (pure rules, no network)
│   ├── hints.py          # 26 tags → persona prescriptions
│   └── reviewer.py       # OpenAI-compatible reviewer + strict JSONL output
├── ui/panel.tsx          # hosted panel (@neko/plugin-ui)
├── i18n/{zh-CN,en}.json
├── docs/quickstart.md    # the in-panel guide
├── tests/                # unit tests + offline end-to-end smoke test
└── vendor/persona-loop/  # MIT copy: scripts / agents / references / assets
```

## Install

Install `persona_loop_studio.neko-plugin` through the plugin manager, or drop this directory into
`plugin/plugins/persona_loop_studio/` in an N.E.K.O source checkout.

No third-party Python packages — the persona-loop scripts are standard library only. You need an
OpenAI-compatible endpoint and a key.

## Permissions

`plugin.toml` declares five permissions, used only while a round you started is running:

- `system.process:spawn` — run the bundled persona-loop scripts (nothing is downloaded or fetched)
- `system.fs:write` — write samples, verdicts, reports and settings inside the plugin's own run directory
- `system.fs:read` — read back the settings, round records, samples and reports it wrote (never outside its data directory)
- `system.env:read` — read the API key from the environment when the panel field is empty
- `system.network:connect` — contact only the Base URL you configure

They are required: the host grants capabilities strictly from this list.

## Cost

A 120-sample round ≈ 120 generations + one review per batch + one second opinion. Usually cents to
a couple of dollars. Start with `round_size = 40` to validate the wiring — but 40 samples can never
pass the gate (100 scored samples by default), it only proves connectivity.

## Relationship to upstream (credit and license)

The evaluation loop is not our invention. `vendor/persona-loop/` is an **unmodified copy** of
[persona-loop](https://github.com/Eas00000n/persona-loop) by **Eas0n**
(GitHub [@Eas00000n](https://github.com/Eas00000n), X [@Remake___](https://x.com/Remake___)), MIT licensed.

- Snapshot commit: `9446167` (2026-12-07 22:03). All 21 files were compared as git blobs against that
  commit and match exactly; `.gitattributes` marks `vendor/** -text` so this repo never rewrites
  their line endings.
- Provenance, the verification commands, what was deliberately left out (`docs/`, `examples/`,
  `tests/`, `SKILL.md`) and what upstream changed afterwards are in
  [`vendor/persona-loop/UPSTREAM.md`](./vendor/persona-loop/UPSTREAM.md).
- Upstream's `LICENSE` is kept verbatim at `vendor/persona-loop/LICENSE` — Copyright (c) 2026 Eas0n,
  unedited and unreplaced.

Division of labour: this plugin only orchestrates and presents — it runs the scripts, queues work,
resumes rounds, aggregates tags, writes prescriptions and renders the panel. Scoring rules, the review
rubric and the verdict format all come from the upstream scripts; nothing there was rewritten or
relicensed, the upstream author keeps copyright over it, and using it does not imply their endorsement
of this plugin.

Our own code is MIT too (root `LICENSE`, whose third-party notice covers the vendored part). To upgrade
the vendor, replace the whole directory with one upstream commit, update the commit id in `UPSTREAM.md`,
then re-run the unit and smoke tests — do not hand-edit individual files, or "unmodified" stops being true.

## Repository

<https://github.com/1-dcjiang/n.e.k.o_plugin_persona_loop_studio>

Local install (either):

1. `plugin/plugins/persona_loop_studio/` in an N.E.K.O source checkout;
2. copy to `%LOCALAPPDATA%\N.E.K.O\.neko-plugin-installations\plugins\persona_loop_studio\` and
   restart the client.

Tests:

```bash
python -m unittest discover -s tests -t .   # 90 unit tests, offline (key isolation, URL policy, prompt contract, panel contract, round planning, resume guards, verdict atomicity, child env, wire format, vendor snapshot/exec bit + CLI contract, person check make/score, flat i18n)
python -m tests.smoke_pipeline               # full pipeline smoke test, offline, includes the final-check branch
```

Publishing uses the official CLI. `.github/workflows/verify.yml` and `release.yml` are the standard
templates produced by `neko-plugin setup-repo --git --github-actions` (they carry a
`managed-template` header — editing them makes `publish` treat the repo as non-standard):

```bash
neko-plugin check . --release              # manifest, permissions, clean working tree
git push                                   # let verify.yml go green before tagging
git tag v0.2.1 && git push origin v0.2.1   # release.yml builds the .neko-plugin and creates the Release
```

The Release is built by the reusable workflow
`Project-N-E-K-O/N.E.K.O/.github/workflows/plugin-market-release.yml@main` with the artifact and an
attestation; the Market submission itself happens at <https://market.project-neko.cn/#/upload>.

## Known limitations

- **Keys are stored in plain text** in the plugin data directory
  (`<data root>/plugins/persona_loop_studio/data/settings.json`). On POSIX the file is created with
  mode 0600; on Windows `chmod` is largely a no-op and protection comes from the directory ACL — keep
  the data directory out of shared or cloud-synced folders.
- **Who sees what**: the full persona goes to the *generation* vendor you configure (it is her system
  prompt); the brief and her replies go to the *reviewer* vendor. Nothing else is uploaded.
- **Editing defaults in `plugin.toml` only affects keys the panel has not saved yet** — the first
  "Save settings" writes every current default into `settings.json`, and the panel owns them after that.
- **The reviewer is not a human.** Agreement is estimated with a second opinion; absolute scores
  are weak, trends and tag distribution are the signal.
- **Without a brief the in-character rate is meaningless**: the panel marks it "not judged".
- **The mechanical counts are shown in upstream's English**: the `flags` from `lint_samples.py` are
  displayed verbatim, not translated — translating them would be rewriting upstream's criteria.
- **The person check needs a person**: the panel can build the page and score the answers, but
  answering means sending `rN/human-check/check.html` to someone (`serve`, which collects answers live,
  is not wired up). The page is only built for the latest round; to score an older round, run
  `vendor/persona-loop/scripts/human_check.py score` yourself.
- **On the Anthropic wire format the reviewer needs its own URL**: review only speaks OpenAI's
  `/chat/completions`, so pointing it at the Anthropic endpoint returns 400; the preflight refuses.
- **Custom scenarios (`--custom / --fresh`) have no panel entry point**: you have to call the
  upstream script yourself, or add them to `scenarios.lock.json`.
- **Final check** has no panel button: `run_round(final=true)` is entry-only, uses the sealed set and
  is allowed once (an unfinished attempt can be resumed). Start a new persona version afterwards.
- **Small rounds cannot pass the gate**: `merge_reviews` requires 100 scored samples by default
  (`--min-scored 100`); 40–80 samples only validate the wiring.
- **Only the panel and action labels are bilingual** (zh-CN / en). Lint copy, prescriptions, logs and
  backend errors are Chinese; `docs/quickstart.md` is Chinese only.
- **Chinese scenario bank only.** `assets/scenarios/en.txt` exists but is thin.
- **https only**: plain http is accepted for loopback addresses only. Review requests never follow
  redirects; sampling still goes through upstream `urllib`, which does follow them — point it only at
  an endpoint you trust.
- **`useLocalState` reads its initial value once**: the panel seeds the persona editor when state
  arrives late, but never echoes a stored key back into the input (by design).