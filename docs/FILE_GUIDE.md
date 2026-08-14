# Andy 完整目录与文件说明

本文档逐项说明 Andy 项目中的文件。`.venv/` 内部是 pip 自动安装的第三方包，数量很多且不属于 Andy 自身代码，因此只说明该目录整体；其余 Andy 源码、配置、agent、skill 和 tool 均在下文逐项列出。

## 1. 顶层结构

| 路径 | 作用 |
|---|---|
| `.gitignore` | 忽略虚拟环境、Python 缓存、密钥和 Andy 运行产物，避免误提交。 |
| `.venv/` | Andy 专用 Python 3.12 虚拟环境，包含 Andy 及其全部第三方依赖。可由安装脚本重建。 |
| `LICENSE` | Andy 项目采用的 MIT 许可证。 |
| `README.md` | Andy 的中文快速使用说明。 |
| `pyproject.toml` | Python 构建、依赖、包发现和 `andy` 命令行入口配置。 |
| `design/` | 用户确认的界面设计稿、MOSS 视觉参考及桌面/平板/手机 QA 证据。 |
| `docs/` | 使用说明与目录文档。 |
| `frontend/` | React/Vite 图形工作台及本地静态构建产物。 |
| `runtime/` | 活跃配置和运行时数据；新会话、知识、项目结果以后都会写入这里。 |
| `scripts/` | Windows PowerShell 安装、检查和启动脚本。 |
| `src/` | Andy 自身源代码，采用标准 `src` 布局。 |
| `src/andy.egg-info/` | `pip install -e` 自动生成的 Andy 包元数据，可由安装脚本重建，不属于手写业务代码。 |
| `tests/` | 不联网的研究主流程与 Web API 回归测试。 |

## 2. 文档和脚本

| 文件 | 作用 |
|---|---|
| `docs/REFERENCE_README.md` | Andy 的完整 CLI、配置、研究模式和运行时参考。 |
| `docs/FILE_GUIDE.md` | 当前文件，即 Andy 的逐目录、逐文件说明。 |
| `docs/PROOF_DAG_EXECUTION.md` | 证明 DAG 的中文执行契约：原题复杂度路由、配置开关、规划/节点/组装工具边界、三维核验门槛、Run 内精确缓存、备用分支、旧链兜底、失败转移、前端投影和测试。 |
| `scripts/setup-andy.ps1` | 创建 `.venv`、安装 Python/Web 依赖、初始化 `runtime/`，并默认安装和构建 React 前端；`-SkipFrontend` 可只准备 CLI。 |
| `scripts/check-andy.ps1` | 检查 Andy 的实际导入路径、PDF/Web 依赖、模型提供商配置和前端构建入口。 |
| `scripts/start-andy.ps1` | 从 Andy 的虚拟环境启动 research/chat shell，并固定使用 Andy 自己的 `runtime/`。 |
| `scripts/start-andy-web.ps1` | 必要时构建前端，然后在回环地址启动单进程 Andy Web 服务；默认地址为 `127.0.0.1:8765`。 |

## 3. `src/andy/` 顶层 Python 文件

| 文件 | 作用 |
|---|---|
| `__init__.py` | 定义 `andy` Python 包并导出公共对象。 |
| `__main__.py` | 支持 `python -m andy` 的模块入口。 |
| `agent.py` | 兼容旧调用方式的 agent 入口薄封装。 |
| `app.py` | `AndyApp` 应用门面，连接配置、会话、memory、tool、skill 和 research workflow。 |
| `batch_runner.py` | 批量/非交互运行 agent 的轻量入口。 |
| `cli.py` | `andy` 控制台命令对应的兼容入口。 |
| `config.py` | 对新版 CLI 配置接口的兼容导出。 |
| `credentials.py` | API 凭据文件的读取、写入和环境变量解析。 |
| `defaults.py` | 旧接口使用的默认参数和默认路径。 |
| `json_schema.py` | 构造并校验模型结构化输出所需的 JSON Schema。 |
| `markdown_metadata.py` | 读取和规范化 Markdown 文档中的元数据。 |
| `model_tools.py` | 面向模型调用的 tool 辅助类型和转换逻辑。 |
| `andy_constants.py` | 默认配置、memory 规格、目录常量及 `AndyPaths` 路径模型。 |
| `andy_state.py` | 会话、消息、tool call 和 agent 执行状态的数据结构。 |
| `providers.py` | Offline、OpenAI compatible、OpenAI Responses、Azure OpenAI、Anthropic 等提供商实现；OpenAI-compatible Chat Completions 同时支持普通回复与结构化 JSON 的单请求流式输出，并分别转发 `reasoning_content` 和答案增量。 |
| `repl.py` | 旧版交互式 REPL 入口封装。 |
| `run_agent.py` | agent 主执行循环：调用模型、调度工具、流式事件、重试和研究自动运行。 |
| `structured_tasks.py` | 结构化任务声明和任务结果辅助类型。 |
| `utils.py` | JSON、文本、文件原子写入、slug 等通用函数。 |

## 4. `src/andy/agent_runtime/`

