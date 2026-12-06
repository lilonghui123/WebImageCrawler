# Web 图片爬虫管理器 V3.1.0 旗舰版

**English Overview** — Web Image Crawler Manager V3.1.0 is a Windows 10/11 desktop application for real webpage image extraction and local image asset management. It combines Python + PySide6, Playwright rendering, an embedded Microsoft Edge WebView2 browser center, OpenCV analysis, SQLite storage and multi-threaded downloads. Every extraction, classification and download is real; there are no mock buttons or demo data. The UI follows the Windows light/dark theme and keeps the previous version's bilingual documentation. All V1/V2/V3 data is migrated automatically.

**中文简介** — Windows 10/11 桌面端网页图片采集与图片资产管理软件。V3.1.0 在 V3.0 同一项目、同一数据库上升级，新增完整的 Microsoft Edge WebView2 浏览器中心，保留原有全部功能，并自动迁移旧任务、图片、设置、规则与统计。

Windows 10/11 桌面端网页图片采集与图片资产管理软件。基于 Python + PySide6 构建，集成 Playwright 动态渲染、Microsoft Edge WebView2 浏览器中心、OpenCV 视觉分析、SQLite 数据层与多线程下载队列。所有采集、识别、下载均为真实执行，界面中不存在演示用假按钮或模拟数据。

> V3.1.0 在 V1/V2/V3.0 的同一项目、同一数据库上升级，保留全部旧功能，并自动迁移旧数据（任务、图片、设置、规则、统计）。

![首页仪表盘](screenshots/page_0.png)

## 一、V3.1.0 核心功能

### 1. AI 网页结构识别（高清图片识别）

- 识别原图地址、缩略图地址、`srcset` 最大候选、懒加载属性、CSS 背景图、`og:image` 与链接型图片
- 自动去 WordPress 尺寸后缀、`/thumb/` 目录与缩略词，优先还原原图
- 网页结构报告：原图数、缩略图数、背景图数、格式分布、静态/动态、懒加载/无限滚动/分页线索与采集建议
- 可在分析结果中直接创建采集任务，跳转下载管理器

![高清图片识别](screenshots/page_2.png)

### 2. AI 图片中心

- 本地规则分类：人物 / 动物 / 风景 / 建筑 / 商品 / 插画 / 其他
- OpenCV 人脸、肤色、边缘密度、饱和度、SVG 等特征联合判定；可选 OpenAI 兼容视觉接口
- 质量评分：分辨率、Laplacian 清晰度、曝光对比与文件体积综合评分；标记模糊图与高清图
- 视觉向量索引：HSV、饱和度、明度与灰度纹理共 112 维，本地计算，不上传图片
- 文字搜图：文件名 / URL / AI 关键词 / 描述 / 分类 / 标签 + 颜色与纹理向量混合排序
- 感知哈希（dHash）相似图分组、重复图片清理

![AI 图片中心](screenshots/page_3.png)

### 3. 独立图片搜索中心

- 关键词、分类、格式、来源域名、标签、最小宽度、最低质量、仅高清多条件组合
- 按相关度 / 质量 / 大小 / 最新排序，36 张一页的分页结果
- 六列卡片网格、双击大图预览、对搜索结果补下载

![图片搜索](screenshots/page_4.png)

### 4. 专业图片资源库

- 网格视图、瀑布流视图、表格视图三种浏览方式；瀑布流滚动到底自动加载更多
- 分类、收藏、标签筛选，文件名 / 关键词 / 描述搜索
- 批量收藏、标签、重命名、格式转换、压缩、导出、删除
- 重复图片分组清理：每组保留最早一张，只删除下载目录内文件与数据库记录

![瀑布流](screenshots/page_5_waterfall.png)

### 5. 高清采集

- 原图优先、缩略图自动回退；原图 404 时继续尝试缩略图并记录最终地址
- `srcset` 选择最大候选、懒加载属性与父级原图链接
- 仅下载高清模式：短边小于 1080 的图片跳过
- 下载完成后真实解码，记录宽高、格式、体积、质量分与 SHA1

### 6. 可视化拖拽工作流

- 九类节点：网页输入、网页分析、图片提取、高清识别、图片筛选、AI 分类、图片去重、下载任务、自动归档
- 节点拖动、端口连线、双击改参数、Delete 删除；工作流保存 / 加载 JSON / 清空
- 真实线性执行：抓取分析 → 提取 → 高清筛选 → 格式/尺寸过滤 → 本地分类 → URL+尺寸去重 → 并发下载 → 按分类/格式归档
- 支持暂停、停止、日志与进度；默认蛇形布局，连线不穿过节点

![自动化工作流](screenshots/page_7.png)

### 7. Edge 浏览器中心（Microsoft Edge WebView2）

