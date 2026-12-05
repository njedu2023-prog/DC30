# 如何复算并跟踪新的交易日

使用项目的 Python 3.12 研究环境及仓库根目录下的 `requirements-research.txt`。日期用八位数字。公开仓库存放代码、统计结果和数据指纹；获授权的行情、训练工件和大体积历史明细留在本地研究目录。所有命令均不连接券商。

## 复算历史风险和组合

```sh
export PYTHONPATH=src
export OPENBLAS_NUM_THREADS=1 LOKY_MAX_CPU_COUNT=1
P='研究结果/DC30尾部风险-20261204'
WORK=$(mktemp -d)
python scripts/risk_peer_features.py
python scripts/risk_downside_model.py train --mode both --out "$WORK" --peer "$P/peer.jsonl.gz"
python scripts/evaluate_tail_veto.py --main "$WORK/risk.jsonl.gz" --core "$WORK/risk-core.jsonl.gz" --out "$WORK/evaluation.json"
python scripts/check_risk_calibration.py --risk "$WORK/risk.jsonl.gz" --out "$WORK/calibration.json"
python scripts/verify_tail_results.py --dir "$WORK" --report "$WORK/evaluation.json" --out "$WORK/verification.json"
python -m unittest discover -s tests -v
```

第一条 Python 命令读取本地按日期冻结的主板触板清单及行业进出记录。模型用 21 个季度向前验证。新的风险对照与原始预测归档均保留股票代码，以便重建风险线、盈利名单和每个信号日的收益前 20% 基准。独立 SQL 实现另外从两套原始预测及交易账本起算。[模型与输出指纹](risk-freeze-manifest.json) · [训练输入和特征清单](risk-audit.json)

## 在 D 收盘后冻结名单

以 2026 年 12 月 4 日为可复算示例。用已独立核对的首板名单、当日触板行情指纹和截至当日的行业区间，重新生成单日同行数据。下列评分命令使用同日已合并基础字段、同行和历史结算统计的特征快照。

```sh
export PYTHONPATH=src
P='研究结果/DC30尾部风险-20261204'
OUT='reports/20261204/tail-risk'
WORK=$(mktemp -d)
python scripts/risk_peer_features.py --asof 20261204 \
  --day-candidates '研究结果/DC30条件盈利模型-20261204/latest_features.jsonl.gz' \
  --day-tape "$P/peer-touch-tape.jsonl.gz" --day-memberships "$P/peer-memberships.jsonl.gz" \
  --day-manifest "$P/peer-day-manifests.jsonl.gz" --day-output "$WORK/day-peer.jsonl.gz"
python scripts/risk_downside_model.py score --date 20261204 --expected-count 23 \
  --features "$P/risk-latest-features.jsonl.gz" --model "$P/risk-latest.joblib" --out "$WORK/day-scores.json"
python -m dc30.tail_shadow freeze --baseline 'reports/20261204/direct-exit/d-list.json' \
  --risk "$WORK/day-scores.json" --model "$P/risk-latest.joblib" \
  --features "$P/risk-latest-features.jsonl.gz" --audit "$P/risk-audit.json" --out "$WORK/freeze.json"
python -m dc30.tail_shadow settle --freeze "$WORK/freeze.json" \
  --ledger '研究结果/DC30原生首板-20261204/input.jsonl.gz' --as-of 20261204 --out "$WORK/settled.json"
```

新的 D 先按[盈利名单流程](../direct-exit/replay.md)冻结原名单，再补当日全池和交易日历、行业、同行及已确认的历史退出信息。可以使用 `risk_downside_model.py snapshot` 从累积历史构建 D 的完整风险特征；新股当天的买入、退出标签均可为空。只载入可信的自训模型。同季度沿用冻结参数，跨季度按训练标签截止重新训练。对完整 D 输入执行 `score` 后把逐股风险交给 `tail_shadow freeze`。冻结保存全部风险分、原始名次、标记或撤掉哪一只、数据及权重指纹。T 开盘后补做的名单明确标成回放。

T 将按原规则模拟买入，T+1 到目标时间起按第一个能成交的分钟模拟退出，不能卖则继续等。使用截至结算日可知的账本运行 `settle`，能分别看到原策略和试验策略的未买入、未平仓、已结算情况。每次指定新文件名，保留历次冻结与结算，避免后来用真实收益回改 D 日名单。

本次从当季权重和独立 D 日特征重新打分，冻结的 23 条概率和选择逐条相同，两组待结算记录也一致。[单日复核与对应的输入指纹](list-verification.json)
