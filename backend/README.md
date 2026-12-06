# 知枢 RAG 后端

更新：2026-12-06。基于上一阶段的 FastAPI、SQLite 和原文件目录，按顺序实现了真实解析、云模型适配、向量检索、LangChain 流式问答、访问范围和用量日志。

## 实现与验收状态

| 步骤 | 已实现 | 验证情况 |
| --- | --- | --- |
| 1. 真实解析与云端 OCR | PDF 文字、表格及页码；DOCX 正文、表格、图片 OCR；XLSX/XLS 与 CSV；图片和扫描 PDF 调用视觉 OCR | Word、PDF、Excel 真实解析通过；百炼中文/英文图片 OCR 真实调用通过 |
| 2. Embedding、索引、检索、Rerank | 通义兼容 Embedding、SQLite 持久化向量、精确余弦检索、百炼原生 Rerank、原件来源 | 百炼真实 Embedding、持久化索引、语义检索和 qwen3-rerank 通过合成资料验收 |
| 3. LangChain 问答与流式输出 | LangChain Runnable 检索、ChatPromptTemplate + ChatOpenAI、逐段 SSE、历史会话、引用、停止、失败记录 | qwen-plus 真实流式输出、回答事实、原文引用、历史和实际 Token 已通过 API 及侧边页面验收 |
| 4. 密钥、权限、真实用量 | Fernet 加密 API Key、访问码角色/知识库范围、失效/撤销、HttpOnly 会话、用量与操作审计 | 加密、拒绝越权、知识库隔离、会话归属、撤销和服务商用量透传测试通过 |

本地密钥现已可用，四类模型及完整流程已通过真实云端调用。此前格式错误作为失败历史保留，不计入成功验收。**接口契约测试不等于真实服务验收**，不能据此声称 OCR 准确率、检索效果或问答质量达标。没有密钥时返回明确配置错误，没有示例回答或随机向量兜底。

## 启动

Python 3.9+，推荐 3.11+；本次锁定依赖在 macOS Python 3.9 环境验证。

```bash
python3 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.lock.txt
backend/.venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000 --no-access-log
```

另一终端运行 `npm run dev`，Vite 将 `/api` 转发至 8000。

- 工作台：http://127.0.0.1:4173/workbench
- 模型配置：http://127.0.0.1:4173/models
- OpenAPI 文档：http://127.0.0.1:8000/docs
- 健康检查：http://127.0.0.1:8000/api/v1/health

此前服务版六个模块已连接本后端，但用户要求恢复原界面。目前活动入口保留原导航、卡片及工作区布局，六模块逐页接回真实接口；原型资料有独立模式入口，浏览器资料未清除。应用草稿和发布快照、关联知识库、提示词、模型、检索参数均保存到数据库。前端对话使用已发布应用，API 支持每个应用关联最多 8 个库。旧示例原型不再作为运行入口，也不自动导入数据库。

## 第一次配置与真实验收

1. 首次启动自动生成 `backend/data/admin-access-token`（仅当前用户可读）。将该访问码填入服务连接页，之后用 HttpOnly Cookie 维持 12 小时服务访问。不需要创建账号或接 SSO。API 也接受 `Authorization: Bearer <访问码>`。
2. 在「模型配置」分别保存云端 OCR、Embedding、Rerank、LLM 的模型 ID、官方地址和百炼 API Key。密钥留空表示保留旧值，更换服务商/地址必须重新填写。每项点击“测试已保存配置”，会产生真实请求和可能的费用。
3. 本地默认建议 ID：`qwen-vl-ocr`、`text-embedding-v4`（1024 维）、`qwen3-rerank`、`qwen-plus`。模型可用性和地域以你的百炼账号为准。
4. 默认兼容地址 `https://dashscope.aliyuncs.com/compatible-mode/v1`；支持账号对应的 `https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1` 等专属官方域名。Rerank 按该域名转换为原生 `/api/v1/services/rerank/text-rerank/text-rerank`。
5. 新建知识库，上传原件，按「解析 → 检查分块 → 建立索引 → 检索测试 → 创建并发布问答应用 → 在线对话」验收。扫描 PDF/图片需勾选 OCR，勾选后相关图片会发送到模型服务商。
6. 检查引用内容及来源、问答流、停止、用量日志，再用“模型服务 → 访问权限”创建管理人员或使用者访问码，并指定库范围。使用者只能看到已授权且已开放的库。

