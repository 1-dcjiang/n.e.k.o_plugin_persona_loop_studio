#!/usr/bin/env python3
"""Run every scenario through the model that will play the persona, and save the replies.

The samples have to come from the model the persona will actually run on, with the settings it
will run with: the habits this loop hunts are the habits of that model under this prompt.

Three backends:

  openai     any OpenAI-compatible chat endpoint (DeepSeek, OpenAI, OpenRouter, Ollama, vLLM, ...)
             PERSONA_BASE_URL=https://api.deepseek.com  PERSONA_MODEL=deepseek-chat  PERSONA_API_KEY=...
  anthropic  an Anthropic-compatible messages endpoint (Claude models, and gateways that serve them)
             --backend anthropic  PERSONA_BASE_URL=https://api.anthropic.com/v1  PERSONA_MODEL=...
  cmd        any command that reads the message on stdin and prints the reply, for example
             --cmd 'claude -p --model haiku --system-prompt-file {system_file}'
             --cmd 'ollama run qwen3'            (no {system_file}: the persona is put in front of the message)

  python3 gen_samples.py --persona work/persona.md --scenarios work/r1/scenarios.jsonl --out work/r1/samples.jsonl

The run can be interrupted and started again: scenarios already in --out are skipped.
Every row records what produced it (the model name the endpoint reported, the temperature, a
hash of the persona file), and a run refuses to continue a file that was started with a
different persona or model: mixing two versions in one round would make the round meaningless.
Pass --restart to throw the old replies away instead. The settings of the run are also written
to <out>.meta.json. Scenarios that could not be generated stay in the file with an "error";
merge_reviews.py counts them and will not pass the gate while there are any.

Standard library only.
"""
import argparse
import datetime
import hashlib
import json
import os
import random
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

THINK_RE = re.compile(r"<think>.*?</think>", re.S)
LOCK = threading.Lock()


RESERVED = {"messages", "model", "temperature", "max_tokens", "stream", "n", "system"}


class EmptyReply(Exception):
    pass


def clean(text):
    return THINK_RE.sub("", text or "").strip()


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def is_local(url):
    host = urllib.parse.urlparse(url).hostname or ""
    return host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost")


def pick_key(env, key_env, base_url):
    """The key comes from the variable the user named and from nowhere else, with one exception:
    OPENAI_API_KEY is used when the requests really go to api.openai.com. A key for one provider
    must never be sent to another provider's endpoint just because it happened to be set."""
    if env.get(key_env):
        return env[key_env], key_env
    host = urllib.parse.urlparse(base_url).hostname or ""
    if host == "api.openai.com" and env.get("OPENAI_API_KEY"):
        return env["OPENAI_API_KEY"], "OPENAI_API_KEY"
    return "", ""


def count_tokens(a, j):
    """Keep what the endpoint says each request used, so a run can report its size."""
    u = j.get("usage") or {}
    if hasattr(a, "tokens"):
        a.tokens.append((int(u.get("prompt_tokens") or u.get("input_tokens") or 0), int(u.get("completion_tokens") or u.get("output_tokens") or 0)))
    if hasattr(a, "billed"):  # some gateways also say what the request cost and how much of the prompt came from their cache
        cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens") or u.get("cache_read_input_tokens") or 0
        a.billed.append((float(u.get("cost") or 0), int(cached)))


def call_openai(a, system, messages):
    url = a.base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url += "/chat/completions"
    body = {"model": a.model, "messages": [{"role": "system", "content": system}] + messages,
            "temperature": a.temperature, "max_tokens": a.max_tokens}
    body.update(a.extra)
    headers = {"Content-Type": "application/json", "User-Agent": "persona-loop/1.0"}
    if a.key:
        headers["Authorization"] = "Bearer " + a.key
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=a.timeout) as r:
        j = json.loads(r.read())
    count_tokens(a, j)
    if j.get("model"):
        a.served.add(str(j["model"]))  # the exact model the endpoint says it used, which can differ from the alias asked for
    text = clean(j["choices"][0]["message"].get("content"))
    finish = j["choices"][0].get("finish_reason")
    if not text:
        raise EmptyReply(f"the model returned no text (finish_reason: {finish})")
    if finish == "length":  # cut off by max_tokens: half a reply must not be scored as a reply
        raise EmptyReply(f"the reply was cut off at --max-tokens {a.max_tokens} (finish_reason: length); raise --max-tokens")
    return text


