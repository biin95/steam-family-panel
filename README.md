# Steam 家庭库推荐面板

本地网页面板：读取你的 Steam 家庭组（Steam Families）共享库，按 Steam 评分 / 分类 / 归属、
以及史低价格来推荐游戏。两个页签：**游戏推荐** 与 **史低好价**。

## 快速开始

```powershell
# 用 bundled python（或任意 Python 3.10+）
python run.py
# → 浏览器打开 http://127.0.0.1:8000
```

首次启动会用 `data/steam_family_test.json`（已从浏览器 `/um/` 网关抓到的家庭库）初始化。
之后点右上角「刷新」即可重新拉取。

## 数据来源

| 数据 | 来源 | 说明 |
|---|---|---|
| 家庭组 + 共享库 | `store.steampowered.com/um/FamilyGroups/*`（同源网关） | 需浏览器登录态；见 `app/family_collect.py` |
| 家庭库 seed | `data/steam_family_test.json` | 已验证：6 成员 / 809 条 / 525 款可玩 |
| 当前价 / 折扣 | Store API `appdetails`（`price_overview`） | 免 key，支持多 appid 批量 |
| 分类/标签/发行日/MC | Store API `appdetails` | 免 key |
| 好评率 | 官方 `appreviews?json=1`（可能 302 需浏览器上下文） | `app/steam_api.fetch_reviews` 自动降级 |
| 成员昵称头像、我的时长 | Steam Web API（key） | `GetPlayerSummaries` / `GetOwnedGames` |
| 历史最低价（史低） | 第三方，IsThereAnyDeal API（`config.json` → `price_sources.itad_api_key`） | 填 key 后生效；没配时「史低」状态为未知 |

## 刷新方式

- 页面右上角「刷新」按钮 → `POST /api/refresh` → 后端后台线程执行，前端轮询 `/api/refresh/status`。
  - 下拉「全部」：家庭库 + 价格 +（限量）元数据
  - 「仅价格」：只重拉 `appdetails.price_overview` + 史低判定
- `config.json` 中 `collector`：
  - `seed`（默认）：从 `data/steam_family_test.json` 读家庭库（离线可用）
  - `playwright`：用 Playwright 持久 profile 在 store 页同源拉取最新 `/um/` 数据
    （`pip install playwright && playwright install chromium`）

## 页面功能

- **游戏推荐**：搜索 / 类型 / 只看未玩过；按推荐分排序（未玩过 → 好评 → 家人共享 → MC）；
  🎲 随机抽一个；每张卡「📋 复制名字」「Steam 搜索」。
- **史低好价**：只显示 `is_lowest==1` 的史低游戏，按 史低 → 好评 → 折扣 排序；
  若当天没有史低 → 空状态「🎈 今天没有史低游戏」+「查看全部打折」；
  若没有打折 → 「🛒 当前没有打折游戏」；史低源没配 → 提示并降级为折扣+评分。
- 复制名字：全站 `navigator.clipboard` + `execCommand` 回退。

## 目录

```
steam-family-panel/
├── run.py                     # 启动
├── server.py                  # 标准库 ThreadingHTTPServer + API
├── config.json
├── app/
│   ├── proto.py               # /um/ protobuf 编解码
│   ├── db.py                  # SQLite schema
│   ├── family_collect.py      # /um/ 采集（playwright）+ seed 解析
│   ├── steam_api.py           # appdetails / appreviews / WebAPI
│   ├── pricing.py             # 史低判定 + ITAD 适配器 + 降级
│   ├── scoring.py             # 推荐分 / 史低排序 / 随机
│   └── refresh.py             # 刷新总控
├── static/  (index.html, app.js, style.css)
├── data/    (steam_family_test.json, library.db, ...)
└── tests/   (test_core.py)
```

## 已知限制

- `/um/` 网关只能从 store.steampowered.com 同源上下文发起（Playwright 页面上下文）。
- `appreviews` 接口在某些 IP 会被 302 拦；代码会自动降级（仅用 Metacritic / 推荐数）。
- 史低依赖第三方历史低价；未配置 ITAD key 时史低显示"未知"，不影响折扣展示。

---

## v1.1 变更（P0/P1/P2 修复）

- **封面**：`header_image` 空时兜底 `https://cdn.steamstatic.com/steam/apps/{appid}/header.jpg`；
  `apps` 表新增 `capsule_filename` / `img_icon_hash` 列（`db.migrate()` 自动补列），
  二级兜底 `https://shared.st.dl.eccdnx.com/store_item_assets/steam/apps/{appid}/{capsule_filename}`。
- **评分降级**：`reviews` 为空时显示 `recommendations_total` / `metacritic`。
- **刷新不挂死**：`http_json` 默认 8s 单次；`fetch_price_overview` 90s 预算 + 连续 2 次失败即返回；
  `/api/refresh/status` 带 `progress{stage,detail,done,total}`，前端轮询显示进度。
