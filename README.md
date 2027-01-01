# DC30

DC30 的产品要求是每个交易日 D 收盘后，对沪深主板非 ST、适用常规 10% 涨跌幅的全部首板，分别输出完整的晋级榜和盈利榜。两榜的股票集合相同，预估净收益为负的股票也有盈利名次。前台按 DC20 的样式和交互展示；[a-share-top3-data](https://github.com/njedu2023-prog/a-share-top3-data) 是每日出榜和结算的唯一行情上游。MX04-S 和 SD01 的原研究权重使用过混合历史，详见[来源与校验](cascade/artifacts/README.md)。

**当前退出规则**　从北京时间 2026 年 12 月 14 日起，凡计划在当日或之后到期的持仓，均在买入后的下一交易日（T+1）10:19 起退出。模拟结算从结束于 10:20 的一分钟线开始。买入条件、每日全池排序和原有冻结记录保持不变。[退出规则与结算口径](docs/trading/exit-time.md)

## 每日研究系统

[打开 DC30 每日首板榜和十个模拟账户](https://njedu2023-prog.github.io/DC30/)。晋级层使用直方图梯度提升分类器与 Platt 校准，自 D 日 2026-12-30 起，盈利榜使用 [MX04-S 三席分工模型](cascade/artifacts/mx04s/manifest.json)。前三依次为稳健席、综合席和大赢家席，名称表示排序侧重。参考分未计入三席分工，以正式名次为准。全池不足三只时直接保留 MX02-C 顺序。2026-12-14 至 12-29 的正式盈利模型为 [SD01](cascade/artifacts/sd01/manifest.json)，切换后仍保留 SD01 同日全池对照。此前名单使用当时冻结的盈利版本。两层均对当天全部合格首板排序。负分照常显示。双榜模型文件已冻结，出榜任务只取数、推理和核算模拟账户。整个系统不连接券商、实盘账户或委托接口。

[运行、核验与口径](docs/cascade-runbook.md) · [权重和训练说明](cascade/artifacts/README.md) · [最新双榜 JSON](docs/data/latest.json) · [影子账本 JSON](docs/data/ledger.json)

## 首板风险管理

[全榜风险](https://njedu2023-prog.github.io/DC30/risk.html) · [模型验证](https://njedu2023-prog.github.io/DC30/risk.html?view=validation) · [方法和复核](risk30/README.md) · [独立研究账本](docs/data/risk/)

在每日出榜和退出研究完成后，独立核对竞价未买、买入日走弱、全池净亏、隔夜再跌、扣费重亏及 MX04-S 三个席位的净亏。只有当晚核对通过才能新增风险预测。达到各项门槛后独立试训，后续验证、研究版切换和回退均限于风险研究账本。提示只供核验，不改变双榜或模拟交易。

当前仓库保留研发原型和历史研究。下列报告的空仓、筛选和交易笔数用于比较交易方案，不表示有些交易日无需出榜。

- [五年逐日全盈利榜与模拟交易收益](reports/20261204/offline-allrank/README.md)可按日期查看每只首板的盈利名次及 10:00、13:01 两种扣费结果。
- [系统设计与 DC20 对照](docs/design/dc30-first-board.md)
- [首板专训回放与 2026-12-04 最终盈利名单](reports/20261204/README.md)
- [研究原型运行说明](research/runbook.md)
- [条件盈利模型 v2 与五年对照](reports/20261204/conditional-v2/README.md)保留了可复算的影子研究版本。历史对照仍按该报告原模型评估。

- [D 日首板盈利排序、五年回放与最近一次冻结名单](reports/20261204/direct-exit/README.md)比较了每天前两名的净收益、空仓和市场环境。

- [尾部风险检验与交易日前冻结名单](reports/20261204/tail-risk/README.md)比较了规避大亏、延迟退出和错过强票的代价。

- [20 个维度的首板盈利排序实测](reports/20261204/rank-research/README.md)列出技术指标对前两名的影响、可核对的换票结果和人工复核名单。

- [技术版盈利排序五年离线实测](reports/20261204/offline-five-year-tech/README.md)包括盈1至盈10、年度账户收益、最大回撤和每日交易记录。

## 开发参考

- [2026-12-05 · DC20 盈1、盈2策略研究记录](docs/research/2026-12-05/README.md)涵盖退出日、亏损延持、资金容量与盈利持续性，附逐笔对照和复核脚本。
- [五年沪深主板涨停的次日表现](docs/research/2026-12-05/mainboard-limit/README.md)包含常规 10% 与特殊限价事件的年度计数、分母及 Excel 核验方法。
- [DC30 首板进二板研发评估](docs/research/2026-12-05/mainboard-limit/dc30-first-board.md)区分晋级率、竞价可买性和次日卖出后的模拟净收益。

这些记录供 DC30 设计和验证时参考。仓库中的研究文档不会改变 DC20 的线上交易规则。
