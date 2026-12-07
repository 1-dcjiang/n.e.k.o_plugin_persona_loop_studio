"""人设调校台 —— N.E.K.O 插件入口。

刻意做成「开发工具」而不是运行期插件：
  * passive = true，Agent 不会在日常对话里把它当成工具调用；
  * 不注册 llm_tool、不注入系统提示、不监听消息事件；
  * 只有用户从插件面板点按钮时才工作。

面板里的每一步都对应 vendor/persona-loop 里的一个脚本，这里只负责编排、进度、
把审稿结果翻译成人设处方。
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import time
from pathlib import Path

from plugin.sdk.plugin import (
    NekoPluginBase,
    Ok,
    SdkError,
    Err,
    neko_plugin,
    plugin_entry,
    tr,
    ui,
)

from .core.hints import rank_tags
from .core.lint import lint_persona
from .core.reviewer import patterns_md, review_batch

PLUGIN_ROOT = Path(__file__).resolve().parent
VENDOR = PLUGIN_ROOT / "vendor" / "persona-loop"
SCRIPTS = VENDOR / "scripts"

DEFAULT_SETTINGS = {
    "python": "",
    "base_url": "https://api.deepseek.com/v1",
    "api_key": "",
    "model": "",
    "reviewer_base_url": "",
    "reviewer_api_key": "",
    "reviewer_model": "",
    "temperature": 1.0,
    "max_tokens": 400,
    "round_size": 120,
    "batch_size": 40,
    "audit_size": 40,
    "concurrency": 6,
    "script_timeout": 1800,
    "review_timeout": 300,
}

STAGE_LABELS = {
    "scenarios": "发场景",
    "samples": "出样本",
    "lint": "静态检查",
    "split": "切批次",
    "review": "盲审",
    "merge": "合并报告",
}


@neko_plugin
class PersonaLoopStudio(NekoPluginBase):
    """人设调校向导。"""

    def __init__(self, ctx):
        super().__init__(ctx)
        self._proc: asyncio.subprocess.Process | None = None
        self._task: asyncio.Task | None = None
        self._cancel = False
        self._log: list[str] = []
        self._toml_cache: dict | None = None
        self._run: dict = {"status": "idle", "stage": "", "progress": 0, "round": None, "error": ""}

    # ------------------------------------------------------------------ 存储
    @property
    def _data(self) -> Path:
        return self.data_path()

    @property
    def _project(self) -> Path:
        p = self._data / "projects" / "default"
        p.mkdir(parents=True, exist_ok=True)
        return p

    def _read_json(self, path: Path, default):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default

    def _write_json(self, path: Path, data) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    def _settings(self) -> dict:
        s = dict(DEFAULT_SETTINGS)
        # 1) plugin.toml 的 [persona_loop] 作出厂默认（用户可能手改过）
        s.update(self._toml_defaults())
        # 2) 面板保存的 data/settings.json 优先级更高
        s.update(self._read_json(self._data / "settings.json", {}) or {})
        return s

    def _toml_defaults(self) -> dict:
        if self._toml_cache is None:
            self._toml_cache = {}
            try:
                import tomllib
                raw = (PLUGIN_ROOT / "plugin.toml").read_bytes()
                self._toml_cache = dict(tomllib.loads(raw.decode("utf-8")).get("persona_loop", {}))
            except Exception:
                self._toml_cache = {}
        # 只取认识的键，避免把注释掉的空串当成有效配置覆盖默认
        return {k: v for k, v in self._toml_cache.items() if k in DEFAULT_SETTINGS and v not in ("", None)}

    def _persona(self) -> str:
        p = self._project / "persona.md"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def _python(self) -> str:
        return self._settings().get("python") or sys.executable

    # ------------------------------------------------------------------ 快照
    def _latest_round(self) -> Path | None:
        rounds = sorted(
            (d for d in self._project.glob("r*") if d.is_dir() and d.name[1:].isdigit()),
            key=lambda d: int(d.name[1:]),
        )
        # r_final 之类不算轮次
        return rounds[-1] if rounds else None

    def _snapshot(self) -> dict:
        persona = self._persona()
        lint = lint_persona(persona) if persona else {"score": 0, "chars": 0, "checks": []}
        latest = self._latest_round()
        scores, hints, history = {}, [], []

        for d in sorted(self._project.glob("r*"), key=lambda p: int(p.name[1:]) if p.name[1:].isdigit() else 0):
            sc = self._read_json(d / "scores.json", {}) or {}
            if not sc:
                continue
            history.append({
                "round": d.name,
                "human_pass": sc.get("human_pass"),
                "persona_pass": sc.get("persona_pass"),
                "samples": sc.get("scored"),
            })
        if latest:
            scores = self._read_json(latest / "scores.json", {}) or {}
            tags = scores.get("by_tag") or scores.get("tags") or {}
            if isinstance(tags, list):
                tags = {row.get("tag"): row.get("n", 0) for row in tags if isinstance(row, dict)}
            hints = rank_tags({k: int(v) for k, v in tags.items() if k}) if isinstance(tags, dict) else []

        s = self._settings()
        return {
            "persona": {
                "chars": lint["chars"],
                "score": lint["score"],
                "checks": lint["checks"],
                "updated_at": int((self._project / "persona.md").stat().st_mtime) if persona else 0,
                "version": len(list((self._project / "versions").glob("persona-v*.md")))
                if (self._project / "versions").exists() else 0,
                "preview": persona[:600],
            },
            "settings": {
                "base_url": s["base_url"],
                "model": s["model"],
                "reviewer_model": s["reviewer_model"],
                "reviewer_base_url": s["reviewer_base_url"],
                "temperature": s["temperature"],
                "round_size": s["round_size"],
                "batch_size": s["batch_size"],
                "key_set": bool(s["api_key"]),
                "python": s["python"],
            },
            "run": {**self._run, "log_tail": self._log[-40:]},
            "scores": scores,
            "hints": hints,
            "history": history,
            "workdir": str(self._project),
            "vendor_missing": not (SCRIPTS / "merge_reviews.py").exists(),
        }

    def _push(self) -> None:
        self.report_status({
            "status": self._run["status"],
            "stage": self._run["stage"],
            "progress": self._run["progress"],
            "message": self._run.get("error") or STAGE_LABELS.get(self._run["stage"], ""),
        })

    # ------------------------------------------------------------------ 子进程
    async def _script(self, name: str, args: list[str], stage: str, done: int, cwd: Path) -> int:
        self._run.update(stage=stage, progress=max(self._run["progress"], done - 10))
        self._push()
        self._append_log(f"[{time.strftime('%H:%M:%S')}] $ {name} {' '.join(args)}")

        env = os.environ.copy()
        st = self._settings()
        env.update({
            "PERSONA_API_KEY": st.get("api_key", ""),
            "PERSONA_BASE_URL": st.get("base_url", ""),
            "PERSONA_MODEL": st.get("model", ""),
            "PYTHONUNBUFFERED": "1",
            "PYTHONIOENCODING": "utf-8",
        })
        if st.get("api_key"):
            env.setdefault("OPENAI_API_KEY", st["api_key"])

        self._proc = await asyncio.create_subprocess_exec(
            self._python(), str(SCRIPTS / name), *args,
            cwd=str(cwd), env=env,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        )
        try:
            assert self._proc.stdout is not None
            async for raw in self._proc.stdout:
                line = raw.decode("utf-8", "replace").rstrip()
                if line:
                    self._append_log(line)
            code = await asyncio.wait_for(self._proc.wait(), timeout=int(st.get("script_timeout", 1800)))
        except asyncio.TimeoutError:
            self._proc.kill()
            self._append_log("!! 脚本超时，已终止")
            code = -1
        finally:
            self._proc = None

        self._run["progress"] = done
        self._push()
        self._append_log(f"[{time.strftime('%H:%M:%S')}] exit={code} ({STAGE_LABELS.get(stage, stage)})")
        return code

    def _append_log(self, line: str) -> None:
        self._log.append(line[-500:])
        if len(self._log) > 400:
            del self._log[:100]
        try:
            with (self._project / "run.log").open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except Exception:
            pass
        if self.logger:
            self.logger.debug("persona-loop | %s", line)

    # ------------------------------------------------------------------ 流水线
    async def _run_round(self, final: bool = False) -> None:
        self._cancel = False
        st = self._settings()
        work = self._project
        try:
            if not self._persona().strip():
                raise RuntimeError("还没有人设。先粘贴一份人设再跑。")
            if not st.get("model"):
                raise RuntimeError("还没填出样本用的模型名。")
            if not st.get("api_key"):
                raise RuntimeError("还没填 API Key。")

            rounds = [int(d.name[1:]) for d in work.glob("r*") if d.name[1:].isdigit()]
            n = (max(rounds) + 1) if rounds else 1
            rdir = work / (f"r{n}" if not final else f"r{n}_final")
            rdir.mkdir(parents=True, exist_ok=True)
            reviews = rdir / "reviews"
            reviews.mkdir(exist_ok=True)
            self._run.update(status="running", round=n, error="", progress=3)

            # 1) 发场景
            size = int(st["round_size"])
            args = [
                "--lang", "zh",
                "--round", str(n),
                "--lock", str(work / "scenarios.lock.json"),
                "--out", str(rdir / "scenarios.jsonl"),
            ]
            if final:
                args.append("--final")
            elif size <= 120:
                args += ["--lite", "--n", str(size)]
            else:
                args += ["--n", str(size)]
            code = await self._script("make_scenarios.py", args, "scenarios", 12, work)
            if code != 0:
                raise RuntimeError("发场景失败，见日志")

            # 2) 出样本
            code = await self._script("gen_samples.py", [
                "--persona", str(work / "persona.md"),
                "--scenarios", str(rdir / "scenarios.jsonl"),
                "--out", str(rdir / "samples.jsonl"),
                "--base-url", st["base_url"],
                "--model", st["model"],
                "--temperature", str(st["temperature"]),
                "--max-tokens", str(int(st["max_tokens"])),
                "--concurrency", str(int(st["concurrency"])),
            ], "samples", 55, work)
            if code != 0:
                raise RuntimeError("出样本失败，见日志")

            # 3) 静态检查
            await self._script("lint_samples.py", [
                str(rdir / "samples.jsonl"), "--out", str(rdir / "lint.json"),
            ], "lint", 60, work)

            # 4) 切批次
            code = await self._script("split_batches.py", [
                str(rdir / "samples.jsonl"), "--dir", str(reviews),
                "--size", str(int(st["batch_size"])), "--audit", str(int(st["audit_size"])),
                "--archive",
            ], "split", 66, work)
            if code != 0:
                raise RuntimeError("切批次失败，见日志")

            # 5) 盲审
            await self._review(reviews)

            # 6) 合并
            prev = None
            for d in sorted(work.glob("r*")):
                if d != rdir and (d / "scores.json").exists() and (prev is None or d.stat().st_mtime > prev.stat().st_mtime):
                    prev = d
            merge_args = [str(rdir)]
            if prev:
                merge_args += ["--prev", str(prev / "scores.json")]
            if final:
                merge_args += ["--final"]
            await self._script("merge_reviews.py", merge_args, "merge", 96, work)

            self._run.update(status="done", stage="merge", progress=100, error="")
        except asyncio.CancelledError:
            self._run.update(status="cancelled", error="已取消")
            raise
        except Exception as exc:  # noqa: BLE001
            self._run.update(status="failed", error=str(exc))
            self._append_log(f"!! {exc}")
        finally:
            self._push()
            self._task = None

    async def _review(self, reviews: Path) -> None:
        st = self._settings()
        rubric_path = VENDOR / "agents" / "reviewer.md"
        rubric = rubric_path.read_text(encoding="utf-8") if rubric_path.exists() else ""
        manifest = self._read_json(reviews / "batches.json", {}) or {}
        batches = manifest.get("batches", {}) or {}
        audits = manifest.get("audits", {}) or {}
        total = max(len(batches) + len(audits), 1)
        i = 0

        async def judge(name: str, ids: list[str], target: Path) -> None:
            nonlocal i
            md = (reviews / f"{name}.md").read_text(encoding="utf-8")
            verdicts, problems = await asyncio.to_thread(
                review_batch, md, ids, rubric, st
            )
            lines = "\n".join(json.dumps(v, ensure_ascii=False) for v in verdicts)
            target.write_text(lines + ("\n" if lines else ""), encoding="utf-8")
            (reviews / f"{name}.patterns.md").write_text(patterns_md(name, verdicts), encoding="utf-8")
            if problems:
                self._append_log(f"[{name}] {len(problems)} 处告警: {problems[0]}")
            i += 1
            self._run["progress"] = 66 + int(28 * i / total)
            self._run["stage"] = "review"
            self._push()

        # 先正批，再 audit（第二次意见用来算审稿人自己的一致率）
        for name, ids in batches.items():
            if self._cancel:
                raise RuntimeError("已取消")
            await judge(name, ids, reviews / f"{name}.verdicts.jsonl")
            self._append_log(f"审完 {name}（{len(ids)} 条）")

        for name, ids in audits.items():
            if self._cancel:
                raise RuntimeError("已取消")
            await judge(name, ids, reviews / f"{name}.verdicts.jsonl")
            self._append_log(f"复审 {name}（{len(ids)} 条）")

    # ------------------------------------------------------------------ UI 上下文
    @ui.context(id="studio", title=tr("context.title", default="人设调校台"))
    async def studio(self, **_):
        return Ok(self._snapshot())

    # ------------------------------------------------------------------ 动作
    @ui.action(label=tr("actions.savePersona.label", default="保存人设"), tone="primary",
               group="persona", order=10, refresh_context=True)
    @plugin_entry(
        id="save_persona",
        name=tr("entries.savePersona.name", default="保存人设"),
        description=tr("entries.savePersona.description", default="保存人设文本并做静态体检。"),
        input_schema={
            "type": "object",
            "properties": {"text": {"type": "string", "description": "人设全文"}},
            "required": ["text"],
        },
        llm_result_fields=["score", "chars"],
    )
    async def save_persona(self, text: str = "", **_):
        text = (text or "").strip()
        if not text:
            return Err(SdkError("人设不能为空"))
        work = self._project
        versions = work / "versions"
        versions.mkdir(exist_ok=True)
        if (work / "persona.md").exists():
            n = len(list(versions.glob("persona-v*.md"))) + 1
            shutil.copyfile(work / "persona.md", versions / f"persona-v{n}.md")
        (work / "persona.md").write_text(text + "\n", encoding="utf-8")
        lint = lint_persona(text)
        self._run["status"] = "idle"
        return Ok({"score": lint["score"], "chars": lint["chars"], "checks": lint["checks"]})

    @ui.action(label=tr("actions.saveSettings.label", default="保存设置"), tone="primary",
               group="setup", order=10, refresh_context=True)
    @plugin_entry(
        id="save_settings",
        name=tr("entries.saveSettings.name", default="保存模型设置"),
        description=tr("entries.saveSettings.description", default="保存出样本/审稿用的模型与 Key。"),
        input_schema={
            "type": "object",
            "properties": {
                "base_url": {"type": "string"},
                "api_key": {"type": "string"},
                "model": {"type": "string"},
                "reviewer_base_url": {"type": "string"},
                "reviewer_api_key": {"type": "string"},
                "reviewer_model": {"type": "string"},
            },
        },
        llm_result_fields=["ok"],
    )
    async def save_settings(self, base_url: str = None, api_key: str = None, model: str = None,
                           reviewer_base_url: str = None, reviewer_api_key: str = None,
                           reviewer_model: str = None, **_):
        cur = self._settings()
        for key, val in {
            "base_url": base_url, "model": model,
            "reviewer_base_url": reviewer_base_url, "reviewer_model": reviewer_model,
        }.items():
            if val is not None:
                cur[key] = str(val).strip()
        # Key 单独处理：空字符串表示「不改」，显式 "-" 表示清空
        for key, val in {"api_key": api_key, "reviewer_api_key": reviewer_api_key}.items():
            if val is None:
                continue
            val = str(val).strip()
            if val == "-":
                cur[key] = ""
            elif val:
                cur[key] = val
        self._write_json(self._data / "settings.json", cur)
        return Ok({"ok": True, "key_set": bool(cur["api_key"])})

    @ui.action(label=tr("actions.runRound.label", default="跑一轮"), tone="success",
               group="run", order=10, refresh_context=True)
    @plugin_entry(
        id="run_round",
        name=tr("entries.runRound.name", default="跑一轮人设测试"),
        description=tr("entries.runRound.description", default="发场景→出样本→盲审→出报告。耗时几分钟。"),
        input_schema={
            "type": "object",
            "properties": {
                "final": {"type": "boolean", "description": "最终验收：用封存集，只跑一次"},
            },
        },
        llm_result_fields=["status"],
    )
    async def run_round(self, final: bool = False, **_):
        if self._task and not self._task.done():
            return Err(SdkError("已经有一轮在跑了"))
        self._log.clear()
        self._run.update(status="running", stage="", progress=1, error="")
        self._push()
        self._task = asyncio.create_task(self._run_round(bool(final)))
        return Ok({"status": "started", "final": bool(final)})

    @ui.action(label=tr("actions.cancel.label", default="停止"), tone="danger",
               group="run", order=20, confirm=tr("actions.cancel.confirm", default="停止当前这一轮？已经出的样本会保留。"),
               refresh_context=True)
    @plugin_entry(
        id="cancel_run",
        name=tr("entries.cancelRun.name", default="停止本轮"),
        description=tr("entries.cancelRun.description", default="终止正在跑的一轮。"),
        llm_result_fields=["status"],
    )
    async def cancel_run(self, **_):
        self._cancel = True
        if self._proc and self._proc.returncode is None:
            try:
                self._proc.kill()
            except Exception:
                pass
        if self._task and not self._task.done():
            self._task.cancel()
        self._run.update(status="cancelled", error="已取消")
        return Ok({"status": "cancelled"})

    @ui.action(label=tr("actions.poll.label", default="刷新状态"), group="run", order=30, refresh_context=True)
    @plugin_entry(
        id="poll",
        name=tr("entries.poll.name", default="刷新状态"),
        description=tr("entries.poll.description", default="读取当前进度与最新分数。"),
        llm_result_fields=["status", "progress"],
    )
    async def poll(self, **_):
        return Ok(self._snapshot())

    @ui.action(label=tr("actions.openFolder.label", default="打开运行目录"), group="run", order=40)
    @plugin_entry(
        id="open_folder",
        name=tr("entries.openFolder.name", default="打开运行目录"),
        description=tr("entries.openFolder.description", default="在文件管理器里打开本轮产物。"),
        llm_result_fields=["path"],
    )
    async def open_folder(self, **_):
        path = str(self._project)
        try:
            if sys.platform.startswith("win"):
                os.startfile(path)  # type: ignore[attr-defined]
            else:
                import subprocess
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", path])
        except Exception as exc:  # noqa: BLE001
            return Err(SdkError(f"打不开目录: {exc}"))
        return Ok({"path": path})