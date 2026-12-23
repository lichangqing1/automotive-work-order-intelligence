# Automotive Work Order Intelligence 技术审计

审计日期 2026-12-07（Asia/Shanghai）。源码基准为 `automotive-work-order-clean` 的 `fix/evidence-locale-navigation`，HEAD `fba9de4d14b5657f25170dc35fbaf52cf6d5d9e3`，审计前工作区和索引干净。原工作区 `automotive-work-order-intelligence` 位于 `391856805cb75f775f9dc1cefb3ab6ea4620ef49`，已有 22 个跟踪文件被修改及多项未跟踪内容。本报告以近期开发使用的干净工作树为源码基准，原工作区只提供历史原始输出和审核记录。以下相对链接以干净工作树为准。

## 1. Executive Summary

这是一个以 PostgreSQL 为主存储、由固定 Python 工作流编排的汽车工单质量工程平台。最有说服力的成果是能够复测的缺陷注入、测试结果完整性、人工复核证据、RCA 评分器回归，以及 PostgreSQL/Redis 可靠性控制。真实模型实验表明 AI 比模板覆盖更多需求场景，但低于人工设计，并且测试生成与 RCA 两套实验策略均为 **BLOCK**。简历可引用特定基准的结果和工程机制，个人贡献需要历史记录或本人说明另行佐证。

| 视角 | 审计判断 |
|---|---|
| Senior SDET | 有行级缺陷 oracle、API 负向测试、审核状态与实际结果约束、数据库回滚测试。合成数据规模验证与真实负载基准是两项不同工作。 |
| AI Evaluation Engineer | 可复算覆盖率、人工净耗时及 RCA 指标修正。对审核者一致性、代表性和语义支持的证据有限。 |
| Software Architect | 模块化单体，Redis 租约与 PostgreSQL 幂等状态各司其职，外部调用存在不可原子提交的窗口。 |
| QA Lead | 发布证据完整与质量门禁分别判断。CI 可阻止基础设施测试静默跳过，共享和生产的运维条件仍未验收。 |
| Senior Technical Interviewer | 应能解释宏平均、拒绝/复核语义、事务与外部同步边界，以及评分算法为何改变数字而不改变模型输出。 |

## 2. 系统架构与核心业务流程

`dashboard/app.py` 是通过 API 操作的工程界面。双语 `landing/` 是展示和演示界面。应用入口 `src/automotive_quality/api/main.py` 注册 FastAPI 路由和请求治理。以下路由均以 `/api/v1` 为前缀。核心路径为 API → 应用编排 → 域校验或模型适配器 → SQLAlchemy/PostgreSQL，Redis 在部分请求进入业务执行前负责准入。

