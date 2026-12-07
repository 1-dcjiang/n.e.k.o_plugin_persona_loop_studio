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

- **Static lint**: 19 deterministic rules aimed at writing that *always* breaks character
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

`plugin.toml` declares four permissions, used only while a round you started is running:

- `system.process:spawn` — run the bundled persona-loop scripts (nothing is downloaded or fetched)
- `system.fs:write` — write samples, verdicts, reports and settings inside the plugin's own run directory
- `system.env:read` — read the API key from the environment when the panel field is empty
- `system.network:connect` — contact only the Base URL you configure

They are required: the host grants capabilities strictly from this list.

## Cost

A 120-sample round ≈ 120 generations + one review per batch + one second opinion. Usually cents to
a couple of dollars. Start with `round_size = 40` to validate the wiring.

## Relationship to upstream

`vendor/persona-loop/` is an unmodified MIT copy of
[Eas00000n/persona-loop](https://github.com/Eas00000n/persona-loop). This plugin only orchestrates,
tracks progress and interprets results; scoring, gate thresholds and verdict format all come from
the upstream scripts. Updating upstream means replacing that directory.

This plugin is MIT as well; `vendor/persona-loop/LICENSE` keeps the original license and attribution.

## Repository

<https://github.com/1-dcjiang/n.e.k.o_plugin_persona_loop_studio>

Local install (either):

1. `plugin/plugins/persona_loop_studio/` in an N.E.K.O source checkout;
2. copy to `%LOCALAPPDATA%\N.E.K.O\.neko-plugin-installations\plugins\persona_loop_studio\` and
   restart the client.

Tests:

```bash
python -m unittest discover -s tests -t .   # 25 unit tests, offline (key isolation, URL policy, prompt contract)
python -m tests.smoke_pipeline               # full pipeline smoke test, offline
```

Publishing uses the official CLI. `.github/workflows/verify.yml` and `release.yml` are the standard
templates produced by `neko-plugin setup-repo --git --github-actions` (they carry a
`managed-template` header — editing them makes `publish` treat the repo as non-standard):

```bash
neko-plugin check . --release              # manifest, permissions, clean working tree
git push                                   # let verify.yml go green before tagging
git tag v0.1.1 && git push origin v0.1.1   # release.yml builds the .neko-plugin and creates the Release
```

The Release is built by the reusable workflow
`Project-N-E-K-O/N.E.K.O/.github/workflows/plugin-market-release.yml@main` with the artifact and an
attestation; the Market submission itself happens at <https://market.project-neko.cn/#/upload>.

## Known limitations

- **Keys are stored in plain text** in the plugin data directory
  (`<data root>/plugins/persona_loop_studio/data/settings.json`), with file mode 600 (owner only).
  Still plain text: do not copy it into shared folders or cloud drives.
- **Editing defaults in `plugin.toml` only affects keys the panel has not saved yet** — once you
  hit "Save settings", `settings.json` owns those fields.
- **The reviewer is not a human.** Agreement is estimated with a second opinion; absolute scores
  are weak, trends and tag distribution are the signal.
- **Without a brief the in-character rate is meaningless**: the panel marks it "not judged".
- **Custom scenarios (`--custom / --fresh`) have no panel entry point**: you have to call the
  upstream script yourself, or add them to `scenarios.lock.json`.
- **Final check** (`--final`) uses the sealed set and can only be run once (the plugin blocks a
  second attempt). Start a new persona version afterwards.
- **Chinese scenario bank only.** `assets/scenarios/en.txt` exists but the UI copy and the quickstart
  are Chinese-first.
- **https only**: plain http is accepted for loopback addresses only, and redirects are not followed
  (so the Authorization header cannot leak through a 30x).