# 多模态素材管理端

使用 React、TypeScript、Vite、React Router、TanStack Query 和 Lucide 实现。所有业务数据通过 Python 后端 API 读取和修改，模型推理继续由后端调用远程 API。

## 功能

- 工作概览提供项目统计、类型分布和近期任务。
- 素材库支持分页、类型与状态筛选、标签、标题搜索、显式语义检索和详情抽屉。
- 详情支持发布版本、原件预览和下载、标题与标签编辑、按类型提交 JSON 内容修订。
- 上传中心支持选择或拖入多文件、逐项信息、批量标签、两项并发、传输进度和入队结果。
- 处理任务支持阶段、错误、尝试次数、轮询和管理员重试最新失败任务。
- 管理员可维护标签、实例配置及声音授权。
- API 指南提供 Python 与 Bash cURL 示例、复制功能和显式只读在线调试。
- 窄屏导航、键盘焦点、原生模态抽屉及减少动态效果支持。

## 文件职责

```text
frontend/
├── src/
│   ├── main.tsx             React 与查询缓存初始化
│   ├── App.tsx              登录、路由、侧栏与管理员入口
│   ├── lib/
│   │   ├── api.ts           Bearer 请求、错误、会话隔离、上传与下载
│   │   ├── session.tsx      会话凭据与身份验证
│   │   ├── types.ts         后端响应类型
│   │   └── uploadQueue.ts   格式识别、上传字段与校验
│   ├── components/ui.tsx    状态、分页、抽屉和通用组件
│   ├── pages/               八个业务页面
│   └── styles.css           视觉、组件与响应式样式
├── tests/                   单元测试与真实 API 浏览器联调
├── vite.config.ts           /console/ 资源前缀与开发代理
├── playwright.config.ts     独立临时后端的浏览器测试
└── package-lock.json        前端依赖锁定
```

## 开发

需要 Node.js 22.12 或更高版本。以下命令在 `frontend/` 执行。

```powershell
npm ci
npm run dev
```

访问 `http://127.0.0.1:5173/console/`。先按 `../backend/README.md` 初始化并启动后端 API，开发代理将 `/v1` 与 `/health` 转发到 `http://127.0.0.1:8000`。API 文档在开发阶段直接访问后端的 `/docs`。

登录使用后端初始化时签发的项目 API Key。管理员与普通调用方由服务端身份接口区分。凭据保存在当前标签页的 `sessionStorage` 中，退出后清除，并清理查询缓存。生产部署应使用 HTTPS，避免共享浏览器会话。

## 生产部署

```powershell
npm ci
npm run build
```

构建输出到 `frontend/dist/`。然后从 `backend/` 启动 `asset-library-api`，访问 `http://127.0.0.1:8000/console/`。前端与 API 同源，无需额外运行 Node 服务。每次重新构建后重启 Python API，确保加载当前构建目录。

部署保留仓库的 `backend/` 与 `frontend/dist/` 相邻结构。Python wheel 当前只包含后端，前端构建产物需单独部署。`npm run preview` 仅预览静态资源，不提供 API 代理，完整业务联调使用开发代理或 Python 同源入口。

## 验证

```powershell
npm test
npm run format:check
npm run build
npx playwright install chromium
npm run test:e2e
```

端到端测试在 8910 端口启动真实 FastAPI，使用临时 SQLite 与临时原件目录，测试结束后清理。测试专用凭据仅属于该临时服务，不应作为生产凭据。测试不启动 Worker，不访问 BGE、Milvus 或其他模型服务。可通过 `E2E_PYTHON` 指定已安装后端依赖的 Python 解释器。

## 操作说明与边界

- 上传需明确点击开始。HTTP 202 表示入队，100% 传输不代表内容已发布。
- 网络或服务异常导致上传响应不明确时，队列显示结果待确认。先核对最近上传，再决定是否重新添加文件。
- 上传队列仅保留在当前页面，离开、刷新与退出会提示。暂不支持断点续传。
- 原件预览由用户点击加载，通过认证读取完整文件。大视频需要较长下载时间与较多内存，浏览器还需支持原件编码。
- 内容修订目前使用按类型的 JSON 表单，提交后创建真实新版本，后端验证字段及定位一致性。
- 实例配置保存在数据库。密钥不回显，留空保留原值，勾选清除才提交 `null`。数据库连接和加密主密钥仍由后端启动环境提供。
- 工作概览的可用数量按发布版本计数，处理状态按最新可见任务计数，修订失败的素材仍可能有可用旧版。
- 设计文档和早期 HTML 预览继续保留本地，不上传到仓库。正式 React 源码与必要运行说明随代码提交。