| 功能与实现状态 | 入口、调用与持久化 | 主要测试 |
|---|---|---|
| 已实现，导入与版本化 | `POST /requirements/import/jira` → `v1.import_jira_requirement` → `AITestingWorkflow.import_requirement` → `IssueTracker.get_issue`。按 issue 内容哈希复用最新同内容版本，写 `RequirementVersion`。 | `test_v1_api.py`、`test_jira_client.py` |
| 已实现，需求分析 | `POST /ai/requirements/analyze` → `v1.analyze_requirement` → `AIWorkflowService.analyze_requirement`。持久化版本入口 `POST /requirements/{id}/analyze` 另走 `AITestingWorkflow.analyze`，把分析绑定到需求版本。直接入口也写 `AIRun`。 | `test_ai_workflows.py`、`test_v1_api.py`、`test_ai_run_audit_durability.py` |
| 已实现，生成候选 | `POST /ai/tests/generate` 直接返回 `GeneratedTestSuite`。 `POST /requirements/{id}/generate-tests` → `generate_persisted_tests` → `AITestingWorkflow.generate_tests`，必要时先分析。平台生成持久化 ID，保存 `TestCase`、`TestCaseVersion`、`ReviewRequest` 和外部链接，初始状态 `REVIEW_REQUIRED`。 | `test_generated_test_identity.py`、`test_ai_operation_idempotency.py` |
| 已实现，人工审核 | `/reviews/{id}/start`、`/assessment`、`/decision`、`/sync`。`v1._bind_reviewer` 绑定审核人，`decide_local_review` 或 `AITestingWorkflow.sync_review` 推进状态。已生成版本与审核批次可追踪。 | `test_api_authorization.py`、`integration/test_postgres_authorization.py` |
| 已实现，结果提交与校验 | `POST /test-runs` → `launch_test_run` → `AITestingWorkflow.execute`。验证已批准版本、需求归属、数据版本与完整实际结果，比较提交值与预期后记录 `TestRun/TestResult`。执行步骤或自动驱动被测系统的通用 runner 未实现。 | `test_test_execution_integrity.py`、`test_v1_api.py` |
| 已实现，RCA 建议 | `POST /ai/rca/analyze` → `analyze_root_cause` → `AIWorkflowService.analyze_rca` → `_validate_rca_output`，只接受当前授权证据范围内的引用。失败结果路径也可触发 RCA，外部同步另外记录状态。语义证据充分性仍需要人工判断。 | `test_rca_runtime_validation.py`、`test_test_execution_integrity.py` |
| 已实现，离线评测 | `run_ai_value_experiment.py` 的 `run_test_generation/run_rca` 生成或重放模型输出，匹配人工审核，汇总并运行策略。`persist_experiment` 可写 `EvaluationRun/EvaluationMetric`。`GET /ai-value/experiments` 读取实验记录。 | `test_ai_value.py`、`test_ai_value_review_completeness.py`、`test_rca_metric_integrity.py` |
| 已实现，工单质量 | `PlatformRuntime.execute` → `evaluate_rules` → `ingest_generated_dataset` → `dataset_reconciliation`、`SQLAssetExecutor`。隔离缺陷行并核对版本化数据和结果。 | `test_enterprise_data_quality.py`、`test_dataset_version_isolation.py`、`integration/test_postgres_runtime.py` |

模型负责从需求生成结构化分析、测试建议、DQ 草案与 RCA 建议。测试和治理代码负责输入输出契约、证据、人工审核、评分与策略决策。模型不能直接授权测试或改变门禁。代码入口见 [v1.py](../src/automotive_quality/api/v1.py)、[应用编排](../src/automotive_quality/application/ai_testing_workflow.py)、[持久化模型](../src/automotive_quality/infrastructure/database/models.py)、[平台运行时](../src/automotive_quality/application/runtime.py)。

## 3. AI Agent 能力与技术定位

| 能力 | 审计结论 |
|---|---|
| LLM API、结构化输出 | 已实现。`OpenAIProvider.generate_structured` 调用 `responses.stream`，传递 Pydantic 类型作为 `text_format`，读取 `output_parsed`。`MockProvider` 返回确定性结构。 |
| Prompt 版本 | 已实现。`PromptRegistry.load` 按任务和版本读取 YAML 并记录哈希。`AIWorkflowService._run` 拼装任务指令和标记为不可信的任务 JSON。运行时默认与实验 v2 版本应分别注明。 |
| Pydantic 验证 | 已实现。`RequirementAnalysis`、`GeneratedTestSuite`、`AIRootCauseAnalysis` 约束字段和形状。RCA 另有证据 ID 检查。 |
| 多步骤、状态、人审与权限 | 已实现固定步骤，例如需求分析→生成→待审核。`AIOperationStore`、`AIRun`、审核状态与 API RBAC 管理可观察业务状态。 |
| Tool Calling、自主选工具、动态规划 | 未发现模型工具注册、工具调用回传循环或自主管理计划的实现。Jira 由 Python 按预定业务步骤调用。 |
| 异常与重试 | 模型适配器重试校验/部分网络读取错误，幂等包装记录成功或不确定状态，Jira 同步可重试。 |
| 执行轨迹 | 有模型、prompt 哈希、输入哈希、耗时、状态、输出及业务 ID；没有自主 Agent 的计划/工具调用轨迹。 |
| Agent Evaluation | 有 AI 产物离线评测和 Mock 回归。没有 Agent 工具选择、计划达成率或多步自主行为指标。 |

