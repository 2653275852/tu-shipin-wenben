# tu-shipin-wenben

多模态素材库，前端与后端位于独立的一级目录。

```text
本地向量多模态整合/
├── frontend/        React + TypeScript 管理端
│   ├── src/         登录、素材、上传、任务、配置及 API 指南
│   ├── tests/       单元与浏览器测试
│   └── README.md
├── backend/         Python FastAPI 与任务 Worker
│   ├── src/         接口、业务、数据库和远程 API 适配
│   ├── tests/       后端自动化测试
│   ├── migrations/  数据库迁移
│   ├── scripts/     初始化与启动脚本
│   └── README.md
├── .github/         前后端自动检查
└── README.md
```

模型推理全部通过远程 API 调用。Milvus 默认连接 `http://127.0.0.1:19530`。业务数据库默认 SQLite，并支持 MySQL，运行配置保存在数据库并可通过管理端修改。

## 启动

先按 [后端说明](backend/README.md) 安装依赖、设置加密主密钥、完成数据库迁移和初始化，保存初始化返回的管理员 API Key。然后构建前端。

```powershell
Set-Location frontend
npm ci
npm run build
Set-Location ../backend
.\.venv\Scripts\Activate.ps1
asset-library-api
```

管理端访问 `http://127.0.0.1:8000/console/`，使用项目 API Key 登录。模型处理需要另开终端启动 `asset-library-worker`，并提供 Milvus 与对应模型 API。

开发阶段可在 `frontend/` 运行 `npm run dev`，访问 `http://127.0.0.1:5173/console/`。详细开发、部署和测试步骤见 [前端说明](frontend/README.md)。

## 资料与提交范围

仅提交项目源码、依赖锁定、自动检查和必要运行说明。`.env`、密钥、数据库、上传原件、虚拟环境、前端依赖和构建产物不提交。

工作目录中原有的 `bge-M3.md` 与 `素材库业务方案/` 保留原位。前后端设计文档和早期 HTML 预览仅保留本地。
