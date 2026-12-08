"""人设静态体检。

这里全是确定性规则——不调模型，几毫秒出结果。它的作用不是「评价人设好不好」，
而是在花钱跑样本之前，先把那些必然会导致 off-persona 的写法挑出来。
规则取自 persona-loop 的 references/persona-writing.md 与 review-rubric.md。
"""

from __future__ import annotations

import re

_CHECKS = [
    ("assistant_words", "error", 18,
     re.compile(r"(助手|乐于助人|帮助用户|解答|为您服务|有问必答)"),
     "人设里出现助手词汇",
     "「助手/帮助/解答/服务」会让模型把你当成客服系统。删掉这些词，改为描述她作为一个人会做什么。"),
    ("ai_leak", "error", 20,
     re.compile(r"(作为一个\s*(AI|人工智能|语言模型)|我是\s*(一个)?\s*(AI|模型|程序)|"
                r"你是\s*(一个)?\s*(AI|人工智能|语言模型)|AI\s*助手|人工智能助手)", re.I),
     "人设里出现 AI 身份自述",
     "这句话会被她原样说出来。用「她是谁、在哪、为什么在这」替换掉身份声明。"),
    ("absolute_words", "warn", 4,
     re.compile(r"(总是|永远|每次|一贯|随时都|从不)"),
     "绝对化描述",
     "「总是/永远/每次」会被执行成每句话都这样。改成带条件的描述（「被夸的时候」「不熟的时候」）。"),
    ("ask_back", "warn", 6,
     re.compile(r"(主动提问|引导(用户|对方)?多(说|聊)|多问|反问)"),
     "要求她主动提问",
     "这是「每条都以问句结尾」的主因。改成「真的想知道时才问」。"),
    ("length", "info", 3,
     # 「控制在两句话以内」「每次回复很短」「一句话就够」这些写法和「字数」一样是长度约束。
     # 只按关键词判，命不中不代表没写——提示里也这么写，别让用户误以为这就是全部判据。
     re.compile(r"(字数|不超过.{0,6}字|一句话|简短|简洁|"
                r"控制在.{0,8}(?:字|句)|(?:一|两|三|几)句话?(?:以内|之内|就够)|"
                r"回复.{0,4}短|短句|别长|不要长)"),
     "缺少篇幅约束",
     "没写长度，模型会按默认长度（偏长）回答。建议分段写：闲聊 1 句、解释 2-3 句。"
     "（这条按关键词判断，命不中不代表你真的没写。）"),
    ("markdown", "info", 3,
     re.compile(r"^(#{1,6}\s|-\s|\*\s|\d+\.\s)", re.M),
     "人设自身使用 markdown 排版",
     "她会照抄人设的排版习惯，回复里出现列表和加粗。人设改纯文本，或在规则里明确禁止。"),
    ("emoji", "info", 2,
     re.compile(r"(emoji|颜文字|表情包)"),
     "指定了 emoji/颜文字用法",
     "如果她其实不用表情，这条会被当成硬性要求。确认保留与否。"),
]


# 这几条规则是「反过来判」的：命中说明写到了（好事），没命中才是问题。
# 其余规则相反——命中才是问题。0.1.2 里 length 混在前一类口径里，写了篇幅约束的人设
# 反而被提示「缺少篇幅约束」，真没写的却一条提示都没有。
_PRESENCE_ONLY = {"length"}


def _strip_code_blocks(text: str) -> str:
    return re.sub(r"```.*?```", "", text, flags=re.S)


def lint_persona(text: str) -> dict:
    """返回 {score, chars, checks:[{code,level,title,hint,evidence}]}"""
    text = (text or "").strip()
    chars = len(re.sub(r"\s", "", text))
    checks: list[dict] = []

    if not text:
        return {"score": 0, "chars": 0, "checks": [{
            "code": "empty", "level": "error", "title": "人设是空的",
            "hint": "先把她是谁、怎么说话、底线是什么写下来，哪怕只有五句。", "evidence": "",
        }]}

    if chars < 200:
        checks.append({"code": "too_short", "level": "warn", "title": "人设偏短",
                       "hint": "不到 200 字通常写不出「怎么说话」。补两段：说话方式、底线。", "evidence": ""})

    for code, level, weight, pattern, title, hint in _CHECKS:
        found = bool(pattern.search(text))
        if code in _PRESENCE_ONLY:
            # 没写才有问题；写了就什么都不提示
            if not found:
                checks.append({"code": code, "level": level, "title": title, "hint": hint,
                               "evidence": "", "count": 0})
            continue
        if not found:
            continue
        matches = pattern.findall(text)
        # 「always」类规则：命中太少不算问题（正常叙述里也会出现）
        if code in ("absolute_words", "ask_back") and len(matches) < 2:
            continue
        if code == "markdown" and len(matches) < 3:
            continue
        evidence = _evidence(text, pattern)
        checks.append({
            "code": code, "level": level, "title": title, "hint": hint, "evidence": evidence,
            "count": len(matches),
        })

    # 有没有一句真实的台词样例
    if not re.search(r"[「“\"'][^「”\"']{6,}[」”\"']", text):
        checks.append({"code": "no_sample_line", "level": "warn", "title": "没有一句台词样例",
                       "hint": "至少给两句她会说的话（一短一长）。示例比形容词更能决定语气。", "evidence": ""})

    # 有没有底线/边界段
    if not re.search(r"(底线|边界|不可以|红线|安全)", text):
        checks.append({"code": "no_boundary", "level": "warn", "title": "没有底线段落",
                       "hint": "边界单独成段、放在最前或最后，比夹在长文中间更容易被遵守。", "evidence": ""})

    if chars > 6000:
        checks.append({"code": "too_long", "level": "info", "title": "人设过长（%d 字）" % chars,
                       "hint": "超过 6000 字后，越靠后的规则越容易被忽略。把规则挪到首尾，中间留给设定。", "evidence": ""})

    score = 100
    for c in checks:
        score -= {"error": 18, "warn": 6, "info": 2}[c["level"]]
    score = max(0, min(100, score))

    order = {"error": 0, "warn": 1, "info": 2}
    checks.sort(key=lambda c: order[c["level"]])
    return {"score": score, "chars": chars, "checks": checks}


def _evidence(text: str, pattern: re.Pattern, pad: int = 18) -> str:
    # 在「去掉代码块后」的正文里找，也在同一段文字里切——以前拿它算出的偏移去切原文，
    # 人设里只要有 ``` 代码块，摘出来的证据片段就会错位。
    plain = _strip_code_blocks(text)
    m = pattern.search(plain)
    if not m:
        return ""
    s, e = max(0, m.start() - pad), min(len(plain), m.end() + pad)
    return ("…" if s > 0 else "") + plain[s:e].replace("\n", " ") + ("…" if e < len(plain) else "")