技术定位为 **带人工审核与离线评测的 LLM 测试设计与 RCA 工作流**。Celery 后台编排和 pgvector 检索未在当前运行路径实现。 [提供方](../src/automotive_quality/domains/ai/providers/openai.py) · [Prompt 注册](../src/automotive_quality/domains/ai/prompts.py) · [工作流](../src/automotive_quality/domains/ai/workflows.py) · [操作状态](../src/automotive_quality/application/ai_operations.py)。

## 4. 数据集与证据清单

口径为当前 Git 跟踪的评测输入，加上原目录中与发布报告对应的历史原始输出及审核文件。按非空 JSONL 行及有效场景/运行身份计数。历史中间产物、报告和审核记录单列。

| 输入或证据 | 数量 | 分类、预期结果与核验 |
|---|---:|---|
| [requirements.jsonl](../evaluation/ai_value/requirements.jsonl) | 30 | simple 5、medium 12、hard 13。每条包含需求文本、风险和 gold 场景 ID、类型、匹配词。140 个场景为 negative 40、positive 29、boundary 20、integration 16、exception 13、data_quality 12，另有 63 条风险项。业务涉及 OTA、工单状态及时序、引用完整性、权限、通知、隐私、质保、支付/库存与故障回滚。样本中的业务要求不代表平台已实现对应产品功能。 |
| [rca_cases.jsonl](../evaluation/ai_value/rca_cases.jsonl) | 30 | 25 条证据充分，5 条应弃答。证据含 ID 和事实，参考答案为失败分类、根因标识和支持证据 ID。INSUFFICIENT_EVIDENCE 5，DATA_QUALITY、REFERENTIAL_INTEGRITY、TEMPORAL_CONSISTENCY、AUTHORIZATION 各 2，其余 17 个失败分类各 1。文件未标难度。 |
| [ai_baseline.json](../evaluation/datasets/ai_baseline.json) | 2 | 1 个 requirement、1 个 RCA，专用于确定性 smoke/mock 源和 `ai_quality_policies.yaml`。 |
| [test_generation_gold.jsonl](../evaluation/ai_value/test_generation_gold.jsonl) | 1 行元数据 | 指向主集中的 10 个需求身份。评分使用主集每条内嵌 gold，而不是把这 10 个再加为样本。 |
| 历史原始输出 | 每个实验 90 个 AI case-run + 30 个确定性 case-run | 按 case ID × run number 核对三个模型轮次。模板为 `generate_template_tests`，RCA 基线为 `analyze_evidence`。两个实验都记录 provider=openai。 |
| 本地审核和人工基线 | 测试生成 1,122 条、RCA 90 条、人工设计 30 条 | 测试生成审核为 1,014 个 AI 测试和 108 个模板测试。实际数据来自旧目录的 `evaluation/ai_value/reviews.jsonl`、`rca_reviews.jsonl`、`human_only_measurements.jsonl`。`completed_test_reviews.jsonl` 虽名为 completed，实际是 1,122 条未填决策的队列。 |

主集均通过当前 Pydantic 装载。两个主集内分别有 30 个唯一身份，无整行重复、无规范化需求文本重复、无去除 case ID 后完全相同的 RCA 样本。两个主集无 ID 重叠，允许共享业务主题。gold 场景 ID 在需求内唯一，RCA 引用均能解析，根因是否存在与证据充分标签一致。此检查无法判定语义近重复、数据泄漏或现实代表性。旧目录有 15 个历史实验配置，本次采用 manifest 指定的两个发布实验，未将早期实验叠加到最终 N。 [证据说明](../artifacts/ai_value/README.md) · [评分数据模型](../src/automotive_quality/domains/evaluation/ai_value.py)。

## 5. 自动化测试与覆盖率

| 命令或环境 | Collected | Passed | Failed | Skipped | Errors | Duration | Exit Code |
|---|---:|---:|---:|---:|---:|---:|---:|
| `pytest --collect-only -q -p no:cacheprovider` | 253 | — | — | — | 0 | 1.12 s | 0 |
| 全量 pytest，未接入外部服务 | 253 | 238 | 0 | 15 | 0 | 65.67 s | 0 |
| 全量 pytest，新建隔离 PostgreSQL 16 / Redis 7 | 253 | **252** | 0 | **1** | 0 | 81.75 s | 0 |