云端 OCR/LLM/Embedding 保留 OpenAI 兼容形式的 OpenRouter、AIHubmix 配置，具体模型能力需要分别实测；**本版 Rerank 只适配百炼**，不假设所有服务商都提供统一排序接口。当前每种能力使用一份全局配置，更换 Embedding 后全部库的向量失效，必须重建。

## 状态、来源和一致性

- 文档：`uploaded → parsing → parsed → indexing → ready`。解析失败为 `failed`；索引失败回到 `parsed`，可重试。
- 文件格式：PDF、DOC/DOCX、MD、PNG/JPG/JPEG/WEBP、XLS/XLSX、CSV。单文件最大 50 MiB，每批最多 20 份、总计 100 MiB。超量返回 413/422，批次失败回滚。
- PDF 页码来自实际页面；Word 只有段落/表格定位，Excel 只有工作表/行定位。无可靠页码时为 `null`，不编造 Word 页码。
- 解析结果、分块、向量、任务、会话、引用、用量及审计都存入数据库。分块重建以原始解析结果为依据，避免重复拼接重叠文本；重建会覆盖手工修订。
- 修改分块后旧向量清除，整个文档暂退出检索，重新建立索引后恢复。更换模型配置、分块参数会使旧索引失效；分块参数变更后须主动重新分块再索引。
- 索引先在内存中收集全部批次向量，再以事务提交；校验向量数量、数值、维度和版本，失败不标记可用。
- 服务重启把中断的解析/索引/问答标记为失败；目前后台执行采用本机线程任务，不具备跨机器队列和自动断点续传。失败可在界面重试。
- 下载强制附件，不执行原文件；同库文件名或 SHA-256 重复返回 409。删除非空知识库需要先清理文件。
- 文字内容上限 500 万字符、文档解压上限 200 MiB、PDF 最多 200 页、表格最多 20 万单元格；OCR 单图最多 15 MiB，分块最多 2 万条。

## 访问范围和密钥

- 主界面角色来自服务端主体，没有本地角色切换；历史 Local Storage 不授予 API 权限。
- 管理员管理配置、全部资料、访问码、调用日志和审计。
- 管理人员管理其被授权的知识库，可新建知识库并自动获得新库范围，不能修改模型密钥和访问码。
- 使用者只能读取、检索及询问被授权且开放的库，不能上传、解析、索引或修改资料。
- 会话归属服务访问主体，已撤销/过期访问码不再能访问 API。跨库文件 ID 和分块 ID 仍检查范围。
- 服务商 API Key 用 `master.key` 加密后入库，不返回前端。访问码只存 SHA-256 摘要（初始化码保存在本机受限文件）；创建的其他码只在响应里显示一次。
- 浏览器不使用 Local Storage 保存真实密钥和访问码。Cookie 为 HttpOnly、SameSite=Strict；默认仅本机 HTTP，不面向公开网络部署。若部署到 HTTPS，需配置 Secure Cookie、同源 API 代理、访问限流和备份策略。
- 请求日志不记录 Authorization 和密钥；异常不返回供应商原始敏感报文。LangChain 调用明确关闭 LangSmith 追踪，不向未配置的追踪服务发送资料。

## API 概览

