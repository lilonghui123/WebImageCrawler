"""示例插件：演示 V3 插件接口，默认只记录日志，不修改任何数据。"""
from __future__ import annotations

PLUGIN = {
    "name": "示例统计插件",
    "version": "1.0",
    "author": "WebImageCrawler",
    "description": "演示 on_startup / on_task_finished 钩子",
}


def on_startup(app_context):
    print(f"[插件] 启动，应用版本 {app_context.get('app_version')}")


def on_task_finished(task_id, summary):
    print(f"[插件] 任务 {task_id} 完成：{summary}")
