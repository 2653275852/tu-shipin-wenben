import { useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  Check,
  Code2,
  Copy,
  ExternalLink,
  Play,
  ShieldCheck,
} from "lucide-react";
import { api } from "../lib/api";
import { Notice, PageHeader, Spinner } from "../components/ui";

type Topic =
  | "quickstart"
  | "upload"
  | "status"
  | "search"
  | "detail"
  | "revision"
  | "download";
type Language = "python" | "curl";
const topics: {
  id: Topic;
  title: string;
  method?: string;
  path?: string;
  description: string;
}[] = [
  {
    id: "quickstart",
    title: "快速开始",
    description: "从上传到检索，只需完成一次异步处理流程。",
  },
  {
    id: "upload",
    title: "上传素材",
    method: "POST",
    path: "/v1/assets",
    description: "multipart/form-data 上传原件并创建异步处理任务。",
  },
  {
    id: "status",
    title: "处理状态",
    method: "GET",
    path: "/v1/assets/{asset_id}/status",
    description: "轮询最新处理进度，保留已发布版本与最新任务的区别。",
  },
  {
    id: "search",
    title: "语义检索",
    method: "POST",
    path: "/v1/assets/search",
    description: "通过自然语言、类型和标签筛选已发布素材。",
  },
  {
    id: "detail",
    title: "素材详情",
    method: "GET",
    path: "/v1/assets/{asset_id}",
    description: "读取结构化内容、命中片段、标签和元数据。",
  },
  {
    id: "revision",
    title: "内容修订",
    method: "POST",
    path: "/v1/assets/{asset_id}/revisions",
    description: "修订内容会创建新版本并异步重新索引。",
  },
  {
    id: "download",
    title: "下载原件",
    method: "POST",
    path: "/v1/assets/{asset_id}/download-url",
    description: "获取短期签名地址，再携带 Bearer 凭据下载原始文件。",
  },
];
const pythonHeader = `import os\nimport requests\n\nbase = os.environ.get("API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")\nheaders = {"Authorization": f"Bearer {os.environ['API_KEY']}"}\n`;
const curlHeader = `# 先设置 API_BASE_URL 与 API_KEY 环境变量\n# API_BASE_URL=http://127.0.0.1:8000\n`;
export function guideExample(topic: Topic, language: Language): string {
  if (language === "python") {
    const bodies: Record<Topic, string> = {
      quickstart: `import time\n\n# 1. 上传文本，音频需额外提供 audio_kind\nwith open("example.txt", "rb") as file:\n    response = requests.post(f"{base}/v1/assets", headers=headers,\n        files={"file": ("example.txt", file, "text/plain")},\n        data={"type": "text", "title": "使用说明", "tag_ids": "[]", "fields": "{}"}, timeout=120)\nresponse.raise_for_status()\nasset_id = response.json()["asset_id"]\n\n# 2. 最长等待约 10 分钟，不做无限轮询\nfor _ in range(120):\n    result = requests.get(f"{base}/v1/assets/{asset_id}/status", headers=headers, timeout=30)\n    result.raise_for_status()\n    status = result.json()\n    if status["status"] == "failed":\n        raise RuntimeError(status.get("error"))\n    if status["status"] == "ready":\n        break\n    time.sleep(5)\nelse:\n    raise TimeoutError("处理仍未完成，请稍后继续查询")\n\n# 3. 检索已发布素材\nresult = requests.post(f"{base}/v1/assets/search", headers=headers,\n    json={"query": "产品使用方法", "filters": {"type": "text"}, "limit": 10}, timeout=120)\nresult.raise_for_status()\nprint(result.json())`,
      upload: `import json\n\nwith open("example.png", "rb") as file:\n    response = requests.post(f"{base}/v1/assets", headers=headers,\n        files={"file": ("example.png", file, "image/png")},\n        data={"type": "image", "title": "产品主视觉",\n              "tag_ids": json.dumps([]),\n              "fields": json.dumps({"ratio_mode": "auto"})}, timeout=120)\nresponse.raise_for_status()\n# HTTP 202 表示已入队，需要继续查询处理状态\nprint(response.json())`,
      status: `asset_id = "YOUR_ASSET_ID"\nresponse = requests.get(f"{base}/v1/assets/{asset_id}/status", headers=headers, timeout=30)\nresponse.raise_for_status()\nprint(response.json())\n# status: processing / ready / failed\n# 修订失败后，version 仍可能指向旧的可用版本，请同时检查 error`,
      search: `response = requests.post(f"{base}/v1/assets/search", headers=headers,\n    json={"query": "日落时的海边", "filters": {"type": "image", "tag_ids": []}, "limit": 10},\n    timeout=120)\nresponse.raise_for_status()\nfor item in response.json()["items"]:\n    print(item["asset_id"], item.get("score"), item.get("excerpt"))`,
      detail: `asset_id = "YOUR_ASSET_ID"\nresponse = requests.get(f"{base}/v1/assets/{asset_id}", headers=headers, timeout=30)\nresponse.raise_for_status()\nprint(response.json())\n# 可选 query 参数为 version_id 与 parent_id\n# 使用检索结果的 parent_id 可以定位文本父块`,
      revision: `asset_id = "YOUR_IMAGE_ASSET_ID"\n# 图片示例，会写入新版本并触发异步向量化\nresponse = requests.post(f"{base}/v1/assets/{asset_id}/revisions", headers=headers,\n    json={"description": "绿色背景上的产品包装", "ocr_text": "产品使用说明"}, timeout=30)\nresponse.raise_for_status()\nprint(response.json())\n# 图片支持 description / ocr_text\n# 视频支持 summary / video_segments / transcript_segments\n# 音频支持 transcript_segments\n# 文本支持 parent_chunks / child_chunks，需保持父子块与偏移一致`,
      download: `from pathlib import Path\nfrom urllib.parse import urlsplit\n\nasset_id = "YOUR_ASSET_ID"\nresponse = requests.post(f"{base}/v1/assets/{asset_id}/download-url", headers=headers, timeout=30)\nresponse.raise_for_status()\npath = response.json()["url"]\n# 当前接口返回同源相对路径，拒绝向其他站点发送凭据\nif urlsplit(path).scheme or urlsplit(path).netloc or not path.startswith("/v1/assets/"):\n    raise ValueError("非预期下载地址")\nwith requests.get(base + path, headers=headers, stream=True, timeout=120) as download:\n    download.raise_for_status()\n    with Path("downloaded-original.bin").open("wb") as output:\n        for chunk in download.iter_content(1024 * 1024):\n            output.write(chunk)`,
    };
    return pythonHeader + "\n" + bodies[topic];
  }
  const bodies: Record<Topic, string> = {
    quickstart: `# 1. 上传，记录响应中的 asset_id\ncurl --fail-with-body "$API_BASE_URL/v1/assets" \\\n  -H "Authorization: Bearer $API_KEY" \\\n  -F 'type=text' -F 'file=@example.txt;type=text/plain' \\\n  -F 'title=使用说明' -F 'tag_ids=[]' -F 'fields={}'\n\n# 2. 将 YOUR_ASSET_ID 替换为返回值，间隔查询直到 ready\ncurl --fail-with-body "$API_BASE_URL/v1/assets/YOUR_ASSET_ID/status" \\\n  -H "Authorization: Bearer $API_KEY"\n\n# 3. 素材已发布后再检索\ncurl --fail-with-body "$API_BASE_URL/v1/assets/search" \\\n  -H "Authorization: Bearer $API_KEY" -H 'Content-Type: application/json' \\\n  -d '{"query":"产品使用方法","filters":{"type":"text"},"limit":10}'`,
    upload: `curl --fail-with-body "$API_BASE_URL/v1/assets" \\\n  -H "Authorization: Bearer $API_KEY" \\\n  -F 'type=image' -F 'file=@example.png;type=image/png' \\\n  -F 'title=产品主视觉' -F 'tag_ids=[]' -F 'fields={"ratio_mode":"auto"}'`,
    status: `curl --fail-with-body "$API_BASE_URL/v1/assets/YOUR_ASSET_ID/status" \\\n  -H "Authorization: Bearer $API_KEY"`,
    search: `curl --fail-with-body "$API_BASE_URL/v1/assets/search" \\\n  -H "Authorization: Bearer $API_KEY" -H 'Content-Type: application/json' \\\n  -d '{"query":"日落时的海边","filters":{"type":"image","tag_ids":[]},"limit":10}'`,
    detail: `curl --fail-with-body "$API_BASE_URL/v1/assets/YOUR_ASSET_ID" \\\n  -H "Authorization: Bearer $API_KEY"`,
    revision: `# 该请求创建真实的新版本，请确认后执行\ncurl --fail-with-body "$API_BASE_URL/v1/assets/YOUR_IMAGE_ASSET_ID/revisions" \\\n  -H "Authorization: Bearer $API_KEY" -H 'Content-Type: application/json' \\\n  -d '{"description":"绿色背景上的产品包装","ocr_text":"产品使用说明"}'`,
    download: `# 1. 获取短期下载地址\ncurl --fail-with-body -X POST "$API_BASE_URL/v1/assets/YOUR_ASSET_ID/download-url" \\\n  -H "Authorization: Bearer $API_KEY"\n\n# 2. 将返回的同源相对 url 填入下方，仍需携带凭据\n# 不要把 API_KEY 发送到其他域名\ncurl --fail-with-body "$API_BASE_URL/v1/assets/YOUR_ASSET_ID/file?expires_at=...&token=..." \\\n  -H "Authorization: Bearer $API_KEY" -o downloaded-original.bin`,
  };
  return curlHeader + bodies[topic];
}

