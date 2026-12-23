# AI 项目技术审计与简历证据报告

## 1. 项目概况

审计基准为 `automotive-work-order-clean`，分支 `fix/evidence-locale-navigation`，提交 `fba9de4d14b5657f25170dc35fbaf52cf6d5d9e3`。沿用此前实际开发与验证的工作树。审计开始时，跟踪文件和索引干净，已有未跟踪的 `reports/automotive_ai_technical_audit.md`。旧工作区是较早的快照。以下结论适用于所列提交。

项目解决汽车工单质量规则、需求到测试结果追踪，以及 AI 生成资产的审核与评估问题。根据 API 权限和界面实际能力，主要使用者可分为执行摄取、分析或生成的操作者，负责批准的审核者，查看指标与记录的读者，以及负责恢复的管理员。真实用户规模和组织采用情况待确认。

完成度为可运行、可集成验证的工程原型。工单质量、需求版本、测试提交和 AI 审核链路已实现。生产部署与运营条件未通过验收，两项历史 AI 质量策略仍为 **BLOCK**。Streamlit 提供指标、运行记录、历史案例和实验查看，不覆盖全部写入业务。双语 landing 是交互演示和证据展示，实际业务写入通过 FastAPI。 [API](../src/automotive_quality/api/v1.py) · [权限](../src/automotive_quality/api/authorization.py) · [仪表板](../dashboard/app.py) · [发布复核](reports/C1_SECURITY_RELEASE_GATE.md)

## 2. 架构与核心流程

代码采用模块化单体。FastAPI 请求依赖管理身份、权限和 Redis 准入。应用服务协调工作流和事务。域层负责规则、输出契约与评分，基础设施层提供 SQLAlchemy、数据源、SQL 与外部系统适配。PostgreSQL 保存业务与审计状态，Redis 保存限流计数和并发租约。

| 流程 | 调用与数据流 |
|---|---|
| 合成工单到质量结果 | `scripts/run_enterprise_platform.py` → `PlatformRuntime.execute` → `evaluate_rules`，按规则失败行隔离 → `ingest_generated_dataset` → `dataset_reconciliation` 与 `SQLAssetExecutor`。版本、快照、摄取尝试和 DQ 结果进入 PostgreSQL。 |
| 导入到 AI 分析 | `v1.import_jira_requirement` → `AITestingWorkflow.import_requirement` → `IssueTracker.get_issue` → `RequirementVersion`。按内容哈希复用最新同内容版本。版本分析调用 `AITestingWorkflow.analyze`，直接分析路由则直接调用 `AIWorkflowService.analyze_requirement` 并记录 AI run，无需求版本绑定。 |
| 生成到审核 | `v1.generate_persisted_tests` → `AITestingWorkflow.generate_tests`，缺分析时先分析 → `AIWorkflowService.generate_tests` → Prompt 与 provider → `GeneratedTestSuite`。平台为候选分配持久 ID，创建 `TestCaseVersion` 和 `ReviewRequest`。先提交业务记录，再尝试外部同步。审核人绑定、独立性与决策由路由及应用逻辑验证。 |
| 提交结果到 RCA | `v1.launch_test_run` → `AITestingWorkflow.execute`，检查需求归属、已批准版本、数据集版本和完整 actuals → 比较提交值与预期 → `TestRun/TestResult`。失败结果可附加 RCA 和缺陷同步记录。该接口记录和校验执行证据，通用步骤执行器未实现。 |
| 检索 | `v1.search` → `RetrievalService.search` → `PostgresCaseRepository.list_cases` 按数据版本取案例 → `TfidfRetriever.build/search` → 按余弦相似度返回工单。 |
| 离线实验到证据 | `run_test_generation/run_rca` → 生成或读取原始结果 → 匹配人工审核 → `test_generation_metrics/rca_metrics` → 聚合 → `evaluate_quality_gates`。可通过 `persist_experiment` 保存实验及指标，API 可查询记录。 |

[运行时](../src/automotive_quality/application/runtime.py) · [路由](../src/automotive_quality/api/v1.py) · [测试编排](../src/automotive_quality/application/ai_testing_workflow.py) · [检索](../src/automotive_quality/domains/retrieval/service.py) · [实验](../scripts/run_ai_value_experiment.py) · [数据库模型](../src/automotive_quality/infrastructure/database/models.py)

## 3. 已实现功能清单

