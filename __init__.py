"""人设调校台 —— N.E.K.O 插件入口。

刻意做成「开发工具」而不是运行期插件：
  * passive = true，Agent 不会在日常对话里把它当成工具调用；
  * 不注册 llm_tool、不注入系统提示、不监听消息事件；
  * 只有用户从插件面板点按钮时才工作。

面板里的每一步都对应 vendor/persona-loop 里的一个脚本，这里只负责编排、进度、
把审稿结果翻译成人设处方。

两条安全约定写在代码里，不靠文档提醒：

1. 出样本的 Key 只会发给出样本那家厂商；审稿地址换了主机就必须单独填审稿 Key。
2. 关掉 HTTP 重定向，避免 Authorization 跟着跳转跑到第三方。
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import re
import shutil
import sys
import time
import urllib.parse
from pathlib import Path

from plugin.sdk.plugin import (
    Err,
    NekoPluginBase,
    Ok,
    SdkError,
    lifecycle,
    neko_plugin,
    plugin_entry,
    tr,
    ui,
)

from .core.hints import rank_tags
from .core.lint import lint_persona
from .core.reviewer import (
    ReviewCancelled,
    ReviewConfigError,
    check_endpoint,
    patterns_md,
    resolve_reviewer,
    review_batch,
)

PLUGIN_ROOT = Path(__file__).resolve().parent
VENDOR = PLUGIN_ROOT / "vendor" / "persona-loop"
SCRIPTS = VENDOR / "scripts"

# 允许的取值：面板写进来的字符串里，空串一律按「不改」处理，显式 "-" 才是「清空」
_KEEP = ""

DEFAULT_SETTINGS = {
    "python": "",
    # 出样本的接口格式：openai / anthropic（上游 0f0acf5 起支持）。审稿仍走 OpenAI 兼容接口。
    "backend": "openai",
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
    "review_max_tokens": 8000,
    "review_retries": 2,
    "review_concurrency": 2,
    "round_retries": 2,
}

STAGE_LABELS = {
    "scenarios": "发场景",
    "samples": "出样本",
    "lint": "静态检查",
    "split": "切批次",
    "review": "盲审",
    "merge": "合并报告",
}


def _host(url: str) -> str:
    """地址的主机名（含端口），用来判断「还是不是同一家」。"""
    return urllib.parse.urlsplit((url or "").strip()).netloc.lower()


def _atomic_write(path: Path, text: str) -> None:
    """写文本先落 .tmp 再 replace：中途被杀时不会留下半截文件冒充完整产物。"""
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _verdict_ids(path: Path) -> set[str]:
    """读出一份判词文件里真正写成功的 id（坏行忽略）。用来判断它是不是完整的一批。"""
    out: set[str] = set()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            vid = str(json.loads(line).get("id", "")).strip()
        except (json.JSONDecodeError, AttributeError):
            continue
        if vid:
            out.add(vid)
    return out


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

    def _write_json(self, path: Path, data, *, private: bool = False) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        payload = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
        if private:
            # settings.json 里有明文 Key。chmod 在 Windows 上基本不起作用，所以文件
            # 在创建时就带上 0600（POSIX 上这是真正的权限；Windows 上退化为「只有本用户
            # 的可写目录 + NTFS 继承的 ACL」，README 里按平台写清楚，不再宣称「仅本用户」）。
            fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                os.write(fd, payload)
            finally:
                os.close(fd)
            with contextlib.suppress(OSError):
                os.chmod(tmp, 0o600)
        else:
            tmp.write_bytes(payload)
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

    def _brief(self) -> str:
        p = self._project / "brief.md"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def _python(self) -> str:
        return self._settings().get("python") or sys.executable

    def _api_key(self) -> str:
        """面板里的 Key 优先；没填就回退到环境变量（这是 plugin.toml 里声明的 env:read）。"""
        key = (self._settings().get("api_key") or "").strip()
        if key:
            return key
        for name in ("NEKO_PERSONA_API_KEY", "PERSONA_API_KEY"):
            val = (os.environ.get(name) or "").strip()
            if val:
                return val
        return ""

    def _effective_settings(self) -> dict:
        """「这一轮实际会用」的配置：面板设置 + 环境变量里的 Key 回退。

        预检、出样本、盲审必须用同一份。以前预检取的是回退后的 Key、审稿取的是面板里
        那个空串，只在环境变量里填 Key 的人预检能过、审稿必然 401。环境变量里的 Key
        只留在内存里，不会被写进 settings.json。
        """
        st = self._settings()
        st["api_key"] = self._api_key()
        return st

    # ------------------------------------------------------------------ 快照
    def _round_dirs(self) -> list[tuple[int, Path]]:
        out: list[tuple[int, Path]] = []
        for d in self._project.glob("r*"):
            if d.is_dir() and d.name[1:].isdigit():
                out.append((int(d.name[1:]), d))
        return sorted(out)

    def _latest_round(self) -> Path | None:
        rounds = self._round_dirs()
        return rounds[-1][1] if rounds else None

    def _snapshot(self) -> dict:
        persona = self._persona()
        brief = self._brief()
        lint = lint_persona(persona) if persona else {"score": 0, "chars": 0, "checks": []}
        latest = self._latest_round()
        scores, hints, history = {}, [], []

        for _, d in self._round_dirs():
            sc = self._read_json(d / "scores.json", {}) or {}
            if not sc:
                continue
            # 这一轮当时判没判 persona，要跟着轮次走：事后补 brief 不会让旧成绩变可信
            history.append({
                "round": d.name,
                "human_pass": sc.get("human_pass"),
                "persona_pass": sc.get("persona_pass"),
                "samples": sc.get("scored"),
                "review_mode": self._round_meta(d).get("review_mode") or sc.get("review_mode") or "",
            })
        if latest:
            scores = self._read_json(latest / "scores.json", {}) or {}
            if scores:
                scores = {**scores,
                          "review_mode": self._round_meta(latest).get("review_mode") or scores.get("review_mode") or ""}
            tags = scores.get("by_tag") or scores.get("tags") or {}
            if isinstance(tags, list):
                tags = {row.get("tag"): row.get("n", 0) for row in tags if isinstance(row, dict)}
            hints = rank_tags({k: int(v) for k, v in tags.items() if v}) if isinstance(tags, dict) else []

        s = self._settings()
        from_env = not (s.get("api_key") or "").strip() and bool(self._api_key())
        # 最近一轮的机械统计（lint_samples.py 的产物）：不含语义判断，只数重复。
        # 0.2.0 起上游会多给一段 moves（同一种「招」换措辞也算重复），这里一并呈现。
        sample_lint: dict = {}
        if latest:
            raw = self._read_json(latest / "lint.json", {}) or {}
            flags = [str(x).strip() for x in (raw.get("flags") or []) if str(x).strip()][:6]
            moves = [
                {"move": str(m.get("move")), "share": float(m.get("share") or 0)}
                for m in (raw.get("moves") or []) if isinstance(m, dict) and m.get("move")
            ][:6]
            if flags or moves:
                sample_lint = {"flags": flags, "moves": moves, "samples": raw.get("samples") or 0}
        # 续跑会不会混用两种人设/模型：面板据此提示并提供「放弃旧轮重开」
        resume = {"blocked": False, "reason": ""}
        rounds_all = self._round_dirs()
        if rounds_all:
            last_n, last_d = rounds_all[-1]
            unfinished = not (last_d / "scores.json").exists()
            has_work = (last_d / "samples.jsonl").exists() or (last_d / "scenarios.jsonl").exists()
            if unfinished and has_work:
                reason = self._resume_block(last_d, s)
                if reason:
                    resume = {"blocked": True, "reason": reason}
        return {
            "persona": {
                "chars": lint["chars"],
                "score": lint["score"],
                "checks": lint["checks"],
                "updated_at": int((self._project / "persona.md").stat().st_mtime) if persona else 0,
                "version": len(list((self._project / "versions").glob("persona-v*.md")))
                if (self._project / "versions").exists() else 0,
                # 全量人设：面板的编辑框必须从这里初始化，截断版会把长人设改短
                "text": persona,
                "preview": persona[:200],
            },
            "settings": {
                "base_url": s["base_url"],
                "backend": s.get("backend") or "openai",
                "model": s["model"],
                "reviewer_model": s["reviewer_model"],
                "reviewer_base_url": s["reviewer_base_url"],
                "temperature": s["temperature"],
                "round_size": s["round_size"],
                "batch_size": s["batch_size"],
                "key_set": bool((s.get("api_key") or "").strip()) or from_env,
                "key_from_env": from_env,
                "reviewer_key_set": bool((s.get("reviewer_api_key") or "").strip()),
                "python": s["python"],
                "brief_chars": len(brief),
                # 没有 brief 就没有 persona 判据：面板要据此标红，而不是假装评过了
                "review_mode": "briefed" if brief.strip() else "human-only",
            },
            "brief": {"text": brief, "chars": len(brief)},
            "run": {**self._run, "log_tail": self._log[-40:]},
            "scores": scores,
            "hints": hints,
            "sample_lint": sample_lint,
            "human_check": self._human_check_summary(self._human_check_round()),
            "history": history,
            "resume": resume,
            "workdir": str(self._project),
            "final_done": any(self._project.glob("r*_final")),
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
    async def _pump(self, proc: asyncio.subprocess.Process) -> int:
        """把「读输出」和「等退出」放进同一个协程，超时才能真的截住卡住的脚本。"""
        assert proc.stdout is not None
        async for raw in proc.stdout:
            line = raw.decode("utf-8", "replace").rstrip()
            if line:
                self._append_log(line)
        return await proc.wait()

    @staticmethod
    def _kill(proc: asyncio.subprocess.Process | None) -> None:
        if proc is None or proc.returncode is not None:
            return
        with contextlib.suppress(Exception):
            proc.kill()

    @staticmethod
    async def _reap(proc: asyncio.subprocess.Process | None) -> None:
        if proc is None:
            return
        with contextlib.suppress(Exception):
            await asyncio.wait_for(proc.wait(), timeout=5)

    def _child_env(self, st: dict) -> dict:
        """子进程的环境：只带必要的，顺手摘掉会改变上游行为的变量。"""
        env = os.environ.copy()
        # 只传出样本这一家的 Key；不再额外写 OPENAI_API_KEY（上游不需要，写了等于多一处泄漏点）
        env.update({
            "PERSONA_API_KEY": self._api_key(),
            "PERSONA_BASE_URL": st.get("base_url", ""),
            "PERSONA_MODEL": st.get("model", ""),
            "PYTHONUNBUFFERED": "1",
            "PYTHONIOENCODING": "utf-8",
        })
        # 宿主环境里如果设过 PERSONA_CMD（上游 CLI 的用法），gen_samples 会悄悄切到
        # 「执行这条命令」的 backend。接口格式由面板的 backend 决定，所以只摘掉这个变量。
        for name in ("PERSONA_CMD", "OPENAI_API_KEY"):
            env.pop(name, None)
        return env

    async def _script(self, name: str, args: list[str], stage: str, done: int, cwd: Path) -> int:
        self._run.update(stage=stage, progress=max(self._run["progress"], done - 10))
        self._push()
        self._append_log(f"[{time.strftime('%H:%M:%S')}] $ {name} {' '.join(args)}")

        st = self._effective_settings()
        env = self._child_env(st)

        proc = await asyncio.create_subprocess_exec(
            self._python(), str(SCRIPTS / name), *args,
            cwd=str(cwd), env=env,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        )
        self._proc = proc
        try:
            code = await asyncio.wait_for(self._pump(proc), timeout=int(st.get("script_timeout", 1800)))
        except asyncio.TimeoutError:
            self._kill(proc)
            await self._reap(proc)
            self._append_log("!! 脚本超时，已终止")
            code = -1
        except asyncio.CancelledError:
            self._kill(proc)
            await self._reap(proc)
            raise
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

    # ------------------------------------------------------------------ 预检
    def _preflight(self, st: dict) -> None:
        """开跑之前把会烧钱的问题全部拦下来。"""
        if not self._persona().strip():
            raise RuntimeError("还没有人设。先粘贴一份人设再跑。")
        if (st.get("backend") or "openai") not in ("openai", "anthropic"):
            raise RuntimeError("出样本接口格式只能是 openai 或 anthropic。")
        if not (st.get("model") or "").strip():
            raise RuntimeError("还没填出样本用的模型名。")
        if not self._api_key():
            raise RuntimeError("还没填 API Key（面板里没有，环境变量里也没找到）。")
        check_endpoint(st.get("base_url") or "", "base_url")
        # 出样本走 Anthropic 格式时，审稿接口不能跟着用同一个地址：审稿只发 OpenAI 格式的
        # POST /chat/completions，打到 Anthropic 的 /messages 上会 400，钱花了、判词一条没有。
        if (st.get("backend") or "openai") == "anthropic" and not (st.get("reviewer_base_url") or "").strip():
            raise RuntimeError(
                "出样本已切成 Anthropic 格式，但审稿还指向同一个地址。"
                "审稿需要 OpenAI 兼容接口：请单独填「审稿地址」和审稿 Key（同一家转发 Anthropic 的网关也算）。"
            )
        # 跨厂商又没有审稿 Key 时，这里会直接拒绝——而不是把 A 家的 Key 发给 B 家。
        # st 必须是 _effective_settings()：环境变量里的 Key 也要参与判断，否则预检放行、审稿 401。
        resolve_reviewer(st)

    def _plan_round(self, work: Path, final: bool, fresh: bool = False) -> tuple[int, Path, bool]:
        """返回 (轮次号, 目录, 是否续跑)。

        * `fresh`：把上一轮没出成绩的目录归档成 `rN_stale`，从新轮次重开（不删文件）。
        * `final`：封存集只能用一次；只有「跑了一半没出 scores.json」才允许接着跑。
        """
        if fresh:
            rounds = self._round_dirs()
            if rounds:
                last_n, last_d = rounds[-1]
                if not (last_d / "scores.json").exists():
                    target = work / f"r{last_n}_stale"
                    k = 2
                    while target.exists():
                        target = work / f"r{last_n}_stale{k}"
                        k += 1
                    last_d.rename(target)
                    self._append_log(f"已把上一轮归档为 {target.name}，从新轮次开始")

        if final:
            done = [d for d in sorted(work.glob("r*_final")) if (d / "scores.json").exists()]
            if done:
                raise RuntimeError("已经跑过最终验收（封存集只能用一次）。要重新验收请先换一份人设。")
            half = sorted(work.glob("r*_final"))
            if half:
                number = half[-1].name[1:].split("_")[0]
                return int(number) if number.isdigit() else 1, half[-1], True

        rounds = self._round_dirs()
        if not final and rounds:
            last_n, last_d = rounds[-1]
            incomplete = not (last_d / "scores.json").exists()
            has_work = (last_d / "scenarios.jsonl").exists() or (last_d / "samples.jsonl").exists()
            if incomplete and has_work:
                return last_n, last_d, True
        # 编号要跳过已归档/已验收的目录，避免 r1_stale 之后又生出一个 r1
        used = []
        for d in work.iterdir():
            m = re.match(r"^r(\d+)(?:_|$)", d.name)
            if d.is_dir() and m:
                used.append(int(m.group(1)))
        n = (max(used) + 1) if used else 1
        name = f"r{n}" if not final else f"r{n}_final"
        return n, work / name, False

    # ------------------------------------------------------------ 续跑与轮次元数据
    @staticmethod
    def _sha(text: str) -> str:
        return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def _sha_file(path: Path) -> str:
        if not path.exists():
            return ""
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()[:16]

    def _round_meta(self, rdir: Path) -> dict:
        return self._read_json(rdir / "run_meta.json", {}) or {}

    def _has_verdicts(self, rdir: Path) -> bool:
        """这一轮有没有已经花钱买来的判词。

        brief / 审稿模型只影响审稿阶段：一份判词都还没出时，整轮都能按新判据判，
        没有理由逼用户丢掉已经出好的样本（那是真金白银）。只有已经出过判词、
        换了判据会让同一轮混进两套标准时，才拦。
        """
        for path in (rdir / "reviews").glob("*.verdicts.jsonl"):
            with contextlib.suppress(OSError):
                if path.stat().st_size > 0:
                    return True
        return False

    def _resume_block(self, rdir: Path | None, st: dict) -> str:
        """续跑前确认还是同一个人设/模型。返回空串表示可以续。"""
        if rdir is None:
            return ""
        meta = self._round_meta(rdir)
        if not meta:
            return ""
        if meta.get("persona_sha") and meta["persona_sha"] != self._sha(self._persona()):
            return ("上一轮用的是旧人设：续跑会把两个人设的样本混在一起。"
                    "点「放弃旧轮重开」把旧轮归档，再从新轮次开始。")
        if meta.get("model") and meta["model"] != (st.get("model") or ""):
            return ("上一轮用的出样本模型和现在不一样：续跑会混用两个模型。"
                    "点「放弃旧轮重开」把旧轮归档，再从新轮次开始。")
        # 同样的模型名在不同接口格式下未必是同一个东西（网关两侧的行为可以不同），
        # 后端变了就当成换了模型处理。老轮次没有这个键时跳过。
        if meta.get("backend") and meta["backend"] != (st.get("backend") or "openai"):
            return ("上一轮用的接口格式和现在不一样（openai / anthropic）：续跑会把两种后端的样本混在一起。"
                    "点「放弃旧轮重开」把旧轮归档，再从新轮次开始。")
        # brief 是 persona 那一项的判据：中途改过，同一轮里就会既有按旧 brief 判过的批次、
        # 又有按新 brief 判的批次，合并出来的 persona 通过率不可信。但只有在「已经出过判词」
        # 时才值得拦——一份判词都还没有时，整轮都能按新 brief 判，没必要丢掉已出的样本。
        if "brief_sha" in meta and meta["brief_sha"] != self._sha(self._brief()):
            if self._has_verdicts(rdir):
                return ("这一轮已经有批次按旧 brief 判过了，现在 brief 变了：续跑会把两套判据"
                        "混在一起，「判过 persona」和「没判 persona」的批次被一起统计，通过率会显得可信。"
                        "点「放弃旧轮重开」把旧轮归档，再从新轮次开始。")
        cur_reviewer = (st.get("reviewer_model") or "").strip() or (st.get("model") or "")
        if meta.get("reviewer_model") and cur_reviewer and meta["reviewer_model"] != cur_reviewer:
            if self._has_verdicts(rdir):
                return ("这一轮已经有批次用旧审稿模型判过了：续跑会把两套判词混在同一轮里。"
                        "点「放弃旧轮重开」把旧轮归档，再从新轮次开始。")
        return ""

    # ------------------------------------------------------------------ 流水线
    async def _run_round(self, final: bool = False, fresh: bool = False) -> None:
        self._cancel = False
        st = self._effective_settings()
        work = self._project
        try:
            self._preflight(st)

            n, rdir, resume = self._plan_round(work, final, fresh)
            rdir.mkdir(parents=True, exist_ok=True)
            reviews = rdir / "reviews"
            reviews.mkdir(exist_ok=True)
            self._run.update(status="running", round=n, error="", progress=3)
            if resume:
                block = self._resume_block(rdir, st)
                if block:
                    raise RuntimeError(block)
                self._append_log(f"接着跑第 {n} 轮（上一轮没出成绩，已出的样本会复用）")
                self._push()
            # 这一轮是用什么人设/模型/模式跑的：续跑校验和面板回看都靠它
            meta = self._round_meta(rdir)
            meta.update({
                "round": n,
                "final": bool(final),
                "persona_sha": self._sha(self._persona()),
                "model": st.get("model") or "",
                "backend": st.get("backend") or "openai",
                "reviewer_model": (st.get("reviewer_model") or "").strip() or (st.get("model") or ""),
                "brief_chars": len(self._brief()),
                "started_at": meta.get("started_at") or int(time.time()),
            })
            # review_mode / brief_sha 只在这一轮第一次开跑时写：续跑时事后补了 brief，
            # 不能把「没判 persona」的旧批次洗成「判过」，否则面板上的 persona 通过率是假的。
            meta.setdefault("review_mode", "briefed" if self._brief().strip() else "human-only")
            meta.setdefault("brief_sha", self._sha(self._brief()))
            # 一份判词都还没出：整轮都还能按现在的 brief 判，把模式对齐到当前，
            # 而不是逼用户为了补 brief 丢掉已经出好的样本。
            if not self._has_verdicts(rdir):
                meta["review_mode"] = "briefed" if self._brief().strip() else "human-only"
                meta["brief_sha"] = self._sha(self._brief())
            self._write_json(rdir / "run_meta.json", meta)

            # 1) 发场景（已有场景就复用：重跑会从场景池里再抽，白耗留出集）
            if (rdir / "scenarios.jsonl").exists():
                self._append_log("场景已存在，跳过发场景")
                self._run["progress"] = 12
            else:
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
                if self._cancel:
                    raise asyncio.CancelledError()

            # 2) 出样本：部分失败时脚本自己支持续跑（已写进同一文件），重试再不行就保留现场
            gen_args = [
                # 显式指定后端：宿主环境里若有 PERSONA_CMD，上游会悄悄切成「执行命令」。
                # openai / anthropic 都来自面板设置，默认 openai（与 0.1.x 行为一致）。
                "--backend", str(st.get("backend") or "openai"),
                "--persona", str(work / "persona.md"),
                "--scenarios", str(rdir / "scenarios.jsonl"),
                "--out", str(rdir / "samples.jsonl"),
                "--base-url", st["base_url"],
                "--model", st["model"],
                "--temperature", str(st["temperature"]),
                "--max-tokens", str(int(st["max_tokens"])),
                "--concurrency", str(int(st["concurrency"])),
            ]
            attempts = 1 + max(0, int(st.get("round_retries", 2)))
            code = 1
            for i in range(attempts):
                code = await self._script("gen_samples.py", gen_args, "samples", 55, work)
                if code == 0:
                    break
                if code == 2:
                    raise RuntimeError("出样本全部失败：先确认模型名、地址和 Key，再点一次「跑一轮」。")
                if self._cancel:
                    raise asyncio.CancelledError()
                if i < attempts - 1:
                    self._append_log(f"有样本没出成，第 {i + 1} 次重试（只补缺的那几条）")
                    await asyncio.sleep(2)
            if code != 0:
                raise RuntimeError(
                    "还有样本没出成（脚本退出码 1）。再点一次「跑一轮」会接着跑同一轮、只补缺的几条，"
                    "不会重新开始，也不会多耗留出集。"
                )

            # 3) 静态检查（只做参考，不拦流程）
            await self._script("lint_samples.py", [
                str(rdir / "samples.jsonl"), "--out", str(rdir / "lint.json"),
            ], "lint", 60, work)

            # 4) 切批次（样本没变就别重切：split --archive 会把已有判词挪进 archive-N，等于白花钱）
            samples_sha = self._sha_file(rdir / "samples.jsonl")
            manifest = self._read_json(reviews / "batches.json", {}) or {}
            if manifest.get("batches") and meta.get("samples_sha") == samples_sha:
                self._append_log("样本没变，沿用上一轮的批次和已出的判词（不重复计费）")
                self._run["progress"] = 66
                self._push()
            else:
                args = [
                    str(rdir / "samples.jsonl"), "--dir", str(reviews),
                    "--size", str(int(st["batch_size"])), "--audit", str(int(st["audit_size"])),
                ]
                if (reviews / "batches.json").exists():
                    args.append("--archive")
                code = await self._script("split_batches.py", args, "split", 66, work)
                if code != 0:
                    raise RuntimeError("切批次失败，见日志")
                meta["samples_sha"] = samples_sha
                # 切完立刻落盘：审稿/合并中途失败再跑时，磁盘上得有这个 sha 才认得出
                # 「样本没变、判词还在」，否则会走 split --archive 把已出的判词归档重审（重复花钱）。
                self._write_json(rdir / "run_meta.json", meta)

            # 5) 盲审
            await self._review(reviews)

            # 6) 合并（merge_reviews 没有 --final：是否最终验收由数据里的 split 决定）
            prev = self._prev_round(rdir)
            merge_args = [str(rdir)]
            if prev:
                merge_args += ["--prev", str(prev / "scores.json")]
            code = await self._script("merge_reviews.py", merge_args, "merge", 96, work)
            if code != 0:
                raise RuntimeError("合并报告失败（退出码非 0），本轮判词还在 reviews/ 里，见日志")
            if not (rdir / "scores.json").exists():
                raise RuntimeError("合并跑完了但没有 scores.json，看日志里的 problem 行")

            meta.update({"finished_at": int(time.time())})
            self._write_json(rdir / "run_meta.json", meta)

            self._run.update(status="done", stage="merge", progress=100, error="")
        except asyncio.CancelledError:
            self._run.update(status="cancelled", error="已取消（已出的样本保留，下次接着跑）")
            raise
        except Exception as exc:  # noqa: BLE001
            self._run.update(status="failed", error=str(exc))
            self._append_log(f"!! {exc}")
        finally:
            self._push()
            self._task = None

    def _prev_round(self, rdir: Path) -> Path | None:
        """按轮次编号找上一轮（不用 mtime：重跑旧轮会选错）。"""
        cur = rdir.name[1:].split("_")[0]
        cur_n = int(cur) if cur.isdigit() else 10 ** 9
        best: tuple[int, Path] | None = None
        for n, d in self._round_dirs():
            if d == rdir or n >= cur_n:
                continue
            if (d / "scores.json").exists():
                best = (n, d)
        return best[1] if best else None

    async def _review(self, reviews: Path) -> None:
        st = self._effective_settings()
        rubric_path = VENDOR / "references" / "review-rubric.md"
        rubric = rubric_path.read_text(encoding="utf-8") if rubric_path.exists() else ""
        if not rubric:
            self._append_log("!! 找不到 references/review-rubric.md，这次只用通用标准判 human")
        brief = self._brief()
        if not brief.strip():
            self._append_log("!! 没有填 brief：persona 项没有判据，本轮 persona 通过率不可信")

        manifest = self._read_json(reviews / "batches.json", {}) or {}
        batches = manifest.get("batches", {}) or {}
        audits = manifest.get("audits", {}) or {}
        total = max(len(batches) + len(audits), 1)
        done = 0
        sem = asyncio.Semaphore(max(1, int(st.get("review_concurrency", 2))))
        retries = max(0, int(st.get("review_retries", 2)))

        async def judge(name: str, ids: list[str]) -> None:
            nonlocal done
            target = reviews / f"{name}.verdicts.jsonl"
            if target.exists() and target.stat().st_size > 0:
                have = _verdict_ids(target)
                if have == set(ids):
                    self._append_log(f"{name} 已有判词，跳过（不重复花钱）")
                    done += 1
                    self._run["progress"] = 66 + int(28 * done / total)
                    self._push()
                    return
                # 文件在、但 id 和批次对不上：多半是上次写到一半被杀的残片。
                # 当成完整判词跳过，合并阶段就会把它们算成漏判。
                self._append_log(f"{name} 的判词和批次对不上（{len(have)}/{len(ids)} 条），重判这一批")
            md_path = reviews / f"{name}.md"
            if not md_path.exists():
                raise RuntimeError(f"缺少 {md_path.name}，批次文件不完整")
            md = md_path.read_text(encoding="utf-8")
            for attempt in range(retries + 1):
                if self._cancel:
                    raise asyncio.CancelledError()
                try:
                    verdicts, problems = await asyncio.to_thread(
                        review_batch, md, ids, rubric, st, brief, lambda: self._cancel
                    )
                except ReviewCancelled as exc:
                    raise asyncio.CancelledError() from exc
                except ReviewConfigError:
                    raise  # 配置问题重试没用
                except Exception as exc:  # noqa: BLE001
                    if attempt >= retries:
                        raise RuntimeError(f"{name} 审稿失败（重试 {retries} 次）: {exc}") from exc
                    self._append_log(f"{name} 第 {attempt + 1} 次审稿失败：{exc}；稍后重试")
                    await asyncio.sleep(min(2 ** attempt, 8))
                    continue
                got = {v["id"] for v in verdicts}
                missing = [i for i in ids if i not in got]
                if missing and attempt < retries:
                    self._append_log(f"{name} 漏判 {len(missing)} 条，重试这一批")
                    await asyncio.sleep(1)
                    continue
                if missing:
                    raise RuntimeError(f"{name} 漏判 {len(missing)} 条（重试已用尽）")
                break
            lines = "\n".join(json.dumps(v, ensure_ascii=False) for v in verdicts)
            # 先写 .tmp 再 replace：进程写到一半被杀时，磁盘上要么没有判词、要么是完整判词，
            # 不会留下半截文件被后面当成「已有判词」跳过（那会表现为漏判）。
            _atomic_write(target, lines + ("\n" if lines else ""))
            _atomic_write(reviews / f"{name}.patterns.md", patterns_md(name, verdicts))
            if problems:
                self._append_log(f"[{name}] {len(problems)} 处告警: {problems[0]}")
            done += 1
            self._run["progress"] = 66 + int(28 * done / total)
            self._run["stage"] = "review"
            self._push()

        async def guarded(name: str, ids: list[str], label: str) -> None:
            # 信号量真的要包住整批判词：以前是 for + await 串行，调并发数一点用都没有
            async with sem:
                await judge(name, ids)
            self._append_log(f"{label} {name}（{len(ids)} 条）")

        tasks = [asyncio.create_task(guarded(n, i, "审完")) for n, i in batches.items()]
        tasks += [asyncio.create_task(guarded(n, i, "复审")) for n, i in audits.items()]
        try:
            await asyncio.gather(*tasks)
        except BaseException:
            for task in tasks:
                task.cancel()
            raise

    # ------------------------------------------------------------------ 生命周期
    @lifecycle(id="shutdown")
    async def on_shutdown(self, **_):
        """插件停止/重载时收尾：不留孤儿脚本在后台继续烧钱。"""
        self._cancel = True
        task = self._task
        self._task = None
        if task is not None and not task.done():
            task.cancel()
        proc = self._proc
        self._proc = None
        self._kill(proc)
        return None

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
        if self._task and not self._task.done():
            return Err(SdkError("正在跑一轮，先点「停止」再改人设——否则这一轮的样本会出自两个人设"))
        text = (text or "").strip()
        if not text:
            return Err(SdkError("人设不能为空"))
        work = self._project
        old = self._persona().strip()
        if old != text:
            versions = work / "versions"
            versions.mkdir(exist_ok=True)
            if (work / "persona.md").exists():
                n = len(list(versions.glob("persona-v*.md"))) + 1
                shutil.copyfile(work / "persona.md", versions / f"persona-v{n}.md")
            (work / "persona.md").write_text(text + "\n", encoding="utf-8")
        lint = lint_persona(text)
        return Ok({"score": lint["score"], "chars": lint["chars"], "checks": lint["checks"],
                   "changed": old != text})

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
                "backend": {"type": "string", "enum": ["openai", "anthropic"]},
                "api_key": {"type": "string"},
                "model": {"type": "string"},
                "reviewer_base_url": {"type": "string"},
                "reviewer_api_key": {"type": "string"},
                "reviewer_model": {"type": "string"},
                "brief": {"type": "string"},
            },
        },
        llm_result_fields=["ok"],
    )
    async def save_settings(self, base_url: str = None, api_key: str = None, model: str = None,
                           reviewer_base_url: str = None, reviewer_api_key: str = None,
                           reviewer_model: str = None, brief: str = None, backend: str = None, **_):
        if self._task and not self._task.done():
            return Err(SdkError("正在跑一轮，等这一轮结束再改设置"))
        cur = self._settings()
        old = dict(cur)
        # 空串 = 不改（面板状态晚加载时不该把已有配置清空）；显式 "-" = 清空
        if backend is not None:
            b = str(backend).strip().lower()
            if b and b not in ("openai", "anthropic"):
                return Err(SdkError("出样本接口格式只能是 openai 或 anthropic"))
            if b:
                cur["backend"] = b
        for key, val in {
            "base_url": base_url, "model": model,
            "reviewer_base_url": reviewer_base_url, "reviewer_model": reviewer_model,
        }.items():
            if val is None:
                continue
            val = str(val).strip()
            if val == "-":
                cur[key] = ""
            elif val:
                if key in ("base_url", "reviewer_base_url"):
                    try:
                        val = check_endpoint(val, key)
                    except ReviewConfigError as exc:
                        return Err(SdkError(str(exc)))
                cur[key] = val
        for key, val in {"api_key": api_key, "reviewer_api_key": reviewer_api_key}.items():
            if val is None:
                continue
            val = str(val).strip()
            if val == "-":
                cur[key] = ""
            elif val:
                cur[key] = val

        # 换地址不换 Key，等于把 A 家的 Key 发给 B 家（跨厂商拦截只防「出样本 Key 发给审稿方」，
        # 防不住这种情况）。改了主机就必须在同一次保存里给出新 Key，或显式填 "-" 清空。
        for url_key, key_key, label in (
            ("base_url", "api_key", "出样本地址"),
            ("reviewer_base_url", "reviewer_api_key", "审稿地址"),
        ):
            old_host, new_host = _host(old.get(url_key) or ""), _host(cur.get(url_key) or "")
            if not (old_host and new_host) or old_host == new_host:
                continue
            if not (old.get(key_key) or "").strip():
                continue  # 本来就没存 Key，没什么可带过去的
            supplied = str({"api_key": api_key, "reviewer_api_key": reviewer_api_key}[key_key] or "").strip()
            if supplied and supplied != "-":
                continue  # 同一次保存带了新 Key，后面会覆盖旧值
            if supplied == "-":
                continue  # 用户明确要清空旧 Key
            return Err(SdkError(
                f"{label}换了主机（{old_host} → {new_host}），旧 Key 不能跟着发过去。"
                "请在同一次保存里把 Key 也填成新地址的 Key；只想清掉旧 Key 就填 `-`。"
            ))

        if brief is not None:
            bt = str(brief)
            if bt.strip() == "-":
                with contextlib.suppress(FileNotFoundError):
                    (self._project / "brief.md").unlink()
            elif bt.strip():
                (self._project / "brief.md").write_text(bt.strip() + "\n", encoding="utf-8")

        self._write_json(self._data / "settings.json", cur, private=True)
        return Ok({
            "ok": True,
            "key_set": bool(cur["api_key"]) or bool(self._api_key()),
            "reviewer_key_set": bool((cur.get("reviewer_api_key") or "").strip()),
        })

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
                "fresh": {"type": "boolean", "description": "放弃上一轮没跑完的产物（归档不删），从新轮次开始"},
            },
        },
        llm_result_fields=["status"],
    )
    async def run_round(self, final: bool = False, fresh: bool = False, **_):
        if self._task and not self._task.done():
            return Err(SdkError("已经有一轮在跑了"))
        # 先在花钱之前把配置问题拦下来
        try:
            st = self._effective_settings()
            self._preflight(st)
            _n, _rdir, will_resume = self._plan_round(self._project, bool(final), False)
            if will_resume and not fresh:
                # 人设/模型变了还续跑，会把两种样本混在一起；先停在这里让用户决定
                reason = self._resume_block(_rdir, st)
                if reason:
                    raise RuntimeError(reason)
        except Exception as exc:  # noqa: BLE001
            return Err(SdkError(str(exc)))
        self._log.clear()
        self._run.update(status="running", stage="", progress=1, error="")
        self._push()
        self._task = asyncio.create_task(self._run_round(bool(final), bool(fresh)))
        return Ok({"status": "started", "final": bool(final), "fresh": bool(fresh)})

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
        running = bool(self._task and not self._task.done())
        if not running and not (self._proc and self._proc.returncode is None):
            return Ok({"status": "idle"})
        self._cancel = True
        self._kill(self._proc)
        if running:
            self._task.cancel()  # type: ignore[union-attr]
        self._run.update(status="cancelled", error="已取消（已出的样本保留，下次接着跑）")
        self._push()
        return Ok({"status": "cancelled"})

    @ui.action(label=tr("actions.poll.label", default="刷新状态"), group="run", order=30, refresh_context=True)
    @plugin_entry(
        id="poll",
        name=tr("entries.poll.name", default="刷新状态"),
        description=tr("entries.poll.description", default="读取当前进度与最新分数。"),
        # 返回的是整份快照，进度藏在 run 下面；以前声明 status/progress 两个字段，
        # 在返回值里根本对不上（一致性与可用性都说不通）。
        llm_result_fields=["run"],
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

    # -------------------------------------------------------- 真人盲测（human_check）
    # 上游 human_check.py 的 make/serve/score 三段。这里只接 make + 粘贴答案 + score：
    # 页面在 post 为空时会给出「下载结果文件 / 复制结果」，不需要起本地 HTTP 服务，
    # 也就不会有一个阻塞 120 分钟的进程挂在面板里。
    def _resolve_round(self, name: str) -> Path | None:
        """面板传进来的轮次名（r3 / 3 / 空=最新）→ 真实目录，别的路径一律不认。"""
        key = str(name or "").strip()
        rounds = {d.name: d for _, d in self._round_dirs()}
        if not key:
            return self._latest_round()
        return rounds.get(key if key.startswith("r") else f"r{key}")

    def _human_check_round(self) -> Path | None:
        """最近一个真出过盲测页的轮次（可能不是最新轮次：只给旧轮出过题）。"""
        for _, d in reversed(self._round_dirs()):
            if (d / "human-check" / "key.json").exists():
                return d
        return None

    def _human_check_summary(self, rdir: Path | None) -> dict:
        if rdir is None:
            return {}
        hd = rdir / "human-check"
        key = self._read_json(hd / "key.json", {}) or {}
        if not key:
            return {}
        res = self._read_json(hd / "result.json", {}) or {}
        pairs = res.get("pairs") or {}
        singles = res.get("singles") or {}
        against = str(key.get("against") or "")
        return {
            "round": rdir.name,
            "against": Path(against).name if against else "",
            "asked": len(key.get("items") or []),
            "has_page": (hd / "check.html").exists(),
            "answered": res.get("answered"),
            "pairs": {
                "new": pairs.get("new"), "old": pairs.get("old"), "same": pairs.get("same"),
                "p": pairs.get("p"), "verdict": pairs.get("verdict") or "",
            } if pairs else {},
            "singles": {
                "pass": singles.get("pass"), "fail": singles.get("fail"),
                "estimated": singles.get("estimated_pass_rate"),
            } if singles else {},
            # 结论按上游原文给出，不在这里改写措辞
            "says": [str(x) for x in (res.get("says") or [])][:6],
            "report": str(hd / "report.md") if (hd / "report.md").exists() else "",
        }

    async def _tool(self, name: str, args: list[str], timeout: float = 180.0) -> tuple[int, str]:
        """跑一个短脚本，不占用一轮的进度条和取消按钮（真人盲测就几秒）。"""
        env = self._child_env(self._effective_settings())
        self._append_log(f"[{time.strftime('%H:%M:%S')}] $ {name} {' '.join(args)}")
        proc = await asyncio.create_subprocess_exec(
            self._python(), str(SCRIPTS / name), *args,
            cwd=str(self._project), env=env,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            self._kill(proc)
            await self._reap(proc)
            return -1, f"{name} 超时（{int(timeout)}s）"
        text = (out or b"").decode("utf-8", "replace")
        for line in text.splitlines()[-80:]:
            if line.strip():
                self._append_log(line)
        self._push()
        return proc.returncode or 0, text

    @ui.action(label=tr("actions.humanCheck.label", default="生成真人盲测页"), group="run", order=50, refresh_context=True)
    @plugin_entry(
        id="human_check",
        name=tr("entries.humanCheck.name", default="生成真人盲测页"),
        description=tr("entries.humanCheck.description", default="按上游 human_check 出一套盲测题：同题两轮对比 + 单条判真。"),
        input_schema={
            "type": "object",
            "properties": {
                "round": {"type": "string", "description": tr("schema.round", default="轮次名（r3 或 3），留空取最新")},
                "again": {"type": "boolean", "description": tr("schema.again", default="已有答案时，把旧的一套归档并重新出题")},
                "pairs": {"type": "integer", "description": tr("schema.pairs", default="对比题数量，缺省 24")},
            },
        },
        llm_result_fields=["html"],
    )
    async def human_check(self, round: str = "", again: bool = False, pairs: int = 0, **_):
        if self._task and not self._task.done():
            return Err(SdkError(tr("errors.busy", default="正在跑一轮，等这一轮结束再做真人盲测")))
        target = self._resolve_round(round)
        if target is None:
            return Err(SdkError(tr("errors.noRound", default="还没有可测的轮次：先跑一轮。")))
        if not (target / "samples.jsonl").exists():
            return Err(SdkError(f"{target.name} 还没有样本，先把这一轮跑完。"))
        # 上游 make 允许同一轮只留一份答案；这里先拦一道，给中文的处置建议
        if not again and (target / "human-check" / "answers.jsonl").exists():
            return Err(SdkError(tr("errors.checkScored", default="这一轮已经有一份答案了：要重出就点「重新出一套」，旧的会归档。")))
        args = ["make", str(target)]
        prev = self._prev_round(target)
        if prev is not None and (prev / "samples.jsonl").exists():
            args += ["--against", str(prev)]
        if int(pairs or 0) > 0:
            args += ["--pairs", str(int(pairs))]
        if again:
            args.append("--again")
        code, out = await self._tool("human_check.py", args)
        html = target / "human-check" / "check.html"
        if code != 0 or not html.exists():
            tail = "\n".join([x for x in out.strip().splitlines() if x.strip()][-3:])
            return Err(SdkError(tail or "生成盲测页失败，见日志"))
        key = self._read_json(target / "human-check" / "key.json", {}) or {}
        items = key.get("items") or []
        n_pair = sum(1 for i in items if isinstance(i, dict) and i.get("kind") == "pair")
        return Ok({
            "round": target.name,
            "against": prev.name if prev is not None and (prev / "samples.jsonl").exists() else "",
            "pairs": n_pair,
            "singles": len(items) - n_pair,
            "html": str(html),
        })

    @ui.action(label=tr("actions.openHumanCheck.label", default="打开盲测页"), group="run", order=51)
    @plugin_entry(
        id="open_human_check",
        name=tr("entries.openHumanCheck.name", default="打开盲测页"),
        description=tr("entries.openHumanCheck.description", default="在浏览器里打开已生成的盲测页（file:// 即可作答）。"),
        llm_result_fields=["path"],
    )
    async def open_human_check(self, **_):
        # 取「最近一个真的出过盲测页」的轮次，而不是最新轮次：可能只给旧轮出过题
        found = self._human_check_round()
        html = found / "human-check" / "check.html" if found else None
        if html is None or not html.exists():
            return Err(SdkError(tr("errors.noCheck", default="还没有生成盲测页：先点「生成真人盲测页」。")))
        path = str(html.resolve())
        # 只允许打开本项目里的页面，别的路径一律不开
        if not path.startswith(str(self._project.resolve())):
            return Err(SdkError("盲测页不在运行目录里，拒绝打开"))
        try:
            if sys.platform.startswith("win"):
                os.startfile(path)  # type: ignore[attr-defined]
            else:
                import subprocess
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", path])
        except Exception as exc:  # noqa: BLE001
            return Err(SdkError(f"打不开盲测页: {exc}"))
        return Ok({"path": path})

    @ui.action(label=tr("actions.scoreHumanCheck.label", default="按答案评分"), group="run", order=52, refresh_context=True)
    @plugin_entry(
        id="score_human_check",
        name=tr("entries.scoreHumanCheck.name", default="按答案评分"),
        description=tr("entries.scoreHumanCheck.description", default="把盲测页给出的结果文件内容粘进来，算出真人对比结论。"),
        input_schema={
            "type": "object",
            "properties": {
                "answers": {"type": "string", "description": tr("schema.answers", default="盲测页「下载结果文件」的内容，或「复制结果」的文本")},
                "round": {"type": "string", "description": tr("schema.round", default="轮次名（r3 或 3），留空取最新")},
            },
        },
        llm_result_fields=["pairs", "singles", "says"],
    )
    async def score_human_check(self, answers: str = "", round: str = "", **_):
        # 留空时优先给「已经出过盲测页」的那一轮评分，而不是最新一轮
        target = self._resolve_round(round) if str(round or "").strip() else (self._human_check_round() or self._latest_round())
        if target is None:
            return Err(SdkError(tr("errors.noRound", default="还没有可测的轮次：先跑一轮。")))
        hd = target / "human-check"
        if not (hd / "key.json").exists():
            return Err(SdkError(tr("errors.noCheck", default="还没有生成盲测页：先点「生成真人盲测页」。")))
        text = (answers or "").strip()
        if not text:
            return Err(SdkError("答案为空：先把盲测页给的结果贴进来"))
        if len(text) > 2_000_000:
            return Err(SdkError("答案文本太大，不像是盲测页给出的结果文件"))
        # 上游 score 用 --answers 读文件（正则抽 JSON、校验 check id），落一个临时文件最稳
        upload = hd / "answers-upload.json"
        upload.write_text(text, encoding="utf-8")
        code, out = await self._tool("human_check.py", ["score", str(target), "--answers", str(upload)])
        if code != 0:
            tail = "\n".join([x for x in out.strip().splitlines() if x.strip()][-3:])
            return Err(SdkError(tail or "评分失败，见日志"))
        summary = self._human_check_summary(target)
        if not summary:
            return Err(SdkError("评分没有产出结果，见日志"))
        return Ok(summary)