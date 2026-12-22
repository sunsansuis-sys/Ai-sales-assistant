# Ai Sales Assistant

把微信销售对话整理成可审核、可追溯的训练语料和问答知识库。项目从聊天记录清洗入手，保留每段对话与原始消息的关联，方便审核人员检查分段、分类和答复是否准确。

## 从聊天记录到训练数据

| 阶段 | 处理方式 |
| --- | --- |
| 导入 | 读取已授权的微信 SQLite 分库，解析联系人、发送方和消息时间，支持重复导入检查 |
| 清洗 | 过滤系统消息、广告和闲聊，合并重复消息，标记敏感信息，按时间窗口切分对话 |
| 标注 | 通过规则初筛和模型精评识别销售场景、回答质量和风险，保留人工复核入口 |
| 审核 | 对照原始消息，确认分类、脱敏和训练授权，区分审核通过与允许训练 |
| 导出 | 按用途构建 ShareGPT、Alpaca、OpenAI 等格式的数据集 |

同一批审核过的资料也可以用于客服问答。管理员可维护标准答案和同义问法。其他问题通过 BM25、向量检索和重排寻找证据，回答时保留来源。无法核实的活动价格和售后承诺需要进一步确认。

## 代码导览

| 目录 | 内容 |
| --- | --- |
| [backend/app/services](backend/app/services) | ETL、清洗、质量评估、检索、回答校验和后台任务 |
| [backend/app/routers](backend/app/routers) | FastAPI 接口与业务流程 |
| [backend/app/models](backend/app/models) | SQLAlchemy 数据模型 |
| [backend/scripts](backend/scripts) | 数据导入、清洗、去重检查与知识库处理 |
| [frontend/src](frontend/src) | React、TypeScript、Vite 和 Tailwind CSS 管理界面 |
| [finetune](finetune) | 数据准备、QLoRA 训练与推理代码，依赖独立环境和模型权重 |

## 本地开发

准备 Python 3.11、uv、Node.js 22.20 或更高版本。下面的命令使用 PowerShell，默认以 SQLite 启动。需要向量索引时可配置 PostgreSQL 和 pgvector。

在项目根目录打开终端，首次运行时创建本地配置并初始化管理员。

```powershell
cd backend
uv sync --locked --python 3.11
if (!(Test-Path .env)) { Copy-Item env.example .env }
uv run python -m app.migrate
uv run python -m app.bootstrap_admin
uv run python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

在另一个终端从项目根目录启动前端。

```powershell
cd frontend
npm ci
npm run dev
```

打开 [管理界面](http://localhost:3000/admin)。要导入自己的数据，请先在本地 `backend/.env` 中设置 `WECHAT_DB_PATH`，再从 `backend` 目录运行 `uv run python scripts/run_etl.py`。建议先预览小批次的清洗结果，再进行批量标注。

## 测试

```powershell
cd backend
uv run python -m pytest tests -q
cd ../frontend
node --experimental-strip-types --test tests/*.test.ts
```

## 数据与配置

仓库不含实际聊天记录、业务数据库、私有配置、模型权重或离线评测资料。依赖外部数据集的演示及评测需要自行提供相应文件。模型精评、向量化和云端问答需要单独配置服务，可能产生费用。请只处理已获授权的数据，使用外部模型前核对脱敏结果与数据使用范围。
