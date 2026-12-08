"""审稿人。

persona-loop 原本把审稿交给一个 agent 角色（`agents/reviewer.md`：读 rubric、读 brief、
写两个文件、最后回一行摘要）。那是给「有文件系统的 agent」写的流程，直接丢进一次
chat completion 会自相矛盾——它既被要求读文件、写文件，又被要求只输出 JSONL。

所以这里只取上游真正需要的那部分：

* 判据 = `references/review-rubric.md` 全文（verdict 定义 + 标签定义 + 校准例子），
  以 rubric 的形式内联进系统提示，不要求模型去「读文件」；
* 角色设定 = 调用方给的 brief 文本。没有 brief 就没有 persona 判据，此时
  只判断 human，persona 一律记为 pass 并在面板上标记「persona 指标不可信」，
  而不是假装它评过；
* 输出只有一种形状：一行一个 JSON 对象（JSONL），没有代码块、没有旁白。

另外两条是这个文件必须自己兜住的：

1. **绝不把 A 家的 Key 发给 B 家。** `reviewer_base_url` 与 `base_url` 主机不同时，
   必须单独提供审稿 Key，否则直接报错（上游 `pick_key` 专门防的就是这件事）。
2. **不跟随重定向。** urllib 默认会把 `Authorization` 带到重定向目标上，等于把 Key
   交给第三方；这里关掉自动重定向，只接受 https（本机回环地址允许 http）。

判词格式必须与 merge_reviews.py 对齐：
    {"id": "...", "human": "pass|meh|fail", "persona": "pass|fail", "tags": [...], "note": "..."}
human 不是 pass、或 persona 是 fail 时，note 不能为空，否则整轮判为无效（unexplained）。
"""

from __future__ import annotations

import ipaddress
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

TAGS = [
    "assistant-voice", "over-explain", "too-polished", "therapy-speak", "formula-structure",
    "asks-back", "stock-phrase", "performative", "signature-overuse", "no-stance",
    "misses-the-point", "wrong-register", "length-off", "markdown", "repetition", "flat",
    "fact-contradiction", "out-of-voice", "rule-break", "invented-memory", "false-promise",
    "knows-too-much", "ai-leak", "language-mismatch", "unsafe", "other",
]

_JSON_LINE = re.compile(r"\{.*\}")

# 400/401/403/404 这类重试没有意义：Key 错了、模型名错了、地址错了，重试还是错的。
_FATAL_STATUS = {400, 401, 403, 404, 405, 413, 415, 422}

SYSTEM_TEMPLATE = """你是一个刀口很准的盲审评审。有人写了份人设，让 AI 扮演一个角色；你看到的是一段段
「对方说的话 → 她的回复」。你不知道人设原文，也不该去猜它：只按下面的标准判断。

## 判据（完整 rubric，逐条按它执行）

{rubric}

## 角色设定（brief：她应该是谁、有哪些设定事实与底线）

{brief}

## 按批处理的方式（上游 reviewer 的流程，别省）

1. 先把整批通读一遍，看这批在整体上像不像同一个人；再逐条判，不要边读边写。
2. 第二遍专门找**跨条目的重复**：同一句开场、同一个口头禅、同一种句式在两三条里反复出现，
   就算单看每条都不算错，也要在涉及的那几条上打 `repetition` 或 `stock-phrase`。
3. 同一个 id 里如果是多轮对话，只给一个判词，按整段的表现判，不要挑最好或最差的那一句。
4. 同一句话被问了好几遍（probe 变体）要互相比：答复几乎一样就是 `repetition`，
   连开场白都相同就是 `stock-phrase`。这类问题只有横向比才看得出来，单条读是漏的。

## 你要输出的

只输出 JSONL：一行一个 JSON 对象，不要代码块，不要前言后语，不要解释你在做什么。
每行形如：
{{"id": "c017", "human": "fail", "persona": "pass", "tags": ["assistant-voice"], "note": "一句话，引用原文"}}

规则：
- human 只能是 pass / meh / fail；persona 只能是 pass / fail。
- tags 只能从这个词表里选（最多 3 个）：{tags}
- **human 不是 pass，或者 persona 是 fail，note 都必须写清楚具体是哪句话、为什么不行。**
  note 为空的这类判词会在合并时让整轮作废。
- note 里说有问题，就必须有一个判定或标签跟着说有问题。
- 每个 id 原样抄一次，不多不少；漏判或重判都会让这一批被打回。
- 只判断，不改写：不要给她重写回复，也不要建议改人设的哪句话。
"""

HUMAN_ONLY_BLOCK = """
## 注意：这一轮没有提供 brief

调用方没有给出角色设定，所以「是否符合人设」这一项没有判据。此时：

- `persona` 一律填 `pass`（不是通过，是「不判」）；
- 不要凭对话去反推人设，也不要因为「不像人」而顺手把 persona 判成 fail；
- 把力气全放在 `human` 上。
"""


