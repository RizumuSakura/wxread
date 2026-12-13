# 领域词表（GLOSSARY）

按 `docs/agents/domain.md` 的 single-context 约定维护；只收录本仓库代码里真实出现的名词。

| 术语 | 代码位置 | 含义 |
| --- | --- | --- |
| 段 / period | `main.read_periods`、`READ_NUM` | 一次"真实等待 30 秒 + 提交一次 `/book/read`"的循环单位 |
| 真实等待 | `main.wait_interval`、`time.monotonic()` | 用单调时钟量的实际经过秒数，`rt` 上限 30，不足不上报 |
| 快照位置 | `book_context.BookContext.position()` | 进入书籍时读到的 `chapterUid`/`chapterOffset`/小数百分比；每段提交都用它，脚本从不推进 |
| 原始进度 | `book_context.saved_position(progress)` | 从阅读器状态里取出的 `progress` 字段（含 `summary`/`appId`/`updateTime`），用于重建上下文 |
| 上下文 / context | `book_context.load_context()` | `BookContext` 实例：书籍、章节、位置、`ps`/`pc`、`token` |
| synckey | `main.read_periods` | 阅读接口成功响应里的同步键；原始位置不在网页目录时服务端不回它，只记一条警告，时长照常计入 |
| 续期 / renewal | `weread_session.WeReadSession.renew()` | 用 `wr_rt` 刷新 `wr_skey`；失败回滚 Cookie，成功立即落盘 |
| 登录态 / login state | `login_store`、`.state/login.enc` | `{version, cookies, headers}`，AES-GCM（`cloud_crypto`）或本地 Fernet 加密 |
| 云端口令 | `WXREAD_QR_PASSWORD`、`cloud_crypto.password()` | ≥20 位，参与 AES-GCM KDF；不再参与 cache key |
| 二维码 / QR | `actions_login.write_viewer()`、`qr_viewer.html`、`qr.png` | 本次运行的一次性登录二维码；直接内联进运行摘要并发布到 `gh-pages`，不加密、不留附件 |
| 虚拟章节 | `book_context.PROGRESS_URL`、`map_percent_to_chapter()` | 电子墨水屏客户端写入的负 `chapterUid`（如 `-2147473634`），不在网页目录里；按原值回写，只借用目录章节做日志标题 |
| 今晚已读标记 | `.github/workflows/deploy.yml`、`wxread-done-<CST 日期>` | 三条 cron 可能在同一晚各投递一次，缓存标记保证每晚只读一次；手动触发不受限 |
| 阅读器诊断 | `reader_probe.py`、`main.py --describe-reader`、`inputs.debug` | 只读转储阅读器状态与进度接口结构，用来核对「网页不返回位置」这类线上问题 |
| 检查点 / checkpoint | ~~`progress_guard.checkpoint()`~~ | 已移除；现在只有运行结束时的 cache save |
| 书架循环 | ~~`weread_shelf`~~ | 已移除；曾用官方 Skill `/shelf/sync` 循环多本书 |
| 默认书 | `config.DEFAULT_BOOK_ID` = `25615385` | 《被讨厌的勇气》，未配置 `WXREAD_BOOK_URL` 时的目标 |
| 凌晨窗口 | `start_window.window_delay()` | 01:00–05:00 CST 半开区间；窗口前等到目标时刻，白天到达则跳过本次 |
| 交棒点 | `start_window.wake_lead_seconds()`、`WXREAD_WAKE_LEAD_SECONDS` | 前一个 job 提前交出的时刻；定时链路里是 00:30:00（01:00 减 1800 秒） |
| 等待上限 | `start_window.MAX_WAIT_SECONDS` = 300 分钟 | 距离目标超过这个值就跳过本次运行，不空等到天亮 |
| 迟到 | `start_window.wait_for_window()` 的迟到分支 | 已在 01:00–05:00 内到达：立即开始，并在日志里报出迟到分钟数 |
| 跳过 / skip | `start_window.wait_for_window()` → `window_ok=false` | 队列把运行推到白天时放弃这一轮，不算失败，次日重来 |
| 强制运行 | `WXREAD_FORCE_WINDOW`、`inputs.force` | 手动触发时忽略窗口限制立即跑，仅用于验证 |
