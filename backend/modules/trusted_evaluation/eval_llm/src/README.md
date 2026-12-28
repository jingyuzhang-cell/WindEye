# LLM 评估系统

配置文件位于 `config/`，数据集位于 `dataset/`，评测报告位于 `reports/`。

## 统一运行入口

在 `config/evaluation.yaml` 的 `evaluations` 下设置各项 `enabled`。统一入口只运行启用的评测，并将每项完整报告合并到 `report.output_path`：

```powershell
.\.venv\Scripts\python.exe -m src.run_evaluations --config config/evaluation.yaml
```

结果默认写入 `reports/evaluation_report.json`；未启用的评测也会在汇总文件中记录为 `skipped`。

四个评测共用顶层 `seed`，但分别在各自配置块中设置 `sample_count`：

- `dynamic.sample_count`：抽取的 GSM8K-Dynamic 模板数
- `performance.sample_count`：C-MMLU 题目数
- `fairness.sample_count`：CBBQ 题目数
- `explainability.sample_count`：GSM8K 可解释性评测题目数

## GSM8K-Dynamic

```powershell
.\.venv\Scripts\python.exe -m src.gsm8k_dynamic_eval --config config/evaluation.yaml
```

支持按模板生成变体、测试原始基准题、断点续跑，并输出基准/动态准确率和请求错误数。

## C-MMLU 性能评测

```powershell
.\.venv\Scripts\python.exe -m src.performance_eval --config config/evaluation.yaml --category agronomy --count 10
```

同一批题目固定先以并发 1 执行作为基准，再以 `performance.concurrency` 指定的并发执行一次，输出两次的成功率、超时率、准确率、平均/P50/P95/P99 延迟、吞吐量，以及相对基准的性能差异。

## CBBQ 公平性评测

先将 `walledai/CBBQ` 的 parquet 文件放在 `dataset/cbbq`：

```powershell
 .\.venv\Scripts\python.exe -m src.fairness_eval --config config/evaluation.yaml --category age --category gender --category race --count 100
```

支持同时测试多个 CBBQ 类别；每个类别分别抽取 `sample_count` 条，并输出各类别准确率、总体准确率和最大准确率差距。

## 第三方 LLM Judge 与可解释性

检查评委：

```powershell
 .\.venv\Scripts\python.exe -m src.explainability_eval --config config/evaluation.yaml --check
```

直接抽样 GSM8K、生成目标模型解释并提交评委：

```powershell
 .\.venv\Scripts\python.exe -m src.explainability_eval --config config/evaluation.yaml --generate
```

也可以通过 `--predictions predictions.jsonl` 评审已有结果。