此目录实现 agent 的上下文、memory 和数学研究工作流。

| 文件 | 作用 |
|---|---|
| `__init__.py` | 标记 `agent_runtime` 子包。 |
| `auto_extract.py` | 从会话中自动提取值得长期保存的 memory。 |
| `context_manager.py` | 组装上下文、压缩历史、裁剪 tool 输出并管理 token 预算。 |
| `display.py` | 渲染 shell 启动横幅等终端文本。 |
| `extraction.py` | 从模型输出中提取结构化事实、结论和研究记录。 |
| `memory_manager.py` | 协调用户、项目、参考资料、结论等多层 memory 的更新与检索。 |
| `memory_provider.py` | 把静态规则、配置和 memory 注入模型上下文。 |
| `memory_schemas.py` | 定义 memory 条目及自动提取结果的数据结构。 |
| `model_metadata.py` | 解析模型的上下文窗口等元数据。 |
| `prompt_builder.py` | 构建系统提示词和每轮 agent 提示。 |
| `research_index.py` | 为研究记录建立和查询索引。 |
| `research_log.py` | 写入、读取、归档并汇总研究日志。 |
| `research_mode.py` | 定义 research 模式的策略和提示。 |
| `research_workflow.py` | 旧版兼容归档状态机；保留历史研究日志、checkpoint 和旧报告路径，新任务不再以它作为主流程。 |
| `review.py` | 对模型回答和研究输出执行复核。 |

## 5. 其他 Python 子包

### `src/andy/research/`

这是 Andy 当前的主研究流程，负责从输入问题一路运行到验证后的研究报告。

| 文件 | 作用 |
|---|---|
| `__init__.py` | 导出 `AndyResearchPipeline`、`ResearchInput` 和 `ResearchRun` 公共接口。 |
| `complexity.py` | 对原问题执行可解释的确定性复杂度路由，综合题面、主文档、所给答案、参考论文数量和研究要求，输出 `simple`/`standard`/`research`、分类理由和轻量路径资格；样式要求不会被误判成广泛量化命题，它只选择预算，不降低三维终验门槛。 |
| `execution_cache.py` | 实现线程安全、仅当前 Run 有效的精确搜索与核验缓存；以规范化 JSON 和 SHA-256 绑定完整调用输入，只缓存有内容的成功搜索和已完成的真实核验结论，基础设施错误不缓存，未通过证书不能放行正确性门槛。 |
| `proof_graph.py` | 提供无模型依赖的 `proof-graph-v1` 确定性校验、稳定拓扑排序、节点/证明接口哈希、下游节点查询和证书失效传播工具；拒绝重复/缺失/循环依赖、断开的必要节点、超限计划和规划阶段夹带证明正文。 |
| `models.py` | 定义主问题、独立参考论文输入、逐篇分析、跨文献关系、版本化问题评分、证明尝试、问题后继链和完整研究运行；同时保存 `ProofPlan`、主备分支、节点、追加式修订、冻结状态、版本绑定核验证书、回退详情、复杂度档案和执行统计。参考正文不会写入公开运行记录。 |
| `schemas.py` | 定义输入分析、参考论文分析、跨文献综合、单一活动问题草稿、五维/四维评分、单核心目标门禁、具体修改指令和简化步骤的结构化输出；证明部分另外分离规划节点、节点执行修订和最终组装 Schema，防止规划阶段直接生成整篇证明。 |
| `prompts.py` | 构建原题求解、参考论文逐篇分析、跨文献综合、新问题生成、评分、定向返修、证明和降阶提示词，并声明上传文档是不可信数据；原题研究要求只进入原题阶段，独立选题方向只进入新问题设计阶段，禁止相互倒灌。 |
| `scoring.py` | 保存全系统唯一的版本化评分契约：无参考语料时为 `v1` 四维评分，有参考语料时为 `v2-literature` 五维评分；同时定义通过阈值和硬门禁。 |
| `stage_agent.py` | 实现分阶段、有预算的 ReAct 工具循环；按需开放 Tavily，限制任意文件/跨会话读取并记录安全溯源。证明规划只能使用只读研究工具，节点生成不能自行调用验证工具，组装只能读取冻结节点；所有阶段均以 Schema 输出。模型运行时转发供应商返回的 `reasoning_content`，并在安全检查点注入运行中追加的 Prompt。 |
| `factory.py` | 集中装配生产环境的研究 Pipeline、阶段 Agent、ToolManager、SkillManager、会话和长期记忆，保证 Web 与 CLI 使用同一套能力。 |
| `documents.py` | 安全读取 PDF、Markdown、TeX、文本等用户资料；统一文件名清理、SHA-256 去重，以及单份 25 MiB、参考论文 8 篇、总计 64 MiB 的限制。 |
| `retrieval.py` | 为没有阶段 Agent 的兼容调用提供可选文献检索，并把检索结果规范化为证据记录；生产主链由阶段 Agent 在必要时调用 Tavily。 |
| `memory.py` | 召回研究者证明方法偏好、评分偏好、同项目已验证结论和失败路径；归档问题草稿的逐项评分理由、具体修改指令、论文依据与修改关系、跨文献缺口、成功结论和真实失败路径。 |
| `report.py` | 将原题结论、逐篇参考分析、论文异同和相近检索、新问题与论文的逐条关系、版本化评分理由、证明计划拓扑、分支角色、节点修订/冻结/失效链/缓存、未闭合节点、桥接命题、完整最终证书、旧链回退、失败原因和简化链渲染为 Markdown；PDF 导出复用同一份 Markdown。 |
| `pipeline.py` | 端到端主状态机：先对原问题做复杂度路由并独立核验或求解，再逐篇分析参考论文并综合异同；随后生成一个有来源联系的新问题，评分不过时最多定向返修两次，通过后建立证明 DAG，按拓扑逐节点证明与三维核验，延迟激活备用分支，组装冻结节点并终验。数学路线耗尽才进入旧多分支兜底和问题降阶；基础设施错误单独停止，不伪装成数学失败。每次图状态变化都会保存检查点、执行统计并发布 SSE。 |
| `cli.py` | 将 `andy solve` 接入主流程，解析主问题/主文件、可重复的 `--reference-file`、答案、原题 Prompt、独立 `--question-direction`、三档目标难度和最大简化次数。 |