253 个节点包含 36 个带参数 ID 的实例，来自 38 个测试模块。第二轮执行了 15 个不同的真实基础设施测试节点，其中 PostgreSQL 文件 12 项（含 1 项同时依赖 Redis 的丢租约用例），Redis 文件 3 项。Redis 相关验证因此覆盖 4 项，其中 1 项与 PostgreSQL 文件计数重叠。唯一跳过为 Live Jira。空数据库应用 Alembic 至 `20261112_0006 (head)`，`alembic check` 未发现新操作。容器只绑定 localhost，审计结束后回收。

全量命令为 `pytest -q -rs -p no:cacheprovider --junitxml=<路径> --cov=automotive_quality --cov=automotive --cov-branch --cov-report=term --cov-report=xml:<路径>`。本轮覆盖率以 XML 分别报告语句和分支，两者避免与终端合并覆盖率 88% 混淆。

| 环境 | 语句覆盖 | 分支覆盖 |
|---|---:|---:|
| 未接入外部服务 | 3,073 / 3,466（88.66%） | 437 / 596（73.32%） |
| 隔离 PostgreSQL/Redis | 3,127 / 3,466（90.22%） | 450 / 596（75.50%） |

本地原始审计产物目录为 本地私有运行目录（未随公开版本发布），含 `collection.txt`、`junit-real.xml`、`coverage-real.xml`、`regression-real.txt`、`migration.txt`。对照轮产物为 `junit.xml`、`coverage.xml`、`regression.txt`。覆盖范围为两个 Python 源包，未纳入前端、实验脚本本身、外部 SDK 或数据库引擎。

以下按关注点列出模块以及针对的风险。每个模块内可同时包含多种测试，不对类别数量重复求和。完整展开身份见 `collection.txt`，实际结果、失败及 skip 原因见 JUnit。

| 实际目标 | 模块路径（以 tests/ 为根）| 风险 |
|---|---|---|
| Unit Testing | `test_automotive_ai.py`、`test_test_management.py` | 确定性基线、测试与规则状态 |
| Integration Testing | `integration/test_postgres_runtime.py`、`integration/test_redis_rate_limits.py`、`integration/test_jira_live.py` | 跨组件行为、真实存储和外部同步。Live Jira 受配置约束 |
| API Testing | `test_v1_api.py`、`test_automotive_api.py`、`test_test_execution_integrity.py` | 响应契约、审批、提交结果完整性 |
| Database Testing | `test_database_schema.py`、`test_persistent_repositories.py`、`integration/test_postgres_ai_run_audit.py` | 模型、事务、审计持久化 |
| Data Quality Testing | `test_automotive_generator_quality.py`、`test_enterprise_data_quality.py`、`test_reconciliation_policy.py`、`test_dataset_version_isolation.py` | 缺陷 oracle、交叉规则、对账和版本隔离 |
| LLM Evaluation | `test_ai_evaluation.py`、`test_run_ai_evaluation.py`、`test_ai_value.py` | 离线计算和政策，不发生真实模型调用 |
| Prompt Regression | `test_ai_workflows.py`、`test_security_hardening.py`、`test_openai_provider.py` | Prompt 包装、版本字段、结构化响应契约、模拟 SDK 异常 |
| Security Testing | `test_api_authentication.py`、`test_api_authorization.py`、`test_security_hardening.py`、`integration/test_postgres_authorization.py` | 认证、角色、审核独立性、输入与外部数据边界 |
| Reliability Testing | `test_ingestion_retry_integrity.py`、`test_ai_operation_idempotency.py`、`test_rate_limits.py`、`integration/test_postgres_ingestion_retry.py`、`integration/test_postgres_ai_operation_idempotency.py` | 幂等、并发、限流、请求回放、租约丢失 |
| Evaluation Engine Testing | `test_rca_metric_integrity.py`、`test_ai_value_review_completeness.py`、`test_rca_runtime_validation.py` | 分母边界、误匹配、遗漏/重复审核、证据 ID 归属 |

