# 插件开发接口（V3）

把 `*.py` 文件放进程序目录的 `plugins/`，启动时自动加载；插件异常不会影响主程序。

## 最小插件

```python
PLUGIN = {"name": "我的插件", "version": "1.0", "author": "you", "description": "说明"}

def on_startup(app_context):
    # app_context: {"config": Config, "app_version": "3.0.0"}
    pass

def on_task_finished(task_id, summary):
    pass
```

## 可用钩子

- `on_startup(app_context)`：软件启动后调用一次。
- `on_task_finished(task_id, summary)`：采集/下载任务结束时调用。

插件可以读取 `webcrawler.db.db` 的公开方法访问数据；请勿在钩子中做长时间阻塞操作。
