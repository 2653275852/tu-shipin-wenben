import { useEffect, useRef, useState } from "react";
import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useBlocker } from "react-router-dom";
import {
  ArrowRight,
  CheckCircle2,
  FilePlus2,
  FileText,
  Image,
  Music2,
  Trash2,
  UploadCloud,
  Video,
} from "lucide-react";
import { api } from "../lib/api";
import { useSession } from "../lib/session";
import { EmptyState, Notice, PageHeader, Spinner } from "../components/ui";
import {
  assetTypeLabels,
  buildUploadFields,
  defaultUploadFields,
  inferAssetType,
  isUncertainUploadError,
  supportedExtensions,
  validateUpload,
  type UploadAssetType,
  type UploadFields,
} from "../lib/uploadQueue";

interface Tag {
  tag_id: string;
  name: string;
}
interface Accepted {
  asset_id: string;
  version_id: string;
  job_id: string;
  status: string;
}
type QueueStatus =
  "waiting" | "uploading" | "accepted" | "failed" | "uncertain";
interface QueueItem {
  id: string;
  file: File;
  type: UploadAssetType;
  title: string;
  tagIds: string[];
  fields: UploadFields;
  status: QueueStatus;
  progress: number;
  message?: string;
  accepted?: Accepted;
}
const types: UploadAssetType[] = ["image", "video", "audio", "text"];
const statusLabels: Record<QueueStatus, string> = {
  waiting: "等待上传",
  uploading: "正在传输",
  accepted: "已入队",
  failed: "上传未完成",
  uncertain: "结果待确认",
};
const icons = { image: Image, video: Video, audio: Music2, text: FileText };
function bytes(value: number) {
  return value < 1024 * 1024
    ? `${(value / 1024).toFixed(1)} KB`
    : `${(value / 1024 / 1024).toFixed(1)} MB`;
}
function messageOf(error: unknown) {
  return error instanceof Error
    ? error.message
    : "请求失败，请检查连接后重试。";
}

