# Installing persona-loop

This file is for the AI agent that was asked to install the skill. Do the steps yourself and
report at the end. Installing is all that was asked: do not start tuning a persona.

The whole repository is the skill. `SKILL.md` is at its root and needs the folders beside it
(`scripts/`, `references/`, `agents/`, `assets/`), so install the repository, not one file.
Nothing else gets installed: no packages, no hooks, no changes to any config. The scripts are
plain Python 3.8+ using the standard library only.

## 1. Find your skills folder

Use the user-level skills folder of the harness you are running in.

| harness | folder | checked |
|---|---|---|
| Claude Code | `~/.claude/skills/` | used by the author |
| Codex (CLI, app, IDE) | `~/.codex/skills/` | installed and run there |
| Gemini CLI | `~/.gemini/skills/` | from its documentation |
| Cursor | `~/.cursor/skills/` | from its documentation |
| OpenCode | `~/.config/opencode/skills/` | from third-party listings |
| GitHub Copilot CLI | `~/.copilot/skills/` | from third-party listings |
| anything else | `~/.agents/skills/` | read by several harnesses, Codex and Gemini CLI among them |

If you are not sure which harness you are, see which of these folders already exists with skills
in it, or look up "skills" in your harness's documentation. Create the folder if it is missing.

If your harness has no skills at all, clone to `~/persona-loop` instead. The skill then works by
reading `~/persona-loop/SKILL.md` when the user asks for it; say so in your report.

## 2. Put the repository there

```bash
git clone --depth 1 https://github.com/Eas00000n/persona-loop "<skills folder>/persona-loop"
```

- **Already there, and a git checkout** (`.git` exists): `git -C "<skills folder>/persona-loop" pull --ff-only` and go on.
- **Already there, not a git checkout** (somebody copied it by hand): move that folder out of
  the skills folder, then clone. Do not rename it in place, because two folders with the same
  skill name both get listed. Do not delete it; say in your report where you moved it.
- **No git**: download `https://github.com/Eas00000n/persona-loop/archive/refs/heads/main.zip`
  and unpack it so that the file is at `<skills folder>/persona-loop/SKILL.md`.
- **The user works in several harnesses**: clone once, then symlink that folder into the other
  skills folders.
- **Your harness has its own skill installer** (Codex and Gemini CLI do): using it is fine, as
  long as the whole repository ends up in the folder with `SKILL.md` at its top.
- **Your sandbox will not let you write to the skills folder**: that folder is usually outside
  the workspace, so this is common. Ask the user to approve that write, or give them the clone
  command above to run themselves. Do not install somewhere else instead, and do not report
  the skill as installed when it is not.

## 3. Check it

```bash
python3 -m unittest discover -s "<skills folder>/persona-loop/tests"
```

93 tests, about ten seconds, no network. If they pass, the scripts work on this machine. If
`python3` is missing or older than 3.8, the skill cannot run: say so in your report.

## 4. Report to the user

Keep it to a few lines, in the user's language:

- where it is installed, and the commit (`git -C "<folder>" rev-parse --short HEAD`);
- that the skill is listed from the next session if it does not show up in this one;
- how to start: "use persona-loop to tune a persona for ..." with a line about the character,
  or with an existing persona that sounds like an AI;
- what they will need then: API access to the model that will play the character (any
  OpenAI-compatible endpoint), given as three environment variables in the shell the harness is
  started from: `PERSONA_BASE_URL`, `PERSONA_MODEL`, `PERSONA_API_KEY`. Do not ask for the key
  in the chat and do not write it to a file.

Two things worth one line each if they apply. The loop sends each batch of replies to a
separate reviewer with a fresh context; if your harness cannot start sub-agents, `SKILL.md`
step 6 says what to do instead. And the reviewing should be done by a strong model: with a
small one the scores came out unusable (see "A test in Codex" in the README).

## Updating and removing

Update: `git -C "<skills folder>/persona-loop" pull --ff-only`. Remove: delete that one folder.
