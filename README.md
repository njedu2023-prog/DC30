# DC30

DC30 在沪深主板非 ST 的常规 10% 首板中，分别计算晋级名次和盈利名次。所有候选都进入两层模型，最终按可买概率与买到后预期净收益的乘积排序。当前为研究原型，不连接券商。

- [系统设计与 DC20 对照](docs/design/dc30-first-board.md)
- [首板专训回放与 2026-12-04 最终盈利名单](reports/20261204/README.md)
- [研究原型运行说明](research/runbook.md)
- [条件盈利模型 v2 与五年对照](reports/20261204/conditional-v2/README.md)保留了可复算的影子研究版本。当前默认模型不变。

- [D 日首板盈利排序、五年回放与最近一次冻结名单](reports/20261204/direct-exit/README.md)比较了每天前两名的净收益、空仓和市场环境。

- [尾部风险检验与交易日前冻结名单](reports/20261204/tail-risk/README.md)比较了规避大亏、延迟退出和错过强票的代价。

## 开发参考

- [2026-12-05 · DC20 盈1、盈2策略研究记录](docs/research/2026-12-05/README.md)涵盖退出日、亏损延持、资金容量与盈利持续性，附逐笔对照和复核脚本。
- [五年沪深主板涨停的次日表现](docs/research/2026-12-05/mainboard-limit/README.md)包含常规 10% 与特殊限价事件的年度计数、分母及 Excel 核验方法。
- [DC30 首板进二板研发评估](docs/research/2026-12-05/mainboard-limit/dc30-first-board.md)区分晋级率、竞价可买性和次日卖出后的模拟净收益。

这些记录供 DC30 设计和验证时参考。仓库中的研究文档不会改变 DC20 的线上交易规则。