| 功能 | 实现、技术与位置 | 状态 | 可验证证据 |
|---|---|---|---|
| 数据质量与对账 | pandas 规则、版本化摄取、SQL 校验。见 `PlatformRuntime.execute`、`domains/data_quality/service.py::evaluate_rules` | 已实现 | 合成行级 oracle、对账与版本隔离测试 |
| 需求分析及测试建议 | `AIWorkflowService.analyze_requirement/generate_tests`。FastAPI、Prompt YAML、OpenAI 或 Mock | 已实现 | `test_ai_workflows.py`、`test_v1_api.py` |
| 结构化输出 | Pydantic `RequirementAnalysis`、`GeneratedTestSuite`、`AIRootCauseAnalysis`；`OpenAIProvider.generate_structured` 传 `text_format` | 已实现 | `test_openai_provider.py`、`test_ai_workflows.py` |
| 人工审核与执行结果校验 | `AITestingWorkflow.generate_tests/execute`、`v1._bind_reviewer`；SQLAlchemy 持久化版本与审核 | 已实现 | `test_generated_test_identity.py`、`test_test_execution_integrity.py`、`test_api_authorization.py` |
| 检索增强 | 检索和确定性综合已实现。历史案例从 PostgreSQL 读取，scikit-learn TF-IDF 排序，`assist_resolution/build_rca` 用规则生成建议；未找到该检索链把 top-k 注入 LLM 的入口 | 部分实现 | `test_v1_api.py` 的检索契约和无数据分支；`test_automotive_ai.py` |
| LLM RCA | `AIWorkflowService.analyze_rca` 接收调用方证据，`_validate_rca_output` 检查引用归属及结构一致性 | 已实现 | `test_rca_runtime_validation.py`、历史报告 |
| AI 评测与门禁 | `run_ai_value_experiment.py` + `domains/evaluation/ai_value.py`。审核完整性、指标聚合、阈值策略 | 已实现 | `test_ai_value_review_completeness.py`、`test_rca_metric_integrity.py` |
| 审计、幂等与并发限制 | `AIRunRepository` 独立写审计；`AIOperationStore` 记录请求状态；`RedisRateLimiter` 跨客户端限流和租约 | 已实现 | 对应 API/unit 与 PostgreSQL/Redis 集成测试 |
| 通用测试步骤执行、向量数据库、自主 Agent | 对应运行入口和实现未找到。Celery/pgvector 出现在范围说明，计划状态待确认 | 未实现 | `AITestingWorkflow.execute`、检索服务、提供方接口与依赖声明 |

## 4. 测试与质量工程

本轮在 Python 3.12.10 收集 253 个测试节点（38 个模块，36 个带参数 ID 的实例），用时 1.85 秒，退出 0。使用 Mock provider 和本地 tracker，全量回归 **238 通过、15 跳过、0 失败、0 错误**，52.56 秒，退出 0。15 项跳过源于本轮未接入 PostgreSQL/Redis（14 项）及 Live Jira（1 项）。本轮语句覆盖 88.60%（3071/3466），分支覆盖 73.15%（436/596），覆盖范围为两个 Python 源包。

```bash
.venv/bin/pytest --collect-only -q -p no:cacheprovider
mkdir -p results/runtime/local-audit
COVERAGE_FILE=results/runtime/local-audit/.coverage .venv/bin/pytest -q -rs -p no:cacheprovider \
  --junitxml=results/runtime/local-audit/junit.xml \
  --cov=automotive_quality --cov=automotive --cov-branch \
  --cov-report=xml:results/runtime/local-audit/coverage.xml
```

运行前设置 `LLM_PROVIDER=mock`、`ISSUE_TRACKER=local`，清除数据库、Redis 测试地址及 Live Jira 环境变量。本轮证据见 收集清单（本地私有证据，未随公开版本发布）、JUnit（本地私有证据，未随公开版本发布）、覆盖率（本地私有证据，未随公开版本发布） 和 pytest 日志（本地私有证据，未随公开版本发布）。这些是本机临时路径。

同一提交的既有本地审计采用新建 PostgreSQL 16 / Redis 7 容器，执行 **252 通过、1 跳过、0 失败、0 错误**，81.75 秒，退出 0。共有 15 个不同的真实基础设施测试节点通过，其中有一个 PostgreSQL 测试也使用 Redis，Live Jira 是唯一跳过项。语句覆盖 90.22%（3127/3466），分支覆盖 75.50%（450/596）。新库迁移到 `20261112_0006`，`alembic check` 无新增迁移操作。这是独立的历史运行证据。 历史审计（本地私有证据，未随公开版本发布） · JUnit（本地私有证据，未随公开版本发布）