## 6. 实验指标核实

测试生成发布实验 `EXP-20261028T140042Z-D1B9B4C5`，源实验 `EXP-20261022T044058Z-2E53566B`。RCA 发布实验 `EXP-20261029T132933Z-4731BD11`，源实验 `EXP-20261028T141922Z-AEB083B0`。报告均记录 `gpt-5-mini`、`openai`、任务 prompt `v2`、`ai-value-v1`、3 轮、重试 5 次及超时 120 秒。需求分析流程另固定 `v1`。报告文件、数据集与原目录源报告分别对照 manifest 哈希通过。本次直接使用 raw outputs 和已完成的审核重算，未调用模型。新模型采样可能不同，三次重复也不能视作 90 个独立业务需求。 [测试生成报告](../artifacts/ai_value/test_generation_report.json) · [RCA 报告](../artifacts/ai_value/rca_report.json) · [Manifest](../artifacts/ai_value/manifest.json)。

| 指标与结果 | 定义与分母 | 简历口径和风险 |
|---|---|---|
| Test Generation 30、RCA 30 | 各有 30 个经 schema 验证且唯一的需求/案例，两个独立任务集 | 可写“各 30 个受控案例”。样本从业务主题覆盖角度整理，无随机抽样证据。 |
| 各 3 轮真实模型实验 | 30×3 = 90 个 AI case-run，各另有 30 个模板/确定性结果。发布来源及本地保存输出可查 | 可写“对保存的三轮 gpt-5-mini 实验做离线重评分”。没有对历史网络日志独立取证。 |
| AI 覆盖 49.35% | 每需求×轮次计算：审核确认的唯一合规场景数 ÷ 该需求 gold 场景数，再对 90 个比例宏平均，总比例和约 44.4167 | 可与模板和人工并列，不可称为执行通过率。 |
| 模板覆盖 5.83% | 同定义，对 30 个模板需求比例宏平均，总比例和 1.75 | 可写“模板基线”，程度受模板设计影响。 |
| 人工覆盖 63.78% | 每需求用人工测量的场景 ID 与 gold 取交集，再除以 gold 数。30 个比例的均值，总比例和约 19.1333 | 可写“人工设计基线”，AI 在此任务低于人工约 14.43 个百分点。 |
| 人工投入减少 48.98% | `(360.8667 − 184.10) / 360.8667`。360.87 秒为 30 条人工从头设计的平均活跃时间。184.10 秒为 90 个 AI case-run 的平均人工审核时间，每个 run 先对旗下用例的审核秒数求和。 | 可写“人工活跃时间减少约 49%（离线受控实验）”。这是记录的耗时，工作类别不同。加入 108.20 秒平均生成耗时后，端到端约 292.30 秒，相对人工减少 19.00%。未测操作次数、生产人力或成本。 |
| RCA 支持 94.52%→13.33% | 原 v1 宏平均为引用比例，v2 宏平均为 claim/support 结构评分。均使用同一 90 个 AI 输出 | 适合表述为发现并修复评分偏差。模型结果和模型质量没有因重评分而变化。 |
| 两套质量门禁 BLOCK | 每套策略对所列指标全部做阈值比较，任一失败即 BLOCK。测试生成 4/7 失败，RCA v1 3/4 失败，RCA v2 4/4 失败 | 可写“质量门禁阻断两项待推广能力”，阈值状态为 `proposed_until_calibrated`。 |

覆盖用 `test_generation_metrics`、`aggregate`，时间用 `run_test_generation`，策略用 `evaluate_quality_gates` 与域 `evaluate_policies`。重算得到审核完整性 1,122/1,122、人工 30/30、RCA 90/90，未出现重复、缺项、额外身份。 [评分实现](../src/automotive_quality/domains/evaluation/ai_value.py) · [实验脚本](../scripts/run_ai_value_experiment.py) · [阈值](../configs/ai_value_policies.yaml)。