- **新增 `GET /api/diag`**：store / webapi / cdn 三连自检（5s 超时）。
- **新增 `api_mode: "browser"`**：用 Playwright 页面上下文同源 fetch appdetails / appreviews
  （`app/browser_net.py`）；`collector: playwright` 则家庭库也走浏览器。
- `config.json`: `meta_limit` 0（全量）、`api_mode` 默认 `urllib`。

## v1.2 备注

- 本机已把 Playwright Chromium 解压到 `data/ms-playwright/chromium-1259`（从 npmmirror 镜像下载的 chrome-for-testing）。
  换机器时可重新执行 `python -m playwright install chromium`，或把该目录拷过去。
- `config.json`: `api_mode = "browser"` —— 价格/元数据走 Playwright 页面同源 fetch（本机 urllib 直连 store 超时，但浏览器通道正常）。
- 已拿到：457/525 款在打折（price_overview），272/525 款有 genres/metacritic/recommendations（其余 appdetails 返回 success:false）。
- 好评率（appreviews）在浏览器里返回 HTML，不是 JSON，暂未抓；评分先用 `metacritic` / `recommendations_total` 降级展示。

## v1.3 全站史低好价（与家庭库解耦）

- 新增 `global_deals` 表 + `app/deals_global.py`：解析 Steam 官方 specials 搜索 `results_html`
  - 一次拿：appid / name / capsule_image / discount% / 现价 / **Steam 好评率(总+近期)** / 评测数 / 评级文案
  - Steam 好评率来自 `data-tooltip-html`（如：此游戏的 128,838 篇用户评测中有 95% 为好评）
  - 不用 MC，不用 appdetails，不用 appreviews
- 新接口：`GET /api/global_deals?limit&q&min_ratio&discount_min&sort=score|rating|discount&only_family`
  - 返回 `counts{fetched,lowest,in_family}`、`total_global`、`updated_at`、`pages`
- 刷新：`scope=deals_global`（默认 20 页 × 100 条 ≈ 1980 条，browser 通道约 7 秒）
  - `config.json`: `global_deals_pages` / `global_deals_page_size`
- 前端「🔥 史低好价」页重做：默认**全站**打折，不再绑定家庭库；筛选 好评率/折扣/排序/只看我家库；
  每条显示 Steam 好评率、折扣、封面、📋 复制名字
- 史低徽章 `is_lowest` 仍需第三方历史价（ITAD key），当前为 -1 未知 → 页面提示按 Steam 好评率排序

## v1.4 修复（家庭库评分 / 库外筛选 / 史低标记）

- **家庭库评分**：`_all_apps` 自动用 `global_deals` 的 Steam 好评率补足（254 款）；
  `refresh_family_reviews` 用 Playwright 打开商店 app 页解析 `data-tooltip-html` 抓好评率（补 258 款）
  → 515/525 有 Steam 好评率；评分公式 `review_ratio` 优先 `total_positive_ratio` / `review_count`
  - refresh scope `family_reviews`；刷新下拉加「家庭库评分」
- **史低页「库里没有」筛选**：`/api/global_deals` 新增 `family_mode=all|yes|no`
  （no=只看库里没有，当前 1726）；前端下拉「库状态：全部/只看我家库/只看库里没有」
- **史低标记**：卡片 `is_lowest` 徽章：1=🔥史低 / 0=非史低 / -1=史低未知；
  有 `lowest_price` 时显示「史低 ¥xx」；summary 加 我家库/库里没有 计数
- `reviews` 表新增 total_positive_ratio / recent_positive_ratio / review_count / review_label（migrate 自动补列）

## v1.5 ITAD 史低上线

- `config.json → price_sources.itad_api_key` 已填有效 key
- `ItadSource` 改用 ITAD 官方 v2 端点（POST）：
  `/lookup/id/shop/61/v1`（Steam appid → ITAD game id，批量 200）
  `/games/historylow/v1`（批量 200 拿历史最低 low.price）
- `refresh_global_deals` 现在在拉完全站折扣后批量查 ITAD：填 `lowest_price`，
  `current_price <= lowest_price` → `is_lowest=1`；否则 0（不再有 -1 未知）
- 本轮结果：1960 条全站折扣，有 lowest_price 1919 条，**is_lowest=1 19 条**（🔥 史低）
- 页面：`is_lowest=1` 卡片显示「🔥 史低」+「史低 ¥xx」；其他不显示史低徽章

## v1.6 刷新按钮收敛 / 回到顶部 / 桌面快捷方式

