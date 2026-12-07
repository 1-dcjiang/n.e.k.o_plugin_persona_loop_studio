"""不依赖宿主的单元测试：`python -m unittest discover -s tests`"""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.hints import TAG_GUIDE, rank_tags          # noqa: E402
from core.lint import lint_persona                    # noqa: E402
from core.reviewer import TAGS, parse_verdicts        # noqa: E402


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
    def test_every_panel_key_is_translated(self):
        tsx = (ROOT / "ui" / "panel.tsx").read_text(encoding="utf-8")
        keys = set(re.findall(r't\("([a-zA-Z0-9_.]+)"', tsx))
        self.assertGreater(len(keys), 30)
        for locale in ("zh-CN", "en"):
            data = json.loads((ROOT / "i18n" / f"{locale}.json").read_text(encoding="utf-8"))
            missing = [k for k in keys if _lookup(data, k) is None]
            self.assertEqual(missing, [], f"{locale} 缺少: {missing}")


def _lookup(data: dict, dotted: str):
    node = data
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


if __name__ == "__main__":
    unittest.main()