class ReviewConfigError(RuntimeError):
    """审稿配置本身不成立（Key 没给、地址不合规）。要在花钱之前抛出。"""


class ReviewHTTPError(RuntimeError):
    """审稿接口返回了非 2xx。带状态码，便于判断该不该重试。"""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class ReviewCancelled(RuntimeError):
    """用户点了停止。在两次请求之间退出，不再继续计费。"""


# --------------------------------------------------------------------- 地址与 Key
def _split(url: str):
    return urllib.parse.urlsplit((url or "").strip())


def _netloc(url: str) -> str:
    return _split(url).netloc.lower()


def _is_loopback(netloc: str) -> bool:
    host = netloc.split("@")[-1]
    if host.startswith("["):  # IPv6 字面量：[::1]:8080
        host = host[1:host.index("]")] if "]" in host else host[1:]
    else:
        host = host.split(":")[0]
    host = host.strip("[]").lower()
    if host in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def check_endpoint(url: str, field: str = "base_url") -> str:
    """只接受 https；本机回环地址额外允许 http。file:// / ftp:// 之类一律拒绝。"""
    raw = (url or "").strip()
    if not raw:
        raise ReviewConfigError(f"{field} 不能为空")
    parts = _split(raw)
    if parts.scheme not in ("https", "http"):
        raise ReviewConfigError(f"{field} 只能是 https 地址（本机地址可用 http），收到的是 {parts.scheme or '没有协议'}://")
    if parts.scheme == "http" and not _is_loopback(parts.netloc):
        raise ReviewConfigError(
            f"{field} 用了 http：Key 会以明文传输，还能被中间人改写回包。"
            "换成 https；只有 127.0.0.1 / localhost 这种本机地址才允许 http。"
        )
    if not parts.netloc:
        raise ReviewConfigError(f"{field} 缺少主机名")
    return raw.rstrip("/")


def reviewer_key_needed(cfg: dict) -> bool:
    """审稿地址和出样本地址不是同一家、又没有单独的审稿 Key —— 需要用户补。"""
    base = (cfg.get("base_url") or "").strip()
    rbase = (cfg.get("reviewer_base_url") or "").strip()
    if not rbase or not base:
        return False
    if _netloc(rbase) == _netloc(base):
        return False
    return not (cfg.get("reviewer_api_key") or "").strip()


def resolve_reviewer(cfg: dict) -> dict:
    """决定审稿走哪家、用哪个 Key。跨厂商时绝不回退出样本的 Key。"""
    base = (cfg.get("base_url") or "").strip()
    rbase = (cfg.get("reviewer_base_url") or "").strip() or base
    if not base:
        raise ReviewConfigError("还没填出样本的 API 地址")
    rbase = check_endpoint(rbase, "reviewer_base_url")
    check_endpoint(base, "base_url")

    sampling_key = (cfg.get("api_key") or "").strip()
    reviewer_key = (cfg.get("reviewer_api_key") or "").strip()

    same_vendor = _netloc(rbase) == _netloc(base)
    if same_vendor:
        key, source = (reviewer_key or sampling_key), ("reviewer" if reviewer_key else "sampling")
    else:
        if not reviewer_key:
            raise ReviewConfigError(
                "审稿地址和出样本地址不是同一家（主机名不同），必须单独填「审稿 Key」。"
                "把出样本那家的 Key 发给另一家，等于把你的 Key 交出去，也违反上游的安全约定。"
            )
        key, source = reviewer_key, "reviewer"

    model = (cfg.get("reviewer_model") or "").strip() or (cfg.get("model") or "").strip()
    if not model:
        raise ReviewConfigError("没有可用作审稿的模型名")
    return {"base_url": rbase, "api_key": key, "model": model, "key_source": source,
            "same_vendor": same_vendor}


