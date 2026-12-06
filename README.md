# 知枢 · 企业知识中台

保留六模块界面的本机 RAG 应用：工作台、模型服务、知识库、问答应用、在线对话、运行日志。

当前版本使用 React / TypeScript / Ant Design、FastAPI、SQLite 和原文件目录。通义百炼提供 OCR、Embedding、Rerank 与问答模型，LangChain 编排检索和流式生成。右上角可切换「真实服务」与保留的「原型资料」，两类数据分别保存。

## 已完成

- Word、PDF、Markdown、图片、Excel、CSV 的上传、解析、分块编辑和来源定位。
- 中文图片 OCR、真实向量索引、语义检索和 Rerank。
- 应用草稿、发布快照、流式问答、历史会话、原文引用及服务商实际用量。
- API Key 服务端加密、访问码权限、知识库范围和操作审计。
- 本机正式构建、启动/停止/重启、健康检查与一致性备份。

2026-12-06 已用合成资料完成真实百炼全链路验收：上传 → OCR/解析 → 索引 → 检索/重排 → 发布应用 → 流式问答 → 引用 → 用量日志。服务重启后数据保留。详见 [验收报告](docs/acceptance/bailian-live-2026-12-06.json) 和 [后端说明](backend/README.md)。

## 首次本机启动

需要 Node.js 20+、Python 3.9+（推荐 3.11+）。

```bash
npm ci
python3 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.lock.txt
npm run build
npm run local:start
```

打开 http://127.0.0.1:4173/workbench 。首次使用的服务访问码在本机 `backend/data/admin-access-token` 文件中。在「模型服务 → 通义百炼」填写自己的 API Key；配置页默认使用 qwen-plus、text-embedding-v4、qwen3-rerank、qwen-vl-ocr，具体可用性以百炼账号为准。

真实模式首次启动是空数据库；验收报告中的知识库、文件、应用与会话不会随源码分发。原型模式提供独立演示资料。

需要恢复最初六张业务知识库卡片时，在服务启动后执行 `backend/.venv/bin/python scripts/restore_business_catalog.py`。此命令只创建缺失的名称、描述和分类，不覆盖已有知识库，也不生成示例原件或伪造索引。知识库页面默认显示业务卡片，开发验收库与业务库分开显示；本机此次验收库已按用户要求备份后移除。

```bash
npm run local:status
npm run local:stop
npm run local:backup
python3 scripts/local_service.py restart
```

服务仅监听本机 127.0.0.1:4173。当前提供手动启动与备份，不包含开机自启动、定时备份或云端部署。

恢复原业务助手时，在知识库资料完成索引后执行 `backend/.venv/bin/python scripts/restore_business_assistants.py`。脚本将地方饮食、员工服务、产品支持三个原助手关联到真实知识库；前两个按原配置发布，产品支持保留草稿。已存在的同名应用不会被覆盖。

### 找回原型保留的资料

知识库页面的「找回原有资料」读取当前浏览器原型中保留的正文和修订，按原业务分类导入真实后端，作为带来源说明的恢复文本 Markdown 保存、解析和索引。没有原件或正文的文件会列明缺失，不生成虚假的 PDF/Word 文件；不同正文版本保留为不同恢复文件，不覆盖已有内容。恢复后的个人资料只保存在本机数据目录，不随 GitHub 源码分发。

## 开发和测试

开发时先停止正式服务以释放 4173 端口，然后分别启动后端与 Vite：

```bash
npm run local:stop
backend/.venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000 --no-access-log
# 另一终端
npm run dev
```

```bash
npm test
npm run build
backend/.venv/bin/python -m pytest backend/tests -q
```

需要重新进行真实百炼验收时，在运行中的正式服务上执行：

```bash
backend/.venv/bin/python scripts/accept_bailian.py
```

该命令会创建独立的合成验收知识库、应用和会话，并调用真实模型产生少量用量。自动化测试中的模拟服务仅验证接口契约，不替代真实云端验收。

## 数据与代码

- `src/HubApp.tsx`、`src/hub.css`：保留的应用外壳及原型界面。
- `src/LivePages.tsx`：六模块真实接口路由。
- `src/LiveImport.tsx`：真实四步导入。
- `backend/`：API、解析、模型网关、索引、问答及权限。
- `scripts/`：本机服务管理与真实验收。
- `backend/data/`：本机数据库、加密密钥、原件与备份，**不提交 Git**。

恢复资料时，数据库、`master.key` 和原件需要作为一组保留，具体见 [备份说明](backend/README.md)。Word 使用段落/表格位置、Excel 使用工作表/行号，PDF 使用实际页码，不编造不存在的页码。

本次源码更新替换旧 Docker/PostgreSQL/Celery 实现，删除未使用的旧页面入口和重复服务版备份；历史提交保留。旧部署数据库不自动迁移到当前 SQLite 版本。

![真实问答与用量](docs/screenshots/bailian-live-answer.png)