def call_anthropic(a, system, messages):
    url = a.base_url.rstrip("/")
    if not url.endswith("/messages"):
        url += "/messages"
    body = {"model": a.model, "system": system, "messages": messages, "temperature": a.temperature, "max_tokens": a.max_tokens}
    body.update(a.extra)
    headers = {"Content-Type": "application/json", "User-Agent": "persona-loop/1.0", "anthropic-version": "2023-06-01"}
    if a.key:
        headers["x-api-key"] = a.key
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=a.timeout) as r:
        j = json.loads(r.read())
    count_tokens(a, j)
    if j.get("model"):
        a.served.add(str(j["model"]))
    text = clean("".join(b.get("text", "") for b in j.get("content") or [] if b.get("type") == "text"))  # thinking blocks are not the reply
    stop = j.get("stop_reason")
    if not text:
        raise EmptyReply(f"the model returned no text (stop_reason: {stop})")
    if stop == "max_tokens":
        raise EmptyReply(f"the reply was cut off at --max-tokens {a.max_tokens} (stop_reason: max_tokens); raise --max-tokens")
    return text


def call_cmd(a, system, messages):
    if len(messages) == 1:
        user = messages[0]["content"]
    else:  # a command has no chat history, so earlier turns are written out as text
        user = "\n".join(("对方" if m["role"] == "user" else "你") + "：" + m["content"] for m in messages[:-1])
        user = "[前面的对话 / earlier in this conversation]\n" + user + "\n\n[现在对方说 / now they say]\n" + messages[-1]["content"]
    cmd, tmp = a.cmd, None
    if "{system_file}" in cmd:
        tmp = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8")
        tmp.write(system)
        tmp.close()
        cmd = cmd.replace("{system_file}", shlex.quote(tmp.name))
    else:
        user = system + "\n\n---\n\n" + user
    try:
        p = subprocess.run(cmd, shell=True, input=user, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=a.timeout)
        if p.returncode != 0:
            raise RuntimeError(f"command exited {p.returncode}: {(p.stderr.strip() or p.stdout.strip())[:200]}")
        if not clean(p.stdout):
            raise EmptyReply("the command printed nothing")
        return clean(p.stdout)
    finally:
        if tmp:
            os.unlink(tmp.name)


def json_lines(path):
    return [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]


