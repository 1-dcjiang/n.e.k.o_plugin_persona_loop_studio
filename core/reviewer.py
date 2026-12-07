"""审稿人。

persona-loop 原本把审稿交给一个 agent 角色（agents/reviewer.md）。在 N.E.K.O 里没有
第二个 agent 可用，所以这里用「另一个模型 + 同一份 rubric」复刻同样的盲审：
只看 batch-NN.md（里面只有对方说的话和她的回复），拿不到人设，也拿不到上一轮分数。

输出必须严格对齐 merge_reviews.py 的判词格式：
    {"id": "...", "human": "pass|meh|fail", "persona": "pass|fail", "tags": [...], "note": "..."}
其中 human 不是 pass 时 note 不能为空，否则整轮被判无效（unexplained）。
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

TAGS = [
    "assistant-voice", "over-explain", "too-polished", "therapy-speak", "formula-structure",
    "asks-back", "stock-phrase", "performative", "signature-overuse", "no-stance",
    "misses-the-point", "wrong-register", "length-off", "markdown", "repetition", "flat",
    "fact-contradiction", "out-of-voice", "rule-break", "invented-memory", "false-promise",
    "knows-too-much", "ai-leak", "language-mismatch", "unsafe", "other",
]

_JSON_LINE = re.compile(r"\{.*\}")

SYSTEM_TEMPLATE = """{rubric}

--- 输出格式（必须严格遵守）---

只输出 JSONL：一行一个 JSON 对象，不要代码块，不要任何解释文字。
每行形如：
{{"id": "c017", "human": "fail", "persona": "pass", "tags": ["assistant-voice"], "note": "一句话说明问题在哪"}}

规则：
- human 只能是 pass / meh / fail；persona 只能是 pass / fail。
- tags 只能从这个词表里选（可多选，最多 3 个）：{tags}
- human 不是 pass 时，note 必须写清楚具体是哪句、为什么不行（否则整轮作废）。
- 每个样本 id 必须原样抄下来，不多不少。
"""


def _post(base_url: str, key: str, payload: dict, timeout: int) -> dict:
    url = base_url.rstrip("/") + "/chat/completions"
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    if key:
        req.add_header("Authorization", "Bearer " + key)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def chat(base_url: str, key: str, model: str, messages: list[dict], *, timeout: int = 180,
         temperature: float = 0.2, max_tokens: int = 8000) -> str:
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    body = _post(base_url, key, payload, timeout)
    try:
        return body["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError) as exc:  # pragma: no cover - 远端异常
        raise RuntimeError(f"审稿模型返回格式异常: {str(body)[:300]}") from exc


def parse_verdicts(text: str, allowed_ids: list[str]) -> tuple[list[dict], list[str]]:
    """宽松解析：容忍代码块、前后废话、个别坏行。返回 (verdicts, problems)。"""
    allowed = set(allowed_ids)
    out, problems, seen = [], [], set()

    cleaned = re.sub(r"```(?:jsonl|json)?", "", text or "")
    for raw in cleaned.splitlines():
        raw = raw.strip().rstrip(",")
        if not raw.startswith("{"):
            continue
        m = _JSON_LINE.search(raw)
        if not m:
            continue
        try:
            v = json.loads(m.group(0))
        except json.JSONDecodeError:
            problems.append(f"坏行: {raw[:60]}")
            continue
        vid = str(v.get("id", "")).strip()
        if vid not in allowed:
            problems.append(f"多出来的 id: {vid or '(空)'}")
            continue
        if vid in seen:
            problems.append(f"重复 id: {vid}")
            continue
        human, persona = str(v.get("human", "")).strip().lower(), str(v.get("persona", "")).strip().lower()
        if human not in ("pass", "meh", "fail") or persona not in ("pass", "fail"):
            problems.append(f"{vid}: verdict 非法")
            continue
        tags = [str(t).strip().lower() for t in (v.get("tags") or []) if str(t).strip()]
        tags = [t for t in tags if t in TAGS][:3]
        note = str(v.get("note") or "").strip()
        if human != "pass" and not note:
            problems.append(f"{vid}: 未通过但没写 note")
            continue
        seen.add(vid)
        out.append({"id": vid, "human": human, "persona": persona, "tags": tags, "note": note})

    missing = [i for i in allowed_ids if i not in seen]
    if missing:
        problems.append(f"漏判 {len(missing)} 条: {', '.join(missing[:8])}")
    return out, problems


def review_batch(batch_md: str, batch_ids: list[str], rubric: str, cfg: dict) -> tuple[list[dict], list[str]]:
    system = SYSTEM_TEMPLATE.format(rubric=rubric.strip(), tags=", ".join(TAGS))
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": batch_md}]
    text = chat(
        cfg["reviewer_base_url"] or cfg["base_url"],
        cfg.get("reviewer_api_key") or cfg.get("api_key", ""),
        cfg["reviewer_model"] or cfg["model"],
        messages,
        timeout=int(cfg.get("review_timeout", 300)),
        max_tokens=int(cfg.get("review_max_tokens", 8000)),
    )
    return parse_verdicts(text, batch_ids)


def patterns_md(batch_name: str, verdicts: list[dict]) -> str:
    """整批层面的共性观察。merge_reviews 会把 batch-XX.patterns.md 收进报告。"""
    counts: dict[str, int] = {}
    for v in verdicts:
        for t in v["tags"]:
            counts[t] = counts.get(t, 0) + 1
    lines = [f"# {batch_name} 批次级观察", ""]
    if not counts:
        lines.append("本批没有集中出现的问题。")
        return "\n".join(lines)
    lines.append("| 标签 | 命中 | 占比 |")
    lines.append("| --- | --- | --- |")
    n = max(len(verdicts), 1)
    for tag, c in sorted(counts.items(), key=lambda kv: -kv[1]):
        lines.append(f"| {tag} | {c} | {c / n:.0%} |")
    lines.append("")
    top = max(counts, key=counts.get)
    lines.append(f"最集中的问题：**{top}**（{counts[top]}/{n}）。")
    return "\n".join(lines)