## 7. 评测器缺陷与回归

RCA 修复由 `b22394ba31bd23ecc8a202807eff099bad666e5d` 引入。比对父提交的 `rca_metrics`，v1 将 evidence correctness 和 evidence support 都算成“在支持 ID 集合内的引用次数 ÷ 引用总次数”。`citation_validity_rate` 另算“在已知 ID 集合内的引用次数 ÷ 总次数”，本次历史结果为 100%。因此问题是把引用正确性当成 claim support，且空 claim 默认给满分、重复引用参与计数、根因用子串匹配。根本原因是评分单位落在引用，缺少 claim 级与根因身份约束。

v2 对同一 claim 的引用去重。引用有效性按已知 ID 计算，正确性按 gold 中的支持 ID 计算，支持率按满足证据与根因约束的 claim 数除以 `max(结构化 claim 数, 预测根因数)`。在无断言时，只有正确的无证据弃答得到支持分 1。根因采用 NFKC、casefold 与分隔符归一后的精确标签或声明的同义标签。另一提交 `0172b19` 在运行时强化证据 ID 验证，两者覆盖不同层。

本次以同一原始数据跑父提交与当前算法，v1 每行支持分分布为 81×1、4×2/3、3×0、1×0.8、1×0.6，合计约 85.0667÷90 = 94.5185%。v2 为 12×1、78×0，12÷90 = 13.3333%。其中正确弃答均值也是 12÷90。v2 引用有效 90%、引用正确 84.5185%、无支持 76.6667%、根因准确 0%。支持率和无支持率并不必然互补，因为充分证据情况下无断言行的两个分数均可能是 0。18 个 RCA 指标测试在本轮执行，覆盖子串、重复 citation、错误根因、缺失 claim 与弃答。 [比较报告](../docs/reports/RCA_METRIC_INTEGRITY_V2_COMPARISON.md) · [回归测试](../tests/test_rca_metric_integrity.py)。

| 门禁 | 失败明细（百分比） |
|---|---|
| 测试生成 | 需求 49.35 < 75，负向 47.96 < 75，模型自报的 unsupported assumption 100 > 5，含编辑通过率 39.58 < 70 |
| RCA 历史 v1 | 无支持 5.48 > 5，正确弃答 13.33 < 90，根因准确 0 < 70 |
| RCA 修正 v2 | 支持 13.33 < 90，无支持 76.67 > 5，正确弃答 13.33 < 90，根因准确 0 < 70 |

其他历史回归可定位到提交 `b36b633`，审核期待和实际使用 Counter 处理重复，完整性拒绝 missing/unexpected/duplicate，避免 set 折叠。提交 `f942f93` 修复未提交实际值却计为通过的问题。提交 `9cb8ada` 用平台身份隔离生成用例，模型的 ID 保留作为展示元数据。 [审核回归](../tests/test_ai_value_review_completeness.py) · [执行回归](../tests/test_test_execution_integrity.py) · [生成身份回归](../tests/test_generated_test_identity.py)。

当前评分限制包括用非空 steps/expected result 代理可执行性，`schema_validity=1.0` 仅适用于进入该评分函数的 schema 合法批次，假设率依赖模型自报，重复率仅按标题，且某类 gold 为空时该类覆盖给 1。RCA 弃答门禁还有分母不一致风险，代码对所有 RCA 行宏平均，而当前只有 5/30 个案例允许正确弃答，三轮中理论上限为 15/90=16.67%，无法触及 90% 门槛。以合格弃答案例为分母会得到 12/15=80%，是审计诊断值，发布指标和策略保持现有口径。建议把指标定义与策略校准作为单独变更评审。

## 8. 工单数据质量与可靠性