- **单元和负向测试**使用假 SDK、`MockProvider`、`monkeypatch`、`pytest.raises` 及参数化数据，覆盖超时、流读取异常、schema 缺字段、无授权证据引用和错误状态。 [模型适配器测试](../tests/test_openai_provider.py) · [RCA 运行校验](../tests/test_rca_runtime_validation.py)
- **API 业务流程测试**使用 TestClient、依赖替换、SQLite 和本地 tracker，测试导入、生成、审核、结果、缺陷及追踪。它覆盖跨层业务流程，浏览器到生产栈尚无等价验收证据。 [API 测试](../tests/test_v1_api.py)
- **真实服务测试**用独立 Session、线程和 Barrier/Event 控制竞争；Redis 用 UUID key 前缀及独立客户端清理自己的键。关键断言包括记录唯一、一次 provider 执行、成功回放和租约丢失后 AMBIGUOUS。 [摄取](../tests/integration/test_postgres_ingestion_retry.py) · [AI 幂等](../tests/integration/test_postgres_ai_operation_idempotency.py) · [Redis](../tests/integration/test_redis_rate_limits.py)
- **安全**覆盖认证、权限、审核独立性、限流、输入大小、外部错误清理。RCA 能拦截伪造或错误归属的 ID，语义正确性仍由人工和 gold 证据核验。 [安全测试](../tests/test_security_hardening.py) · [授权测试](../tests/test_api_authorization.py)
- **CI** 在 push/PR 执行 Ruff、迁移、PostgreSQL 与 Redis 集成、pytest、Mock 回归，另有依赖审核、Docker build、前端 lint/build 测试。两组基础设施测试读取 JUnit 并拒绝零用例或跳过。工作流定义没有部署步骤。 [CI 配置](../.github/workflows/ci.yml)

## 5. 工程设计与技术深度

- **可追溯业务状态**。摄取按数据版本和源内容指纹处理，数据版本、需求版本、候选版本、审核与结果均有显式身份。测试提交必须匹配版本与 actuals，请求重放由持久操作记录、唯一性和请求哈希共同约束。 [摄取](../src/automotive_quality/domains/work_orders/ingestion.py) · [幂等](../src/automotive_quality/application/ai_operations.py)
- **多事务边界**。生成候选与待同步链接先提交，外部 Jira 失败可单独记录和重试。独立 `AIRunRepository.save/mark_failed` 区分模型执行和业务事务失效。Redis 租约、PostgreSQL 和外部 API 不构成原子事务。 [工作流](../src/automotive_quality/application/ai_testing_workflow.py) · [仓储](../src/automotive_quality/infrastructure/database/repositories.py)
- **以适配器替换依赖**。`LLMProvider` 和 `IssueTracker` 独立于具体供应商。OpenAI 适配器本体主要负责连接、结构化结果和重试，业务校验在人审/域层。 `Settings` 提供环境配置，Docker Compose 支持本地 API、PostgreSQL 和 Redis。 [提供方接口](../src/automotive_quality/domains/ai/providers/base.py) · [设置](../src/automotive_quality/shared/config.py) · [Compose](../docker-compose.yml)
- **可观测性**。AI run 记录模型、版本、Prompt 哈希、输入哈希、耗时、状态及输出；安全事件与外部同步使用专门日志和清理逻辑。当前证据支持按 ID 对账，集中追踪、告警和生产日志留存待确认。 [模型定义](../src/automotive_quality/infrastructure/database/models.py) · [日志](../src/automotive_quality/shared/security_logging.py)

## 6. AI 工程能力与历史实验

`AIWorkflowService._run` 通过 `PromptRegistry.load` 加载版本化 YAML，将需求或证据编码到标明不可信的数据块，再交给 `OpenAIProvider.generate_structured` 或 `MockProvider`。OpenAI 走 Responses API，返回解析后的 Pydantic 模型；SDK stream 读取和 schema 校验失败有受限重试。代码未发现模型工具调用、自主规划或自主选择动作。Jira 与数据库由确定的 Python 逻辑调用。

检索中的稀疏向量来自 TF-IDF，当前无模型 embedding、pgvector/向量库及 top-k→LLM 的证据。LLM RCA 使用请求证据并验证引用，属于受证据约束的固定工作流。Pydantic 负责字段和结构，内容的事实正确性与是否支持 claim 需要独立评测。 [Prompt](../src/automotive_quality/domains/ai/prompts.py) · [AI 工作流](../src/automotive_quality/domains/ai/workflows.py) · [OpenAI](../src/automotive_quality/domains/ai/providers/openai.py) · [检索基线](../src/automotive_quality/baselines/lexical_retrieval.py) · [规则综合](../src/automotive_quality/baselines/deterministic_ai.py)