前缀 `/api/v1`，完整字段见 OpenAPI。除健康检查、服务访问码会话入口外，均需服务访问码/会话。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/workbench` | 权限内的真实资产统计、应用和任务 |
| GET | `/model-catalog` | 已认证主体可见的模型名称/配置状态，不含密钥 |
| GET / POST | `/applications` | 权限过滤列表/创建草稿 |
| GET / PUT / DELETE | `/applications/{id}` | 读取/带 version 保存草稿/删除已撤回应用 |
| POST | `/applications/{id}/publish` | 校验索引/配置并发布独立快照，body 为 `{version}` |
| POST | `/applications/{id}/unpublish` | 撤回并请求停止相关在途生成 |
| GET / POST | `/knowledge` | 列表（q、department、limit、offset）/创建 |
| GET / PATCH / DELETE | `/knowledge/{kbId}` | 详情/更新/删除空库 |
| GET / POST | `/knowledge/{kbId}/documents` | 分页文件列表/上传 multipart files |
| GET / DELETE | `/knowledge/{kbId}/documents/{docId}` | 文件详情/删除 |
| GET | `/knowledge/{kbId}/documents/{docId}/original` | 下载原件 |
| POST | `/knowledge/{kbId}/documents/{docId}/parse` | `{ocr: boolean}`，返回 202 + jobId |
| GET | `/knowledge/{kbId}/jobs` | 任务状态及错误 |
| GET | `/knowledge/{kbId}/documents/{docId}/chunks` | 分页真实分块 |
| PATCH | `/knowledge/{kbId}/chunks/{chunkId}` | 修订文字，清除旧索引 |
| POST | `/knowledge/{kbId}/documents/{docId}/rechunk` | 按当前参数重切 |
| POST | `/knowledge/{kbId}/documents/{docId}/index` | 实际 Embedding 任务 |
| POST | `/knowledge/{kbId}/search` | `{query,topK,threshold,rerank}` |
| GET | `/model-configs` | 只返回配置和 configured，不返回密钥 |
| PUT | `/model-configs/{ocr|embedding|rerank|llm}` | 加密保存配置 |
| POST | `/model-configs/{capability}/test` | 真实服务测试 |
| GET / POST | `/chat/sessions` | 当前主体的会话/创建（正式应用入口传 assistantId，使用服务端发布快照） |
| GET | `/chat/sessions/{id}` | 会话及消息 |
| POST | `/chat/sessions/{id}/stream` | `{question}`，SSE 增量输出 |
| POST | `/chat/runs/{id}/stop` | 请求停止 |
| GET | `/usage-logs`、`/chat-runs`、`/audit-logs` | 模型用量、问答请求、操作审计 |
| POST / DELETE | `/access/session` | 建立/断开 HttpOnly 服务会话 |
| GET | `/access/me` | 当前服务权限 |
| GET / POST / DELETE | `/access/keys`、`/access/keys/{id}` | 列表、创建、撤销访问码 |

SSE 事件：`start → stage → citations → token* → done`，失败为 `error`。服务商未返回 Token 时数据库记 `null`，不以字符数估算；停止时可能拿不到最终服务商用量。问答请求记录首字延时、总耗时、完成/失败/停止状态；各模型调用单独记录实际耗时及服务商返回用量。

## 应用版本与删除保护

应用表 `applications` 分开存储 `draft`、`publishedConfig` 和各自版本；`application_knowledge` 维护两者关联库的并集，并通过外键保护知识库。保存草稿使用乐观版本检查，陈旧页面提交返回 409。发布会校验所有关联库均有当前向量模型的可用索引，且具备模型配置和访问范围。

会话记录 assistantId/assistantVersion 以及创建时的发布配置。外部传入 prompt/kbIds 不覆盖应用快照；每次生成重新检查应用发布、权限和模型状态。重新发布后旧版本会话返回 409，提示新建；撤回后不能新建或继续生成。编辑草稿不影响已发布快照。删除保留已产生的历史会话，但不允许继续向已删除应用提问。

普通使用者只读取已发布快照；管理人员只能编辑其有权限的关联库应用。模型配置变化会令发布快照暂不可用，需按提示重建索引或重新发布。问答日志补充保存回答、应用 ID、库范围和引用，列表支持服务端分页。

## 数据目录、备份与部署限制

`RAG_DATA_DIR` 默认为 `backend/data`，包含：

- `hub.sqlite3` 及 SQLite WAL/SHM：元数据和所有真实业务记录。
- `originals/`：原文件，以 UUID 命名。
- `master.key`：解密服务商密钥所必需，必须和数据库一起备份。
- `admin-access-token`：初始化管理员访问码。

数据目录已被 Git 忽略，目录权限 0700，密钥文件权限 0600。`RAG_ALLOWED_ORIGINS` 默认 `http://127.0.0.1:4173,http://localhost:4173`，前端换端口时同步配置。

一致备份：先停止 API，复制整个数据目录；恢复时同样先停服务，再整体恢复。不要只复制数据库或只复制原文件。文件系统与 SQLite 不是跨系统事务，强制退出时可能留下未引用原件；本版不自动清理孤立文件，也没有删除回收站。

向量使用 SQLite 中的持久化 JSON + 精确余弦扫描，是单机可用的真实检索实现，并非 ANN 引擎。每次检索最多 2 万条候选；大规模部署需要迁移专用向量引擎。当前没有真实云端发布，既有 Sites 静态托管不能直接运行 Python 服务。

## 测试与证据

```bash
backend/.venv/bin/python -m pytest backend/tests -q
npm test
npm run build
```