- **刷新只在史低页**：顶栏的刷新下拉已移除；「🔥 史低好价」工具栏右侧只有「⟳ 刷新史低」按钮（固定 scope=deals_global，全站刷）
- **回到顶部**：`#back-to-top` 浮动按钮，`window.scrollY > window.innerHeight` 才显示，点击平滑滚回顶部
- **桌面快捷方式（方案 A）**：
  - `start_panel.vbs`：wscript 静默启动 `run.py --no-browser --port 8000` 后自动打开 http://127.0.0.1:8000
  - `create_shortcut.ps1`：桌面生成 `Steam Family Panel.lnk`（目标 wscript.exe start_panel.vbs）
  - `run.py` 增加端口检测：8000 已在监听 → 只打开浏览器，不重复起服务
- 已执行 create_shortcut.ps1，桌面出现 Steam Family Panel.lnk；cscript 启动验证 8000 返回 200

## v1.7 Steam 登录态兼容（登录入口 + 状态 + 未登录兜底）

- 新增 `app/steam_session.py`
  - `check_login(cfg)`：BrowserNet 打开 store 主页看 `document.cookie` 是否有 `steamLoginSecure`
  - `start_login(cfg)`：后台线程打开 store 登录页，用户登录后自动检测 cookie 并结束（最多等 5 分钟）
- 新端点：
  - `GET /api/steam_session[?check=1]` → logged_in / checked_at / state / check
  - `POST /api/steam_login` → 启动登录流程
  - `GET /api/steam_login/status` → busy / logged_in / message
  - `GET /api/status` 增加 `steam_login{status,checked_at,collector}`
- `config.json`: `collector: "auto"` — 有登录态用 Playwright 拉实时家庭库，未登录自动回退 seed 快照
- `refresh_family(playwright)` 未登录 → 抛 `not_logged_in: Steam 登录已失效，请点「登录 Steam」`
- 前端「🎯 游戏推荐」工具栏：`Steam 登录：未知/已登录/未登录` + `🔐 登录 Steam` 按钮 + `⟳ 刷新家庭库` 按钮
- 全站史低页不受登录态影响（公开接口）

已验证：`/api/steam_session?check=1` 返回 logged_in=false（当前 profile 未登录）并写 meta `steam_login=0`；
`/api/refresh scope=family` 在 collector=auto/未登录时回退 seed 快照成功（9s）

## v1.8 登录窗被关闭后的 busy 卡死修复

- 现象：点「登录 Steam」弹出 Chromium 后手动关闭窗口，再点会提示「已有登录窗口」，因为 `_LOGIN.busy` 一直为 True（worker 还在 300 秒循环）
- 修复：`steam_session._login_worker` 每轮先 `page.is_closed()`；`page.evaluate` 抛异常（窗口被关）也立即 break
  → `_LOGIN.busy=False`，message="登录窗口已关闭，请重新点「登录 Steam」"
- 已重启 8000/8123 服务清掉当前卡住的 busy（`/api/steam_login/status` busy:false）
- 前端 toast 文案更新：提示找弹出的 Chromium 窗口；窗口关掉后自动恢复

## v1.9 登录态检测修复（HttpOnly cookie）

- Bug：`steamLoginSecure` 是 **HttpOnly** cookie，`document.cookie.includes(...)` 永远 false → 登录成功也检测不到、worker 卡 busy
- 修复三处改用 Playwright `context.cookies()` 读取：
  - `app/steam_session.py` `check_login`
  - `app/steam_session.py` `_login_worker` 循环
  - `app/family_collect.py` `collect_with_playwright` 的登录检测
- 清掉残留 Chromium（旧登录窗占着 profile），重启 8000 服务
- 实测：`/api/steam_session?check=1` → logged_in:true（steam_login=1）；`/api/refresh scope=family` 通过 Playwright 6s 成功（6 成员/809/525）

## 仓库与私密信息

- `config.json` 已被 `.gitignore` 忽略；首次克隆后：`copy config.example.json config.json`，填入自己的
  `steamid` / `steam_api_key` / `price_sources.itad_api_key`
- `data/` 整体被 gitignore（library.db、steam_family_test.json、members_profile.json、browser_profile、ms-playwright）
  — 这些含个人 SteamID、家庭组成员、登录 cookie、缓存数据，不进仓库
- 仓库内不含任何 API key、SteamID、家庭组名单等私密信息

## 一键启动（Windows）

- **`start_panel.bat`**：双击即可（自动找 .venv / py / python → 运行 run.py 并打开 http://127.0.0.1:8000）
- **`start_panel.vbs`**：静默版（wscript 运行，不弹黑窗）
- **`create_shortcut.ps1`**：在本机桌面生成 `Steam Family Panel.lnk` → 指向 start_panel.vbs（右键 PowerShell 运行：
  `powershell -ExecutionPolicy Bypass -File create_shortcut.ps1`）
- 前提：已 `pip install -r requirements.txt`，并已 `python -m playwright install chromium`