| 实验 | 证据与结果 | 解释边界 |
|---|---|---|
| 测试生成 | 30 条需求 × 三轮，历史报告记录 gpt-5-mini、OpenAI、任务 Prompt v2，历史离线重算审核 1122/1122。AI/模板/人工覆盖分别 49.35% / 5.83% / 63.78% | 每需求场景覆盖比例宏平均，AI 低于人工。BLOCK。 |
| 工时 | 人工独立设计平均 360.87 秒 vs AI 条件下人工审核 184.10 秒，人工活跃耗时降幅 48.98%。加入生成时间后端到端降幅 19.00% | 基准记录的耗时，无生产成本或人员节省证据。 |
| RCA | 30 案例 × 三轮，同输出 v1 94.52%→v2 13.33% 支持率，v2 无支持 76.67%、根因准确 0% | 纠正评分粒度，不代表模型改变。两种评分均 BLOCK。 |
| CI Mock 回归 | `evaluation/datasets/ai_baseline.json` 各 1 条需求分析及 RCA 条目，`evaluate_mock_baseline` 运行 | 适合契约回归。真实模型实验与当前运行分开。 |

[实验清单](../artifacts/ai_value/manifest.json) · [需求数据](../evaluation/ai_value/requirements.jsonl) · [RCA 数据](../evaluation/ai_value/rca_cases.jsonl) · [指标修正](reports/RCA_METRIC_INTEGRITY_V2_COMPARISON.md) · [门禁](../configs/ai_value_policies.yaml)

## 7. Codex 与个人贡献边界

代码、Git 提交、测试及产物证明项目包含可运行的实现和可复核的修复。例子包括 `f942f93` 缺失实际结果假阳性、`b36b633` 评审完整性、`b22394b` RCA 评分纠正、`70dcb9b` AI 操作重放。提交身份不能区分 Codex 生成、开发者编写、审查和决策责任。

待开发者确认的问题：

1. 哪些需求、设计方案和取舍由你提出？有哪些 issue、评审记录或草稿可证实？
2. 哪些代码、测试 oracle、样本 gold 和门禁阈值由你撰写、修改或复核？
3. 你是否亲自复现缺陷、解释修复前后行为并跟踪 CI？能否现场重新完成一个例子？
4. 人审、耗时测量和数据收集由谁执行，评审者人数及方法是什么？
5. 哪部分是 Codex 产出、你负责验证的，哪部分由你独立实现？你能独立调试哪些模块？

## 8. SDET 简历价值

评分对象为仓库证据。5 分表示有可运行实现，8 分表示可通过源码、负向或集成用例与记录交叉验证，10 分还需更完整的生产或规模验证。

| 维度 | 分数 /10 | 依据 |
|---|---:|---|
| 测试开发能力 | 9 | 缺陷 oracle、结果提交状态与评测器回归 |
| Python 工程能力 | 8 | typed schemas、协议、依赖注入、事务及迁移 |
| 自动化测试能力 | 9 | 253 个收集节点，真实服务回归及 CI 零跳过门禁 |
| 系统设计与模块化 | 8 | 明确 API/域/基础设施分层，显式治理和事务边界 |
| AI 应用工程 | 7 | 版本化 Prompt、结构化模型输出、运行审计与人工审核 |
| AI 评测能力 | 9 | 真人审核基线、离线重评分、原始与修正口径保留 |
| 工程完整度 | 8 | CI、迁移、可测部署配置、风险记录，生产验收未完成 |
| 面试可验证性 | 9 | 可复现数字、回归用例、可定位的 Git 修复 |

优先写入四项工程成果：

1. 受控工单缺陷注入与行级 oracle。既有审计在 30,000 合成行上复测 1,200/1,200，FP/FN 均为 0。
2. pytest API、事务、真实并发和 CI 自动化，具体讲一次并发摄取或 AMBIGUOUS 防重试。
3. 需求、审核、测试版本与真实提交结果的追踪，讲清批准状态和数据库回滚。
4. 离线 AI 评测与 RCA 评分纠偏，保留两套 BLOCK 及对模型质量的解释边界。

避免采用自主 Agent、向量数据库 RAG、生产准确率、生成用例自动执行、绝对 exactly-once、节省约 49% 生产人力等声明。 既有规模验证（本地私有证据，未随公开版本发布） · [结果完整性测试](../tests/test_test_execution_integrity.py) · [评分比较](reports/RCA_METRIC_INTEGRITY_V2_COMPARISON.md)

## 9. 技术风险与不足