最近一次后端 33 项、前端 40 项通过（源码清理后已将有效服务测试迁移至活动入口，移除重复旧版测试），生产构建成功。后端测试覆盖应用快照/发布/撤回/重开/权限及存储重开、原件一致、解析、来源坐标、重切稳定性、云接口请求契约、索引失效、检索隔离、重排、LangChain SSE、失败日志、服务商用量、访问码范围、会话归属、撤销及数据库迁移。前端覆盖原有业务流程和中文 UTF-8/CRLF 分片流的解析。

Codex 内实测：使用真实服务访问码连接、创建“真实解析验收”、上传并解析 `差旅制度.docx`、`差旅标准.xlsx`、`差旅说明.pdf`，检查 Word 原文/表格分块。证据：`docs/screenshots/real-parsing-word.png`、`real-model-settings.png`。新增页面实测：六模块正式路由、工作台统计、草稿保存/刷新、缺少模型时发布被拒绝、操作审计。截图 `workbench-live.png`、`applications-live.png`、`knowledge-live-chunks.png`。外部模型的最新成功证据见文末真实百炼验收记录。

参考官方接口：[百炼视觉接口](https://help.aliyun.com/zh/model-studio/qwen-vl-compatible-with-openai)、[Embedding](https://help.aliyun.com/zh/model-studio/text-embedding-synchronous-api)、[Rerank](https://help.aliyun.com/zh/model-studio/text-rerank-api)、[LangChain ChatOpenAI](https://docs.langchain.com/oss/python/integrations/chat/openai)、[PyMuPDF 文字提取](https://pymupdf.readthedocs.io/en/latest/recipes-text.html)。

## 本机服务管理（已切换）

`python3 scripts/local_service.py doctor` 检查构建、数据库和模型配置，不输出密钥。

完成页面接入及验收后，先停止 Vite 开发服务，再运行：

```bash
npm run build
python3 scripts/local_service.py start
python3 scripts/local_service.py status
python3 scripts/local_service.py stop
```

服务仅监听本机 127.0.0.1:4173，同一进程提供前端和 API。工具只停止自己管理且经过命令核对的进程，不会自动杀掉占用端口的其他服务。进程脱离终端运行，日志在 `backend/data/runtime/service.log`；尚未安装登录自启动。当前已停止 Vite 和 8000 开发服务，由正式构建与 API 同进程提供 4173 服务；已实测停止/启动后数据不变。

运行中备份：`python3 scripts/local_service.py backup`。工具在数据库写锁内创建一致 SQLite 快照，打包必要密钥及所有被引用原件，逐件核对 SHA256 并检查压缩包。备份包含私有数据及密钥，请保留在受保护目录。恢复时先停止服务，将备份解压到新的空数据目录，核对 `manifest.json`、数据库和原件后，以 `RAG_DATA_DIR` 指向该目录启动；不要覆盖运行中的数据目录。隔离目录恢复已纳入测试。

## 2026-12-06 本轮验收记录

- 活动前端：原导航、工作台欢迎区与卡片、应用卡片、对话结构；真实服务模式六模块使用 API，原型资料独立保留。
- 四步导入：在 Codex 侧边选择合成资料 `docs/fixtures/本机流程验收.md`，执行上传、解析并显示真实正文与 Markdown 来源。保持待索引状态，未制造随机向量。
- 应用草稿：差旅资料助手选择 qwen-plus 并保存，刷新后保留；点击发布被服务端明确拒绝，原因是关联库没有可用索引。
- 前端 41 项、后端 31 项测试通过，生产构建通过。测试中的模型 HTTP/SSE 模拟仍只代表契约验证。
- 正式构建在 127.0.0.1:4173 运行；重启前后 2 个库、6 个文件、7 个分块一致，6 份原件逐件 SHA256 校验通过；SPA 六路由返回正常。
- 备份：本轮生成一致性压缩包并校验；隔离恢复测试通过。备份及密钥不提交 Git。
- 原待验收项已在后续真实百炼验收中完成，详见下一节。

## 2026-12-06 真实百炼全链路验收（已通过）

模型：qwen-vl-ocr、text-embedding-v4（1024 维）、qwen3-rerank、qwen-plus。使用独立的合成资料知识库，未将示例界面的虚构原件导入真实数据库。

验收顺序：上传 Markdown 与中文/英文图片 → 核对原件 SHA256 → 实际 OCR 与解析 → 真实 Embedding 索引 → 语义检索及 Rerank → 发布应用 → LangChain SSE 问答 → 核对引用原文 → 四类模型实际用量与问答日志。该脚本直接请求正在运行的本机 API，没有 MockTransport。执行命令：

```bash
backend/.venv/bin/python scripts/accept_bailian.py
```

每次运行创建独立验收知识库、应用和会话，调用真实百炼并产生少量用量。报告存入 `backend/data/runtime/cloud-acceptance.json`。本次脱敏的合成资料报告在 `docs/acceptance/bailian-live-2026-12-06.json`，不包含 API Key。

- OCR 正确提取 QS-2026-1206 及“归档期限：7个工作日”。
- 回答正确包含 7 个工作日与三项材料，正文显示来源 [1]。API 验收观察到多次 token 事件，完成状态及用量均落库。
- Codex 侧边实际发送问题并收到回答；点击 [1] 展示真实 Markdown 原文与原件下载链接。该次问答输入 252、输出 43、合计 295 Tokens，页面与后端日志一致。
- 修复 OCR 用量缺少知识库关联的问题，OCR 调用现可与同库 Embedding、Rerank、LLM 一同追踪；相应回归测试通过。
- 服务重启后，验收应用仍可对话、文档仍已索引、原件哈希正确、会话回答与四类模型用量仍存在。已再次生成校验后的本机备份。

页面证据：`docs/screenshots/bailian-live-answer.png`、`bailian-live-citation.png`、`bailian-live-usage.png`。本次结论是该本地版本和合成验收样例的完整链路通过，不将单次样例视为任意业务资料的质量统计。

## 原业务知识库版面恢复

按用户要求，真实知识库列表恢复原先的六张业务卡片及顺序、配色、描述、搜索和部门筛选。四个开发验收知识库保留在独立的「验收资料」入口，未删除原件、会话或日志。恢复脚本为 `scripts/restore_business_catalog.py`，配置为 `docs/fixtures/business-knowledge.json`，重复执行不会覆盖已有库。

恢复的是业务卡片与元数据；原型中未上传过真实原件的示例文档不计入服务端文件数，也不伪造已索引状态。继续使用真实接口导入文件后，文档与分块数量随实际结果更新。桌面三列排列和卡片进入真实知识库已在 Codex 侧边验证，截图 `docs/screenshots/business-knowledge-restored.png`。

## 原型资料恢复及验收库清理

用户随后要求找回业务资料并移除四个开发验收库。已先生成一致性备份，再移除四个验收库及仅关联这些库的验收应用，业务库保留。此前真实百炼验收报告作为历史测试证据保留。

知识库页面提供「找回原有资料」，读取当前浏览器原型保留的正文、标题及人工修订，标注恢复来源和非原件性质后导入 Markdown、真实解析与索引。按内容哈希区分不同缓存版本，不覆盖已有恢复内容。恢复过程只操作当前有权限的业务库，不会凭空生成没有正文的文件。

本机恢复结果：特色菜 2 份、企业制度 4 份、产品文档 1 份、客服资料 1 份、合同资料 1 份，共 9 份正文，均已索引；过桥米线问题的真实向量检索与重排通过。采购审批流程图原型中解析失败且无缓存正文，在本机同名文件查找和 6 份旧备份中未找到原件；项目交付经验库在原型中原本无文件。不能将缓存正文恢复表述为原始 PDF、Word、Excel 文件已找回。

本机详细恢复报告位于 `backend/data/runtime/business-recovery-report.json`，不提交 Git。

## 原业务助手重新接回在线对话

移除开发验收应用后，在线对话没有可用业务应用，会正确禁用发送。已补充 `scripts/restore_business_assistants.py` 和 `docs/fixtures/business-assistants.json`，将原来的三个业务助手关联到真实知识库与当前 LLM；地方饮食知识助手、员工服务助手发布可用，产品支持助手保留原草稿状态。同名应用重复执行不覆盖，发布仍要求真实索引。

另修复历史会话引用已删除应用时的交互：提示该历史应用已移除，仍保留记录；新建对话自动选择当前可用业务助手，不再停留在失效应用 ID。对应前端回归和后端恢复/发布/幂等测试通过。

Codex 侧边实际提问“过桥米线的主要食材有哪些？”，得到鸡汤、猪里脊、鸡肉片、豆腐皮、韭菜与米线的回答及恢复文本来源，服务商用量 740 Tokens。截图 `docs/screenshots/business-chat-ready.png`。