- 入口位于**左侧导航底部的「内置 Edge 浏览器」**，不占用顶部工具栏
- 采用官方 Microsoft Edge WebView2（Chromium）SDK，支持 HTML5 / CSS3 / JavaScript / HTTPS / Cookie / Session / 缓存 / 本地存储 / 动态网页 / 文件下载 / 弹窗
- 完整浏览器操作：多标签页、新建/关闭/切换/拖动排序、标签右键菜单、关闭其他标签、恢复最近关闭、后退/前进/刷新/主页/地址栏/Bing 搜索/收藏/下载/设置/全屏
- 独立浏览器配置文件：Cookie、登录态、历史、收藏、缓存、网站权限与下载记录；支持默认/多配置文件、新建/删除、清理浏览数据、隐私会话
- 与爬虫深度集成：一键采集当前网页图片、自动识别原图/懒加载/动态加载、显示缩略图并勾选、发送到图片下载管理器；右键菜单支持采集整页、下载当前图片、下载全部、查看地址/信息、发送到图片资源库
- 内置下载中心：文件名、大小、进度、速度、暂停/继续、取消、打开目录、下载记录与自动归档
- 支持 Evergreen Runtime 自动检测与官方安装引导，也支持通过 `webview2_fixed_runtime` 配置固定版本 Runtime 离线部署
- 浏览器与爬虫通过本机标准输入输出 JSON 事件通信；不导出、不记录密码或 Cookie 明文；采集仅使用用户当前授权会话
- 不使用 QtWebEngine 冒充 Edge，也不把 WebView2 Runtime 宣称为完整独立 Edge 应用

![Edge 浏览器中心](screenshots/page_12.png)

### 8. 网络监控

- 真实请求计数、活动连接、失败请求、累计流量与平均速度
- 最近请求事件表（时间、类型、状态、地址、耗时、字节）
- HTTP / HTTPS / SOCKS5 代理，UA、Cookie、超时、请求频率与间隔；连通性测试、出口 IP、下载测速

### 9. 数据统计中心

- 八个核心指标：网站、网页、发现、高清、下载、重复、成功率、总体积
- 30 日发现 / 下载 / 高清趋势，格式与分类环图，来源站点排行
- 全部来自本地 SQLite 与每日统计，不使用随机模拟数据

![数据统计](screenshots/page_10.png)

### 10. 十二页深色 UI

首页仪表盘、智能网页采集、高清图片识别、AI 图片中心、图片搜索、图片资源库、下载管理器、自动化工作流、网站规则管理、网络监控、数据统计、系统设置；另有内置 Edge 浏览器、批量下载、批量管理、历史记录、关于五个辅助页。支持深色 / 浅色 / 跟随系统即时切换。

### 11. 插件接口

`plugins/` 目录下的 Python 文件会在启动时加载；实现 `on_startup(app)`、`on_task_started(task)`、`on_task_finished(task)`、`on_image_downloaded(row)` 等函数即可扩展。插件异常被隔离，不影响主程序。

### 12. 数据兼容与迁移

- `SCHEMA_VERSION=3`，旧库启动自动迁移，失败不破坏原库
- 新增原图、缩略图、域名、质量分、模糊分、高清标记、向量、采集时间等字段
- 历史数据回填：采集时间、域名、高清判定
- 独立迁移工具 `tools/migrate_db.py`，迁移前自动备份 `*.backup-v3-时间戳`

## 二、安装与运行

### 安装版（推荐）

双击 `WebImageCrawler_Setup_v3.1.0.exe`。默认安装到 `D:\Web图片爬虫管理器`（无 D 盘时安装到用户目录），自动创建开始菜单与桌面快捷方式，自带 Playwright Chromium 内核。

Edge 浏览器中心使用系统 Microsoft Edge WebView2 Runtime（Windows 11 自带）。缺失时宿主会给出微软官方安装入口；离线部署可配置固定版本 Runtime 目录。

### 便携版

解压 `WebImageCrawler_Portable_v3.1.0.zip`，双击 `WebImageCrawler.exe`，不写注册表。

### 源码运行

```powershell
python -m pip install -r requirements.txt
python -m playwright install chromium
python src\main.py
```

要求 Python 3.11+（开发环境 3.13）。

## 三、数据与配置

| 内容 | 路径 |
| --- | --- |
| 配置 | `%APPDATA%\WebImageCrawler\config.json` |
| 数据库 | `%APPDATA%\WebImageCrawler\crawler.db` |
| 日志 | `%APPDATA%\WebImageCrawler\logs\app.log` |
| WebView2 | `%APPDATA%\WebImageCrawler\webview2\` |

V1/V2 用户无需手动操作，首次启动 V3 自动升级数据库。需要单独迁移时：

```powershell
python tools\migrate_db.py --db "%APPDATA%\WebImageCrawler\crawler.db"
```

## 四、开发与测试

```powershell
python -m compileall -q src
python tests\test_v3.py
python tests\test_db_v2.py
python tests\test_crawler_v2.py
python tests\test_analysis.py
python tests\test_v2_ui.py
```

测试与发布说明见 `docs/V3.1.0_测试报告.md`。

## 五、使用边界

- 仅用于学习研究与有权使用的图片采集；请遵守目标网站服务条款、robots.txt 与版权要求
- 不绕过验证码、登录或付费墙；不采集隐私数据
- 远程 AI 识别会把图片发送到用户自行配置的接口，启用前请确认合规
