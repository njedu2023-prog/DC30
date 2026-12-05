# 首板双模型运行说明

当前版本从已授权的标准化历史数据或当日特征输入运行。没有开通自动抓取、每日自动发布、券商交易或者资金管理。模型训练记录与当期模型文件留在研究工作区，公开仓库只存代码、结果和训练区间。新的数据供应方可按下方字段接入。

## 当前退出规则

计划退出日自 2026-12-07 起统一采用北京时间 T+1 13:01。分钟数据使用结束于 13:02 的第一根线，首个时点无法成交时继续核验。已平仓的旧账和下方归档训练样例保留原时点。登记新卖出收益时，记录 `planned_exit_clock`、实际退出日期以及带明确含义的 `exit_bar_end`（分钟结束标签）或 `exit_clock`（实际执行时刻），旧时点或未标明时点的收益不能记作新规则的平仓收益。当前规则适用于人工执行和行情模拟，未配置自动报单。

## 回放及训练

在仓库根目录使用 Python 3.12。下方假设 `DATA` 指向本地研究输入和训练输出目录。2026-12-04 这一批在研究工作区的 `研究结果/DC30原生首板-20261204/`。

```sh
python -m pip install -r requirements-research.txt
export PYTHONPATH=src
DATA='研究结果/DC30原生首板-20261204'
python -m dc30.models --input "$DATA/input.jsonl.gz" --manifest research/feature_names.json --out "$DATA/replay" --as-of 20261204
python scripts/report_rankings.py --data "$DATA/input.jsonl.gz" --predictions "$DATA/replay/predictions.jsonl.gz" --as-of 20261204 --out "$DATA/report"
python -m unittest discover -s tests -v
```

训练入口读取每个交易日每只合格首板一行的 JSONL（支持 gzip）。`date`、`ts_code` 用作定位，`features` 仅接受[16 项当天收盘特征](feature_names.json)。`promotion_label`、`fill_label`、`net_return` 分别有 `promotion_known_date`、`fill_known_date`、`exit_date`。未知保持 null。日期均用八位字符串，百分比收益在机器数据中以小数表示。报告另读取名称、买入日 T 及计划退出日 U。

`scripts/build_firstboard_dataset.py` 用已冻结的首板事件、成交回放和 D 日特征制作这张表。要离线重建这批标准输入，在同一研究工作区运行：

```sh
python scripts/build_firstboard_dataset.py \
  --features-cache-in '研究结果/DC30原生首板样本-20261204/D日特征.jsonl.gz' \
  --output "$DATA/rebuilt.jsonl.gz" --audit "$DATA/rebuilt-audit.json"
```

冻结输入文件 SHA-256 为 `f97ecf1f1866f829bd564ca1b306e6b83e5975f8986d6bf83780d52e01e430bc`。换到新机器需携带标准输入，或自备有使用权限的等价报价、限价、ST 和分钟线档案。原始报价不随仓库发布。日线、涨停记录及分钟行情的历史修订时间无法逐日还原。

## 收盘后只出名单

`score_day` 只读 D 日特征，支持尚无未来标签的信号。提供当日全部首板的代码、名称及特征，并用独立枚举的总数核对名单完整性。在训练输出目录选择**自行生成、来源可信**且属于同一季度的 joblib 文件。

```sh
python -m dc30.score_day --model "$DATA/latest_quarter.joblib" \
  --input '研究结果/DC30原生首板样本-20261204/D日特征.jsonl.gz' \
  --date 20261204 --expected-count 23 --out "$DATA/day-20261204.json"
```

模型按季度训练。跨季度需用新季度首个信号日及此前已经揭晓的标签重新训练。分数均保留，按盈利分从高到低展示至多十只。交易标记仅表示研究规则下分数是否大于零，没有满足条件的候选时为空仓。该条件尚未证实具有正收益。关于排名、执行和券商成交之间的区别，见[设计说明](../docs/design/dc30-first-board.md)。
