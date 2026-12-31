import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Tags, ArrowRightLeft } from "lucide-react";
import { api } from "../lib/api";
import { PageHeader, Notice, EmptyState, Spinner } from "../components/ui";

type AssetType = "image" | "video" | "audio" | "text";
type Tag = {
  tag_id: string;
  name: string;
  parent_tag_id: string | null;
  is_active: boolean;
  order_index: number;
};
const types: [AssetType, string][] = [
  ["image", "图片"],
  ["video", "视频"],
  ["audio", "音频"],
  ["text", "文本"],
];

export default function TagsPage() {
  const queryClient = useQueryClient();
  const [type, setType] = useState<AssetType>("image");
  const [name, setName] = useState("");
  const [parent, setParent] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const [editName, setEditName] = useState("");
  const [source, setSource] = useState("");
  const [target, setTarget] = useState("");
  const [assetIds, setAssetIds] = useState("");
  const [feedback, setFeedback] = useState("");
  const [validation, setValidation] = useState("");
  const tags = useQuery({
    queryKey: ["admin-tags", type],
    queryFn: () => api.get<Tag[]>(`/v1/admin/tags?type=${type}`),
  });
  function invalidate() {
    queryClient.invalidateQueries({ queryKey: ["admin-tags"] });
    queryClient.invalidateQueries({ queryKey: ["tags"] });
    queryClient.invalidateQueries({ queryKey: ["assets"] });
  }
  const create = useMutation({
    mutationFn: () =>
      api.post("/v1/admin/tags", {
        name: name.trim(),
        type,
        parent_tag_id: parent || null,
      }),
    onSuccess: () => {
      setName("");
      setParent("");
      setFeedback("标签已创建。");
      invalidate();
    },
  });
  const update = useMutation({
    mutationFn: ({
      id,
      changes,
    }: {
      id: string;
      changes: { name?: string; is_active?: boolean };
    }) => api.patch(`/v1/admin/tags/${encodeURIComponent(id)}`, changes),
    onSuccess: () => {
      setEditing(null);
      setFeedback("标签已更新。");
      invalidate();
    },
  });
  const move = useMutation({
    mutationFn: (ids: string[]) =>
      api.post<{ moved: number }>("/v1/admin/tags/move", {
        asset_ids: ids,
        source_tag_id: source,
        target_tag_id: target,
      }),
    onSuccess: (result) => {
      setFeedback(`已迁移 ${result.moved} 个素材的标签。`);
      setAssetIds("");
      invalidate();
    },
  });
  const busy = create.isPending || update.isPending || move.isPending;
  const error = create.error || update.error || move.error;
  const activeTags = tags.data?.filter((tag) => tag.is_active) ?? [];
  return (
    <div className="section-stack">
      <PageHeader
        eyebrow="ORGANIZATION"
        title="标签管理"
        description="按素材类型组织标签，让上传分类和检索筛选保持一致。"
        actions={
          <span className="badge">
            <Tags size={14} />
            租户共享标签
          </span>
        }
      />
      <div className="tabs" aria-label="标签素材类型">
        {types.map(([value, label]) => (
          <button
            className={type === value ? "active" : ""}
            key={value}
            disabled={busy}
            onClick={() => {
              setType(value);
              setEditing(null);
              setParent("");
              setSource("");
              setTarget("");
              setFeedback("");
              setValidation("");
            }}
          >
            {label}
          </button>
        ))}
      </div>
      <Notice>
        标签在当前租户内按类型共享。标签迁移仅作用于当前项目中明确选定的素材。
      </Notice>
      {validation && <Notice tone="warning">{validation}</Notice>}
      {error && <Notice tone="error">{error.message}</Notice>}
      {feedback && <Notice tone="success">{feedback}</Notice>}
      <section className="panel">
        <div className="panel-header">
          <h2>新增标签</h2>
        </div>
        <form
          className="toolbar"
          onSubmit={(event) => {
            event.preventDefault();
            setValidation("");
            setFeedback("");
            if (!name.trim()) {
              setValidation("请填写标签名称。");
              return;
            }
            create.mutate();
          }}
        >
          <div className="field">
            <label htmlFor="tag-name">标签名称</label>
            <input
              id="tag-name"
              value={name}
              maxLength={128}
              onChange={(event) => setName(event.target.value)}
              placeholder="例如 产品展示"
              required
              disabled={busy}
            />
          </div>
          <div className="field">
            <label htmlFor="tag-parent">父标签</label>
            <select
              id="tag-parent"
              value={parent}
              onChange={(event) => setParent(event.target.value)}
              disabled={busy}
            >
              <option value="">无父标签</option>
              {activeTags.map((tag) => (
                <option key={tag.tag_id} value={tag.tag_id}>
                  {tag.name}
                </option>
              ))}
            </select>
          </div>
          <button className="button primary" disabled={busy}>
            <Plus size={16} />
            {create.isPending ? "创建中…" : "创建标签"}
          </button>
        </form>
      </section>
      <section className="panel">
        <div className="panel-header">
          <div>
            <h2>全部标签</h2>
            <p className="muted">包含已停用标签，可随时重新启用。</p>
          </div>
          <button
            className="button small"
            onClick={() => tags.refetch()}
            disabled={tags.isFetching}
          >
            刷新
          </button>
        </div>
        {tags.isPending ? (
          <Spinner />
        ) : tags.error ? (
          <Notice tone="error">{tags.error.message}</Notice>
        ) : !tags.data?.length ? (
          <EmptyState
            title="还没有标签"
            description="在上方创建第一个标签，上传素材时即可使用。"
          />
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>名称</th>
                  <th>父标签</th>
                  <th>状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {tags.data.map((tag) => (
                  <tr key={tag.tag_id}>
                    <td>
                      {editing === tag.tag_id ? (
                        <input
                          aria-label="新的标签名称"
                          value={editName}
                          maxLength={128}
                          onChange={(event) => setEditName(event.target.value)}
                        />
                      ) : (
                        <strong>{tag.name}</strong>
                      )}
                    </td>
                    <td className="muted">
                      {tags.data.find(
                        (item) => item.tag_id === tag.parent_tag_id,
                      )?.name || "—"}
                    </td>
                    <td>
                      <span
                        className={`badge ${tag.is_active ? "success" : ""}`}
                      >
                        {tag.is_active ? "已启用" : "已停用"}
                      </span>
                    </td>
                    <td>
                      <div className="inline-actions">
                        {editing === tag.tag_id ? (
                          <>
                            <button
                              className="button small"
                              disabled={busy || !editName.trim()}
                              onClick={() => {
                                setFeedback("");
                                update.mutate({
                                  id: tag.tag_id,
                                  changes: { name: editName.trim() },
                                });
                              }}
                            >
                              保存
                            </button>
                            <button
                              className="button small"
                              disabled={busy}
                              onClick={() => setEditing(null)}
                            >
                              取消
                            </button>
                          </>
                        ) : (
                          <button
                            className="button small"
                            disabled={busy}
                            onClick={() => {
                              setEditing(tag.tag_id);
                              setEditName(tag.name);
                            }}
                          >
                            改名
                          </button>
                        )}
                        <button
                          className={`button small ${tag.is_active ? "danger" : ""}`}
                          disabled={busy}
                          onClick={() => {
                            if (
                              window.confirm(
                                `${tag.is_active ? "停用" : "启用"}标签“${tag.name}”？${tag.is_active ? "停用后将不再供新上传选择，已有素材关联保留。" : ""}`,
                              )
                            ) {
                              setFeedback("");
                              update.mutate({
                                id: tag.tag_id,
                                changes: { is_active: !tag.is_active },
                              });
                            }
                          }}
                        >
                          {tag.is_active ? "停用" : "启用"}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <section className="panel">
        <div className="panel-header">
          <div>
            <h2>迁移素材标签</h2>
            <p className="muted">
              将指定素材的来源标签替换为目标标签，其他标签保持不变。
            </p>
          </div>
          <ArrowRightLeft size={18} />
        </div>
        <form
          className="section-stack"
          onSubmit={(event) => {
            event.preventDefault();
            setValidation("");
            setFeedback("");
            const ids = [
              ...new Set(assetIds.split(/[\s,，]+/).filter(Boolean)),
            ];
            if (!source || !target || source === target || !ids.length) {
              setValidation(
                "请选择不同的来源与目标标签，并填写至少一个素材 ID。",
              );
              return;
            }
            if (
              window.confirm(
                `确认迁移 ${ids.length} 个素材的标签关联？该操作会修改真实业务数据。`,
              )
            )
              move.mutate(ids);
          }}
        >
          <div className="form-grid">
            <div className="field">
              <label htmlFor="move-source">来源标签</label>
              <select
                id="move-source"
                value={source}
                onChange={(event) => setSource(event.target.value)}
                required
                disabled={busy}
              >
                <option value="">选择标签</option>
                {tags.data?.map((tag) => (
                  <option key={tag.tag_id} value={tag.tag_id}>
                    {tag.name}
                    {tag.is_active ? "" : "（已停用）"}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="move-target">目标标签</label>
              <select
                id="move-target"
                value={target}
                onChange={(event) => setTarget(event.target.value)}
                required
                disabled={busy}
              >
                <option value="">选择已启用标签</option>
                {activeTags
                  .filter((tag) => tag.tag_id !== source)
                  .map((tag) => (
                    <option key={tag.tag_id} value={tag.tag_id}>
                      {tag.name}
                    </option>
                  ))}
              </select>
            </div>
          </div>
          <div className="field">
            <label htmlFor="move-assets">素材 ID</label>
            <textarea
              id="move-assets"
              value={assetIds}
              onChange={(event) => setAssetIds(event.target.value)}
              placeholder="从素材详情复制 ID，多个 ID 使用换行或逗号分隔"
              rows={3}
              required
              disabled={busy}
            />
          </div>
          <div className="inline-actions">
            <button className="button" disabled={busy}>
              <ArrowRightLeft size={16} />
              {move.isPending ? "迁移中…" : "确认迁移"}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
