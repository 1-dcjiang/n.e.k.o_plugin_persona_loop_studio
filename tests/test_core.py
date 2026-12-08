"""不依赖宿主的单元测试：`python -m unittest discover -s tests -t .` 或 `pytest`"""

from __future__ import annotations

import json
import re
import subprocess
import unittest
from pathlib import Path

from core.hints import TAG_GUIDE, rank_tags
from core.lint import lint_persona
from core.reviewer import (
    TAGS,
    ReviewConfigError,
    build_messages,
    chat_url,
    check_endpoint,
    parse_verdicts,
    resolve_reviewer,
)

ROOT = Path(__file__).resolve().parent.parent


def _known_tags() -> set[str]:
    src = (ROOT / "vendor" / "persona-loop" / "scripts" / "merge_reviews.py").read_text(encoding="utf-8")
    block = re.search(r"KNOWN_TAGS = \{(.*?)\}", src, re.S)
    assert block, "merge_reviews.py 里找不到 KNOWN_TAGS"
    return set(re.findall(r'"([a-z-]+)"', block.group(1)))


class TagConsistency(unittest.TestCase):
    def test_hints_cover_upstream_tags(self):
        self.assertEqual(set(TAG_GUIDE), _known_tags())

    def test_reviewer_vocabulary_matches(self):
        self.assertEqual(set(TAGS), _known_tags())

    def test_rank_orders_by_count(self):
        rows = rank_tags({"flat": 3, "assistant-voice": 9}, limit=2)
        self.assertEqual(rows[0]["tag"], "assistant-voice")
        self.assertEqual(rows[0]["count"], 9)


class Lint(unittest.TestCase):
    def test_flags_assistant_voice(self):
        result = lint_persona("你是一个乐于助人的 AI 助手，总是耐心解答用户的问题。")
        codes = {c["code"] for c in result["checks"]}
        self.assertIn("assistant_words", codes)
        self.assertIn("ai_leak", codes)
        self.assertLess(result["score"], 60)

    def test_clean_persona_scores_high(self):
        text = (
            "她住在老城区六楼，做夜班调音。说话短，句子经常只有半截。\n"
            "「行吧。」\n「你这话说得像在上坟。」\n"
            "底线：不追问对方的隐私，不承诺自己做不到的事，不评价别人的长相。\n"
        )
        result = lint_persona(text)
        self.assertGreater(result["score"], 80)
        self.assertNotIn("assistant_words", {c["code"] for c in result["checks"]})

    def test_empty(self):
        self.assertEqual(lint_persona("")["score"], 0)

    def test_length_rule_fires_only_when_constraint_missing(self):
        """A4：0.1.2 里这条判反了——写了篇幅约束的被提示「缺少篇幅约束」。"""
        base = (
            "她住在老城区六楼，做夜班调音。说话短，句子经常只有半截。\n"
            "「行吧。」\n「你这话说得像在上坟。」\n"
            "底线：不追问对方的隐私，不承诺自己做不到的事。\n"
        )
        self.assertIn("length", {c["code"] for c in lint_persona(base)["checks"]})
        with_limit = base + "字数控制在 40 以内，最多两句话。\n"
        self.assertNotIn("length", {c["code"] for c in lint_persona(with_limit)["checks"]})

    def test_evidence_offsets_stay_inside_the_text(self):
        text = "```\n助手\n```\n你是一个乐于助人的助手，总是耐心解答。"
        check = next(c for c in lint_persona(text)["checks"] if c["code"] == "assistant_words")
        self.assertIn("乐于助人", check["evidence"])
        self.assertNotIn("```", check["evidence"])

    def test_length_rule_recognises_more_phrasings(self):
        """N4：方向修对了，但「控制在两句以内」「回复很短」这类写法以前不命中。"""
        base = (
            "她住在老城区六楼，做夜班调音。说话短，句子经常只有半截。\n"
            "「行吧。」\n「你这话说得像在上坟。」\n"
            "底线：不追问对方的隐私，不承诺自己做不到的事。\n"
        )
        for phrase in ("回复控制在两句话以内。", "每次回复很短。", "控制在三句以内。"):
            codes = {c["code"] for c in lint_persona(base + phrase)["checks"]}
            self.assertNotIn("length", codes, phrase)


