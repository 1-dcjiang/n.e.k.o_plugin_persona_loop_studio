"""不联网的整链路过烟测：发场景 → 造样本 → 静态检查 → 切批 → 造判词 → 合并。

它验证的是「插件传给脚本的参数」和「插件写出的判词格式」都能被 persona-loop 接受，
不验证模型质量。用法：

    python tests/smoke_pipeline.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "vendor" / "persona-loop" / "scripts"

PERSONA = """她住在老城区六楼，做夜班调音。
说话短，句子经常只有半截。
「行吧。」
「你这话说得像在上坟。」
底线：不追问隐私，不承诺做不到的事。
"""

REPLIES = ["行吧。", "你这话说得像在上坟。", "嗯。"]


def run(script: str, *args: str) -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(SCRIPTS / script), *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    print(f"$ {script} {' '.join(args)}  -> exit {proc.returncode}")
    if proc.returncode != 0:
        print(proc.stdout[-1500:])
        print(proc.stderr[-1500:])
    return proc


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="persona-loop-smoke-"))
    print(f"work = {work}")
    (work / "persona.md").write_text(PERSONA, encoding="utf-8")

    if run("make_scenarios.py", "--lang", "zh", "--round", "1", "--lite", "--n", "20",
           "--lock", str(work / "scenarios.lock.json"),
           "--out", str(work / "scenarios.jsonl")).returncode != 0:
        return 1

    rows = [json.loads(line) for line in (work / "scenarios.jsonl").read_text(encoding="utf-8").splitlines() if line]
    with (work / "samples.jsonl").open("w", encoding="utf-8") as fh:
        for i, row in enumerate(rows):
            fh.write(json.dumps({
                "id": row["id"],
                "turns": row["turns"],
                "replies": [REPLIES[i % len(REPLIES)]],
                "split": row.get("split"),
                "cat": row.get("cat"),
                "group": row.get("group"),
            }, ensure_ascii=False) + "\n")

    run("lint_samples.py", str(work / "samples.jsonl"), "--out", str(work / "lint.json"))

    reviews = work / "reviews"
    if run("split_batches.py", str(work / "samples.jsonl"), "--dir", str(reviews),
           "--size", "10", "--audit", "6", "--archive").returncode != 0:
        return 1

    manifest = json.loads((reviews / "batches.json").read_text(encoding="utf-8"))
    for name, ids in {**manifest.get("batches", {}), **manifest.get("audits", {})}.items():
        lines = [json.dumps({"id": i, "human": "pass", "persona": "pass", "tags": [], "note": ""},
                            ensure_ascii=False) for i in ids]
        (reviews / f"{name}.verdicts.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
        (reviews / f"{name}.patterns.md").write_text(f"# {name}\n\n无。\n", encoding="utf-8")

    run("merge_reviews.py", str(work), "--min-scored", "0", "--min-holdout", "0")

    scores_path = work / "scores.json"
    if not scores_path.exists():
        print("!! 没有生成 scores.json")
        return 1
    scores = json.loads(scores_path.read_text(encoding="utf-8"))
    print("\n=== scores.json 关键字段 ===")
    for key in ("mode", "samples", "judged", "scored", "human_pass", "persona_pass", "gate", "gate_failures"):
        if key in scores:
            print(f"{key}: {scores[key]}")
    print(f"\n报告：{work / 'report.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())