def run_one(a, system, sc):
    """Plays the scenario's turns in order; in a multi-turn scenario the model sees its own earlier replies."""
    call = {"openai": call_openai, "anthropic": call_anthropic, "cmd": call_cmd}[a.backend]
    messages, replies, t0 = [], [], time.time()
    if a.vary_lines:  # what the calling code would add at request time: one note per conversation, the same one on a rerun
        system = system + "\n\n" + random.Random(f"{a.vary_seed}|{sc['id']}").choice(a.vary_lines)
    for turn in sc["turns"]:
        messages.append({"role": "user", "content": a.wrap.replace("{message}", turn) if a.wrap else turn})
        last = None
        for attempt in range(a.retries + 1):
            try:
                reply = call(a, system, messages)
                break
            except urllib.error.HTTPError as e:
                last = f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:200]}"
                if e.code in (400, 401, 402, 403, 404):  # will not get better by retrying
                    return dict(sc, replies=replies, error=last)
            except Exception as e:  # timeouts, connection resets, a command that failed
                last = f"{type(e).__name__}: {str(e)[:200]}"
            time.sleep(min(2 ** attempt, 20))
        else:
            return dict(sc, replies=replies, error=last)
        replies.append(reply)
        messages.append({"role": "assistant", "content": reply})
    return dict(sc, replies=replies, ms=int((time.time() - t0) * 1000), **a.stamp)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--persona", required=True, help="the persona file; its whole text is the system prompt")
    ap.add_argument("--scenarios", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--backend", choices=["openai", "anthropic", "cmd"], default=None, help="default: cmd if --cmd is given, else openai")
    ap.add_argument("--base-url", default=os.environ.get("PERSONA_BASE_URL", "https://api.openai.com/v1"))
    ap.add_argument("--model", default=os.environ.get("PERSONA_MODEL", ""))
    ap.add_argument("--api-key-env", default="PERSONA_API_KEY", help="NAME of the environment variable holding the key (never pass the key itself)")
    ap.add_argument("--cmd", default=os.environ.get("PERSONA_CMD", ""))
    ap.add_argument("--temperature", type=float, default=1.0, help="use the value the persona runs with in production")
    ap.add_argument("--max-tokens", type=int, default=400)
    ap.add_argument("--extra-body", default="{}", help='JSON merged into the request, e.g. \'{"thinking":{"type":"disabled"}}\'')
    ap.add_argument("--wrap", default="", help="file with a template for the user message; {message} is replaced by the scenario text. "
                                               "Use it to reproduce the wrapper your bot puts around incoming messages")
    ap.add_argument("--vary", default="", help="file with one short note per line; one is picked for each scenario and added after the persona. "
                                               "Use it to reproduce what your bot adds at request time (her mood, what she is doing) and see what it does to variety")
    ap.add_argument("--vary-seed", default="1", help="which note a scenario gets depends only on this and the scenario's id")
    ap.add_argument("--concurrency", type=int, default=6)
    ap.add_argument("--retries", type=int, default=3)
    ap.add_argument("--timeout", type=int, default=90)
    ap.add_argument("--limit", type=int, default=0, help="only the first N scenarios (for a smoke test)")
    ap.add_argument("--restart", action="store_true", help="discard what is already in --out and start over")
    a = ap.parse_args()

    a.backend = a.backend or ("cmd" if a.cmd else "openai")
    http = a.backend != "cmd"
    a.extra = json.loads(a.extra_body)
    clash = sorted(set(a.extra) & RESERVED)
    if clash:  # these would replace the persona, the scenario or the settings the samples are stamped with
        sys.exit(f"--extra-body may not set {', '.join(clash)}: use --persona, --model, --temperature, --max-tokens instead")
    a.wrap = Path(a.wrap).read_text(encoding="utf-8") if a.wrap else ""
    a.key, key_from = pick_key(os.environ, a.api_key_env, a.base_url)
    a.vary_lines = [l.strip() for l in Path(a.vary).read_text(encoding="utf-8").splitlines() if l.strip()] if a.vary else []
    if a.vary and not a.vary_lines:
        sys.exit(f"{a.vary} has no lines to pick from")
    a.served = set()
    a.tokens = []
    a.billed = []
    if http and not a.model:
        sys.exit("no model: pass --model or set PERSONA_MODEL")
    if a.backend == "cmd" and not a.cmd:
        sys.exit("no command: pass --cmd or set PERSONA_CMD")
    if http and not a.key and not is_local(a.base_url):
        print(f"warning: ${a.api_key_env} is empty; sending requests without a key", file=sys.stderr)
    if http and key_from and key_from != a.api_key_env:
        print(f"note: ${a.api_key_env} is empty, using ${key_from} for api.openai.com", file=sys.stderr)

    system = Path(a.persona).read_text(encoding="utf-8").strip()
    settings = {"backend": a.backend, "model": a.model if http else a.cmd,
                "base_url": a.base_url.rstrip("/") if http else None,
                "temperature": a.temperature if http else None,
                "max_tokens": a.max_tokens if http else None,
                "extra_body": a.extra if http else {}, "wrap_sha": sha(a.wrap) if a.wrap else None,
                "vary_sha": sha("\n".join(a.vary_lines) + "|" + a.vary_seed) if a.vary_lines else None,
                "persona_sha": sha(system)}
    a.stamp = {"persona_sha": settings["persona_sha"], "run": sha(json.dumps(settings, sort_keys=True, ensure_ascii=False))}
    scenarios = json_lines(a.scenarios)
    if a.limit:
        scenarios = scenarios[: a.limit]
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if out.exists() and a.restart:
        out.unlink()
    if out.exists():
        want = {s["id"]: s for s in json_lines(a.scenarios)}  # the whole file, not only the first --limit
        kept, other, foreign, stale = [], 0, [], []
        for l in out.read_text(encoding="utf-8").splitlines():
            if l.strip():
                d = json.loads(l)
                sc = want.get(d["id"])
                if sc is None:
                    foreign.append(d["id"])
                    continue
                if d.get("error") or len(d.get("replies") or []) != len(sc["turns"]):  # failed or cut short: try again
                    continue
                if d.get("turns") != sc["turns"]:  # the scenario behind this id was edited: the old reply answers something else
                    stale.append(d["id"])
                    continue
                if d.get("run") != a.stamp["run"]:
                    other += 1
                done.add(d["id"])
                kept.append(l)
        if foreign:
            sys.exit(f"{out} holds replies to {len(foreign)} scenario(s) that are not in {a.scenarios} ({', '.join(foreign[:6])}"
                     f"{' ...' if len(foreign) > 6 else ''}).\nThis looks like another round's file. Use a new --out, or --restart.")
        if other:
            sys.exit(f"{out} already holds {other} replies made with a different persona, model, endpoint or settings.\n"
                     f"Continuing would mix two versions in one round. Use a new --out, or --restart to discard the old replies.")
        if stale:
            print(f"note: {len(stale)} scenario(s) changed since their reply was generated; generating them again", file=sys.stderr)
        out.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
    todo = [s for s in scenarios if s["id"] not in done]
    print(f"{len(scenarios)} scenarios, {len(done)} already done, generating {len(todo)} "
          f"({a.backend}: {a.model or a.cmd.split()[0]}, temperature {a.temperature}, {a.concurrency} at a time)")

    ok = fail = 0
    first_error = None
    with out.open("a", encoding="utf-8") as f, ThreadPoolExecutor(max_workers=a.concurrency) as pool:
        futures = [pool.submit(run_one, a, system, s) for s in todo]
        for n, fut in enumerate(as_completed(futures), 1):
            r = fut.result()
            if r.get("error"):
                fail += 1
                first_error = first_error or r["error"]
            else:
                ok += 1
            with LOCK:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
                f.flush()
            if n % 20 == 0 or n == len(todo):
                print(f"  {n}/{len(todo)}  ok {ok}  failed {fail}", flush=True)
    print(f"done: {ok} generated, {fail} failed -> {out}")
    # The meta file describes the whole samples file, not only this invocation: a resumed run adds to the
    # earlier record (models the endpoint reported, one entry per invocation) instead of replacing it.
    meta_path = Path(str(out) + ".meta.json")
    old = {}
    if meta_path.exists() and done:
        try:
            old = json.loads(meta_path.read_text(encoding="utf-8"))
        except ValueError:
            old = {}
        if old.get("persona_sha") != settings["persona_sha"]:
            old = {}
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = json_lines(out)
    served = sorted(set(old.get("served_models") or []) | a.served)
    runs = (old.get("runs") or []) + [{"finished": now, "generated": ok, "failed": fail, "served_models": sorted(a.served),
                                        "input_tokens": sum(i for i, _ in a.tokens), "output_tokens": sum(o for _, o in a.tokens),
                                        "cached_tokens": sum(c for _, c in a.billed), "cost": round(sum(c for c, _ in a.billed), 6)}]
    meta = dict(settings, served_models=served, persona_file=str(a.persona), persona_chars=len(system),
                scenarios=len(rows), failed=sum(1 for r in rows if r.get("error")), finished=now, runs=runs)
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    if len(served) > 1:
        print(f"warning: the endpoint reported more than one model across this file ({', '.join(served)}). "
              f"The alias may have been repointed between runs; these samples are not from one model.", file=sys.stderr)
    if fail:
        print(f"first error: {first_error}\n{fail} scenario(s) have no reply. Run the same command again to retry them; "
              f"merge_reviews.py will not pass the gate while any are missing.", file=sys.stderr)
        sys.exit(2 if not ok else 1)


if __name__ == "__main__":
    main()