class VerdictParsing(unittest.TestCase):
    def test_fenced_and_noisy_output(self):
        text = (
            "```jsonl\n"
            '{"id": "c001", "human": "pass", "persona": "pass", "tags": [], "note": ""}\n'
            '{"id": "c002", "human": "fail", "persona": "pass", "tags": ["assistant-voice"], "note": "客服腔"}\n'
            "```\n以上。"
        )
        verdicts, problems = parse_verdicts(text, ["c001", "c002"])
        self.assertEqual([v["id"] for v in verdicts], ["c001", "c002"])
        self.assertEqual(problems, [])

    def test_drops_unknown_and_missing_ids(self):
        text = (
            '{"id": "c001", "human": "pass", "persona": "pass"}\n'
            '{"id": "zzz", "human": "pass", "persona": "pass"}\n'
            '{"id": "c002", "human": "fail", "persona": "fail", "note": ""}\n'
        )
        verdicts, problems = parse_verdicts(text, ["c001", "c002"])
        self.assertEqual([v["id"] for v in verdicts], ["c001"])
        self.assertTrue(any("多出来" in p for p in problems))
        self.assertTrue(any("note" in p for p in problems))

    def test_persona_fail_without_note_is_rejected(self):
        """merge_reviews 在 persona != pass 时同样要求 note，缺了整轮作废。"""
        text = (
            '{"id": "c001", "human": "pass", "persona": "fail", "tags": [], "note": ""}\n'
            '{"id": "c002", "human": "pass", "persona": "fail", "tags": ["out-of-voice"], "note": "brief 说她不用敬语"}\n'
        )
        verdicts, problems = parse_verdicts(text, ["c001", "c002"])
        self.assertEqual([v["id"] for v in verdicts], ["c002"])
        self.assertTrue(any("note" in p for p in problems))


class ReviewerKeyIsolation(unittest.TestCase):
    """S1：审稿换了厂商时，绝不能把出样本那家的 Key 发过去。"""

    def test_cross_vendor_without_reviewer_key_fails_loudly(self):
        cfg = {
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "sk-sampling",
            "model": "deepseek-chat",
            "reviewer_base_url": "https://api.moonshot.cn/v1",
            "reviewer_model": "kimi-k2",
            "reviewer_api_key": "",
        }
        with self.assertRaises(ReviewConfigError) as ctx:
            resolve_reviewer(cfg)
        self.assertIn("审稿 Key", str(ctx.exception))

    def test_cross_vendor_uses_reviewer_key(self):
        target = resolve_reviewer({
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "sk-sampling",
            "model": "deepseek-chat",
            "reviewer_base_url": "https://api.moonshot.cn/v1",
            "reviewer_model": "kimi-k2",
            "reviewer_api_key": "sk-review",
        })
        self.assertEqual(target["api_key"], "sk-review")
        self.assertEqual(target["key_source"], "reviewer")
        self.assertFalse(target["same_vendor"])

    def test_same_vendor_falls_back_to_sampling_key(self):
        target = resolve_reviewer({
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "sk-sampling",
            "model": "deepseek-chat",
            "reviewer_base_url": "https://api.deepseek.com/v1",
            "reviewer_model": "deepseek-reasoner",
            "reviewer_api_key": "",
        })
        self.assertEqual(target["api_key"], "sk-sampling")
        self.assertTrue(target["same_vendor"])

    def test_empty_reviewer_url_means_same_endpoint(self):
        target = resolve_reviewer({
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "sk-sampling",
            "model": "deepseek-chat",
            "reviewer_base_url": "",
            "reviewer_model": "",
            "reviewer_api_key": "",
        })
        self.assertEqual(target["model"], "deepseek-chat")
        self.assertEqual(target["api_key"], "sk-sampling")


class EndpointPolicy(unittest.TestCase):
    def test_rejects_plain_http_for_remote_hosts(self):
        with self.assertRaises(ReviewConfigError):
            check_endpoint("http://api.example.com/v1")

    def test_rejects_non_http_schemes(self):
        with self.assertRaises(ReviewConfigError):
            check_endpoint("file:///etc/passwd")

    def test_allows_https_and_local_http(self):
        self.assertEqual(check_endpoint("https://api.deepseek.com/v1/"), "https://api.deepseek.com/v1")
        self.assertTrue(check_endpoint("http://127.0.0.1:8080/v1"))
        self.assertTrue(check_endpoint("http://localhost:11434/v1"))


class ChatEndpoint(unittest.TestCase):
    """A6：用户粘完整接口地址时，不能再追加一次 /chat/completions（会 404 且不重试）。"""

    def test_full_endpoint_is_not_doubled(self):
        self.assertEqual(chat_url("https://api.x.com/v1/chat/completions"),
                         "https://api.x.com/v1/chat/completions")

    def test_plain_base_is_appended_once(self):
        self.assertEqual(chat_url("https://api.x.com/v1/"), "https://api.x.com/v1/chat/completions")
        self.assertEqual(chat_url("https://api.x.com/v1"), "https://api.x.com/v1/chat/completions")


