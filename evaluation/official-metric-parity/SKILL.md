---
name: official-metric-parity
description: Replicate an official evaluation metric 1:1 locally and verify parity with hand-calculable toy vectors, null/oracle anchors, and tie/NaN/empty-set/zero-denominator boundary assertions. Use before trusting any local scorer or scaled proxy score.
metadata:
  origin: self-built
  version: "1.0"
  tags:
    - evaluation
    - metric-parity
    - verification
---

# 官方指标 1:1 对拍验证

在用本地评分器做任何实验取舍前，用最小可手算用例、基准/理想锚点与边界断言确认本地实现与官方口径严格一致。

## 何时用 / 何时不用

- **适用**：
  - 新建或移植本地评估器、缩放公式、多指标聚合逻辑。
  - 官方文档包含特殊边界语义（并列排名、双方空集、最小有效样本数、惩罚截断）。
  - 需要判定某个评估子集上的指标跨度是否足够具备区分度。
- **不适用**：
  - 评估器本身已与官方对拍通过，只是分析模型误差来源（改用 `paired-slice-decomposer`）。
  - 评估器噪声底限与近邻排序可靠性校准（改用 `evaluator-noise-calibrator`）。

## 操作步骤

1. **固化指标契约**：记录原始指标键、好方向（`higher`/`lower`）、聚合方式（逐样本均值还是分量总和之比）、排除规则（如自身排除/掩码）与无定义条件（如有效元素不足或分母为零）。
2. **准备最小对拍集**：用 `init-spec` 生成 JSON 模板，至少覆盖四类用例：
   - `toy`：2–5 条可心算验证的输入与精确期望值。
   - `null_anchor` / `oracle_anchor`：零效应基线与理想重复/真值锚点。
   - `tie`：并列分数或并列距离下的名次口径。
   - `nan` / `empty` / `zero_denom`：缺失、空集、分母无效与样本不足时的无定义返回。
3. **运行双实现或期望值对拍**：传入 `--metric module.py:fn`（及可选官方/基准实现 `--reference ref.py:fn`），要求在 `atol`/`rtol` 内数值一致且无定义状态完全一致（`None`/`NaN` 与 `0.0` 不得混同）。
4. **核验锚点缩放与子集资格**：使用官方固定锚点 `(b, r)` 执行线性缩放 `s = (u - b) / (r - b)` 及原生截断规则（不自行统一截到 `[0, 1]`）。若子集本地锚点跨度方向与官方相反，或低于官方跨度最小比例（默认 `0.25`），将该指标标记为 `ineligible`。
5. **留存反例自检**：确认至少一条“把无定义强行填为 `0.0`”的反向用例会被脚本判 FAIL。

## 输出格式与硬边界

- 输出 JSON 报告：`passed`、`summary`、`case_results[]`、`anchor_checks[]`、`failed_cases[]`。
- **硬边界**：
  - 无定义结果必须保留为 `None`/`NaN`，禁止为了填表改为 `0.0`。
  - 固定官方锚点 `(b, r)` 与子集资格锚点严禁混用；不得因某个弱子集得分异常而悄悄重归一尺子。
  - 若官方实现不可得，必须显式标注 `parity_scope: spec_only`，不可宣称已与隐藏评分服务 1:1 等价。
  - 缩放分允许为负或大于 `1.0`（当官方策略未截断时），不得擅自裁剪。

## 随附脚本

```bash
# 运行内置自检（含手算向量、锚点资格、边界断言与故意破坏实现拦截）
python -X utf8 -B scripts/parity_harness.py --demo

# 生成可编辑对拍规范模板
python -X utf8 -B scripts/parity_harness.py init-spec --out <WORK_DIR>/parity_spec.json

# 对拍自定义指标与基准实现（或仅对照 spec 期望值）
python -X utf8 -B scripts/parity_harness.py run \
  --spec <WORK_DIR>/parity_spec.json \
  --metric <PROJECT_DIR>/metrics.py:my_metric \
  --reference <PROJECT_DIR>/ref_metrics.py:official_metric \
  --atol 1e-9 --rtol 1e-7 \
  --out <WORK_DIR>/parity_report.json
```