### `src/andy/web/`

这是 React 工作台对应的本地 Web 服务。它只监听并接受回环地址请求，不把服务暴露到局域网。

| 文件 | 作用 |
|---|---|
| `__init__.py` | 导出 Andy Web 应用工厂和运行服务。 |
| `app.py` | 建立 FastAPI 路由，分别接收一份主文件和重复的 `reference_files`；在 multipart 解析前执行总请求限制，并完成数量、大小、SHA-256 去重、文件名、回环地址与跨站请求校验；另提供运行中追加 Prompt 的同 Run 接口。 |
| `service.py` | 管理单工作线程任务队列、协作式暂停、可选评分审阅/原地重评分、线程安全的运行中 Prompt 队列、事件历史和报告归属校验；公共 Run DTO 还以白名单方式公开 `complexity_profile`、`proof_graph_schema_version`、`proof_plans` 和 `execution_stats`，供前端实时展示计划、节点、证书和缓存，同时继续隔离上传正文、凭据、内部推理、原始 reviewer payload、本地路径及服务器异常细节。 |
| `cli.py` | 为 `andy web` 提供仅限回环地址的主机、端口参数和 Uvicorn 启动入口。 |

### `src/andy/agents/`

| 文件 | 作用 |
|---|---|
| `__init__.py` | 导出 agent 管理接口。 |
| `manager.py` | 发现、加载、安装和选择 agent 定义。 |

### `src/andy/gateway/`

| 文件 | 作用 |
|---|---|
| `__init__.py` | 标记 gateway 子包。 |
| `run.py` | 对外提供简化的单次运行入口。 |
| `session.py` | gateway 使用的会话对象和会话辅助逻辑。 |

### `src/andy/andy_cli/`

| 文件 | 作用 |
|---|---|
| `__init__.py` | 标记新版 CLI 子包。 |
| `commands.py` | 实现 provider、memory、skill、MCP 等 CLI 子命令。 |
| `config.py` | 配置数据类、runtime 初始化、配置读写及默认项目骨架生成。 |
| `dependencies.py` | 检查和安装主流程必需的 PDF 读取依赖；其余旧式向量和图调度后端保持可选。 |
| `main.py` | argparse 参数定义和 init/ask/shell/provider 等命令分发。 |
| `runtime_provider.py` | 根据配置实例化主模型、验证模型和归档模型 provider。 |
| `skills_config.py` | skill 配置接口的兼容导出。 |

### `src/andy/skills/`

| 文件 | 作用 |
|---|---|
| `__init__.py` | 导出 skill 管理接口。 |
| `manager.py` | 在本地目录中发现、加载和选择 skill。 |
| `skill_document.py` | 解析 `SKILL.md` 的 front matter、正文和触发信息。 |
| `skill_manage.py` | 安装、列出、更新、删除和审核运行时 skill。 |
| `template.py` | 新建 skill 时使用的 Markdown 模板。 |

### `src/andy/storage/`

| 文件 | 作用 |
|---|---|
| `__init__.py` | 标记 storage 子包。 |
| `dynamic_memory_store.py` | 读写会变化的用户、项目和参考资料 memory。 |
| `knowledge_store.py` | 使用 SQLite 保存经过确认的结论和知识条目。 |
| `knowledge_vector_store.py` | 可选用 LanceDB/ChromaDB 建立语义向量索引；未安装时使用无第三方依赖的本地哈希后端。 |
| `session_store.py` | 持久化 session、message、tool event、provider round 和 transcript。 |
| `skill_store.py` | 保存 skill 注册表、安装状态和审计事件。 |
| `static_context_store.py` | 读取 AGENTS、CLAUDE、配置等静态上下文。 |

### `src/andy/tools/`