本次复算默认 `generate_dataset(rows=30_000, seed=42, defect_rate=0.04)` 加企业规则，原始 30,000 行、预置 1,200 行、规则失败并集 1,200 行，TP=1,200，FP=0，FN=0。无放回抽样后五种缺陷各 240 行：缺 vehicle ID、非法状态、非法优先级、完成时间早于创建、重复工单 ID。生成器排序使故意注入的重复行成为 `keep=first` 被拒绝的行。OTA 版本规则另报 92 行，和已标行重叠，不能把各规则失败数相加。用 DataFrame 最终行索引集关联 oracle，TP=交集，FP=失败集减 oracle，FN=oracle 减失败集。该复算只运行内存 DQ 检测；SQL 与持久化证据来自独立集成测试。 [生成器](../src/automotive_quality/infrastructure/sources/synthetic.py) · [规则](../configs/enterprise_data_quality_rules.yaml) · [结果计算](../src/automotive_quality/application/runtime.py)。

| 能力 | 当前实现与验证证据 |
|---|---|
| PostgreSQL 持久化、摄取幂等 | `ingest_generated_dataset` 保存版本与源指纹，唯一约束和审计记录支持重放、冲突、并发及失败后追踪。参见 `integration/test_postgres_ingestion_retry.py` 及本轮服务测试结果。 |
| Redis 限流与并发 | `RedisRateLimiter.admit/acquire_ai_lease` 使用 Redis 准入和带 token 租约，支持续租、释放和丢失处理。单元测试使用受控模拟，真实服务见 Redis integration。 |
| 认证与权限 | `api/auth.py` 和 `api/authorization.py` 验证 bearer principal 并进行权限判断。审核人绑定、独立性和事务冲突有 API 与 PostgreSQL 测试。 |
| AI 幂等 | `canonical_request_hash`、`AIOperationStore.claim/succeed/fail` 支持同键重放、冲突拒绝与 AMBIGUOUS。单元及真实并发集成覆盖。任意 crash 下的提供方费用/副作用依赖外部完成状态。 |
| Timeout、重试、schema | `OpenAIProvider` 支持 SDK timeout 和读错误/校验重试，`test_openai_provider.py` 模拟 SDK/传输，`test_ai_workflows.py` 验证字段与结构，本轮无提供方在线调用。 |
| 异常、日志和审计 | `AIWorkflowService._run` 记录 AI run 状态。`AIRunRepository` 支持独立失败审计。`security_logging.py` 和 `outbound_security.py` 记录结构化事件并清理外部错误，覆盖见 `test_ai_run_audit_durability.py`、`test_security_hardening.py`。 |

## 9. 工程化与技术边界

- Python 3.12.10 用于本轮，包采用 `src/` 布局。FastAPI route + dependency 管边界，Pydantic 管输入输出及设置，SQLAlchemy/Alembic 管模型和迁移。`pyproject.toml` 声明运行与 dev 依赖，`shared/config.py` 管环境变量。 [配置](../pyproject.toml) · [设置](../src/automotive_quality/shared/config.py)。
- PostgreSQL/Redis 分别保存权威状态和做在线准入，`api/v1.py::_execute_idempotent_ai` 负责运行前后操作状态，持久化与外部调用存在边界。`Dashboard` 调业务 API，发布页面是展示。 [路由](../src/automotive_quality/api/v1.py) · [部署复核](../docs/reports/C1_SECURITY_RELEASE_GATE.md)。
- GitHub Actions 定义 Python 3.12、PostgreSQL 16、Redis 7、Alembic、Ruff、真实集成 JUnit 禁跳过检查、pytest、Mock 评估、容器构建、依赖审核及 landing job。Dockerfile 和 Compose 是可复核配置。此前针对本 SHA 的 PR #12 的 push 和 PR checks 均成功，此处引用前次观察的历史 CI。 [CI](../.github/workflows/ci.yml) · [PR #12](https://github.com/lichangqing1/automotive-work-order-intelligence/pull/12) · [Dockerfile](../Dockerfile)。
- 本轮使用确定性 fixtures、历史离线输出和隔离容器，未测 live Jira、新模型、生产基础设施、TLS/密钥管理、Redis HA 或生产负载。生产与共享环境仍为 NO-GO，受控合成演示为 CONDITIONAL GO。 [发布复核](../docs/reports/C1_SECURITY_RELEASE_GATE.md)。

## 10. 技术缺口与优先级

