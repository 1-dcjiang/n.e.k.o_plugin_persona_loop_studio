"""给编排逻辑做单元测试用的极简宿主桩。

真实宿主会提供 `plugin.sdk.plugin`（`neko_plugin` / `lifecycle` / `ui` / `Ok` / `Err` …）。
这里只做一个最小替身，让 `persona_loop_studio/__init__.py` 能被导入、被直接调用，
不联网、不启动宿主动作、不写用户的真实数据目录。
"""

from __future__ import annotations

import importlib
import os
import sys
import types
from pathlib import Path


class NullLogger:
    """吞掉所有日志调用。

    真实宿主的 logger 是懒加载的：第一次 `.debug()` 才会去建
    `~/.local/share/N.E.K.O/...` 这类目录。CI 有「测试不许写真实数据目录」的守卫，
    所以测试里把它换成这个。
    """

    def debug(self, *_args, **_kwargs) -> None:
        pass

    info = warning = error = exception = critical = debug

    def bind(self, **_kwargs) -> "NullLogger":
        return self


def silence_logger(plugin) -> None:
    plugin.logger = NullLogger()
    if hasattr(plugin, "sdk_logger"):
        plugin.sdk_logger = plugin.logger


def install_host_stub() -> None:
    if "plugin.sdk.plugin" in sys.modules:
        return
    try:
        # 真实宿主在场（CI 会把 N.E.K.O 源码放进 sys.path）时不要插手：
        # 装了桩反而会把「插件跑在真宿主里」这件事测没了。
        importlib.import_module("plugin.sdk.plugin")
        return
    except Exception:
        pass

    plugin_pkg = types.ModuleType("plugin")
    plugin_pkg.__path__ = []  # type: ignore[attr-defined]
    sdk_pkg = types.ModuleType("plugin.sdk")
    sdk_pkg.__path__ = []  # type: ignore[attr-defined]
    mod = types.ModuleType("plugin.sdk.plugin")

    class SdkError(Exception):
        pass

    class Ok:
        def __init__(self, value=None):
            self.value = value

        def __repr__(self) -> str:
            return f"Ok({self.value!r})"

    class Err(Ok):
        def __repr__(self) -> str:
            return f"Err({self.value!r})"

    def passthrough(*_args, **_kwargs):
        def deco(fn):
            return fn

        return deco

    class _UI:
        context = staticmethod(passthrough)
        action = staticmethod(passthrough)

    class NekoPluginBase:
        def __init__(self, ctx=None):
            self.ctx = ctx
            self.logger = None
            self.last_status = None

        def data_path(self) -> Path:
            # 测试自己指定数据目录，避免碰真实安装目录
            path = Path(os.environ["PLS_TEST_DATA"])
            path.mkdir(parents=True, exist_ok=True)
            return path

        def report_status(self, payload) -> None:
            self.last_status = payload

    mod.SdkError = SdkError
    mod.Ok = Ok
    mod.Err = Err
    mod.lifecycle = passthrough
    mod.neko_plugin = lambda cls: cls
    mod.plugin_entry = passthrough
    mod.ui = _UI()
    mod.tr = lambda key, default="", **_kw: default or key
    mod.NekoPluginBase = NekoPluginBase

    sys.modules["plugin"] = plugin_pkg
    sys.modules["plugin.sdk"] = sdk_pkg
    sys.modules["plugin.sdk.plugin"] = mod