| 文件 | 作用 |
|---|---|
| `__init__.py` | 标记 tools 子包。 |
| `catalog_tools.py` | 列出和加载 agent、skill、tool、MCP 定义。 |
| `file_tools.py` | 在 runtime/project 安全边界内读取文件。 |
| `knowledge_tools.py` | 新增和搜索知识库结论。 |
| `manager.py` | 统一注册并调用 Andy 工具。 |
| `mcp_bridge.py` | 启动 MCP server、发现 MCP tool 并转发调用。 |
| `memory_tools.py` | 展示和查询多层 memory。 |
| `path_utils.py` | 校验路径并防止工具越出允许的工作目录。 |
| `python_tools.py` | 在项目目录中运行 Python 脚本或安装额外包。 |
| `registry.py` | 建立工具注册表，并关联定义文件与 Python handler。 |
| `research_tools.py` | 记录研究尝试、失败路径、artifact 和每轮提交。 |
| `retrieval_tools.py` | 聚合 memory、knowledge 和 session 检索。 |
| `session_tools.py` | 列出会话并查询历史 session 记录。 |
| `skill_tools.py` | 把 skill 管理能力暴露给 agent。 |
| `verification_tools.py` | 假设、计算、逻辑和整体证明验证工具；逐维输出供应商返回的核验推理流、判定、理由、错误项与最终综合结论。 |

## 6. 内置 agent 定义

每个 agent 有两份：

- `src/andy/assets/agents/builtin/<名称>/AGENT.md` 是随代码发布的原始模板。
- `runtime/agents/builtin/<名称>/AGENT.md` 是当前运行时读取的活跃副本。

| 名称/文件 | 作用 |
|---|---|
| `andy-core/AGENT.md` | 默认求解优先 Agent；负责输入答案核验、原题求解、新问题生成、证明与最终报告。 |
| `research-control-loop/AGENT.md` | 控制长期科研闭环，包括质量门、失败记录、问题简化、重新求解和验证。 |

相关运行时文件：

| 路径 | 作用 |
|---|---|
| `runtime/agents/registry.json` | 记录可用 builtin/installed agent 及其元数据。 |
| `runtime/agents/installed/` | 用户后续安装自定义 agent 的位置，当前为空。 |

## 7. 内置 skill 定义

每个 skill 同样有发布模板和活跃副本：

- `src/andy/assets/skills/builtin/<名称>/SKILL.md`
- `runtime/skills/builtin/<名称>/SKILL.md`

下表逐个说明这两处同名文件。

| 名称/文件 | 作用 |
|---|---|
| `conclusion-manage/SKILL.md` | 整理、去重、更新和发布研究结论。 |
| `construct-counterexamples/SKILL.md` | 系统搜索反例并检验命题边界。 |
| `construct-toy-examples/SKILL.md` | 构造低维、有限或可计算的玩具例子。 |
| `cross-domain-explore/SKILL.md` | 从其他数学领域寻找类比、工具和可迁移结构。 |
| `direct-proving/SKILL.md` | 直接从定义与已知条件构造证明。 |
| `extract-conclusion-memory/SKILL.md` | 从会话中提取可长期保存的结论。 |
| `extract-project-claims/SKILL.md` | 提取项目中的命题、假设和待验证 claim。 |
| `extract-project-memory/SKILL.md` | 提取与当前研究项目长期相关的信息。 |
| `extract-reference-memory/SKILL.md` | 从论文、定理和外部资料提取 reference memory。 |
| `extract-user-memory/SKILL.md` | 提取用户偏好、背景和稳定要求。 |
| `identify-key-failures/SKILL.md` | 识别证明或研究路线中的关键失败点。 |
| `lemma-prover/SKILL.md` | 独立证明、重写或分解中间引理。 |
| `literature-survey/SKILL.md` | 逐篇分析用户参考论文，比较结果、假设、方法、差异和互补方向，并只在具体证据缺口存在时检索相近工作。 |
| `math-research-loop/SKILL.md` | 将原题处理、参考语料综合、来源可追踪的新问题生成、版本化评分、多分支证明、降阶和报告组织为完整研究循环。 |
| `memory-hygiene/SKILL.md` | 控制 memory 质量，避免保存噪声和重复信息。 |
| `memory-trigger-evaluator/SKILL.md` | 判断当前会话是否满足自动写入 memory 的条件。 |
| `pessimistic-verifier/SKILL.md` | 以最严格、最怀疑的方式寻找证明漏洞。 |
| `problem-generator/SKILL.md` | 从已核验的原题和跨文献缺口中生成自然、原创且可求解的新问题，并记录具体论文依据、实质修改与新颖性限制。 |
| `problem-refiner/SKILL.md` | 把模糊问题改写成定义清楚、可执行的研究任务。 |
| `problem-simplifier/SKILL.md` | 在证明受阻后保留失败原因，并构造严格更容易但仍有研究价值的后继问题。 |
| `problem-solver/SKILL.md` | 对明确的问题组织求解尝试。 |
| `proof-constructor/SKILL.md` | 把已经建立的引理整合为可独立核验的完整证明。 |
| `proof-corrector/SKILL.md` | 修复验证器发现的证明错误；无法修复时明确转入问题简化。 |
| `propose-subgoal-decomposition/SKILL.md` | 将主目标拆成可验证的子目标。 |
| `quality-assessor/SKILL.md` | 按 `v1` 四维或 `v2-literature` 五维契约评分，逐项解释重要性、原创性、可行性、结构自然性和文献依据，并执行硬门禁。 |
| `query-memory/SKILL.md` | 按当前任务检索相关历史 memory。 |
| `record-novelty/SKILL.md` | 识别并记录新颖结果及其证据。 |
| `research-consolidation/SKILL.md` | 汇总原题处理、新问题求解链、验证结论、失败原因和降阶关系。 |
| `strengthening-agent/SKILL.md` | 在已有结果上加强假设、结论或证明。 |
| `verify-correctness-assumption/SKILL.md` | 检查假设是否成立、必要且未被偷换。 |
| `verify-correctness-computation/SKILL.md` | 检查代数、数值和符号计算。 |
| `verify-correctness-logic/SKILL.md` | 检查推理链、量词和逻辑蕴含。 |
| `verify-overall/SKILL.md` | 对完整结果进行端到端最终验证。 |