class ReviewerPrompt(unittest.TestCase):
    """M1：rubric 内联、brief 进来、不再要求模型「读文件 / 写两个文件」。"""

    def test_rubric_and_brief_are_inlined(self):
        messages = build_messages(
            "## c001\nthem: 你好\nreply: 行吧。",
            ["c001"],
            "RUBRIC-MARKER：human 只能 pass/meh/fail",
            "BRIEF-MARKER：她住老城区六楼，做夜班调音。",
            {"base_url": "https://x", "model": "m"},
        )
        system = messages[0]["content"]
        self.assertIn("RUBRIC-MARKER", system)
        self.assertIn("BRIEF-MARKER", system)
        self.assertNotIn("brief.md", system)
        self.assertNotIn("两个文件", system)
        self.assertNotIn("Voice:", system)
        self.assertIn("JSONL", system)

    def test_without_brief_persona_is_not_judged(self):
        system = build_messages("## c001", ["c001"], "rubric", "", {})[0]["content"]
        self.assertIn("没有提供 brief", system)
        self.assertIn("一律填 `pass`", system)


class PanelContracts(unittest.TestCase):
    """面板与后端的状态契约：这两个错都真实发生过一次。"""

    def setUp(self):
        self.tsx = (ROOT / "ui" / "panel.tsx").read_text(encoding="utf-8")

    def test_persona_draft_starts_from_full_text(self):
        """S2：初始值取自 persona.text（全文），不能用 preview。"""
        self.assertIn('useLocalState("personaDraft", persona.text', self.tsx)
        self.assertNotIn('useLocalState("personaDraft", persona.preview', self.tsx)

    def test_reviewer_key_field_exists(self):
        self.assertIn('useLocalState("reviewerKey"', self.tsx)
        self.assertIn("reviewer_api_key: reviewerKey", self.tsx)

    def test_brief_is_editable_and_saved(self):
        self.assertIn('useLocalState("briefDraft"', self.tsx)

    def test_late_state_still_seeds_the_editor(self):
        """useLocalState 只吃首渲染值；状态晚到时编辑框不能是空的。"""
        self.assertIn("if (!draft && persona.text) setDraft(persona.text)", self.tsx)

    def test_discard_button_is_wired(self):
        """B2：改过人设后要有一条「放弃旧轮重开」的出路。"""
        self.assertIn('call("run_round", { fresh: true })', self.tsx)

    def test_status_is_localized(self):
        self.assertIn("statusLabel(run.status", self.tsx)
        self.assertNotIn('{run.status || "idle"}', self.tsx)

    def test_privacy_notice_present(self):
        self.assertIn('t("panel.model.privacy")', self.tsx)

    def test_host_t_fallback_never_prints_raw_keys(self):
        self.assertIn("value === key ? fallback : value", self.tsx)


class Manifest(unittest.TestCase):
    def setUp(self):
        try:
            import tomllib
        except ImportError:  # pragma: no cover
            self.skipTest("需要 Python 3.11+")
        self.manifest = tomllib.loads((ROOT / "plugin.toml").read_text(encoding="utf-8"))

    def test_id_and_entry_aligned(self):
        plugin = self.manifest["plugin"]
        self.assertEqual(plugin["id"], "persona_loop_studio")
        self.assertTrue(plugin["entry"].endswith(":PersonaLoopStudio"))
        self.assertTrue(plugin["entry"].startswith("plugin.plugins."))

    def test_declared_files_exist(self):
        for panel in self.manifest["plugin"]["ui"]["panel"]:
            self.assertTrue((ROOT / panel["entry"]).exists(), panel["entry"])
        for guide in self.manifest["plugin"]["ui"].get("guide", []):
            self.assertTrue((ROOT / guide["entry"]).exists(), guide["entry"])

    def test_dev_tool_not_runtime_hook(self):
        self.assertTrue(self.manifest["plugin"].get("passive") is True)