1. 校正 RCA 弃答门禁分母与不可达阈值的组合，并为无 claim/有 claim 的支持率分别报告置信区间或分布。
2. 评测加入独立交叉复核、评审一致性与盲测记录。以需求为聚类单元处理三轮相关性，增加不同模型和未见业务类型。
3. 补充原始输出身份、数据集哈希和重评分配置的强校验。`source_index` 使用 dict，历史 raw 如有重复键会覆盖，缺项也可能回退到模板。本次 RCA 已独立核验 90 个身份全部覆盖，测试生成原始 AI 身份也有 90 条且唯一。
4. 模型假设与可执行性需要与人审理由和实际执行证据分别建指标。测试须覆盖持久化状态、真实测试 runner 和输入证据来源之间的界线。
5. 共享部署需验证端口隔离、TLS、密钥轮换、Redis 可用性、备份恢复、追踪与告警。外部调用若状态不明应对账，避免无条件重试。

## 11. 简历可引用的项目成果

- 在 30,000 行合成工单中注入五类 1,200 个预置缺陷，使用行索引 oracle 核对，当前受控配置检出 1,200/1,200，误报 0、漏报 0。
- 设计并验证测试提交契约，拒绝缺失 actuals、未知数据版本和未批准用例，为 PostgreSQL/Redis 故障场景保留可追踪审计。
- 对 30 条需求与 30 条 RCA 案例的三轮 gpt-5-mini 输出进行离线评测，按人工审核核对覆盖与活跃耗时，并保留两项 BLOCK 结论。
- 修复 RCA 指标中的空输出高分与引用粒度错误，对相同历史输出重算支持率从 94.52% 到 13.33%，建立确定性回归测试。

这些是项目级结果。写“我设计/实现”前请核对自己的实际开发与维护范围。证据见上文各节。

## 12. 不建议写入简历的声明

- 自主 Agent、动态规划、工具调用、Agent benchmark。
- 生产环境零缺陷、生产检测率 100%、生产性能或节省 49% 人力成本。
- AI 覆盖高于人工、RCA 支持率 94.52% 仍为当前结论、两套 AI 门禁通过。
- 自动执行所有 AI 生成用例、绝对 exactly-once 调用与计费、已验证生产部署或 Jira SLA。

## 13. SDET 项目经历建议

先描述模拟工单质量 oracle 与对账，然后用一个 pytest 回归展示“只有真实提交的结果能够形成通过记录”，最后用并发摄取、租约丢失或审核角色错误展示跨层验证。简历可写“构建 Python/FastAPI/PostgreSQL 质量验证链路，覆盖五类注入缺陷、实际结果校验、并发与失败审计”。面试中可展示测试参数、隔离数据库、证据链接与实际断言。

## 14. AI Test Engineer 项目经历建议

重点呈现“固定工作流 + schema + 人工审核 + 离线可重评分”。用 49.35% / 5.83% / 63.78% 对比描述覆盖结果，用 48.98% 人工活跃时间和 19.00% 端到端时间说明两个不同指标。以 RCA 修正案例展示测试评测器本身，并解释为何两套 BLOCK 应保留。

## 15. 技术面试追问

1. 需求版本、AI run、测试版本和 review ID 如何串联？
2. 如何证明 1,200 个失败行就是 1,200 个注入行？
3. 为什么 OTA 规则的 92 个失败不增加独立缺陷总数？
4. 为什么模板、AI、人工的覆盖率是宏平均，如何与微平均比较？
5. 184.10 秒和 292.30 秒分别包含什么？
6. 如何识别模型自报假设、实际人审拒绝及语义错误之间的差异？
7. 哪些输入会让 v1 的 citation 比率误导，v2 如何处理？
8. 为什么弃答策略在当前数据集无法达到 90%？
9. PostgreSQL 事务提交后 Jira 失败，哪一部分还能重试？
10. Redis 租约丢失时为什么必须检查持久化操作状态，何时能安全回放？
11. 怎样区分 Mock regression、历史离线重评分、重新向模型采样和生产验收？
12. CI 如何发现基础设施缺失导致的静默 skip？