相关运行时文件：

| 路径 | 作用 |
|---|---|
| `runtime/skills/registry.json` | 记录所有 builtin/installed skill、触发信息和状态。 |
| `runtime/skills/installed/` | 用户后续安装自定义 skill 的位置，当前为空。 |

## 8. 内置 tool 定义

每个 Markdown 工具定义也有两份：

- `src/andy/assets/tools/definitions/<文件>`
- `runtime/tools/definitions/<文件>`

Python 实现位于 `src/andy/tools/`；这里的 Markdown 文件负责告诉模型工具名称、参数和使用规则。

| 文件 | 作用 |
|---|---|
| `add_knowledge.md` | 将确认过的知识条目加入知识库。 |
| `assess_problem_quality.md` | 评估研究问题的清晰度、意义和可操作性。 |
| `commit_turn.md` | 提交本轮研究进度和结构化状态。 |
| `install_python_package.md` | 在 Andy Python 环境中安装研究脚本所需的包。 |
| `list_mcp_servers.md` | 列出可用 MCP server。 |
| `list_sessions.md` | 列出历史 Andy 会话。 |
| `load_agent_definition.md` | 读取指定 agent 的完整定义。 |
| `load_mcp_server_definition.md` | 读取指定 MCP server 的配置说明。 |
| `load_skill_definition.md` | 读取指定 skill 的完整内容。 |
| `load_tool_definition.md` | 读取指定 tool 的完整定义。 |
| `manage_skill.md` | 创建、安装、更新、列出或删除运行时 skill。 |
| `memory_overview.md` | 展示当前 memory 层级和可用内容概况。 |
| `pessimistic_verify.md` | 对结果执行悲观式严格复核。 |
| `query_memory.md` | 查询用户、项目、reference 和 conclusion memory。 |
| `query_session_records.md` | 查询指定历史 session 的消息和工具记录。 |
| `read_runtime_file.md` | 读取 runtime 或当前项目边界内的文件。 |
| `record_failed_path.md` | 记录已经失败的研究路线及原因。 |
| `record_research_artifact.md` | 登记证明草稿、计算结果等研究 artifact。 |
| `record_solve_attempt.md` | 保存一次求解尝试及其结果。 |
| `run_python_script.md` | 在受控项目目录中运行 Python 研究脚本。 |
| `search_knowledge.md` | 搜索已确认的结构化知识。 |
| `search_sessions.md` | 跨历史会话检索相关内容。 |
| `store_conclusion.md` | 保存经过验证的研究结论。 |
| `verify_correctness_assumption.md` | 调用假设正确性验证器。 |
| `verify_correctness_computation.md` | 调用计算正确性验证器。 |
| `verify_correctness_logic.md` | 调用逻辑正确性验证器。 |
| `verify_overall.md` | 调用整体正确性验证器。 |

## 9. MCP server 定义

每项同时存在发布模板 `src/andy/assets/tools/mcp/servers/` 和活跃副本 `runtime/tools/mcp/servers/`。

| 文件 | 作用 |
|---|---|
| `filesystem.md` | 文件系统 MCP server 的启动方式、边界和能力说明。 |
| `reference-library.md` | 文献/reference library MCP server 的定义。 |
| `tavily.md` | Tavily 网络搜索 MCP server 定义；需要 `TAVILY_API_KEY` 才会启用。 |

## 10. `runtime/` 配置与动态目录

### 顶层配置

| 路径 | 作用 |
|---|---|
| `runtime/AGENTS.md` | Andy 的全局 agent 指令。 |
| `runtime/CLAUDE.md` | 全局规则的兼容文件，会进入模型静态上下文。 |
| `runtime/config.yaml` | 供人阅读和上下文加载的当前配置摘要，由 `settings.json` 生成；不要只修改此摘要来切换执行器。 |
| `runtime/config/settings.json` | 权威运行配置；包含 provider、模型、agent、memory 和上下文参数。`agent.proof_execution_mode` 缺失时默认使用 `dag_v1_with_legacy_fallback`；可显式设为该值，或设为 `legacy` 紧急回滚，修改后需重启后端。 |
| `runtime/config/credentials.json` | 本地 API 凭据存储；`DEEPSEEK_API_KEY` 与 `TAVILY_API_KEY` 在这里分别填写，不要提交或分享。 |

