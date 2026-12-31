# tu-shipin-wenben

本目录是独立的 Python 后端项目。以下全部安装、测试、迁移和启动命令均需在仓库的 `backend/` 目录执行。若当前位于仓库根目录，先运行 `Set-Location backend`。前端位于相邻的 `../frontend/`。

图片、视频、文本和音频素材库的 Python 后端。使用 FastAPI 提供业务接口，通过远程 API 调用 BGE-M3、视觉理解、语音转写和音频分析服务，使用 Milvus 保存向量。

本目录提供后端服务，正式 React 管理端位于相邻的 `../frontend/`。API 与任务 Worker 需要部署运行，模型均由外部服务提供。视频抽帧和媒体信息读取使用 FFmpeg，不加载本地模型或模型权重。

## 默认配置

| 配置项 | 初始值 |
| --- | --- |
| BGE-M3 地址 | `http://120.92.48.252:7059` |
| 向量接口 | `POST /embed`，读取 `dense_vecs` |
| 向量维度 | 1024 |
| Milvus 地址 | `http://127.0.0.1:19530` |
| Milvus 集合 | `asset_vectors` |
| 业务数据库 | `sqlite:///data/asset_library.db` |
| 原件目录 | `data/uploads` |
| API 监听 | `0.0.0.0`，端口 8000 |
| 上传大小上限 | 512 MiB |
| 媒体时长上限 | 6 小时 |
| 视频抽帧 | 默认间隔 5 秒，上限 48 帧，长视频均匀覆盖完整时长 |
| 重试 | 最多 4 次，默认间隔 30、120、600 秒 |

视觉、ASR 和音频分析地址与模型名初始留空，需要按实际服务填写。图片需要视觉 API，含音轨的视频需要视觉和 ASR API，音频需要 ASR 与音频分析 API。

## 项目结构

```text
src/asset_library/
  main.py                 FastAPI 应用与健康检查
  bootstrap.py            初始化租户、项目、管理员凭据与默认配置
  api/                    鉴权依赖和 HTTP 路由
  core/                   数据库引导设置、凭据加密与下载签名
  db/                     SQLAlchemy 表结构与数据库会话
  domain/                 配置、内容目标和处理结果的数据类型
  schemas/                请求与响应校验
  services/               素材、修订、检索、标签、授权、任务和发布流程
  integrations/           BGE-M3、Milvus、视觉、ASR、音频分析及 FFmpeg 适配
  processors/             文本分块及图片、视频、音频处理
  storage/                原件流式保存与路径隔离
  workers/                数据库任务领取、心跳、执行和重试
migrations/               Alembic 数据库迁移
scripts/                  启动、引导与 Milvus 初始化入口
tests/                    自动化测试及可选真实接口联调
```

## 安装与启动

需要 Python 3.11 或更高版本。处理音视频时，运行环境的 PATH 需要包含 `ffmpeg` 和 `ffprobe`。Milvus 需单独提供，建议使用与 PyMilvus 2.6 系列兼容的服务端。

在 PowerShell 中运行以下命令。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

把最后生成的值写入 `.env` 中的 `CONFIG_ENCRYPTION_KEY`。妥善备份这个密钥，丢失后无法解密数据库中保存的供应商凭据。不要提交 `.env`。

随后执行迁移与引导。

```powershell
python -m alembic -c migrations/alembic.ini upgrade head
asset-library-bootstrap
```

引导命令只在首次创建时显示管理员 API Key。保存该值，后续请求使用 `Authorization: Bearer <API_KEY>`。再次执行引导不会重置凭据。

```powershell
python scripts/init_milvus.py
asset-library-api
```

另开一个终端并激活相同虚拟环境，启动 Worker。

```powershell
asset-library-worker
```

API 文档位于 `http://127.0.0.1:8000/docs`，进程健康检查为 `GET /health`。健康检查不代表模型接口或 Milvus 已就绪。SQLite 模式运行单个 Worker，MySQL 8 可通过行锁支持多个 Worker。停止 Worker 后会完成当前任务再退出。

## 前端管理端

在相邻的 `frontend/` 目录运行 `npm ci` 与 `npm run build`，再启动后端。管理端入口为 `http://127.0.0.1:8000/console/`，登录使用初始化生成的项目 API Key。生产通过 Python 同源提供静态文件，不需要额外运行 Node 服务。

部署时保留 `backend/` 与 `frontend/dist/` 相邻结构，构建资源当前不嵌入 Python wheel。前端未构建时 `/console/` 返回 503 并提示构建步骤。管理员可维护实例运行配置、标签和声音授权，普通调用方不能访问管理接口。

