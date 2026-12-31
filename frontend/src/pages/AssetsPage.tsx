import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import {
  ArrowUpRight,
  Download,
  Search,
  SlidersHorizontal,
  Sparkles,
  Upload,
  RefreshCw,
} from "lucide-react";
import { api, assetBlob, downloadAsset, errorMessage } from "../lib/api";
import type {
  Asset,
  AssetDetail,
  AssetType,
  Page,
  SearchItem,
  Tag,
  Version,
} from "../lib/types";
import { assetTypes, typeNames } from "../lib/types";
import {
  Drawer,
  EmptyState,
  formatBytes,
  formatDate,
  Notice,
  PageHeader,
  Pagination,
  Spinner,
  StatusBadge,
  TypeIcon,
} from "../components/ui";

export default function AssetsPage() {
  const [params, setParams] = useSearchParams(),
    [type, setType] = useState<AssetType | "">(""),
    [status, setStatus] = useState(""),
    [tag, setTag] = useState(""),
    [draft, setDraft] = useState(""),
    [q, setQ] = useState(""),
    [page, setPage] = useState(1),
    [semantic, setSemantic] = useState(false),
    [hit, setHit] = useState<SearchItem | null>(null);
  const selected = params.get("asset");
  const list = useQuery({
    queryKey: ["assets", type, status, tag, q, page],
    queryFn: () => {
      const query = new URLSearchParams({
        page: String(page),
        page_size: "20",
      });
      if (type) query.set("type", type);
      if (status) query.set("status", status);
      if (tag) query.set("tag_id", tag);
      if (q) query.set("q", q);
      return api.get<Page<Asset>>("/v1/assets?" + query);
    },
    enabled: !semantic,
    refetchInterval: 15_000,
  });
  const tags = useQuery({
    queryKey: ["tags", type || "all"],
    queryFn: async () => {
      const groups = await Promise.all(
        (type ? [type] : assetTypes).map((item) =>
          api.get<Tag[]>(`/v1/tags?type=${item}`),
        ),
      );
      return groups.flat();
    },
  });
  const search = useMutation({
    mutationFn: (input: { query: string; type: AssetType | ""; tag: string }) =>
      api.post<{ items: SearchItem[] }>("/v1/assets/search", {
        query: input.query,
        filters: {
          ...(input.type ? { type: input.type } : {}),
          ...(input.tag ? { tag_ids: [input.tag] } : {}),
        },
        limit: 30,
      }),
  });
  function select(id: string, match: SearchItem | null = null) {
    setHit(match);
    setParams({ asset: id });
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    setPage(1);
    if (semantic) search.mutate({ query: draft.trim(), type, tag });
    else setQ(draft.trim());
  }
  const tagName = (id: string) =>
    tags.data?.find((item) => item.tag_id === id)?.name || id.slice(0, 8);
  return (
    <div className="section-stack">
      <PageHeader
        eyebrow="YOUR CONTENT, CONNECTED"
        title="素材库"
        description="统一管理多模态内容，用自然语言找到需要的素材。"
        actions={
          <Link to="/upload" className="button primary">
            <Upload size={17} />
            上传素材
          </Link>
        }
      />
      <section className="library-intro">
        <div>
          <span className="intro-mark">
            <Sparkles size={18} />
          </span>
          <strong>让内容成为可检索的知识</strong>
          <p>从原件到语义索引，保留每一份素材的上下文。</p>
        </div>
        <Link to="/guide">
          查看 API 接入 <ArrowUpRight size={16} />
        </Link>
      </section>
      <section className="panel library-panel">
        <div className="type-tabs">
          {(["", ...assetTypes] as const).map((item) => (
            <button
              key={item || "all"}
              className={type === item ? "active" : ""}
              aria-pressed={type === item}
              onClick={() => {
                setType(item);
                setTag("");
                setPage(1);
                search.reset();
              }}
            >
              {item && <TypeIcon type={item} />}
              <span>{item ? typeNames[item] : "全部素材"}</span>
              {!item && list.data && !semantic && (
                <span className="count-chip">{list.data.total}</span>
              )}
            </button>
          ))}
        </div>
        <div className="library-filters">
          <form className="search-box" onSubmit={submit}>
            <Search size={18} />
            <input
              aria-label={semantic ? "语义检索内容" : "搜索素材标题"}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              placeholder={
                semantic
                  ? "描述你要找的内容，例如 雨中的城市街道"
                  : "搜索素材标题…"
              }
              maxLength={32000}
            />
            <button
              className="button small primary"
              disabled={search.isPending || (semantic && !draft.trim())}
            >
              {search.isPending ? "检索中" : "搜索"}
            </button>
          </form>
          <button
            className={`button ${semantic ? "selected" : ""}`}
            aria-pressed={semantic}
            onClick={() => {
              setSemantic(!semantic);
              search.reset();
            }}
          >
            <Sparkles size={16} />
            语义检索
          </button>
          <label className="filter-select">
            <SlidersHorizontal size={15} />
            <select
              aria-label="处理状态筛选"
              value={status}
              disabled={semantic}
              onChange={(event) => {
                setStatus(event.target.value);
                setPage(1);
              }}
            >
              <option value="">全部状态</option>
              <option value="ready">可用</option>
              <option value="processing">处理中</option>
              <option value="failed">失败</option>
            </select>
          </label>
          <select
            aria-label="标签筛选"
            className="compact-select"
            value={tag}
            onChange={(event) => {
              setTag(event.target.value);
              setPage(1);
              search.reset();
            }}
          >
            <option value="">全部标签</option>
            {tags.data?.map((item) => (
              <option key={item.tag_id} value={item.tag_id}>
                {item.name}
              </option>
            ))}
          </select>
          <button
            className="icon-button"
            aria-label="刷新素材列表"
            disabled={list.isFetching}
            onClick={() => list.refetch()}
          >
            <RefreshCw size={17} />
          </button>
        </div>
        {tags.error && (
          <Notice tone="warning">
            标签加载失败，可继续浏览素材。{errorMessage(tags.error)}
          </Notice>
        )}
        {semantic ? (
          <div className="semantic-results">
            {search.error && (
              <Notice tone="error">{errorMessage(search.error)}</Notice>
            )}
            {search.isPending ? (
              <Spinner label="正在调用检索 API" />
            ) : search.data ? (
              <>
                <div className="result-summary">
                  返回 {search.data.items.length} 条匹配内容 · 最多 30 条
                </div>
                {search.data.items.length ? (
                  search.data.items.map((item, index) => (
                    <button
                      className="search-result"
                      key={`${item.asset_id}-${index}`}
                      onClick={() => select(item.asset_id, item)}
                    >
                      <TypeIcon type={item.type} />
                      <div>
                        <strong>{item.title || "未命名素材"}</strong>
                        <p>{item.excerpt || "暂无命中片段"}</p>
                        <small>
                          {typeNames[item.type]}
                          {item.heading_path && ` · ${item.heading_path}`}
                          {item.start_ms != null &&
                            ` · ${(item.start_ms / 1000).toFixed(1)}s`}
                        </small>
                      </div>
                      {item.score != null && (
                        <span className="badge">{item.score.toFixed(3)}</span>
                      )}
                    </button>
                  ))
                ) : (
                  <EmptyState
                    title="没有找到匹配内容"
                    description="换一种描述，或确认素材已有发布版本。"
                  />
                )}
              </>
            ) : (
              <EmptyState
                title="用自然语言检索素材"
                description="输入描述后点击搜索。每次搜索会调用远程向量化与检索服务。"
              />
            )}
          </div>
        ) : list.isPending ? (
          <Spinner />
        ) : list.error ? (
          <Notice tone="error">
            {errorMessage(list.error)}{" "}
            <button className="text-button" onClick={() => list.refetch()}>
              重新加载
            </button>
          </Notice>
        ) : !list.data?.items.length ? (
          <EmptyState
            title={
              q || type || status || tag
                ? "没有符合条件的素材"
                : "素材库正在等待第一份内容"
            }
            description={
              q || type || status || tag
                ? "调整筛选条件后再次查看。"
                : "上传图片、视频、音频或文档，开始建立你的素材库。"
            }
            action={
              <Link to="/upload" className="button primary">
                <Upload size={16} />
                上传素材
              </Link>
            }
          />
        ) : (
          <>
            <div className="table-wrap">
              <table className="data-table assets-table">
                <thead>
                  <tr>
                    <th>素材名称</th>
                    <th>标签</th>
                    <th>处理状态</th>
                    <th>可用版本</th>
                    <th>大小</th>
                    <th>创建时间</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {list.data.items.map((item) => (
                    <tr key={item.asset_id}>
                      <td>
                        <div className="asset-name">
                          <TypeIcon type={item.type} />
                          <div>
                            <button
                              className="name-button"
                              onClick={() => select(item.asset_id)}
                            >
                              {item.title || item.original_name}
                            </button>
                            <small>
                              {typeNames[item.type]} · {item.original_name}
                            </small>
                          </div>
                        </div>
                      </td>
                      <td>
                        <div className="tag-list">
                          {item.tag_ids.length ? (
                            item.tag_ids.slice(0, 2).map((id) => (
                              <span className="tag-chip" key={id}>
                                {tagName(id)}
                              </span>
                            ))
                          ) : (
                            <span className="muted">—</span>
                          )}
                          {item.tag_ids.length > 2 && (
                            <small>+{item.tag_ids.length - 2}</small>
                          )}
                        </div>
                      </td>
                      <td>
                        <StatusBadge status={item.status} />
                      </td>
                      <td>
                        {item.active_version_id ? (
                          <span className="published-label">已发布</span>
                        ) : (
                          <span className="muted">待发布</span>
                        )}
                      </td>
                      <td className="muted nowrap">
                        {formatBytes(item.size_bytes)}
                      </td>
                      <td className="muted nowrap">
                        {formatDate(item.created_at)}
                      </td>
                      <td>
                        <button
                          className="icon-button"
                          aria-label={`查看${item.title || item.original_name}详情`}
                          onClick={() => select(item.asset_id)}
                        >
                          <ArrowUpRight size={17} />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination
              page={page}
              pageSize={20}
              total={list.data.total}
              onChange={setPage}
            />
          </>
        )}
      </section>
      <p className="page-note">
        <ShieldText />
        仅展示当前项目有权访问的素材。模型、配置与数据均由你的后端服务管理。
      </p>
      {selected && (
        <AssetDrawer
          key={selected}
          id={selected}
          hit={hit?.asset_id === selected ? hit : null}
          onClose={() => setParams({})}
        />
      )}
    </div>
  );
}
function ShieldText() {
  return <span className="tiny-dot" aria-hidden="true" />;
}
function AssetDrawer({
  id,
  onClose,
  hit,
}: {
  id: string;
  onClose: () => void;
  hit: SearchItem | null;
}) {
  const cache = useQueryClient(),
    [version, setVersion] = useState(hit?.version || ""),
    [tab, setTab] = useState("content"),
    [title, setTitle] = useState(""),
    [selectedTags, setSelectedTags] = useState<string[] | null>(null),
    [revision, setRevision] = useState(""),
    [error, setError] = useState(""),
    [message, setMessage] = useState(""),
    [mediaUrl, setMediaUrl] = useState(""),
    [mediaLoading, setMediaLoading] = useState(false),
    [previewRequested, setPreviewRequested] = useState(false);
  const observedVersion = useRef<string | null | undefined>(undefined);
  const mediaRef = useRef<HTMLMediaElement | null>(null);
  const detail = useQuery({
    queryKey: ["asset", id, version],
    queryFn: () =>
      api.get<AssetDetail>(
        `/v1/assets/${encodeURIComponent(id)}${version ? `?version_id=${encodeURIComponent(version)}` : ""}`,
      ),
  });
  const versions = useQuery({
    queryKey: ["versions", id],
    queryFn: () =>
      api.get<Version[]>(`/v1/assets/${encodeURIComponent(id)}/versions`),
  });
  const status = useQuery({
    queryKey: ["asset-status", id],
    queryFn: () =>
      api.get<{
        status: string;
        current_stage: string;
        progress: number;
        error: unknown;
        version: string | null;
      }>(`/v1/assets/${encodeURIComponent(id)}/status`),
    refetchInterval: 5000,
  });
  const tags = useQuery({
    queryKey: ["tags", detail.data?.type],
    queryFn: () => api.get<Tag[]>(`/v1/tags?type=${detail.data!.type}`),
    enabled: !!detail.data,
  });
  useEffect(() => {
    if (observedVersion.current === status.data?.version) return;
    observedVersion.current = status.data?.version;
    cache.invalidateQueries({ queryKey: ["asset", id] });
    cache.invalidateQueries({ queryKey: ["versions", id] });
  }, [status.data?.version, id, cache]);
  useEffect(() => {
    setTitle(detail.data?.title || "");
    setSelectedTags(null);
    setRevision("");
  }, [detail.data]);
  useEffect(() => {
    if (!previewRequested || !detail.data?.type || detail.data.type === "text")
      return;
    let active = true;
    let url = "";
    setMediaLoading(true);
    assetBlob(id)
      .then((blob) => {
        if (active) {
          url = URL.createObjectURL(blob);
          setMediaUrl(url);
        }
      })
      .catch((err) => {
        if (active) setError(errorMessage(err));
      })
      .finally(() => {
        if (active) setMediaLoading(false);
      });
    return () => {
      active = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [id, detail.data?.type, previewRequested]);
  const update = useMutation({
    mutationFn: (body: unknown) =>
      api.patch(`/v1/assets/${encodeURIComponent(id)}`, body),
    onSuccess: () => {
      setMessage("素材信息已更新。");
      cache.invalidateQueries({ queryKey: ["asset", id] });
      cache.invalidateQueries({ queryKey: ["assets"] });
    },
  });
  const revise = useMutation({
    mutationFn: (body: unknown) =>
      api.post(`/v1/assets/${encodeURIComponent(id)}/revisions`, body),
    onSuccess: () => {
      setMessage("修订已入队，旧版本继续可用。请到处理任务查看发布结果。");
      setRevision("");
      cache.invalidateQueries({ queryKey: ["asset-status", id] });
      cache.invalidateQueries({ queryKey: ["versions", id] });
      cache.invalidateQueries({ queryKey: ["assets"] });
    },
  });
  const data = detail.data;
  const revisionHelp =
    data?.type === "image"
      ? '{"description":"新的图片说明","ocr_text":"图片中的文字"}'
      : data?.type === "video"
        ? '{"summary":"新的视频摘要"}'
        : data?.type === "audio"
          ? '{"transcript_segments":[{"segment_id":"0","start_ms":0,"end_ms":1000,"text":"修订的文字"}]}'
          : '{"parent_chunks":[{"parent_id":"使用现有父块ID","text":"修订后的父块文字","heading_path":"章节标题"}]}';
  return (
    <Drawer title="素材详情" onClose={onClose}>
      {detail.isPending ? (
        <Spinner />
      ) : detail.error ? (
        <Notice tone="error">{errorMessage(detail.error)}</Notice>
      ) : (
        data && (
          <div className="drawer-body section-stack">
            <div className="detail-title">
              <TypeIcon type={data.type} />
              <div>
                <h2>{data.title || "未命名素材"}</h2>
                <small className="muted">
                  {typeNames[data.type]} · {id}
                </small>
              </div>
            </div>
            <div className="detail-status">
              <StatusBadge status={status.data?.status || data.status} />
              {data.version && (
                <span className="published-label">当前存在可用发布版本</span>
              )}
            </div>
            {status.data?.error != null && (
              <Notice tone="warning">
                最新任务有错误，已发布内容仍按可用版本展示。
                <details>
                  <summary>查看任务错误</summary>
                  <pre>{JSON.stringify(status.data.error, null, 2)}</pre>
                </details>
              </Notice>
            )}
            {(error || update.error || revise.error) && (
              <Notice tone="error">
                {error || errorMessage(update.error || revise.error)}
              </Notice>
            )}
            {message && <Notice tone="success">{message}</Notice>}
            <div className="inline-actions">
              <button
                className="button"
                onClick={async () => {
                  setError("");
                  try {
                    await downloadAsset(id, data.title || "asset");
                  } catch (err) {
                    setError(errorMessage(err));
                  }
                }}
              >
                <Download size={16} />
                下载原件
              </button>
              <Link className="button" to="/tasks" onClick={onClose}>
                查看处理任务
              </Link>
            </div>
            <div className="tabs">
              {[
                ["content", "内容与预览"],
                ["metadata", "信息与标签"],
                ["revision", "内容修订"],
              ].map(([value, label]) => (
                <button
                  key={value}
                  className={tab === value ? "active" : ""}
                  onClick={() => setTab(value)}
                >
                  {label}
                </button>
              ))}
            </div>
            {tab === "content" && (
              <>
                {hit && (
                  <Notice>
                    <strong>已定位检索命中</strong>
                    {hit.parent_id && (
                      <p>
                        父块 {hit.parent_id} · 字符范围 {hit.start_char ?? "—"}–
                        {hit.end_char ?? "—"}
                      </p>
                    )}
                    {hit.start_ms != null && (
                      <p>
                        时间范围 {(hit.start_ms / 1000).toFixed(1)}s–
                        {((hit.end_ms ?? hit.start_ms) / 1000).toFixed(1)}
                        s，加载原件后可跳转。
                      </p>
                    )}
                    <p>{hit.excerpt}</p>
                  </Notice>
                )}
                {data.type !== "text" && !previewRequested && (
                  <div className="media-prompt">
                    <button
                      className="button"
                      onClick={() => setPreviewRequested(true)}
                    >
                      加载原件预览
                    </button>
                    <small className="muted">
                      将通过认证读取完整原件，大视频可能需要较长时间与较多内存。
                    </small>
                  </div>
                )}
                {mediaLoading && <Spinner label="正在读取原件预览" />}
                {mediaUrl && (
                  <div className="media-preview">
                    {data.type === "image" ? (
                      <img src={mediaUrl} alt={data.title || "素材原图"} />
                    ) : data.type === "video" ? (
                      <video
                        ref={mediaRef as React.RefObject<HTMLVideoElement>}
                        src={mediaUrl}
                        controls
                        preload="metadata"
                        onLoadedMetadata={() => {
                          if (hit?.start_ms != null && mediaRef.current)
                            mediaRef.current.currentTime = hit.start_ms / 1000;
                        }}
                      />
                    ) : (
                      <audio
                        ref={mediaRef as React.RefObject<HTMLAudioElement>}
                        src={mediaUrl}
                        controls
                        preload="metadata"
                        onLoadedMetadata={() => {
                          if (hit?.start_ms != null && mediaRef.current)
                            mediaRef.current.currentTime = hit.start_ms / 1000;
                        }}
                      />
                    )}
                  </div>
                )}
                <label className="field">
                  发布版本
                  <select
                    value={version}
                    onChange={(event) => setVersion(event.target.value)}
                  >
                    <option value="">当前可用版本</option>
                    {versions.data
                      ?.filter((item) =>
                        ["ready", "superseded"].includes(item.status),
                      )
                      .map((item) => (
                        <option key={item.version_id} value={item.version_id}>
                          V{item.version_no}
                          {item.is_active ? " · 当前发布版" : ""} ·{" "}
                          {formatDate(item.created_at)}
                        </option>
                      ))}
                  </select>
                </label>
                {versions.error && (
                  <Notice tone="warning">
                    版本列表加载失败。{errorMessage(versions.error)}
                  </Notice>
                )}
                {data.version ? (
                  <ContentView
                    detail={data}
                    hit={hit?.version === data.version ? hit : null}
                  />
                ) : (
                  <EmptyState
                    title="内容尚未发布"
                    description="等待任务完成后，理解结果和检索片段将在这里显示。"
                  />
                )}
                <details>
                  <summary>原始内容与元数据</summary>
                  <pre className="json-view">
                    {JSON.stringify(
                      { content: data.content, metadata: data.metadata },
                      null,
                      2,
                    )}
                  </pre>
                </details>
              </>
            )}
            {tab === "metadata" && (
              <form
                className="section-stack"
                onSubmit={(event) => {
                  event.preventDefault();
                  setMessage("");
                  update.mutate({
                    title: title.trim(),
                    tag_ids: selectedTags ?? data.tag_ids,
                  });
                }}
              >
                <Notice>
                  信息与标签修改作用于素材当前发布版本。处理中需等待任务结束。
                </Notice>
                <label className="field">
                  素材标题
                  <input
                    required
                    maxLength={500}
                    value={title}
                    onChange={(event) => setTitle(event.target.value)}
                  />
                </label>
                <fieldset className="tag-picker">
                  <legend>标签</legend>
                  {tags.isPending ? (
                    <Spinner />
                  ) : tags.error ? (
                    <Notice tone="error">{errorMessage(tags.error)}</Notice>
                  ) : tags.data?.length ? (
                    tags.data.map((item) => (
                      <label key={item.tag_id}>
                        <input
                          type="checkbox"
                          checked={(selectedTags ?? data.tag_ids).includes(
                            item.tag_id,
                          )}
                          onChange={(event) => {
                            const current = selectedTags ?? data.tag_ids;
                            setSelectedTags(
                              event.target.checked
                                ? [...current, item.tag_id]
                                : current.filter(
                                    (value) => value !== item.tag_id,
                                  ),
                            );
                          }}
                        />
                        {item.name}
                      </label>
                    ))
                  ) : (
                    <p className="muted">此类型还没有可用标签。</p>
                  )}
                </fieldset>
                <button
                  className="button primary"
                  disabled={
                    update.isPending ||
                    !title.trim() ||
                    status.data?.status === "processing" ||
                    !!tags.error
                  }
                >
                  保存信息
                </button>
              </form>
            )}
            {tab === "revision" && (
              <form
                className="section-stack"
                onSubmit={(event) => {
                  event.preventDefault();
                  setError("");
                  setMessage("");
                  try {
                    const body: unknown = JSON.parse(revision);
                    if (
                      !body ||
                      typeof body !== "object" ||
                      Array.isArray(body) ||
                      !Object.keys(body).length
                    )
                      throw new Error("请填写包含修改字段的 JSON 对象");
                    if (
                      window.confirm(
                        "提交后将创建新版本与真实处理任务，确认提交？",
                      )
                    )
                      revise.mutate(body);
                  } catch (err) {
                    setError(errorMessage(err));
                  }
                }}
              >
                <Notice>
                  修改内容会创建新版本并重新向量化，成功后自动发布。文本父块使用现有
                  parent_id，后端会重建子块和定位范围。
                </Notice>
                <label className="field">
                  修订内容（JSON）
                  <textarea
                    className="code-input"
                    rows={12}
                    value={revision}
                    onChange={(event) => setRevision(event.target.value)}
                    placeholder={revisionHelp}
                    required
                  />
                </label>
                <details>
                  <summary>本类型示例</summary>
                  <pre className="json-view">{revisionHelp}</pre>
                </details>
                <button
                  className="button primary"
                  disabled={
                    revise.isPending ||
                    !data.version ||
                    status.data?.status === "processing"
                  }
                >
                  提交修订并重新索引
                </button>
              </form>
            )}
          </div>
        )
      )}
    </Drawer>
  );
}
export function ContentView({
  detail,
  hit = null,
}: {
  detail: AssetDetail;
  hit?: SearchItem | null;
}) {
  const content = detail.content,
    metadata = detail.metadata;
  const targets = (
    Array.isArray(content.targets) ? content.targets : []
  ) as Record<string, unknown>[];
  const parents = (
    Array.isArray(content.parents) ? content.parents : []
  ) as Record<string, unknown>[];
  return (
    <div className="content-sections">
      {["summary", "description", "ocr_text", "visible_text", "transcript"].map(
        (key) => {
          const value = content[key] ?? metadata[key];
          return typeof value === "string" && value.trim() ? (
            <section key={key}>
              <h3>
                {
                  {
                    summary: "内容摘要",
                    description: "视觉描述",
                    ocr_text: "识别文字",
                    visible_text: "图片文字",
                    transcript: "语音转写",
                  }[key]
                }
              </h3>
              <p className="preserve-whitespace">{value}</p>
            </section>
          ) : null;
        },
      )}
      {detail.type === "text" &&
        parents.map((parent, index) => (
          <section
            key={String(parent.parent_id || index)}
            className={
              hit?.parent_id === parent.parent_id ? "matched-content" : ""
            }
            ref={(element) => {
              if (element && hit?.parent_id === parent.parent_id)
                element.scrollIntoView({ block: "nearest" });
            }}
          >
            <h3>{String(parent.heading_path || `父块 ${index + 1}`)}</h3>
            <small className="muted">{String(parent.parent_id || "")}</small>
            <p className="preserve-whitespace">
              {hit &&
              hit.parent_id === parent.parent_id &&
              hit.start_char != null &&
              hit.end_char != null ? (
                <HighlightText
                  text={String(parent.text || "")}
                  start={hit.start_char}
                  end={hit.end_char}
                />
              ) : (
                String(parent.text || "")
              )}
            </p>
          </section>
        ))}
      {targets.length > 0 && (
        <section>
          <h3>
            检索片段 <span className="count-chip">{targets.length}</span>
          </h3>
          <div className="target-list">
            {targets.map((target, index) => (
              <article key={String(target.target_id || index)}>
                <small>
                  {target.start_ms != null
                    ? `${(Number(target.start_ms) / 1000).toFixed(1)}s – ${(Number(target.end_ms || 0) / 1000).toFixed(1)}s`
                    : String(target.heading_path || `片段 ${index + 1}`)}
                </small>
                <p className="preserve-whitespace">
                  {String(target.text || "")}
                </p>
              </article>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
function HighlightText({
  text,
  start,
  end,
}: {
  text: string;
  start: number;
  end: number;
}) {
  const characters = Array.from(text),
    from = Math.max(0, start),
    to = Math.min(characters.length, end);
  if (to <= from) return <>{text}</>;
  return (
    <>
      {characters.slice(0, from).join("")}
      <mark>{characters.slice(from, to).join("")}</mark>
      {characters.slice(to).join("")}
    </>
  );
}