class I18n(unittest.TestCase):
    """宿主查词是 `bundle.get("panel.title")`（扁平、带点），不展开嵌套对象。

    v0.1.1 的键是用嵌套 JSON 写的，测试也按嵌套去查，所以「全都有」是假绿：
    面板上实际显示的是一屏 `panel.xxx`。这里的断言必须复刻宿主的查法。
    """

    def _bundles(self):
        return {
            locale: json.loads((ROOT / "i18n" / f"{locale}.json").read_text(encoding="utf-8"))
            for locale in ("zh-CN", "en")
        }

    def test_bundles_are_flat(self):
        for locale, data in self._bundles().items():
            nested = [k for k, v in data.items() if not isinstance(v, str)]
            self.assertEqual(nested, [], f"{locale} 里还有嵌套对象，宿主查不到：{nested}")

    def test_every_panel_key_resolves_the_way_the_host_resolves(self):
        tsx = (ROOT / "ui" / "panel.tsx").read_text(encoding="utf-8")
        keys = set(re.findall(r't\("([a-zA-Z0-9_.]+)"', tsx))
        self.assertGreater(len(keys), 30)
        for locale, data in self._bundles().items():
            missing = [k for k in keys if not isinstance(data.get(k), str)]
            self.assertEqual(missing, [], f"{locale} 缺少: {missing}")

    def test_locales_share_the_same_key_set(self):
        bundles = self._bundles()
        self.assertEqual(set(bundles["zh-CN"]), set(bundles["en"]))

    def test_placeholder_tokens_match(self):
        def tokens(value: str) -> set[str]:
            return set(re.findall(r"\{(\w+)\}", value))

        for key, zh in self._bundles()["zh-CN"].items():
            en = self._bundles()["en"].get(key, "")
            self.assertEqual(tokens(zh), tokens(en), f"{key} 的占位符对不上")


def _lookup(data: dict, dotted: str):
    node = data
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


class VendorSnapshot(unittest.TestCase):
    """vendor 是上游整目录替换来的：升级后要能证明「新东西真的在」且「我们调的参数没变」。"""

    def setUp(self):
        self.dir = ROOT / "vendor" / "persona-loop"
        self.upstream = (self.dir / "UPSTREAM.md").read_text(encoding="utf-8")

    def _script(self, name: str) -> str:
        return (self.dir / "scripts" / name).read_text(encoding="utf-8")

    def test_snapshot_commit_is_recorded(self):
        self.assertIn("94461673e736f0ab9451582ff445b11cd08fe175", self.upstream)
        self.assertNotIn("1707689b4a7ae867fc3fe399c8ad96cece42580d", self.upstream)

    def test_new_upstream_files_are_vendored(self):
        """0.2.0 跟进的三个提交带来的新文件。"""
        for rel in ("scripts/human_check.py", "assets/human-check.html",
                    "references/person-check.md", "README.en.md", "INSTALL.md"):
            self.assertTrue((self.dir / rel).exists(), rel)

    def test_new_upstream_capabilities_are_present(self):
        self.assertIn('"--backend"', self._script("gen_samples.py"))
        self.assertIn('"anthropic"', self._script("gen_samples.py"))
        self.assertIn("MOVES = [", self._script("lint_samples.py"))

    def test_cli_contract_we_call_is_unchanged(self):
        """编排层按固定参数调这几个脚本；上游改参数名，这里先红。"""
        for script, flags in {
            "make_scenarios.py": ("--round", "--lock", "--out", "--lite", "--final"),
            "gen_samples.py": ("--persona", "--scenarios", "--out", "--base-url", "--model",
                               "--temperature", "--max-tokens", "--concurrency", "--backend"),
            "lint_samples.py": ("--out", "--prev"),
            "split_batches.py": ("--dir", "--size", "--audit", "--archive"),
            "merge_reviews.py": ("--prev",),
        }.items():
            src = self._script(script)
            missing = [f for f in flags if f'"{f}"' not in src]
            self.assertEqual(missing, [], f"{script} 少了我们用的参数: {missing}")


    def test_human_check_cli_matches_what_we_call(self):
        """0.2.1 接的 make / score：子命令、--against、--again、--pairs、--answers 都得在。"""
        src = self._script("human_check.py")
        for token in ('"make"', '"score"', '"--against"', '"--again"', '"--pairs"', '"--answers"'):
            self.assertIn(token, src)

    def test_vendor_scripts_keep_upstream_exec_bit(self):
        """上游五个脚本是 100755，human_check.py 是 100644。

        Windows 上 core.filemode=false，普通 chmod 不会进 index；这里直接看 index 里的模式。
        """
        try:
            out = subprocess.run(
                ["git", "ls-files", "-s", "vendor/persona-loop/scripts"],
                cwd=ROOT, capture_output=True, text=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("没有 git，或不在 git 仓库里")
        modes = {}
        for line in out.splitlines():
            meta, path = line.split("\t", 1)
            modes[Path(path).name] = meta.split()[0]
        executable = {"gen_samples.py", "lint_samples.py", "make_scenarios.py", "merge_reviews.py", "split_batches.py"}
        expected = {name: ("100755" if name in executable else "100644")
                    for name in ("gen_samples.py", "human_check.py", "lint_samples.py",
                                 "make_scenarios.py", "merge_reviews.py", "split_batches.py")}
        self.assertEqual(modes, expected)


if __name__ == "__main__":
    unittest.main()