interface DebugResult {
  status: number | null;
  elapsed: number;
  body: unknown;
  failed: boolean;
}
export default function GuidePage() {
  const [topic, setTopic] = useState<Topic>("quickstart");
  const [language, setLanguage] = useState<Language>("python");
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState("");
  const [debugType, setDebugType] = useState<"status" | "detail" | "search">(
    "status",
  );
  const [assetId, setAssetId] = useState("");
  const [query, setQuery] = useState("");
  const [assetType, setAssetType] = useState("");
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<DebugResult | null>(null);
  const [debugError, setDebugError] = useState("");
  const current = topics.find((item) => item.id === topic)!;
  const example = guideExample(topic, language);
  async function copy() {
    try {
      await navigator.clipboard.writeText(example);
      setCopied(true);
      setCopyError("");
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopyError("浏览器未允许复制，请手动选择代码复制。");
    }
  }
  async function debug() {
    if (running) return;
    if (debugType !== "search" && !assetId.trim()) {
      setDebugError("请填写素材 ID。");
      return;
    }
    if (debugType === "search" && !query.trim() && !assetType) {
      setDebugError("请填写查询文本或选择素材类型。");
      return;
    }
    setRunning(true);
    setResult(null);
    setDebugError("");
    const started = performance.now();
    try {
      const body =
        debugType === "search"
          ? await api.post<unknown>("/v1/assets/search", {
              query: query.trim() || null,
              filters: assetType ? { type: assetType } : {},
              limit: 10,
            })
          : await api.get<unknown>(
              `/v1/assets/${encodeURIComponent(assetId.trim())}${debugType === "status" ? "/status" : ""}`,
            );
      setResult({
        status: 200,
        elapsed: performance.now() - started,
        body,
        failed: false,
      });
    } catch (error) {
      const status =
        typeof error === "object" && error !== null && "status" in error
          ? Number((error as { status: unknown }).status)
          : null;
      setResult({
        status: status || null,
        elapsed: performance.now() - started,
        body: {
          error:
            error instanceof Error
              ? error.message
              : "请求未完成，请检查服务连接。",
        },
        failed: true,
      });
    } finally {
      setRunning(false);
    }
  }
  return (
    <div className="section-stack">
      <PageHeader
        eyebrow="DEVELOPER RESOURCES"
        title="API 调用指南"
        description="从第一条请求开始，把素材处理与语义检索接入你的应用。"
        actions={
          <a className="button" href="/docs" target="_blank" rel="noreferrer">
            OpenAPI 文档 <ExternalLink size={15} />
          </a>
        }
      />
      <ol className="flow-steps" aria-label="API 调用顺序">
        <li>
          <span>01</span> 上传原件
        </li>
        <li>
          <span>02</span> 等待处理
        </li>
        <li>
          <span>03</span> 检索素材
        </li>
        <li>
          <span>04</span> 详情与下载
        </li>
      </ol>
      <div className="guide-layout">
        <nav className="panel guide-nav" aria-label="API 指南章节">
          <div className="panel-header">
            <h2>接口目录</h2>
          </div>
          {topics.map((item) => (
            <button
              key={item.id}
              aria-current={topic === item.id ? "page" : undefined}
              className={topic === item.id ? "active" : ""}
              onClick={() => {
                setTopic(item.id);
                setCopied(false);
              }}
            >
              <Code2 size={16} />
              <span>{item.title}</span>
              <ArrowRight size={14} />
            </button>
          ))}
          <div className="guide-nav-note">
            <ShieldCheck size={20} />
            <p>所有业务请求使用 Bearer API Key。项目范围由凭据决定。</p>
          </div>
        </nav>
        <article className="section-stack guide-content">
          <section className="panel">
            <div className="panel-header">
              <div>
                <h2>{current.title}</h2>
                <p className="muted">{current.description}</p>
              </div>
            </div>
            <div className="panel-body section-stack">
              {current.path && (
                <div className="endpoint">
                  <span className={`method ${current.method?.toLowerCase()}`}>
                    {current.method}
                  </span>
                  <code>{current.path}</code>
                </div>
              )}
              {topic === "quickstart" && (
                <>
                  <Notice>
                    先由管理员创建当前项目的 API 凭据，设置 API_BASE_URL 与
                    API_KEY 环境变量。下面示例使用 Python requests，安装命令为{" "}
                    <code>pip install requests</code>。
                  </Notice>
                  <p>
                    HTTP 202 表示文件已接收并进入队列。后台会根据类型调用模型
                    API，完成向量写入后再发布可检索版本。首次上传成功后，应继续轮询状态。
                  </p>
                </>
              )}
              {topic === "upload" && (
                <>
                  <div className="table-wrap">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>字段</th>
                          <th>类型</th>
                          <th>说明</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr>
                          <td>
                            <code>type</code>
                          </td>
                          <td>必填字符串</td>
                          <td>image / video / audio / text</td>
                        </tr>
                        <tr>
                          <td>
                            <code>file</code>
                          </td>
                          <td>必填文件</td>
                          <td>上传原件，不能提交 JSON 文件路径</td>
                        </tr>
                        <tr>
                          <td>
                            <code>title</code>
                          </td>
                          <td>可选字符串</td>
                          <td>省略时使用文件名</td>
                        </tr>
                        <tr>
                          <td>
                            <code>tag_ids</code>
                          </td>
                          <td>JSON 数组字符串</td>
                          <td>标签必须属于当前租户与素材类型</td>
                        </tr>
                        <tr>
                          <td>
                            <code>fields</code>
                          </td>
                          <td>JSON 对象字符串</td>
                          <td>
                            图片视频可指定 ratio_mode，音频必须指定 audio_kind
                          </td>
                        </tr>
                      </tbody>
                    </table>
                  </div>
                  <Notice tone="warning">
                    克隆声音还需要 <code>voice_gender</code> 与{" "}
                    <code>authorization_ref</code>
                    。授权引用必须在当前项目中登记并且有效。视频与图片手动画幅时，需要同时设置{" "}
                    <code>ratio_mode="manual"</code> 和 <code>ratio_class</code>
                    。
                  </Notice>
                  <Link className="button" to="/upload">
                    在上传中心试用 <ArrowRight size={16} />
                  </Link>
                </>
              )}
              {topic === "status" && (
                <Notice>
                  首次处理需等到 ready
                  后再检索。修订过程中旧版可能仍可用，修订失败时也可能返回
                  ready。请同时检查 version、error 和任务页的最新状态。
                </Notice>
              )}
              {topic === "search" && (
                <Notice>
                  文本查询会调用 BGE-M3 与
                  Milvus，可能产生模型调用费用。只提交筛选条件时可省略
                  query。limit 范围为 1–100，响应 items 包含命中片段与定位信息。
                </Notice>
              )}
              {topic === "detail" && (
                <p>
                  可通过 <code>version_id</code> 选择已发布历史版本，通过{" "}
                  <code>parent_id</code> 定位文本父块。详情中的{" "}
                  <code>content.targets</code> 保留检索目标及时间或字符偏移。
                </p>
              )}
              {topic === "revision" && (
                <Notice tone="warning">
                  该接口会保存真实修订并触发重新索引。请按素材类型提交内容字段，同一素材正在处理时不能继续修订。新版本发布前仍可使用旧版内容。
                </Notice>
              )}
              {topic === "download" && (
                <Notice>
                  下载地址有效期为 10 分钟，同时校验签名、API
                  凭据及声音授权。直接在浏览器地址栏打开签名链接无法携带 Bearer
                  头，建议使用带认证的请求获取文件。
                </Notice>
              )}
              <div className="code-panel">
                <div className="code-toolbar">
                  <div className="segmented" role="group" aria-label="示例语言">
                    <button
                      className={language === "python" ? "active" : ""}
                      aria-pressed={language === "python"}
                      onClick={() => {
                        setLanguage("python");
                        setCopied(false);
                      }}
                    >
                      Python
                    </button>
                    <button
                      className={language === "curl" ? "active" : ""}
                      aria-pressed={language === "curl"}
                      onClick={() => {
                        setLanguage("curl");
                        setCopied(false);
                      }}
                    >
                      cURL · Bash
                    </button>
                  </div>
                  <button className="button small" onClick={() => void copy()}>
                    {copied ? <Check size={14} /> : <Copy size={14} />}
                    {copied ? "已复制" : "复制代码"}
                  </button>
                </div>
                <pre
                  tabIndex={0}
                  aria-label={`${current.title} ${language} 示例`}
                >
                  <code>{example}</code>
                </pre>
              </div>
              {copyError && <Notice tone="warning">{copyError}</Notice>}
              <small className="muted">
                示例使用环境变量与占位 ID，复制时不会包含当前会话真实 Key。cURL
                示例适用于 Bash，Windows 可使用 Git Bash 或按 PowerShell
                语法调整。
              </small>
            </div>
          </section>
          <section className="panel">
            <div className="panel-header">
              <h2>常见响应与处理</h2>
            </div>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>状态码</th>
                    <th>处理建议</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>
                      <code>202</code>
                    </td>
                    <td>上传、修订或重试已入队，继续查询任务。</td>
                  </tr>
                  <tr>
                    <td>
                      <code>401</code>
                    </td>
                    <td>检查 Bearer 凭据是否缺失、无效或已停用。</td>
                  </tr>
                  <tr>
                    <td>
                      <code>403 / 404</code>
                    </td>
                    <td>检查管理员权限、项目范围、声音授权及素材是否存在。</td>
                  </tr>
                  <tr>
                    <td>
                      <code>409</code>
                    </td>
                    <td>当前状态不允许写入，等待正在执行的任务完成。</td>
                  </tr>
                  <tr>
                    <td>
                      <code>422</code>
                    </td>
                    <td>检查文件类型、必填字段、JSON 结构和业务参数。</td>
                  </tr>
                  <tr>
                    <td>
                      <code>5xx / 网络中断</code>
                    </td>
                    <td>
                      检查模型、Milvus
                      与后端连接。上传响应丢失时先核对素材库，避免重复上传。
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>
        </article>
        <aside className="panel guide-debug">
          <div className="panel-header">
            <div>
              <h2>在线调试</h2>
              <p className="muted">使用当前会话凭据</p>
            </div>
          </div>
          <div className="panel-body section-stack">
            <Notice>
              仅在点击后发送请求。此处可读取状态、详情或执行检索，不修改业务内容。
            </Notice>
            <label className="field">
              调试接口
              <select
                value={debugType}
                disabled={running}
                onChange={(event) => {
                  setDebugType(event.target.value as typeof debugType);
                  setResult(null);
                  setDebugError("");
                }}
              >
                <option value="status">GET · 处理状态</option>
                <option value="detail">GET · 素材详情</option>
                <option value="search">POST · 语义检索</option>
              </select>
            </label>
            {debugType === "search" ? (
              <>
                <label className="field">
                  查询文本
                  <textarea
                    rows={3}
                    value={query}
                    maxLength={32000}
                    disabled={running}
                    onChange={(event) => setQuery(event.target.value)}
                    placeholder="例如，海边日落的画面"
                  />
                </label>
                <label className="field">
                  素材类型
                  <select
                    value={assetType}
                    disabled={running}
                    onChange={(event) => setAssetType(event.target.value)}
                  >
                    <option value="">全部类型</option>
                    <option value="image">图片</option>
                    <option value="video">视频</option>
                    <option value="audio">音频</option>
                    <option value="text">文本</option>
                  </select>
                </label>
                <small className="muted">
                  查询文本会调用模型 API，可能产生调用费用。
                </small>
              </>
            ) : (
              <label className="field">
                素材 ID
                <input
                  value={assetId}
                  disabled={running}
                  onChange={(event) => setAssetId(event.target.value)}
                  placeholder="粘贴上传响应中的 asset_id"
                />
              </label>
            )}
            {debugError && <Notice tone="error">{debugError}</Notice>}
            <button
              className="button primary"
              disabled={running}
              onClick={() => void debug()}
            >
              {running ? <Spinner /> : <Play size={16} />}
              {running ? "请求中" : "发送请求"}
            </button>
            {result ? (
              <div className="debug-response" aria-live="polite">
                <div className="inline-actions">
                  <span
                    className={`badge ${result.failed ? "error" : "success"}`}
                  >
                    {result.status ? `HTTP ${result.status}` : "未取得响应"}
                  </span>
                  <span className="muted">{Math.round(result.elapsed)} ms</span>
                </div>
                <pre tabIndex={0} aria-label="调试响应">
                  <code>{JSON.stringify(result.body, null, 2)}</code>
                </pre>
              </div>
            ) : (
              <div className="debug-empty">
                <Code2 size={24} />
                <p>响应将在这里显示</p>
                <small>真实请求 · 当前项目范围</small>
              </div>
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}
