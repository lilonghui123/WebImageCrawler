# Web 图片爬虫管理器 V1.0

Windows 10/11 桌面端网页图片批量采集工具。Python + PySide6 深色界面，真实抓取、真实并发下载、真实去重，内置 QtWebEngine 浏览器，可直接提取 JS 渲染后的图片。

> 安装包与便携版见 [Releases](https://github.com/lilonghui123/WebImageCrawler/releases)。

![首页](screenshots/page_0.png)

![内置浏览器](screenshots/page_2.png)

## 功能概览

- **首页**：输入网址一键采集，实时进度、速度、日志与最近任务。
- **网页采集**：多网址批量、深度抓取、自动翻页、同域名限制、robots 校验、格式/尺寸/大小/关键词过滤。
- **内置浏览器**（QtWebEngine）：浏览任意网页，等页面渲染完成后一键「提取图片 / 提取并下载」，专治 JS 动态加载、懒加载图库。
- **图片浏览**：缩略图网格、任务/状态/格式筛选、搜索、勾选批量下载、高清预览。
- **下载任务**：并发下载、断点续传（HTTP Range）、失败重试、暂停/继续/停止/删除、速度统计。
- **图片管理**：批量重命名（模板）、移动、导出、打包 ZIP、内容去重、删除。
- **历史记录**：每次采集结果留档，可重新采集。
- **爬虫设置**：并发、超时、重试、UA、代理、Cookie、间隔限速、分类目录、过滤规则等。

## 运行环境

- Windows 10 / 11（64 位）
- 免安装版无需 Python；源码运行需 Python 3.11+（开发环境 3.13）

## 使用方式

1. **安装版**：双击 `Web图片爬虫管理器_安装版_v1.0.0.exe`，默认安装到 `D:\Web图片爬虫管理器`（无 D 盘则装到用户目录），自动创建开始菜单与桌面快捷方式。
2. **便携版**：解压 `Web图片爬虫管理器_便携版_v1.0.0.zip`，双击 `WebImageCrawler.exe` 即可，不写注册表（配置仍保存在 `%APPDATA%`）。

### 快速上手

1. 首页粘贴图库网址 → 选择保存目录 → 「开始采集」。
2. 若目标站图片由 JS 动态加载、普通抓取抓不到：切到「内置浏览器」，地址栏访问该页，滚动加载后点「提取并下载」。
3. 采集结果在「图片浏览」中勾选下载，或在「下载任务」查看进度。
4. 下载完成的文件按格式分类保存在下载目录（可在设置中改为按站点/日期分类）。

## 数据位置

- 配置：`%APPDATA%\WebImageCrawler\config.json`
- 数据库：`%APPDATA%\WebImageCrawler\crawler.db`
- 日志：`%APPDATA%\WebImageCrawler\logs\app.log`
- 浏览器缓存：`%APPDATA%\WebImageCrawler\webengine\`

## 源码运行

```powershell
pip install -r requirements.txt
python src\main.py
```

## 打包

```powershell
python tools\make_icon.py
python -m PyInstaller build.spec --noconfirm --clean
# 安装包（需 Inno Setup 6）
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" installer\installer.iss
```

## 测试

```powershell
python tests\make_site.py          # 生成本地测试站点
python tests\test_engine.py        # 解析 + 抓取 + 下载
python tests\test_taskmanager.py   # 任务调度
python tests\test_browser.py       # 内置浏览器提取 + 自动下载
python tests\e2e_ui.py             # 界面端到端
```

## 说明与免责

- 仅用于采集您有权访问、且允许下载的公开图片；请遵守目标站点 `robots.txt`、服务条款与版权规定。
- 请合理设置并发与请求间隔，避免对目标站点造成压力。
- 本软件不提供任何绕过登录、付费墙或反爬机制的能力。