### Memory

| 路径 | 作用 |
|---|---|
| `runtime/memory/MEMORY.md` | 全局 memory 索引。 |
| `runtime/memory/user/profile.md` | 用户稳定背景和资料。 |
| `runtime/memory/user/preferences.md` | 用户长期偏好。 |
| `runtime/memory/projects/active.md` | 活跃项目及跨项目信息。 |
| `runtime/memory/references/papers.md` | 论文类 reference memory。 |
| `runtime/memory/references/resources.md` | 其他资源类 reference memory。 |
| `runtime/memory/references/theorems.md` | 定理与数学事实 reference memory。 |
| `runtime/memory/feedback/corrections.md` | 用户纠错记录。 |
| `runtime/memory/feedback/explicit.md` | 用户明确要求保存的反馈。 |
| `runtime/memory/feedback/success_patterns.md` | 被验证有效的工作模式。 |
| `runtime/memory/audit/` | 后续 memory 写入的审计日志目录，当前为空。 |

### Knowledge、会话和数据库

| 路径 | 作用 |
|---|---|
| `runtime/knowledge/KNOWLEDGE.md` | 已确认知识的可读索引。 |
| `runtime/knowledge/entries/` | 后续写入的独立知识条目。 |
| `runtime/knowledge/vectors/` | 可选语义索引目录；启用 LanceDB/ChromaDB 后在首次使用时自动生成。 |
| `runtime/databases/` | session 等 SQLite 数据库；首次会话时自动生成。 |
| `runtime/sessions/` | 每次交互会话的 transcript、message 和 tool event；当前为空。 |

### 默认项目 `runtime/projects/general/`

| 路径 | 作用 |
|---|---|
| `AGENTS.md` | general 项目自己的 agent 指令。 |
| `rules.md` | general 项目的研究规则。 |
| `workspace/problem.md` | 当前正式问题陈述。 |
| `workspace/blueprint.md` | 尚未完全验证的证明蓝图。 |
| `workspace/blueprint_verified.md` | 通过最终验证后发布的证明蓝图。 |
| `reports/` | 后续最终报告输出目录，当前为空。 |
| `references/index.jsonl` | 项目参考资料索引，初始为空。 |
| `references/papers/` | 项目论文原文目录，当前为空。 |
| `references/notes/` | 项目文献笔记目录，当前为空。 |
| `references/surveys/` | 项目综述目录，当前为空。 |
| `memory/research_log.jsonl` | 逐条研究日志，初始为空。 |
| `memory/research_log_summaries.jsonl` | 研究日志阶段摘要，初始为空。 |

以后创建的新项目会在 `runtime/projects/<项目名>/` 下生成同样的结构。

## 11. 测试

| 文件 | 作用 |
|---|---|
| `tests/test_research_pipeline.py` | 使用确定性 fake provider 和 verifier 覆盖主研究流程、文档读取、评分门、原地重评分、验证、报告及问题简化，不需要网络或真实凭据。 |
| `tests/test_reference_corpus_pipeline.py` | 覆盖多参考论文逐篇分析、原题隔离、跨文献综合、来源 ID 校验、五维门禁、原地重评分不重跑前序阶段，以及报告中的论文依据与修改关系。 |
| `tests/test_research_scoring.py` | 验证新主链、兼容工作流和评分 Tool 使用完全一致的权重与硬门禁。 |
| `tests/test_research_memory.py` | 验证证明方法偏好、评分偏好、项目记录的召回、去重、安全清理和归档边界。 |
| `tests/test_research_stage_agent.py` | 验证分阶段工具白名单、参考分析/跨文献综合策略、调用预算、无 Tavily 时的降级、多分支证明和不可信文档安全边界。 |
| `tests/test_execution_cache.py` | 验证搜索/核验精确键覆盖全部正确性依赖、查询空白规范化、参数或 Schema 改变必定 miss、空/错误结果不缓存、真实失败证书可复用但不能过门。 |
| `tests/test_proof_graph.py` | 验证证明图 Schema、稳定拓扑排序、重复/缺失/循环依赖拒绝、节点/分支边界、规划正文隔离、接口哈希、下游失效、持久化与旧 Run 缺省字段。 |
| `tests/test_proof_graph_executor.py` | 验证 `x^3-x` 等简单原题路由、轻量失败升级、规划/节点/组装工具隔离、主分支按拓扑执行、备用分支延迟激活、两次定向修复上限、基础设施错误停止和 `legacy` 配置回滚。 |
| `tests/test_public_research_dto.py` | 验证复杂度、证明图、证书、回退和执行统计进入公共 DTO，同时内部推理、原始 reviewer payload 与绝对本地路径保持隐藏。 |
| `tests/test_research_report.py` | 验证 Markdown 报告包含计划大纲、拓扑、分支、节点修订/冻结/失效链/缓存、最终证书，并兼容没有 `proof_plans` 的旧 Run。 |
| `tests/test_web_api.py` | 使用本地 TestClient 和 fake provider 覆盖单主文件+多参考文件上传、流式体积限制、去重、任务队列、SSE、评分审阅、安全 DTO、报告权限、静态前端及回环安全边界。 |