管理查询新增 `GET /v1/me`、`GET /v1/assets`、`GET /v1/jobs`、`GET /v1/overview`、`GET /v1/admin/tags` 与 `GET /v1/assets/{asset_id}/versions`，均沿用原有凭据、项目隔离和声音授权规则。管理列表处理状态采用最新可见任务，已发布版本独立显示。原有状态接口继续保持旧版可用语义。

## 数据库配置与管理

只有数据库连接 `DATABASE_URL` 与加密主密钥 `CONFIG_ENCRYPTION_KEY` 从 `.env` 读取。模型地址、模型名、供应商密钥、Milvus 参数、上传限制和处理参数均保存于数据库中。

`GET /v1/admin/config` 返回配置值与各密钥的已配置标记。`PATCH /v1/admin/config` 校验并创建新配置版本，敏感字段以 AES-GCM 加密保存。查询接口不会返回密钥明文。

以下 Python 示例配置视觉与 ASR 服务。地址和模型名按实际供应商填写，音频分析服务同样通过配置接口设置。

```python
import os
import httpx

headers = {"Authorization": f"Bearer {os.environ['ASSET_API_KEY']}"}
response = httpx.patch(
    "http://127.0.0.1:8000/v1/admin/config",
    headers=headers,
    json={"values": {
        "vision_api_base_url": "https://provider.example/v1",
        "vision_api_key": os.environ["VISION_API_KEY"],
        "vision_model": "your-vision-model",
        "asr_api_base_url": "https://provider.example/v1",
        "asr_api_key": os.environ["ASR_API_KEY"],
        "asr_model": "your-asr-model",
    }},
)
response.raise_for_status()
```

新上传与修订固定使用入队时的配置版本。API 监听地址和端口修改后需要重启 API。原件保存了上传时的根目录，修改 `upload_root` 只影响新原件。

已有素材时，直接切换 BGE 编码配置、Milvus 地址、集合或维度会被拒绝，避免旧向量与查询不一致。首版没有提供全库向量迁移功能。

MySQL 示例使用 `mysql+pymysql://user:password@host:3306/database?charset=utf8mb4` 作为 `DATABASE_URL`。需预先创建数据库、运行迁移。SQLite 切换 MySQL 还需要迁移业务数据，不能只修改连接地址。

## API 入口

所有业务请求需要 Bearer API Key。管理接口要求管理员凭据。素材数据限定在当前租户与项目范围内。

| 方法和路径 | 功能 |
| --- | --- |
| `POST /v1/assets` | multipart 上传，返回素材、版本与任务 ID |
| `GET /v1/assets/{id}/status` | 处理阶段、进度、错误和任务状态 |
| `GET /v1/assets/{id}` | 当前已发布内容，可传 `version_id` 或 `parent_id` |
| `PATCH /v1/assets/{id}` | 修改标题、标签和业务元数据 |
| `POST /v1/assets/{id}/revisions` | 内容修订并创建重新索引任务 |
| `POST /v1/assets/{id}/retry` | 管理员重新处理最新失败任务 |
| `POST /v1/assets/search` | 语义检索或纯条件筛选 |
| `POST /v1/assets/{id}/download-url` | 签发 10 分钟下载链接 |
| `GET /v1/assets/{id}/file` | 校验凭据、权限和下载签名后读取原件 |
| `GET /v1/tags?type=text` | 读取启用的类型标签 |
| `POST /v1/admin/tags` | 创建标签 |
| `PATCH /v1/admin/tags/{id}` | 改名、排序或停用标签 |
| `POST /v1/admin/tags/move` | 原子迁移素材标签关联 |
| `GET/PATCH /v1/admin/config` | 查看与修改运行配置 |
| `GET/POST /v1/admin/voice-authorizations` | 查看与登记声音授权 |
| `DELETE /v1/admin/voice-authorizations/{id}` | 撤销授权 |

上传字段包括 `type`、`file`、可选 `title`、JSON 字符串 `tag_ids` 和 `fields`。类型可选 `text`、`image`、`video`、`audio`。

```python
from pathlib import Path
import httpx

with Path("example.md").open("rb") as source:
    uploaded = httpx.post(
        "http://127.0.0.1:8000/v1/assets",
        headers=headers,
        data={"type": "text", "title": "示例文档", "tag_ids": "[]", "fields": "{}"},
        files={"file": ("example.md", source, "text/markdown")},
    )
uploaded.raise_for_status()
asset_id = uploaded.json()["asset_id"]
```

