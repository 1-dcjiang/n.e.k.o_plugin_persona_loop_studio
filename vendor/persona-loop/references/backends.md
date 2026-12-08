# Connecting the model that plays the persona

`scripts/gen_samples.py` sends each scenario to the model with the persona as the system prompt.
Use the model, temperature and message wrapper the character will run with in production.

Ask the user which model plays the character and how to reach it. If they have not decided,
that is a real decision (cost per reply, how casual the model can sound); help them pick two
candidates and run round 1 on both.

## OpenAI-compatible endpoint (default)

Most providers and local servers speak this protocol. Three environment variables:

```bash
export PERSONA_BASE_URL=https://api.deepseek.com      # the script appends /chat/completions
export PERSONA_MODEL=your-model-name
export PERSONA_API_KEY=...                              # set by the user in their shell
python3 scripts/gen_samples.py --persona persona.md --scenarios r1/scenarios.jsonl --out r1/samples.jsonl
```

Typical base URLs: OpenAI `https://api.openai.com/v1`, DeepSeek `https://api.deepseek.com`,
OpenRouter `https://openrouter.ai/api/v1`, Ollama `http://localhost:11434/v1`, vLLM or LM Studio
`http://localhost:PORT/v1`. Check the provider's current documentation for model names.

The key: the user exports it themselves. Do not ask them to paste it into the chat, do not write
it to a file, do not echo it. If the variable has another name, pass that name with
`--api-key-env MY_KEY_NAME`.

The script reads the key from that one variable and nowhere else. The single exception: when
the requests go to `api.openai.com` and the named variable is empty, it uses `OPENAI_API_KEY`
and says so. It never sends a key meant for one provider to another provider's endpoint.

What a run leaves behind, besides the replies: each row carries a hash of the persona and of
the settings, and `samples.jsonl.meta.json` records the model name the endpoint reported, the
temperature, any extra request body, the persona's hash and length, the time, and how many
scenarios failed. Keep these files with the round; they are how anyone, including you in a
month, can tell which persona and which model produced a score.

Useful flags:

- `--temperature 1.0`: match production. Low temperature hides the variety problem during
  testing and it comes back when the bot goes live.
- `--max-tokens 400`: match production; a low cap can truncate replies mid-sentence.
- `--extra-body '{"thinking":{"type":"disabled"}}'`: anything else the provider needs (not
  `messages`, `model`, `system`, `temperature`, `max_tokens`, `stream` or `n`, which are refused), merged
  into the request. Reasoning output wrapped in `<think>` tags is removed from replies automatically.
- `--concurrency 6`: lower it if the provider rate-limits (HTTP 429 is retried with backoff).
- `--wrap wrapper.txt`: a template for the user message with `{message}` where the scenario goes.
  If the production bot sends "@someone 在你的帖子下说：…（当前时间 21:40）", reproduce that here;
  the wrapper changes behaviour as much as the persona does.
- `--vary notes.txt`: one line of the file is added after the persona for each scenario (the same
  line on a rerun). If the production bot adds something at request time, her mood or what she is
  doing, reproduce it here, or the samples will be less varied than the live bot and the patches
  will chase a problem production does not have.
- `--limit 5`: smoke test.

## Anthropic-compatible endpoint

For Claude models called directly, and for gateways that serve Claude only in this format. Add
`--backend anthropic`; the same three variables apply, and the flags above work the same way.

```bash
export PERSONA_BASE_URL=https://api.anthropic.com/v1   # the script appends /messages
export PERSONA_MODEL=your-model-name
python3 scripts/gen_samples.py --backend anthropic --persona persona.md --scenarios r1/scenarios.jsonl --out r1/samples.jsonl
```

The persona goes in the request's `system` field and the key in the `x-api-key` header. Thinking
blocks in the answer are dropped; only the text is kept. A reply cut off by `--max-tokens` counts
as a failure and is not saved, so raise the cap if that happens.

## Any command

For a model reached through a CLI. The command gets the incoming message on stdin and must print
only the reply.

```bash
# Claude through Claude Code's CLI; {system_file} becomes the path of a file holding the persona
python3 scripts/gen_samples.py --persona persona.md --scenarios r1/scenarios.jsonl --out r1/samples.jsonl \
  --cmd 'claude -p --model haiku --system-prompt-file {system_file}' --concurrency 4

# a local model through Ollama's CLI (no {system_file}: the persona is put in front of the message)
python3 scripts/gen_samples.py ... --cmd 'ollama run qwen3'
```

The command is run through the shell. If it contains quotes of its own, wrap the whole thing in
the other kind (`--cmd "python3 -c 'print(1)'"`), or put it in a small script and pass that.

Commands are slower (a process per reply) and multi-turn scenarios are flattened into one text
prompt, so prefer the endpoint when the model has one.

## If no model is reachable

Stop and tell the user. Do not generate the samples yourself in the character's voice: you would
be reviewing your own writing, and the habits of the model that will actually run the persona
would never show up. If the user only wants a first draft, give them v0 and say plainly that it
is untested.

## Cost

One round of 240 scenarios is roughly 270 calls (a multi-turn scenario is one call per turn),
each carrying the persona as input and a sentence or two as output. On small chat models that
is cents per round; a model that reasons before answering costs more per call. The reviewing
is the larger cost: six or seven separate reviewer agents per round, one per batch of 40, as
SKILL.md step 6 describes. The agent running the skill reviews batches itself only when it
cannot spawn subagents.