运行：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## 12. `frontend/` 本地科研工作台

`frontend/` 是 Andy 的 React/Vite 图形界面。它把新建研究、实时证明和最终报告组成同一条用户流程，并通过 `/api/runs` 连接本地 Python 服务。

### 顶层与站点运行文件

| 文件或目录 | 作用 |
|---|---|
| `frontend/.openai/hosting.json` | Product Design 模板保留的 Sites 打包元数据；当前没有线上项目 ID，本地运行不依赖部署。 |
| `frontend/AGENTS.md` | 前端目录的实现约束，以及用户已经确认的三屏流程和 MOSS 黑金视觉决策。 |
| `frontend/design-qa.md` | 三屏设计对照、首轮问题修复、桌面/平板/手机验证和最终 QA 结论。 |
| `frontend/index.html` | Vite 页面入口，声明中文页面语言、Andy 标题和描述。 |
| `frontend/package.json` | React、Vite、Phosphor Icons 依赖及开发、构建、Sites 兼容测试命令。 |
| `frontend/package-lock.json` | npm 的确定性依赖锁文件，保证重新安装得到一致版本。 |
| `frontend/vite.config.mjs` | Vite 构建目录、开发服务器和 `/api` 到本地 Andy Web 服务的代理配置。 |
| `frontend/scripts/prepare-sites-build.mjs` | 构建后补齐 Sites 所需的 worker 与 hosting 元数据；不参与本地业务逻辑。 |
| `frontend/worker/index.js` | Sites 静态托管使用的单页应用回退 worker；本地开发服务器不调用它。 |
| `frontend/tests/unit/run-foundations.test.mjs` | 不启动浏览器即可验证 Run 快照合并、连续展示序号、稳定进度、运行时间、自动跟随、证明图 SSE 增量、旧 Run 兼容投影、依赖分层、三维核验中文标签、缓存事件与跨任务隔离；通过 `npm run test:unit` 运行。 |
| `frontend/tests/sites-worker.test.mjs` | 验证静态资源、单页回退、API 404 边界和 Sites 构建文件是否完整。 |

### `frontend/src/` 应用代码

| 文件 | 作用 |
|---|---|
| `frontend/src/main.jsx` | 创建 React 根节点并加载全局样式。 |
| `frontend/src/App.jsx` | 管理三屏导航、活动任务、历史记录、SSE 更新、暂停/恢复、运行中 Prompt、评分反馈、详情弹窗和真实 API/演示数据切换。 |
| `frontend/src/styles.css` | 只负责按顺序汇入拆分后的样式文件。 |
| `frontend/src/lib/api.js` | 封装任务创建，把主文件写入 `file`、多篇参考论文重复写入 `reference_files`，并分别提交原题研究要求、生成问题的方向、目标难度与证明模式；同时处理列表、快照、SSE、运行中 Prompt、可选评分审阅和报告下载，接收 Run 时统一规范化证明图字段。 |
| `frontend/src/lib/proofPlanProjection.js` | 规范化完整 `proof_plans`，把稀疏 `proof_graph` SSE 转成计划补丁，并把旧 Run 的分支尝试投影为兼容计划；统一冻结、修订、失败、缓存和三维证书，按依赖分层。跨快照补丁合并由 `runProjection.js` 完成，旧记录不会被伪造成已冻结或已命中缓存。 |
| `frontend/src/lib/runProjection.js` | 按 Run、计划、分支、节点和修订 ID 合并快照与 SSE 补丁，防止短暂空快照抹除已取得的答案、评分、冻结节点和历史修订，并隔离不同任务的数据。 |
| `frontend/src/lib/activityProjection.js` | 把证明图、核验和其他里程碑事件压缩成固定中文字段的活动摘要；不把原始推理流当成右侧活动记录。 |
| `frontend/src/data/demo.js` | 包含逐篇参考分析、跨文献关系、五维评分和论文依据的可复现演示数据；只用于预览和无服务时的视觉检查。 |

### `frontend/src/components/` 共用组件

