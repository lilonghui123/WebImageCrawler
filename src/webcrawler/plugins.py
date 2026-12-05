"""V3 插件接口：从 plugins/ 目录加载模块化插件，失败不影响主程序。

插件模板：
    PLUGIN = {
        "name": "示例插件",
        "version": "1.0",
        "author": "you",
        "description": "说明",
    }
    def on_startup(app_context): ...
    def on_task_finished(task_id, summary): ...
    def on_image_done(image_id, result): ...
"""
from __future__ import annotations

import importlib.util
import traceback
from pathlib import Path
from typing import Any, Dict, List


class PluginManager:
    def __init__(self, plugin_dir: Path, log=None) -> None:
        self.plugin_dir = Path(plugin_dir)
        self.log = log or (lambda msg: None)
        self.plugins: List[Dict[str, Any]] = []

    def load_all(self) -> List[Dict[str, Any]]:
        self.plugins.clear()
        if not self.plugin_dir.exists():
            return []
        for path in sorted(self.plugin_dir.glob("*.py")):
            if path.name.startswith("_"):
                continue
            try:
                spec = importlib.util.spec_from_file_location(f"wic_plugin_{path.stem}", path)
                if not spec or not spec.loader:
                    continue
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                meta = dict(getattr(module, "PLUGIN", {}) or {})
                meta.setdefault("name", path.stem)
                meta.setdefault("version", "1.0")
                meta["module"] = module
                meta["path"] = str(path)
                self.plugins.append(meta)
                self.log(f"已加载插件：{meta['name']} v{meta['version']}")
            except Exception as exc:
                self.log(f"插件加载失败 {path.name}：{exc}")
        return self.plugins

    def emit(self, event: str, *args, **kwargs) -> None:
        hook = f"on_{event}"
        for plugin in self.plugins:
            func = getattr(plugin.get("module"), hook, None)
            if not callable(func):
                continue
            try:
                func(*args, **kwargs)
            except Exception as exc:
                self.log(f"插件 {plugin.get('name')} 的 {hook} 异常：{exc}")
