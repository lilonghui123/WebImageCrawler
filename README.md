# Web 图片爬虫管理器 V2.0 专业增强版

Windows 10/11 桌面端网页图片采集与图片资产管理软件。基于 Python + PySide6 构建，集成 Playwright 动态渲染、OpenCV 视觉识别、SQLite 数据层与多线程下载队列；所有采集、识别、下载均为真实执行，界面中不存在演示用假按钮。

> V2.0 在 V1.0 的同一个项目与同一个数据库上升级，保留原有功能，并自动迁移 V1 数据（任务、图片、设置）。

![数据总览](screenshots/page_0.png)

## 一、V2.0 功能

### 1. 智能网页采集

- 静态 HTML 与 JavaScript 动态渲染两种模式，Playwright Chromium 真实浏览器渲染
- 懒加载滚动、无限滚动（高度稳定自动停止）、自动翻页（`rel=next` 或自定义选择器）
- 多层链接采集、同域名限制、页数与深度上限
- 批量 URL 导入、网站规则保存与一键复用
- 自动网页结构分析：判定静态/动态、图片属性、脚本注入、iframe、下一页线索
- 广告图与无效资源过滤，采集来源逐张记录
- robots.txt 校验；不绕过验证码、登录或身份验证

### 2. AI 图片智能识别

- 本地规则分类：人物 / 动物 / 风景 / 建筑 / 商品 / 插画 / 其他
- OpenCV Haar 人脸、肤色占比、边缘密度、饱和度、SVG 等特征联合判定
- 可选远程视觉模型（OpenAI 兼容 `/chat/completions` 接口，Base64 传图），自动生成分类、关键词、描述与置信度
- AI 不可用或未配置时自动回退本地规则，不阻塞采集与下载
- 感知哈希（dHash）相似图检测与相同图片去重

### 3. 专业多线程下载

- 多任务并行、可配置线程数、全局令牌桶限速
- HTTP Range 断点续传（服务器支持时）、失败自动重试、指数退避
- 队列管理：暂停 / 继续 / 停止，超过并行上限自动排队
- 文件完整性校验（Pillow 解码验证）、SHA1 与感知哈希双重去重
- 实时速度、进度与失败原因展示
- 软件重启后自动恢复未完成任务

### 4. 图片质量筛选

- 最小/最大宽高、最小/最大文件大小、格式白名单
- 过滤缩略图、低清图、损坏图；高清优先
- 批量下载页与采集页均可自定义条件

### 5. 图片智能管理

- 按网站 / 日期 / 图片类型 / AI 分类自动归档
- 批量重命名（模板）、格式转换（JPEG/PNG/WEBP/BMP）、压缩（质量与最长边）
- 批量导出、收藏夹、标签管理、分类与关键词检索
- 图片资源库缩略图预览、收藏与标签筛选

### 6. 高级网络

- HTTP / HTTPS、HTTP 代理、SOCKS5 代理（含用户名密码）
- 自定义 User-Agent、Cookie、请求超时、请求频率与间隔
- 网络连接测试、出口 IP 查询、下载测速
- 代理同时作用于 requests 与 Playwright 渲染

### 7. 自动化工作流

- 可视化流程：网页分析 → 图片提取 → 图片筛选 → 图片去重 → AI 分类 → 批量下载 → 自动归档
- 支持手动执行与定时执行（每 30 分钟 / 1 小时 / 6 小时 / 每天指定时间）
- 流程日志、执行状态、启用/停用、编辑与删除

### 8. 数据统计中心

- 累计采集网页、发现图片、下载图片、今日采集/下载、实时速度、运行任务、磁盘占用
- 近 7 日采集与下载趋势、图片格式占比、分类占比、下载成功率
- 每日统计持久化，V1 历史数据自动回填

### 9. 十页专业深色 UI

数据总览、网页采集、智能图片识别、图片资源库、批量下载、下载任务、网站规则库、自动化任务、网络代理、系统设置；另有内置浏览器、批量管理、历史记录、关于四个辅助页。深色科技风、蓝色主色、卡片式布局，支持深色 / 浅色 / 跟随系统即时切换。

## 二、安装与运行

### 安装版（推荐）

双击 `WebImageCrawler_Setup_v2.0.0.exe`。默认安装到 `D:\Web图片爬虫管理器`（无 D 盘时安装到用户目录），自动创建开始菜单与桌面快捷方式，自带 Playwright Chromium 内核，无需额外安装浏览器。

### 便携版

解压 `WebImageCrawler_Portable_v2.0.0.zip`，双击 `WebImageCrawler.exe`。便携版同样内置 Chromium 内核。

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
| 浏览器数据 | `%APPDATA%\WebImageCrawler\webengine\` |
| 默认下载目录 | `D:\网页爬虫图片\Downloads`（可在设置中修改） |

V1.0 用户首次启动 V2.0 时，数据库自动迁移到 schema v2：补充任务类型、规则、工作流、AI 字段、收藏与标签，按历史数据回填每日统计，原有任务与图片不丢失。系统设置页提供「备份数据库」。

## 四、项目结构

```
src/main.py                     程序入口（含 --render-test 打包自检）
src/webcrawler/
  config.py                     配置默认值与读写
  db.py                         SQLite 数据层、schema 迁移、统计
  crawler/fetcher.py            请求、限速、robots、Playwright 渲染
  crawler/parser.py             网页结构分析、图片与链接提取
  crawler/spider.py             采集调度、分页、深度、规则
  crawler/downloader.py         并发下载、限速、断点续传、校验
  services/analysis.py          哈希、质量检测、分类、相似、转换压缩
  services/task_worker.py       单任务采集/下载工作线程
  services/task_manager.py      任务队列、并行上限、异常恢复
  services/workflow.py          自动化工作流与定时调度
  services/network.py           代理测试、出口 IP、测速
  services/updater.py           GitHub 版本检查
  ui/                           主窗口、主题、图表、各功能页面
tests/                          数据层、引擎、UI、端到端测试与截图脚本
installer/                      Inno Setup 安装脚本
versions/                       按版本归档的交付目录
```

## 五、构建与测试

```powershell
# 测试
python tests\test_db_v2.py
python tests\test_analysis.py
python tests\test_crawler_v2.py
python tests\test_downloader_v2.py
python tests\test_v2_ui.py
python tests\e2e_ui.py

# 打包（需先准备 build_assets\browsers 下的 Chromium 无头内核）
python tools\make_icon.py
python -m PyInstaller build.spec --noconfirm --clean
# 安装包
& "C:\Users\Administrator\AppData\Local\Programs\Inno Setup 6\ISCC.exe" installer\installer.iss
```

## 六、使用边界

- 仅采集用户有权访问和使用的公开图片；遵守目标网站 robots.txt、服务条款与版权要求。
- 不绕过验证码、登录、付费墙或其他身份验证机制。
- 请合理设置并发、请求间隔与限速，避免对目标站点造成压力。
- 远程 AI 识别会将图片发送到用户自行配置的接口；未启用时全部在本地处理。

## 七、版本

- V1.0.0：九页界面、基础采集与下载、内置浏览器、深色 UI
- V1.1：浅色主题与即时切换（并入 V2.0）
- V2.0.0：智能采集、AI 识别、专业下载、质量筛选、图片管理、自动化、统计、十页 UI、V1 数据迁移