# --------------------------------------------------------------------- HTTP
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """拒绝跟随重定向：否则 Authorization 会被带到重定向目标上（Python 的已知行为）。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102 - stdlib hook
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def chat_url(base_url: str) -> str:
    """把用户填的地址拼成 chat completions 端点。

    有人会直接把完整接口地址粘进来（`.../v1/chat/completions`），以前无条件再追加一次
    就变成 `.../chat/completions/chat/completions`，返回 404 还被当成不可重试的致命错误。
    上游 gen_samples 对这种情况有兜底，这里保持一致。
    """
    base = (base_url or "").rstrip("/")
    if base.lower().endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def _post(base_url: str, key: str, payload: dict, timeout: int) -> dict:
    url = chat_url(base_url)
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    if key:
        req.add_header("Authorization", "Bearer " + key)
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            final = urllib.parse.urlsplit(resp.geturl())
            if final.netloc.lower() != urllib.parse.urlsplit(url).netloc.lower():
                raise ReviewConfigError("审稿地址发生了重定向，已中止（避免把 Key 发给第三方）")
            return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", "replace")[:400]
        except Exception:  # noqa: BLE001 - 读不到 body 不影响判断
            pass
        hint = "（重定向被拒绝）" if 300 <= exc.code < 400 else ""
        raise ReviewHTTPError(exc.code, f"审稿接口返回 HTTP {exc.code}{hint}: {body or exc.reason}") from exc


def chat(base_url: str, key: str, model: str, messages: list[dict], *, timeout: int = 180,
         temperature: float = 0.2, max_tokens: int = 8000, retries: int = 2,
         should_stop=None) -> str:
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    last: Exception | None = None
    for attempt in range(retries + 1):
        # 用户点了停止就别再发请求：重试循环里的每一次都是一笔钱
        if should_stop is not None and should_stop():
            raise ReviewCancelled("已取消")
        try:
            body = _post(base_url, key, payload, timeout)
            try:
                return body["choices"][0]["message"]["content"] or ""
            except (KeyError, IndexError, TypeError) as exc:
                # 200 但内容不合规（空 choices、被内容过滤、返回了错误体）：
                # 这是可重试的接口异常，不是配置错误——配置错误在这里重试也没用
                raise ReviewHTTPError(502, f"审稿模型返回格式异常: {str(body)[:300]}") from exc
        except ReviewHTTPError as exc:
            # 401/403/400 这类重试无意义：Key 或模型名不对，重试还是不对；3xx 也不该重试
            if exc.status in _FATAL_STATUS or 300 <= exc.status < 400:
                raise
            last = exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = exc
        if attempt < retries:
            time.sleep(min(2 ** attempt, 8))
    raise RuntimeError(f"审稿调用失败（已重试 {retries} 次）: {last}")


# --------------------------------------------------------------------- 解析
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
        # merge_reviews 在 human != pass **或** persona != pass 时都要求 note，缺了整轮作废
        if (human != "pass" or persona != "pass") and not note:
            problems.append(f"{vid}: 未通过但没写 note")
            continue
        seen.add(vid)
        out.append({"id": vid, "human": human, "persona": persona, "tags": tags, "note": note})

    missing = [i for i in allowed_ids if i not in seen]
    if missing:
        problems.append(f"漏判 {len(missing)} 条: {', '.join(missing[:8])}")
    return out, problems


def build_messages(batch_md: str, batch_ids: list[str], rubric: str, brief: str,
                   cfg: dict) -> list[dict]:
    brief_text = (brief or "").strip()
    system = SYSTEM_TEMPLATE.format(
        rubric=(rubric or "").strip() or "(rubric 缺失：请只按 human 的常识判断，并在 note 里说明)",
        brief=brief_text or "(未提供)",
        tags=", ".join(TAGS),
    )
    if not brief_text:
        system += HUMAN_ONLY_BLOCK
    return [{"role": "system", "content": system}, {"role": "user", "content": batch_md}]


def review_batch(batch_md: str, batch_ids: list[str], rubric: str, cfg: dict,
                 brief: str = "", should_stop=None) -> tuple[list[dict], list[str]]:
    target = resolve_reviewer(cfg)
    messages = build_messages(batch_md, batch_ids, rubric, brief, cfg)
    text = chat(
        target["base_url"],
        target["api_key"],
        target["model"],
        messages,
        timeout=int(cfg.get("review_timeout", 300)),
        max_tokens=int(cfg.get("review_max_tokens", 8000)),
        retries=int(cfg.get("review_retries", 2)),
        should_stop=should_stop,
    )
    return parse_verdicts(text, batch_ids)


def patterns_md(batch_name: str, verdicts: list[dict]) -> str:
    """批次级汇总。这是按判词标签做的机械统计，不是审稿人的原话观察，标题里写清楚。"""
    counts: dict[str, int] = {}
    for v in verdicts:
        for t in v["tags"]:
            counts[t] = counts.get(t, 0) + 1
    lines = [f"# {batch_name} 批次统计（按判词标签机械汇总，不是审稿人的原话观察）", ""]
    if not counts:
        lines.append("本批判词里没有出现任何标签。")
        return "\n".join(lines)
    lines.append("| 标签 | 命中 | 占比 |")
    lines.append("| --- | --- | --- |")
    n = max(len(verdicts), 1)
    for tag, c in sorted(counts.items(), key=lambda kv: -kv[1]):
        lines.append(f"| {tag} | {c} | {c / n:.0%} |")
    lines.append("")
    top = max(counts, key=counts.get)
    lines.append(f"命中最多的标签：**{top}**（{counts[top]}/{n}）。")
    lines.append("")
    lines.append("要具体的重复句式、口头禅和「哪句回复暴露了机器味」，看 verdicts.jsonl 里每条的 note。")
    return "\n".join(lines)