| 优先级 | 风险与证据 |
|---|---|
| 高 | 针对生产推广，历史 AI 测试生成和 RCA 策略均 BLOCK。弃答当前用所有案例做分母，5/30 个本应弃答的案例使理论上限 16.67%，低于 90% 阈值。该定义应校准，其他失败条件仍独立成立。 [评分](../src/automotive_quality/domains/evaluation/ai_value.py) · [策略](../configs/ai_value_policies.yaml) |
| 高 | 跨外部系统的成功、回放与 side effects 存在时间窗口。进程在外部执行后失效时需要对账。生产 TLS、Redis 可用性、密钥交付和恢复机制尚待验证。 [发布评审](reports/C1_SECURITY_RELEASE_GATE.md) |
| 中 | 假设率来自模型自报，当前可执行率用步骤与预期非空代理，RCA 证据支持是结构化 gold 校验。重评分索引用 dict 构建，重复输出身份可能被折叠，缺项可能回退到基线。应分开验证出样完整性与审核完整性。 [评分脚本](../scripts/run_ai_value_experiment.py) |
| 中 | `RetrievalService.search` 每次从数据库取案例后重建 TF-IDF，未发现向量库或跨请求索引复用；大数据集开销需实际压测。 [检索](../src/automotive_quality/domains/retrieval/service.py) |
| 中 | 主要业务集成覆盖了假模型与本地 tracker，live Jira、提供方线上行为、浏览器全链路、负载与生产故障恢复待确认。 [测试目录](../tests/integration/) |
| 低 | 个别 API 测试模块共享 SQLite 实例，需避免用例依赖执行顺序。覆盖率可定位遗漏，但不直接度量断言强度。 [API 测试](../tests/test_v1_api.py) |

## 10. 最终证据表

| 技术能力 | 实际实现 | 代码证据 | 测试证据 | 完成状态 | 简历可信度 |
|---|---|---|---|---|---|
| 工单质量 | 可控注入、规则检测、对账 | `synthetic.generate_dataset`、`PlatformRuntime.execute` | `test_enterprise_data_quality.py`、既有 30k 复测 | 已实现 | 高，注明合成基准 |
| API 测试与审核 | 实际结果校验、审核独立性 | `v1.launch_test_run`、`AITestingWorkflow.execute` | `test_test_execution_integrity.py`、`test_api_authorization.py` | 已实现 | 高 |
| PostgreSQL / Redis | 事务、版本、请求回放、限流、租约 | `AIOperationStore`、`RedisRateLimiter` | `tests/integration/`、同提交既有实测 | 已实现 | 高，注明隔离环境 |
| 模型输出 | Prompt、结构化校验与 AI 审计 | `PromptRegistry`、`OpenAIProvider`、`AIRunRepository` | `test_openai_provider.py`、`test_ai_run_audit_durability.py` | 已实现 | 高，区分历史真实模型和本轮 mock |
| 检索增强 | TF-IDF、规则综合 | `RetrievalService`、`assist_resolution` | `test_v1_api.py` 的检索场景 | 部分实现 | 高，限于词法检索 |
| AI 评测 | gold、人工基线、RCA 评分重算 | `test_generation_metrics`、`rca_metrics` | `test_rca_metric_integrity.py`、发布证据 | 已实现 | 高，注明 BLOCK |
| CI 与部署 | CI 测试门禁、构建、迁移 | `.github/workflows/ci.yml`、`Dockerfile` | 本地回归、同提交既有 CI 与服务记录 | CI 已实现，生产部署待确认 | 高，限于 CI |

### 中文 SDET 项目描述草案

**汽车工单质量与 AI 辅助测试平台｜Python、FastAPI、pytest、PostgreSQL、Redis**

- 搭建工单质量测试链路，覆盖缺失字段、非法状态和优先级、时序错误、重复工单五类缺陷。在 30,000 行合成工单上通过行级 oracle 验证检出 1,200/1,200 个预置缺陷。
- 使用 pytest 验证 API、人工审核权限、数据版本、实际结果提交、事务回滚和并发幂等。结合 GitHub Actions 与独立 PostgreSQL/Redis 服务执行回归，关键集成用例跳过时阻断 CI。
- 对测试生成与 RCA 各 30 条样本的三轮保存输出做离线评测；复核并修正 RCA 证据支持指标，对同一批历史输出从 94.52% 重算为 13.33%，保留两项 BLOCK，并以确定性用例覆盖修正行为。

以上动词需按本人实际职责采用；只负责验证或评审时，可以使用“验证”“复核”或“参与”。