图片可在 `fields` 提供 `ratio_mode` 和 `ratio_class`。音频要求 `audio_kind` 为 `other` 或 `clone`。克隆声音还要求 `voice_gender` 为 `male` 或 `female`，以及已登记、有效且属于当前项目的 `authorization_ref`。

授权登记需要 `reference` 和证据引用 `evidence_reference`，可提供带时区的 `expires_at`。登记由管理员负责，系统不会替代对授权证据的人工审核。授权过期或撤销后，相关克隆声音的检索、详情和下载均会被拒绝。说话人姓名在自动处理完成后由管理员通过元数据接口确认。

```python
result = httpx.post(
    "http://127.0.0.1:8000/v1/assets/search",
    headers=headers,
    json={"query": "晨光中的海豚", "filters": {"type": "text"}, "limit": 10},
)
result.raise_for_status()
```

纯条件筛选可以省略 `query`，必须至少提供一个筛选条件。该路径只查 SQL，不连接模型服务或 Milvus。文本检索结果包含父子块与父块内字符区间，音视频结果包含毫秒区间。字符偏移采用 Python Unicode 字符计数，前端使用 JavaScript 时需处理 UTF-16 与 Unicode 字符计数差异。

## 处理与版本规则

上传先保存原件，再在 SQL 事务中创建素材、暂存版本和持久任务。Worker 按顺序领取任务，解析媒体、调用远程模型、生成内容目标、向量化并写入 Milvus，完成后原子发布新版本和任务成功状态。

图片使用整图描述与 OCR。视频使用整片摘要、画面片段和音轨转写。音频使用带时间的转写与音频特征。文本支持 TXT、Markdown、DOCX，按字符预算形成父子块并保留标题路径。

元数据修改不调用模型。内容修订建立新版本，变化目标重新调用 BGE，未变化目标复制旧向量。新版本失败时旧版本继续可读、可检索。文本正文修改使用 `parent_chunks` 或 `child_chunks`，系统校验正文、父子关系与定位区间的一致性。

任务采用数据库租约、心跳和尝试编号防止失效 Worker 发布结果。自动重试复用已提交解析结果，重复向量写入使用固定主键。管理员手动重试使用最新配置并清除已完成阶段标记，上传任务会重新执行模型处理，修订任务保留源版本与变化目标分组。

语义检索在 Milvus 中限定租户和类型，再通过 SQL 验证项目、当前版本、授权和业务筛选，候选最多扩大到 16,384 条。严格筛选或大量历史向量可能使结果少于请求数量。旧版本向量目前保留，尚无自动清理任务。

## 模型接口约定

- BGE-M3 调用 `POST /embed`，请求包含 `sentences`、`return_dense=true`、`return_sparse=false`，校验返回向量的数量、维度和有限数值。
- 视觉默认调用 OpenAI 兼容的 `chat/completions`，以图片 data URL 发送内容，请求结构化 JSON 描述。
- ASR 默认调用 OpenAI 兼容的 `audio/transcriptions`，上传文件并请求 `verbose_json`，统一换算为毫秒片段。
- 音频分析调用 `audio_analysis_api_base_url` 加 `audio_analysis_path`，默认路径为 `/audio/analysis`。multipart 字段为 `file`、JSON 字符串 `segments` 和可选 `model`，返回 `speakers` 与 `segments`。音高、语速、停顿、音色标签缺失时保留空值。

供应商协议有差异时，应调整 `integrations` 中对应适配器。服务端使用超时和错误分类，429、超时与 5xx 可重试，401/403 和无效输入直接失败。生产部署建议使用 HTTPS、限制管理接口来源，并设置网络出口访问控制。

## 验证

```powershell
python -m pytest -q
python -m ruff check src scripts migrations tests
python -m ruff format --check src scripts migrations tests
python -m build
```

默认测试使用临时数据库和模拟模型响应。真实 BGE-M3 与 Milvus 联调需要显式开启，它使用临时集合并在结束后删除集合。

```powershell
$env:RUN_LIVE_TESTS = "1"
python -m pytest -q tests/test_live_pipeline.py
Remove-Item Env:RUN_LIVE_TESTS
```

已执行真实文本上传、入库、检索、修订与下载联调，完成 SQLite 迁移升级、降级与结构比对，并生成 MySQL 迁移 SQL。MySQL 实例与具体视觉、ASR、音频分析供应商尚未做真实联调。仓库不包含密钥、数据库、上传原件、模型权重、模型说明或本地设计文档。