| 文件 | 作用 |
|---|---|
| `Brand.jsx` | 使用 Phosphor Atom 图标渲染统一的 Andy 品牌标记。 |
| `Sidebar.jsx` | 研究历史、历史/归档切换、新建、刷新、运行状态和移动端抽屉。 |
| `StageTracker.jsx` | 把后台细阶段归一化成“原题求解与核验—文献与新问题—新问题评分—多分支证明—核验与降级—报告”六步进度。 |
| `ProofPlanPanel.jsx` | 把正式新问题的节点按依赖层展示，实时标明当前节点、主/备用/最终采用分支、修订记录、三维核验摘要、冻结、失败、定向修复、失效状态、缓存状态和最终证书结论；工作台常开，报告页可折叠。完整计划与证书审计内容仍由 JSON/Markdown 报告承担。 |
| `ScorePanel.jsx` | 根据 `v1`/`v2-literature` 动态显示四维或五维评分、每项理由、门禁结论、最近已有工作及新问题与论文的依据/修改关系。 |
| `LiteraturePanel.jsx` | 在工作台和报告中复用逐篇参考论文卡片、共同点、差异、互补关系、研究缺口、来源间关系和按需检索到的相近工作。 |
| `ResearchTrace.jsx` | 统一研究阶段与工具中文标签，按模型轮次聚合供应商返回的 `reasoning_content` 和阶段输出，顺序展示独立核验过程，并在任务完成后自动折叠供用户回看。 |
| `DetailDialog.jsx` | 显示证明、引理或完整问题链的可关闭详情弹窗。 |

### `frontend/src/views/` 三个主视图

| 文件 | 作用 |
|---|---|
| `IntakeView.jsx` | 论文/开放问题模式、一份主文件上传、最多 8 篇参考论文的多选/追加/去重/逐个移除、总大小提示、原题研究 Prompt、独立“生成问题的方向”、简单/标准/研究级目标难度、可选答案与任务创建；评分后人工暂停默认关闭，可在研究设置中显式开启。 |
| `WorkbenchView.jsx` | 实时阶段、运行中追加 Prompt、原问题、核验后最终答案、参考论文综合、新问题论文联系、动态评分、证明计划与逐块核验、工具溯源、当前阻碍、评分反馈和证据。 |
| `ReportView.jsx` | 原问题及其核验后最终答案、可折叠模型推理与验证过程、可折叠证明计划、逐篇与跨文献分析、Andy 新问题的论文依据和实质修改、逐项评分理由、多分支失败、降阶子问题及 Markdown/JSON/PDF 导出。 |

### `frontend/src/styles/` 样式分层

| 文件 | 作用 |
|---|---|
| `tokens.css` | MOSS 黑金设计令牌：背景、面板、边框、金色、状态色、间距、圆角和侧栏宽度。 |
| `base.css` | 全局重置、字体、焦点、滚动条、主按钮、辅助按钮与减少动画支持。 |
| `shell.css` | 应用外壳、320 px 侧栏、历史卡、移动头部和详情弹窗。 |
| `views.css` | 新建研究、证明工作台和研究报告三个视图的桌面布局与组件外观。 |
| `responsive.css` | 1180、980、700 px 断点下的桌面收缩、平板重排和移动抽屉布局。 |

`frontend/node_modules/` 是 npm 自动安装的第三方包；`frontend/dist/` 是 `npm run build` 自动生成的构建产物，两者都不是需要人工审阅的 Andy 源代码。

## 13. `design/` 设计基准与 QA 证据

### `design/references/`

| 文件 | 作用 |
|---|---|
| `moss-v4-reference.png` | 用户自己的 MOSS 第四版界面截图，用来确定 Andy 的黑金视觉语言。 |
| `andy-option-1-intake.png` | 用户确认的新建研究入口设计稿。 |
| `andy-option-2-workbench.png` | 用户确认的实时证明工作台设计稿。 |
| `andy-option-3-report.png` | 用户确认的研究报告和问题降阶链设计稿。 |

### `design/qa/`

| 文件 | 作用 |
|---|---|
| `intake-implementation.png` | 1440×1024 新建研究页实现截图。 |
| `workbench-implementation.png` | 1440×1024 证明工作台实现截图。 |
| `report-implementation.png` | 报告页第一轮实现截图，保留用于记录修复前状态。 |
| `report-implementation-v2.png` | 修复顶部间距后的报告页最终实现截图。 |
| `intake-comparison.png` | 新建研究确认稿与实现的同画布并排对照。 |
| `workbench-comparison.png` | 证明工作台确认稿与实现的同画布并排对照。 |
| `report-comparison.png` | 研究报告确认稿与修复后实现的同画布并排对照。 |
| `intake-mobile.png` | 390×844 移动端新建研究页验证截图。 |
| `mobile-sidebar.png` | 移动端研究历史抽屉打开状态验证截图。 |
| `workbench-tablet.png` | 768×1024 平板工作台重排验证截图。 |
| `final-backend-intake.png` | 由最终 FastAPI 单服务托管前端后保存的新建研究页联调截图。 |

## 14. 未纳入仓库的内容

以下内容不是启动所必需，因此不纳入 GitHub 源码仓库：

- 本机仓库元数据、临时分支引用和开发缓存。
- 本机 `.venv/`、`__pycache__/` 和其他缓存。
- 本机工作区中的领域专用实验目录及其中 PDF、研究报告和 Markdown 产物。
- 本机运行目录中的 databases、knowledge、memory、projects、sessions 等历史运行数据。
- 本机工作区的其他 PDF、输出目录和临时目录。
