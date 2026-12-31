# 前端管理端

此前散放在工作目录中的前端设计与预览已归到 `frontend/`。

```text
frontend/
├── preview/
│   └── console-design.html
├── docs/
│   └── 2026-12-31-frontend-console-design.md
└── README.md
```

## 预览

此入口仅适用于包含本地设计文件的当前工作区，重新克隆的仓库不包含该预览 HTML。直接打开 `preview/console-design.html`，或在当前目录运行以下命令。

```powershell
py -3.11 -m http.server 4173 --bind 127.0.0.1 --directory preview
```

访问 `http://127.0.0.1:4173/console-design.html`。

预览包含素材库、上传中心、任务页、标签、模型配置、声音授权及 API 调用指南。素材库、上传中心、调用指南提供较完整布局，其他页面为功能结构示意。

## 当前状态

- 这是设计预览，示例素材、数量与响应不代表真实业务数据。
- 页面切换、示例筛选、详情抽屉和代码切换可以操作。
- 不会上传文件、调用模型或保存业务配置。
- 正式 React + TypeScript 前端将在本目录内实现，后端代码独立位于 `../backend/`。
- `docs/` 中的设计文件仅保留本地。设计预览本轮也不纳入代码提交。
