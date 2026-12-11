# 退出行情独立归档

本目录保存唯一上游 [a-share-top3-data](https://github.com/njedu2023-prog/a-share-top3-data) 的独立采集工具副本。DC30 日常读取上游产生的文件。这个脚本只在上游的 Actions 中调用其既有行情供应商。它不产生排名、下单或结算收益。

## 安装与运行

| DC30 副本 | 上游路径 |
|---|---|
| `dc30_exit_archive.yml` | `.github/workflows/dc30_exit_archive.yml` |
| `dc30_exit_archive.py` | `scripts/dc30_exit_archive.py` |
| `dc30_exit_archive_publish.py` | `scripts/dc30_exit_archive_publish.py` |

首次向上游 main 发布这三个新文件会触发一次 `DC30 independent exit evidence`。也可从上游的 Actions 页面手动运行，选择 main，`asof` 可留空或填回溯的截至日期。系统以北京时间判断收盘后可处理的市场日期，绝不采集未来日期的分钟行情。常规执行安排在周一至周五 18:50，GitHub 的排队可能带来延迟。独立并发组不与上游其他流程互相取消。供应商请求间隔至少 6 秒，单日回执记录的上限为 42 次，工作流超时 25 分钟。遇供应商报错或配额拒绝立即停止，并尽可能保留已有证据。已留档的有效分钟不可被有冲突的修订静默替换。

程序读取 main 已有的日线、限价、证券基础信息和逐日采集状态，核对上游文件日期、行数和重复记录。复用 [已固定版本的 DC30 首板资格逻辑](https://github.com/njedu2023-prog/DC30/blob/72cff92c6153a99ab403efb842ab7cd945ccb4d0/scripts/build_source_rank_panel.py)，从候选 D 和上一交易日的官方快照独立复建全池。没有用盈利榜或晋级榜前十缩小采集范围。资格争议单列，其股票一并请求。源文件不完整时保留未齐状态。12 月 2 日作为首次追溯的最早 D，之前的历史不会自动补拉。

若上游当天日行情已齐，专用归档的计划时间已过，且当天仍缺完整首板池，请先核对该工作流没有活动运行。可用 Connector 向上游 main 新增一次 `ops/dc30-archive-recovery/YYYYMMDD.json`，写入 `signal_date`、原因及原运行 ID（无则为 null），提交标题为 `dc30-archive-recover: YYYYMMDD`。日期使用八位数字。专用工作流在同一并发组内复核请求；已归档的完整首板池和日历直接跳过。归档结束后核对名册、日历以及当日和前一交易日的行情指纹，再通过 DC30 原有出榜入口恢复。仅网页显示延迟时无需补跑归档。

## 分支与证据

程序读取上游 main 中既有的标准文件。采集任务自身的提交限于同一仓库的 [dc30-minute-archive 分支](https://github.com/njedu2023-prog/a-share-top3-data/tree/dc30-minute-archive/data/dc30_exit_archive) 内以下路径。该分支最初从部署时的 main 创建，之后不借此任务移动 main。分支写入使用 GitHub API 非强制快进，仅允许白名单内的普通文件。

| `data/dc30_exit_archive/` 下的位置 | 内容 |
|---|---|
| `calendar/D.json` | 上游供应商 SSE 交易日历。逐自然日列出 D 至 U 的开闭市标记、T 与 U。日期不足或日历冲突时停止，不猜下一个工作日。 |
| `pools/D.json` | D、T、U、全池代码、资格疑点、源主分支 SHA、原始日线文件指纹、规则版本及采集时间。写明是否在 T 竞价前登记。历史补采不能冒充事前冻结。 |
| `sessions/YYYYMMDD/minute/1min/股票代码.csv` | 官方 1 分钟行情，字段与上游原分钟档案一致。包括交易时间、开高低收、量、额。一份文件可供多个信号日复用。 |
| `coverage/D.json` | 各股票、各会话是否取得文件、可核验机会、已知未买、缺失或待跟踪等状态，以及仍缺早期证据的股票。 |
| `budgets/YYYYMMDD.json`、`runs/运行ID-尝试次数.json` | 北京时间自然日的请求计数、运行的源版本、截至日期、错误或扫描状态。 |

收集完整交易时段。U 日自 2026-12-14 起按 10:19 指令核验，首根分钟线结束于 10:20。更早归档批次沿用既有的 13:02 采集起点。当日没有可卖机会时，继续跟踪以后交易日结束于 09:31 起的分钟证据。有缺口时不会用更晚的价格证实更早时点无法卖出。行情采集的 `VERIFIED_OPPORTUNITY` 只用来判断还需向后采多少天。实际收益另按 T 日买入、费用、除权参考价及完整的退出路径计算。

`ARCHIVE_SCANNED` 表示本次扫描执行完毕。读取结果时应继续检查 `coverage/D.json` 及分钟文件，空响应、停牌未核实、预算中止和未来到期都不能算作零收益，也不能仅凭运行绿色状态认定已平仓。若 GitHub 或供应商服务中断，可能留有缺口。夜间错峰与配额上限降低资源争用；共享服务账户的额度或平台故障无法完全隔离。

若 U 日缺分钟、后来某日出现可核验的可卖机会，`still_tracking` 只表示还需继续向未来日期采集的股票，可能为空。此时仍须看 `earlier_unverified` 和 `per_session`；`complete` 保持为假，后续运行继续尝试补回更早交易日的证据，不能按较晚机会认定已成交。
