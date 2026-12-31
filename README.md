# tu-shipin-wenben

多模态素材库项目，前端与后端分别放在独立的一级目录。

```text
本地向量多模态整合/
├── frontend/              前端管理界面、设计和预览
│   ├── preview/           可点击 HTML 设计预览
│   ├── docs/              本地设计说明，不提交到仓库
│   └── README.md
├── backend/               Python 后端项目
│   ├── src/               FastAPI、业务服务、模型 API 适配、Worker
│   ├── tests/             自动化测试
│   ├── migrations/        Alembic 数据库迁移
│   ├── scripts/           初始化与启动脚本
│   ├── pyproject.toml     Python 依赖与命令入口
│   ├── .env.example       后端启动配置示例
│   └── README.md
├── .github/               仓库自动检查
├── .gitignore
├── .gitattributes
└── README.md
```

## 前端

目前为可点击的管理界面设计预览，尚未接入真实业务 API。

当前本地工作区可以直接打开 `frontend/preview/console-design.html`，或从仓库根目录运行预览服务。设计预览仅保留本地，不随本次目录调整提交，重新克隆仓库时不会包含该 HTML 文件。

```powershell
py -3.11 -m http.server 4173 --bind 127.0.0.1 --directory frontend/preview
```

访问 `http://127.0.0.1:4173/console-design.html`。详见 [前端说明](frontend/README.md)。

## 后端

所有后端安装、测试、迁移、API 与 Worker 命令均在 `backend/` 目录运行。

```powershell
Set-Location backend
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

后续数据库配置、迁移与启动步骤详见 [后端说明](backend/README.md)。`.env`、SQLite 数据库、上传原件、虚拟环境和构建产物均归后端管理，不提交到 Git。

模型推理全部调用远程 API，Milvus 默认地址为 `http://127.0.0.1:19530`。业务数据库默认 SQLite，并支持 MySQL。

工作目录中原有的 `bge-M3.md` 和 `素材库业务方案/` 保留原位，它们是用户资料，不属于前后端代码，也不会上传到仓库。
