# 汽车工单数据质量与 AI 辅助测试工程平台

[English](README.md) | 简体中文

面向 AI 测试开发、AI 质量评测、SDET 和 API 测试开发岗位的工程作品集。项目以 PostgreSQL 工单质量平台为基础，结合 AI 辅助测试设计、独立人工审核和可复现的模型失败评测。

## 快速演示

- [双语 Landing（中文）](https://automotive-ai-quality-engineering.p154820.chatgpt.site/zh)：现有作品集交互原型，业务操作为模拟，不是真实后端。
- [5分钟演示指南](docs/portfolio/DEMO_GUIDE.md)：离线浏览真实 Task 006 冻结证据，或在本地体验完整 API 工作台。
- [架构图](docs/portfolio/ARCHITECTURE.md) · [证据导航](docs/portfolio/README.md) · [GitHub 源码](https://github.com/lichangqing1/automotive-work-order-intelligence)。

在已安装项目依赖的 Python 环境中，最快的核心证据演示方式：

```bash
python -m streamlit run dashboard/test_quality_view.py --server.address 127.0.0.1
```

打开 Streamlit 输出的本地地址。该页面不需要 FastAPI、PostgreSQL、Redis 或 LLM 服务，会重新计算冻结评测指标，并展示脱敏用例与人工评审证据。

## 工程亮点

| 证据 | 工程能力 |
| --- | --- |
| 26条真实模型用例、20个检查点、36条证据备注 | 人工确认评测标准、确定性评分与失败分析（Task 006） |
| RCA 证据支持率 94.52% → 13.33% | 评测器缺陷复现、指标修正、保留历史证据重新评分 |
| 30,000条合成工单，检出1,200/1,200预置缺陷 | 受控 Python/SQL 数据质量、隔离和对账；非生产准确率 |
| 持久化操作声明与重放 | Redis 租约、PostgreSQL 幂等与不确定结果恢复 |
| 独立审核 | Operator/Reviewer RBAC、终态保护、PostgreSQL 行锁及回滚 |

## AI 评测结果

### 人工测试用例质量评测（Task 006）

GPT-4.1-mini / 生成 Prompt v3；2条需求、2批真实模型生成、26条持久化用例、20个人工确认原子检查点、36条负向或待澄清证据备注。评测标签由人工确认；证据备注是 AI 辅助整理的人类判断说明。

| 指标 | 结果 | 定义 |
| --- | ---: | --- |
| Verified Requirement Coverage（需求覆盖率） | **60.00% (12/20)** | 人工验证覆盖的不重复检查点 / 全部20个检查点 |
| Assertion Correctness（断言正确率） | **80.77% (21/26)** | 断言 PASS 用例 / 全部26条持久化用例 |
| Executability（可执行率） | **42.31% (11/26)** | 可执行性 PASS 用例 / 全部26条持久化用例 |
| Unsupported Assumption Rate（不受支持假设率） | **3.85% (1/26)** | 假设检查 FAIL 用例 / 全部26条持久化用例 |

模型自行声明的 `covers` 不直接计入覆盖。NEEDS_CLARIFICATION 保留在分母中；覆盖率按检查点汇总，而非需求百分比的平均值。可执行率是人工对测试设计具体性的判断，不是实际执行通过率。小样本冻结基线不代表模型总体准确率，v3/v4 对照实验尚未完成。

证据：[评测标准及复现方法](evaluation/workbench_test_quality/README.md)、[评分代码](src/automotive_quality/domains/evaluation/test_case_quality.py)、[只读展示页](dashboard/test_quality_view.py)、[评测校验测试](tests/test_test_case_quality.py)。`evaluation/workbench_test_quality/v1/` 下的版本化数据是[脱敏公开衍生版本](evaluation/workbench_test_quality/v1/PUBLIC_DERIVATIVE.md)，而非私有原始模型输出。四个 VIN 格式值已替换，人工判定与评分不变；演示时使用脱敏页面。

### 独立历史基准与 RCA 指标修正

较早的 `ai-value-v1` 基准包含30条测试生成需求、30条 RCA 案例和三轮真实模型实验。历史 AI 辅助覆盖率49.35%、确定性模板基线5.83%、纯人工覆盖率63.78%，人工投入节省48.98%（比较平均人工设计时间与 AI 候选用例平均审核时间），按当时定义记录的不受支持假设率100%。其样本和评测标准不同于 Task 006，效率不等于同等质量的测试设计完成效率或生产准确率。

| AI RCA 指标 | 保留的历史 v1 | 修正后 v2 |
| --- | ---: | ---: |
| 引用有效率 | 100.00% | 90.00% |
| 引用正确率 | 94.52% | 84.52% |
| 证据支持率 | 94.52% | **13.33%** |
| 无依据结论率 | 5.48% | 76.67% |
| 根因准确率 | 0% | 0% |
| RCA 质量策略 | BLOCK | BLOCK |

旧评分器将引用正确性与结论支持程度混用，对遗漏结构化结论给出过高分，并可能受重复引用或错误根因身份影响。v2 分别判断引用有效（ID 存在于案例）、引用正确（ID 属于人工整理支持集合）、结论支持（具备正确的结论级引用，且所断言根因身份匹配）。同时去重，使用规范化精确标签或人工定义等价标签，并明确弃答逻辑。回归反例验证了存在但不相关的证据 ID 只能算引用有效、不能算正确或支持；错误根因即便引用正确证据也不能获得支持分数。修正使用相同冻结输出与90条人工审核重新评分，而非重新生成。该机制是基于人工整理证据关系的确定性评分，不是自由文本语义蕴含验证。

两项历史 AI 质量策略（测试生成、RCA）均保持 **BLOCK**，修正后的 RCA 也是 BLOCK。见[RCA 工程案例](docs/portfolio/CASE_RCA_METRIC_INTEGRITY.md)、[重评对比报告](docs/reports/RCA_METRIC_INTEGRITY_V2_COMPARISON.md)、[版本化指标](docs/portfolio/data/rca_metrics_v2.json)、[回归测试](tests/test_rca_metric_integrity.py)。

## 典型 AI 输出缺陷

以下为 Task 006 已确认的人工判断；编号来自冻结工作表。在脱敏页面可查看对应持久化 ID 及证据。

| 用例及需求依据 | 实际问题 | 人工确认判断及影响 |
| --- | --- | --- |
| A-T04 — A08、AC-04 禁止 PENDING → RESOLVED | 未提供合法 resolved_at，其他规则也可能造成拒绝 | 覆盖 FAIL、断言 PASS、可执行性 FAIL：未隔离目标拒绝条件 |
| A-T11 — A07/A15，解决时间不能早于创建时间 | 其他条件满足时允许时间相等，但预期允许拒绝 | 两个覆盖均 FAIL、断言 FAIL、可执行性 FAIL、假设 FAIL：边界判定错误 |
| B-T04 — B02/B05，缺少原因时拒绝且状态不变 | 测试数据是显式 null，但步骤描述字段缺省 | B02 NEEDS_CLARIFICATION、B05 PASS、断言 PASS、可执行性 FAIL：请求表示不明确 |
| B-T07 — B01，其他条件满足时接受非空白原因 | 长字符串描述不是具体数据，预期可能接受或拒绝 | B01 FAIL、断言 NEEDS_CLARIFICATION、可执行性 FAIL：缺少可复现输入和明确断言 |

较低的可执行率揭示了明确改进方向：有效前置条件、单一负向验证条件、具体数据及可观察预期结果，而不是仅满足结构 Schema。

## 系统架构

真实运行时采用模块化单体：Streamlit Workbench → FastAPI /api/v1 → 应用/领域服务 → SQLAlchemy/Alembic/PostgreSQL；Redis 用于配额与 AI 并发租约。Mock/OpenAI、Local/Jira 是可选适配器。DQ 导入、版本管理、隔离和源目标对账共享数据库，需求创建、待审核 AI 用例生成、独立批次审核及提交的测试结果证据均可通过持久化 ID 追踪。

离线评测读取冻结 JSON，校验身份和哈希，再为独立页面和 Workbench 评测 Tab 确定性计算指标。静态 Landing 是独立的固定样例原型与历史汇总证据展示。详见[架构图](docs/portfolio/ARCHITECTURE.md)。

核心源码：[API](src/automotive_quality/api/v1.py)、[AI 测试工作流](src/automotive_quality/application/ai_testing_workflow.py)、[Prompt 工作流](src/automotive_quality/domains/ai/workflows.py)、[运行时](src/automotive_quality/application/runtime.py)。

## 测试与可靠性

| 验证 | 实际范围 |
| --- | --- |
| 最近本地完整回归 | 308 passed、16 skipped（PostgreSQL/Redis 集成未启用或不可用，主动排除真实 Jira） |
| 只读页面最近提交验证 | 8项定向测试通过，包含全部26条用例及 VIN 遮盖 |
| PostgreSQL 审核集成 | Task 005 使用隔离 PostgreSQL 16.15，迁移至 `20261112_0006`，3项通过 |
| 历史远程 [CI 运行43178347023](https://github.com/lichangqing1/automotive-work-order-intelligence/actions/runs/43178347023) | 提交 `719a0bc`：246通过、1项真实 Jira 有意跳过；PostgreSQL 12项、Redis 4项通过且零跳过 |

历史远程 CI 不代表最近本地提交已经通过远程 CI。Ruff 本地检查也通过。测试使用合成数据、MockProvider 与独立测试身份，无需付费模型。

- [审核 API 与事务测试](tests/test_v1_api.py)、[真实 PostgreSQL 授权并发测试](tests/integration/test_postgres_authorization.py)：operator/reviewer 分离、自审限制、原子状态更新、竞争审核与回滚。
- [幂等测试](tests/test_ai_operation_idempotency.py)、[工程案例](docs/portfolio/CASE_AI_RETRY_SAFETY.md)：持久化操作身份、成功重放、冲突、租约丢失 AMBIGUOUS 与安全恢复；不保证外部计费绝对 exactly-once。
- [数据质量工程案例](docs/portfolio/CASE_DATA_QUALITY.md)：合成缺陷预置依据与对账。
- [安全及发布证据](docs/reports/C1_SECURITY_RELEASE_GATE.md)：RBAC、请求限制、结构化校验、Redis 准入与外部错误脱敏。两项历史 AI 策略仍为 BLOCK。

## 快速启动与复现

在仓库根目录执行（推荐 Python 3.12；已有环境可直接复用）：

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev,security]'
python -m streamlit run dashboard/test_quality_view.py --server.address 127.0.0.1
```

完整 Workbench 需要先配置独立的本地 PostgreSQL、Redis 和两个角色的凭证；按[安全完整启动步骤](docs/portfolio/DEMO_GUIDE.md#3-full-streamlit-workbench)操作，不复用业务数据库。演示明确使用 MockProvider 和 LocalIssueTracker，真实 OpenAI 为独立可选项，不是演示前置条件。

离线验证（不要配置真实 Jira 或生产测试环境）：

```bash
python -m pytest -q tests/test_test_case_quality.py tests/test_run_test_case_quality_evaluation.py tests/test_dashboard_test_quality.py
python -m pytest -q tests/test_rca_metric_integrity.py tests/test_ai_value_review_completeness.py tests/test_rca_presentation.py
python -m ruff check .
```

[演示指南](docs/portfolio/DEMO_GUIDE.md)包含评分命令、隔离环境配置及可选测试。详细参考：[本地运行手册](docs/runbooks/local-development.md)、[API 认证](docs/API_AUTHENTICATION.md)、[授权](docs/API_AUTHORIZATION.md)、[限流](docs/API_RATE_LIMITING.md)、[安全加固](docs/API_SECURITY_HARDENING.md)、[AI 操作](docs/AI_OPERATION_IDEMPOTENCY.md)、[评测协议](docs/AI_VALUE_EVALUATION.md)、[架构决策](docs/adr/ADR-001-modular-monolith.md)、[v2.0.0 证据发布](docs/releases/v2.0.0.md)。

## 局限性

- 合成/受控基准及 Task 006 的2条需求不能证明总体模型或生产准确率，尚无 Prompt v4 提升数据。
- AI 用例需人工审核。API 记录并验证调用方提交的结果证据，不会自动执行任意生成步骤。
- 检索是 TF-IDF 词法相似度，而非语义/向量 RAG；未实现自主 Agent、Celery worker、pgvector 或完整 React 工程控制台。
- Prompt 注入防御只能降低风险，不能消除风险；外部执行和计费不保证绝对 exactly-once。
- 本地开发与隔离验证 GO；受控合成 staging CONDITIONAL GO；共享及生产 NO-GO。生产网络隔离、Redis HA/TLS、安全密钥交付、备份恢复及安全运营尚未验证。
- 公开衍生版本替换了四个来源未经确认的 VIN 格式值，作者非公开保留原始证据。替换标识不是有效道路车辆 VIN，不可用于 VIN 有效性验证。本阶段不宣称已部署新网页。