export default function UploadPage() {
  const { identity } = useSession();
  const queryClient = useQueryClient();
  const [items, setItems] = useState<QueueItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [notice, setNotice] = useState("");
  const [bulkType, setBulkType] = useState<UploadAssetType>("image");
  const [bulkTagIds, setBulkTagIds] = useState<string[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);
  const controllers = useRef(new Map<string, AbortController>());
  const mounted = useRef(true);
  const scope = [identity?.tenant_id, identity?.project_id];
  const tagQueries = useQueries({
    queries: types.map((type) => ({
      queryKey: ["tags", ...scope, type],
      queryFn: () => api.get<Tag[]>(`/v1/tags?type=${type}`),
    })),
  });
  const configuration = useQuery({
    queryKey: ["upload-config", ...scope],
    queryFn: () =>
      api.get<{ values: { max_upload_bytes?: number } }>("/v1/admin/config"),
    enabled: Boolean(identity?.is_admin),
  });
  const maxBytes = configuration.data?.values.max_upload_bytes;
  const unsaved = items.some((item) => item.status !== "accepted");
  const blocker = useBlocker(unsaved);
  useEffect(() => {
    const handler = (event: BeforeUnloadEvent) => {
      if (unsaved) {
        event.preventDefault();
        event.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", handler);
    window.dispatchEvent(
      new CustomEvent("console:upload-pending", { detail: unsaved }),
    );
    return () => {
      window.removeEventListener("beforeunload", handler);
      window.dispatchEvent(
        new CustomEvent("console:upload-pending", { detail: false }),
      );
    };
  }, [unsaved]);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      controllers.current.forEach((controller) => controller.abort());
    };
  }, []);

  function update(id: string, patch: Partial<QueueItem>) {
    setItems((current) =>
      current.map((item) => (item.id === id ? { ...item, ...patch } : item)),
    );
  }
  function addFiles(files: FileList | File[]) {
    const messages: string[] = [];
    const added: QueueItem[] = [];
    for (const file of Array.from(files)) {
      const type = inferAssetType(file);
      if (!type || !file.size) {
        messages.push(`${file.name} 的格式不支持或文件为空`);
        continue;
      }
      if (
        [...items, ...added].some(
          (item) =>
            item.file.name === file.name &&
            item.file.size === file.size &&
            item.file.lastModified === file.lastModified,
        )
      ) {
        messages.push(`${file.name} 已在当前队列中`);
        continue;
      }
      added.push({
        id: crypto.randomUUID(),
        file,
        type,
        title: file.name,
        tagIds: [],
        fields: { ...defaultUploadFields },
        status: "waiting",
        progress: 0,
      });
    }
    setItems((current) => [...current, ...added]);
    setNotice(messages.join("。"));
  }
  async function uploadAll() {
    const queue = items.filter((item) => item.status === "waiting");
    let invalid = false;
    for (const item of queue) {
      const error = validateUpload(
        item.file,
        item.type,
        item.title,
        item.fields,
        maxBytes,
      );
      update(item.id, { message: error ?? undefined });
      if (error) invalid = true;
    }
    if (invalid) {
      setNotice("请修正队列中标出的信息，再开始上传。");
      return;
    }
    if (!queue.length || busy) return;
    setBusy(true);
    setNotice("");
    let cursor = 0;
    async function worker() {
      while (mounted.current && cursor < queue.length) {
        const item = queue[cursor++];
        const form = new FormData();
        form.append("file", item.file);
        form.append("type", item.type);
        form.append("title", item.title.trim());
        form.append("tag_ids", JSON.stringify(item.tagIds));
        form.append(
          "fields",
          JSON.stringify(buildUploadFields(item.type, item.fields)),
        );
        const controller = new AbortController();
        controllers.current.set(item.id, controller);
        update(item.id, {
          status: "uploading",
          progress: 0,
          message: undefined,
        });
        try {
          const accepted = await api.upload<Accepted>(
            form,
            (progress) => update(item.id, { progress }),
            controller.signal,
          );
          if (!accepted.asset_id || !accepted.job_id || !accepted.version_id)
            throw new Error("服务器返回了无法确认的入队响应。");
          update(item.id, { status: "accepted", progress: 100, accepted });
        } catch (error) {
          const uncertain = isUncertainUploadError(error);
          update(item.id, {
            status: uncertain ? "uncertain" : "failed",
            message: uncertain
              ? "未收到明确的入队结果。请先到素材库核对最近上传，确认不存在后再重新添加文件。"
              : messageOf(error),
          });
        } finally {
          controllers.current.delete(item.id);
        }
      }
    }
    try {
      await Promise.all([worker(), worker()]);
      await Promise.all(
        ["assets", "jobs", "overview"].map((key) =>
          queryClient.invalidateQueries({ queryKey: [key] }),
        ),
      );
    } finally {
      setBusy(false);
    }
  }
  const waiting = items.filter((item) => item.status === "waiting").length;
  const accepted = items.filter((item) => item.status === "accepted").length;
  const bulkTags = tagQueries[types.indexOf(bulkType)];
  const acceptedTypes = [
    ...new Set(Object.values(supportedExtensions).flat()),
  ].join(",");

  return (
    <div className="section-stack">
      <PageHeader
        eyebrow="INGESTION"
        title="上传中心"
        description="把素材交给处理流水线。确认信息后上传，模型处理进度可在任务页查看。"
        actions={
          <Link className="button" to="/tasks">
            查看处理任务 <ArrowRight size={16} />
          </Link>
        }
      />
      <ol className="flow-steps" aria-label="上传流程">
        <li>
          <span>01</span> 选择文件
        </li>
        <li>
          <span>02</span> 确认素材信息
        </li>
        <li>
          <span>03</span> 上传并入队
        </li>
      </ol>
      {notice && <Notice tone="warning">{notice}</Notice>}
      {blocker.state === "blocked" && (
        <Notice tone="warning">
          <strong>当前队列还有未确认的文件。</strong>
          <p>
            离开将清空队列，正在传输的文件可能已经入队。请先记录并核对素材库。
          </p>
          <div className="inline-actions">
            <button className="button primary" onClick={() => blocker.reset()}>
              留在上传页
            </button>
            <button className="button" onClick={() => blocker.proceed()}>
              确认离开
            </button>
          </div>
        </Notice>
      )}
      <div className="upload-layout">
        <div className="section-stack">
          <section
            className={`drop-zone${dragging ? " is-dragging" : ""}`}
            onDragOver={(event) => {
              event.preventDefault();
              if (!busy) setDragging(true);
            }}
            onDragLeave={(event) => {
              if (
                !event.currentTarget.contains(
                  event.relatedTarget as Node | null,
                )
              )
                setDragging(false);
            }}
            onDrop={(event) => {
              event.preventDefault();
              setDragging(false);
              if (!busy) addFiles(event.dataTransfer.files);
            }}
          >
            <div className="drop-icon">
              <UploadCloud size={32} strokeWidth={1.5} />
            </div>
            <h2>让每一份素材，都可以被找到</h2>
            <p>拖入图片、视频、音频或文档，也可以从设备选择。</p>
            <input
              ref={inputRef}
              type="file"
              multiple
              accept={acceptedTypes}
              hidden
              onChange={(event) => {
                if (event.target.files) addFiles(event.target.files);
                event.target.value = "";
              }}
              disabled={busy}
            />
            <button
              className="button primary"
              disabled={busy}
              onClick={() => inputRef.current?.click()}
            >
              <FilePlus2 size={17} />
              选择文件
            </button>
            <small>
              {maxBytes
                ? `单文件上限 ${bytes(maxBytes)}`
                : "大小限制以当前后端实例配置为准"}{" "}
              · 最多同时传输 2 个文件
            </small>
          </section>
          <section className="panel">
            <div className="panel-header">
              <div>
                <h2>
                  上传队列 <span className="muted">{items.length}</span>
                </h2>
                <p className="muted">
                  {waiting} 项待上传 · {accepted} 项已入队
                </p>
              </div>
              <div className="inline-actions">
                <button
                  className="button small"
                  disabled={busy || !items.length}
                  onClick={() => {
                    if (
                      !unsaved ||
                      window.confirm("清空队列会移除尚未提交的信息，确定继续？")
                    )
                      setItems([]);
                  }}
                >
                  清空队列
                </button>
                <button
                  className="button primary"
                  disabled={!waiting || busy}
                  onClick={() => void uploadAll()}
                >
                  {busy ? <Spinner /> : <UploadCloud size={16} />}
                  {busy
                    ? "上传进行中"
                    : `开始上传${waiting ? ` ${waiting} 项` : ""}`}
                </button>
              </div>
            </div>
            {items.length > 0 && (
              <div className="panel-body upload-bulk-tags">
                <div className="form-grid">
                  <label className="field">
                    批量设置标签 · 素材类型
                    <select
                      value={bulkType}
                      disabled={busy}
                      onChange={(event) => {
                        setBulkType(event.target.value as UploadAssetType);
                        setBulkTagIds([]);
                      }}
                    >
                      {types.map((type) => (
                        <option key={type} value={type}>
                          {assetTypeLabels[type]}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="field">
                    批量标签
                    <select
                      multiple
                      value={bulkTagIds}
                      disabled={busy || bulkTags.isPending || bulkTags.isError}
                      onChange={(event) =>
                        setBulkTagIds(
                          Array.from(
                            event.target.selectedOptions,
                            (option) => option.value,
                          ),
                        )
                      }
                    >
                      {bulkTags.data?.map((tag) => (
                        <option key={tag.tag_id} value={tag.tag_id}>
                          {tag.name}
                        </option>
                      ))}
                    </select>
                    <small>
                      多选后合并到该类型的待上传条目，保留已有标签。
                    </small>
                  </label>
                </div>
                <button
                  className="button small"
                  disabled={
                    busy ||
                    !bulkTagIds.length ||
                    !items.some(
                      (item) =>
                        item.type === bulkType &&
                        ["waiting", "failed"].includes(item.status),
                    )
                  }
                  onClick={() =>
                    setItems((current) =>
                      current.map((item) =>
                        item.type === bulkType &&
                        ["waiting", "failed"].includes(item.status)
                          ? {
                              ...item,
                              tagIds: [
                                ...new Set([...item.tagIds, ...bulkTagIds]),
                              ],
                            }
                          : item,
                      ),
                    )
                  }
                >
                  应用到队列中的{assetTypeLabels[bulkType]}
                </button>
              </div>
            )}
            {!items.length ? (
              <EmptyState
                title="等待第一份素材"
                description="支持多文件上传。文件选择后可以逐项调整标题、类型和标签。"
              />
            ) : (
              <div className="upload-queue">
                {items.map((item, index) => {
                  const Icon = icons[item.type];
                  const editable =
                    !busy &&
                    (item.status === "waiting" || item.status === "failed");
                  const tags = tagQueries[types.indexOf(item.type)];
                  return (
                    <article className="upload-item" key={item.id}>
                      <div className="upload-item-header">
                        <div className={`asset-icon ${item.type}`}>
                          <Icon size={22} />
                        </div>
                        <div className="upload-file-info">
                          <strong>{item.file.name}</strong>
                          <small>
                            {bytes(item.file.size)} ·{" "}
                            {assetTypeLabels[item.type]}
                          </small>
                        </div>
                        <span
                          className={`badge ${item.status === "accepted" ? "success" : item.status === "failed" ? "error" : item.status === "uncertain" ? "warning" : "neutral"}`}
                        >
                          {statusLabels[item.status]}
                        </span>
                        <button
                          className="button icon-button"
                          aria-label={`移除 ${item.file.name}`}
                          disabled={busy}
                          onClick={() =>
                            setItems((current) =>
                              current.filter((row) => row.id !== item.id),
                            )
                          }
                        >
                          <Trash2 size={16} />
                        </button>
                      </div>
                      {(item.status === "waiting" ||
                        item.status === "failed") && (
                        <div className="upload-fields form-grid">
                          <label className="field">
                            素材标题
                            <input
                              value={item.title}
                              maxLength={500}
                              disabled={!editable}
                              onChange={(event) =>
                                update(item.id, {
                                  title: event.target.value,
                                  message: undefined,
                                })
                              }
                            />
                          </label>
                          <label className="field">
                            素材类型
                            <select
                              value={item.type}
                              disabled={!editable}
                              onChange={(event) =>
                                update(item.id, {
                                  type: event.target.value as UploadAssetType,
                                  tagIds: [],
                                  message: undefined,
                                })
                              }
                            >
                              {types.map((type) => (
                                <option key={type} value={type}>
                                  {assetTypeLabels[type]}
                                </option>
                              ))}
                            </select>
                          </label>
                          <label className="field">
                            标签
                            <select
                              aria-label={`文件 ${index + 1} 标签`}
                              multiple
                              value={item.tagIds}
                              disabled={
                                !editable || tags.isPending || tags.isError
                              }
                              onChange={(event) =>
                                update(item.id, {
                                  tagIds: Array.from(
                                    event.target.selectedOptions,
                                    (option) => option.value,
                                  ),
                                })
                              }
                            >
                              {tags.data?.map((tag) => (
                                <option key={tag.tag_id} value={tag.tag_id}>
                                  {tag.name}
                                </option>
                              ))}
                            </select>
                            <small>
                              {tags.isError
                                ? "标签加载失败，可不选标签上传。"
                                : tags.data?.length
                                  ? "可多选，按 Ctrl / Command 选择多个标签。"
                                  : "该类型暂无可用标签，可稍后补充。"}
                            </small>
                          </label>
                          {(item.type === "image" || item.type === "video") && (
                            <>
                              <label className="field">
                                画幅分类
                                <select
                                  value={item.fields.ratioMode}
                                  disabled={!editable}
                                  onChange={(event) =>
                                    update(item.id, {
                                      fields: {
                                        ...item.fields,
                                        ratioMode: event.target.value as
                                          "auto" | "manual",
                                      },
                                    })
                                  }
                                >
                                  <option value="auto">自动识别原始比例</option>
                                  <option value="manual">手动指定分类</option>
                                </select>
                              </label>
                              {item.fields.ratioMode === "manual" && (
                                <label className="field">
                                  指定比例
                                  <select
                                    value={item.fields.ratioClass}
                                    disabled={!editable}
                                    onChange={(event) =>
                                      update(item.id, {
                                        fields: {
                                          ...item.fields,
                                          ratioClass: event.target.value,
                                        },
                                      })
                                    }
                                  >
                                    {[
                                      "16:9",
                                      "9:16",
                                      "1:1",
                                      "4:3",
                                      "3:4",
                                      "other",
                                    ].map((ratio) => (
                                      <option key={ratio} value={ratio}>
                                        {ratio === "other" ? "其他" : ratio}
                                      </option>
                                    ))}
                                  </select>
                                </label>
                              )}
                            </>
                          )}
                          {item.type === "audio" && (
                            <>
                              <label className="field">
                                声音用途
                                <select
                                  value={item.fields.audioKind}
                                  disabled={!editable}
                                  onChange={(event) =>
                                    update(item.id, {
                                      fields: {
                                        ...item.fields,
                                        audioKind: event.target.value as
                                          "other" | "clone",
                                      },
                                    })
                                  }
                                >
                                  <option value="other">普通音频</option>
                                  <option value="clone">克隆声音素材</option>
                                </select>
                              </label>
                              {item.fields.audioKind === "clone" && (
                                <>
                                  <label className="field">
                                    声音性别
                                    <select
                                      value={item.fields.voiceGender}
                                      disabled={!editable}
                                      onChange={(event) =>
                                        update(item.id, {
                                          fields: {
                                            ...item.fields,
                                            voiceGender: event.target.value as
                                              "female" | "male",
                                          },
                                        })
                                      }
                                    >
                                      <option value="female">女声</option>
                                      <option value="male">男声</option>
                                    </select>
                                  </label>
                                  <label className="field">
                                    有效授权引用
                                    <input
                                      value={item.fields.authorizationRef}
                                      required
                                      disabled={!editable}
                                      onChange={(event) =>
                                        update(item.id, {
                                          fields: {
                                            ...item.fields,
                                            authorizationRef:
                                              event.target.value,
                                          },
                                        })
                                      }
                                      placeholder="填写管理员登记的 reference"
                                    />
                                    <small>
                                      授权必须属于当前项目且尚未过期或撤销。
                                    </small>
                                  </label>
                                </>
                              )}
                            </>
                          )}
                        </div>
                      )}
                      {item.status === "uploading" && (
                        <div className="queue-status" aria-live="polite">
                          <progress
                            max={100}
                            value={item.progress}
                            aria-label={`${item.file.name} 传输进度`}
                          />
                          <span>
                            {Math.round(item.progress)}%{" "}
                            {item.progress >= 100 && "· 等待服务器确认入队"}
                          </span>
                        </div>
                      )}
                      {item.message && (
                        <Notice
                          tone={
                            item.status === "uncertain" ? "warning" : "error"
                          }
                        >
                          {item.message}
                        </Notice>
                      )}
                      {item.status === "failed" && (
                        <button
                          className="button small"
                          disabled={busy}
                          onClick={() =>
                            update(item.id, {
                              status: "waiting",
                              message: undefined,
                            })
                          }
                        >
                          信息修正后，重新加入待上传
                        </button>
                      )}
                      {item.status === "uncertain" && (
                        <Link className="button small" to="/assets">
                          核对最近上传
                        </Link>
                      )}
                      {item.status === "accepted" && (
                        <div className="queue-status">
                          <CheckCircle2 size={17} />
                          <span>
                            文件已接收，正在后台处理中。任务{" "}
                            <code>{item.accepted?.job_id}</code>
                          </span>
                        </div>
                      )}
                    </article>
                  );
                })}
              </div>
            )}
          </section>
        </div>
        <aside className="section-stack upload-aside">
          <section className="panel">
            <div className="panel-header">
              <h2>处理流程</h2>
            </div>
            <div className="panel-body">
              <ol className="processing-steps">
                <li>
                  <strong>文件接收</strong>
                  <p>原件存储后创建素材、版本与处理任务。</p>
                </li>
                <li>
                  <strong>内容理解</strong>
                  <p>根据类型调用视觉、语音转写或音频分析 API。</p>
                </li>
                <li>
                  <strong>向量化与发布</strong>
                  <p>调用 BGE-M3，写入 Milvus 后发布可检索版本。</p>
                </li>
              </ol>
              <Notice>
                100%
                传输进度仅表示文件发送完成。以服务器返回入队结果和后续任务状态为准。
              </Notice>
            </div>
          </section>
          <section className="panel">
            <div className="panel-header">
              <h2>支持的文件</h2>
            </div>
            <div className="panel-body section-stack">
              {types.map((type) => (
                <div key={type}>
                  <strong>{assetTypeLabels[type]}</strong>
                  <p className="muted">
                    {supportedExtensions[type].join(" / ")}
                  </p>
                </div>
              ))}
              <small className="muted">
                暂不支持 PDF、断点续传和浏览器刷新后恢复队列。音频 .webm
                可以手动切换为音频类型。
              </small>
            </div>
          </section>
        </aside>
      </div>
    </div>
  );
}
