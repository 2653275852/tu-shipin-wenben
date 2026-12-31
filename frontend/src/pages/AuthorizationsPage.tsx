import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, ShieldCheck } from "lucide-react";
import { api } from "../lib/api";
import { PageHeader, Notice, EmptyState, Spinner } from "../components/ui";

type Authorization = {
  id: string;
  reference: string;
  evidence_reference: string;
  is_active: boolean;
  expires_at: string | null;
};
function utcDate(value: string) {
  return new Date(/(?:Z|[+-]\d{2}:\d{2})$/i.test(value) ? value : `${value}Z`);
}
function stateOf(row: Authorization) {
  if (!row.is_active) return "已撤销";
  if (row.expires_at && utcDate(row.expires_at).getTime() <= Date.now())
    return "已到期";
  return "有效";
}
function dateLabel(value: string | null) {
  return value
    ? utcDate(value).toLocaleString("zh-CN", { hour12: false })
    : "长期有效";
}

export default function AuthorizationsPage() {
  const queryClient = useQueryClient();
  const [reference, setReference] = useState("");
  const [evidence, setEvidence] = useState("");
  const [expiry, setExpiry] = useState("");
  const [feedback, setFeedback] = useState("");
  const [validation, setValidation] = useState("");
  const rows = useQuery({
    queryKey: ["voice-authorizations"],
    queryFn: () => api.get<Authorization[]>("/v1/admin/voice-authorizations"),
    refetchInterval: 30000,
  });
  const create = useMutation({
    mutationFn: (payload: {
      reference: string;
      evidence_reference: string;
      expires_at: string | null;
    }) => api.post<Authorization>("/v1/admin/voice-authorizations", payload),
    onSuccess: () => {
      setReference("");
      setEvidence("");
      setExpiry("");
      setFeedback("声音授权已登记。上传克隆声音素材时填写该授权引用。");
      queryClient.invalidateQueries({ queryKey: ["voice-authorizations"] });
    },
  });
  const revoke = useMutation({
    mutationFn: (id: string) =>
      api.delete(`/v1/admin/voice-authorizations/${encodeURIComponent(id)}`),
    onSuccess: () => {
      setFeedback("授权已撤销，相关素材的后续访问受授权规则限制。");
      queryClient.invalidateQueries({ queryKey: ["voice-authorizations"] });
      queryClient.invalidateQueries({ queryKey: ["assets"] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
  });
  const busy = create.isPending || revoke.isPending;
  return (
    <div className="section-stack">
      <PageHeader
        eyebrow="CONSENT & ACCESS"
        title="声音授权"
        description="登记可追溯的声音使用授权，管理到期与撤销状态。"
        actions={
          <span className="badge">
            <ShieldCheck size={14} />
            当前项目
          </span>
        }
      />
      <Notice tone="warning">
        克隆声音素材需要有效授权。撤销或到期会影响相关素材的访问和检索。请保存可核验的授权证据，引用记录本身不替代法律授权。
      </Notice>
      {validation && <Notice tone="warning">{validation}</Notice>}
      {(create.error || revoke.error) && (
        <Notice tone="error">{(create.error || revoke.error)?.message}</Notice>
      )}
      {feedback && <Notice tone="success">{feedback}</Notice>}
      <section className="panel">
        <div className="panel-header">
          <div>
            <h2>登记新授权</h2>
            <p className="muted">
              授权引用创建后保持唯一，建议使用内部合同或审批编号。
            </p>
          </div>
        </div>
        <form
          className="section-stack"
          onSubmit={(event) => {
            event.preventDefault();
            setValidation("");
            setFeedback("");
            if (!reference.trim() || !evidence.trim()) {
              setValidation("请填写授权引用和证据引用。");
              return;
            }
            if (
              expiry &&
              (!Number.isFinite(new Date(expiry).getTime()) ||
                new Date(expiry).getTime() <= Date.now())
            ) {
              setValidation("到期时间必须晚于当前时间。");
              return;
            }
            create.mutate({
              reference: reference.trim(),
              evidence_reference: evidence.trim(),
              expires_at: expiry ? new Date(expiry).toISOString() : null,
            });
          }}
        >
          <div className="form-grid">
            <div className="field">
              <label htmlFor="authorization-ref">授权引用</label>
              <input
                id="authorization-ref"
                value={reference}
                onChange={(event) => setReference(event.target.value)}
                placeholder="例如 voice-consent-2026-001"
                maxLength={200}
                required
                disabled={busy}
              />
            </div>
            <div className="field">
              <label htmlFor="authorization-expiry">到期时间</label>
              <input
                id="authorization-expiry"
                type="datetime-local"
                value={expiry}
                onChange={(event) => setExpiry(event.target.value)}
                disabled={busy}
              />
              <small className="muted">
                使用浏览器本地时区，留空表示长期有效。
              </small>
            </div>
          </div>
          <div className="field">
            <label htmlFor="authorization-evidence">证据引用</label>
            <input
              id="authorization-evidence"
              value={evidence}
              onChange={(event) => setEvidence(event.target.value)}
              placeholder="合同编号、审批记录或授权文件的内部引用"
              maxLength={1024}
              required
              disabled={busy}
            />
            <small className="muted">
              此处登记引用，页面不会上传或核验证据文件。
            </small>
          </div>
          <div className="inline-actions">
            <button className="button primary" disabled={busy}>
              <Plus size={16} />
              {create.isPending ? "登记中…" : "登记授权"}
            </button>
          </div>
        </form>
      </section>
      <section className="panel">
        <div className="panel-header">
          <div>
            <h2>授权记录</h2>
            <p className="muted">仅展示当前租户与项目的声音授权。</p>
          </div>
          <button
            className="button small"
            disabled={rows.isFetching}
            onClick={() => rows.refetch()}
          >
            刷新
          </button>
        </div>
        {rows.isPending ? (
          <Spinner />
        ) : rows.error ? (
          <Notice tone="error">{rows.error.message}</Notice>
        ) : !rows.data?.length ? (
          <EmptyState
            title="还没有声音授权"
            description="使用克隆声音素材之前，先在上方登记有效授权。"
          />
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>授权引用</th>
                  <th>证据引用</th>
                  <th>到期时间</th>
                  <th>状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {rows.data.map((row) => (
                  <tr key={row.id}>
                    <td>
                      <strong>{row.reference}</strong>
                      <small className="muted authorization-id">{row.id}</small>
                    </td>
                    <td className="authorization-evidence">
                      {row.evidence_reference}
                    </td>
                    <td>{dateLabel(row.expires_at)}</td>
                    <td>
                      <span
                        className={`badge ${stateOf(row) === "有效" ? "success" : "warning"}`}
                      >
                        {stateOf(row)}
                      </span>
                    </td>
                    <td>
                      {row.is_active ? (
                        <button
                          className="button small danger"
                          disabled={busy}
                          onClick={() => {
                            if (
                              window.confirm(
                                `确认撤销“${row.reference}”？撤销会影响使用此授权的声音素材访问，本页无法恢复该记录。`,
                              )
                            ) {
                              setFeedback("");
                              revoke.mutate(row.id);
                            }
                          }}
                        >
                          {revoke.isPending && revoke.variables === row.id
                            ? "撤销中…"
                            : "撤销"}
                        </button>
                      ) : (
                        <span className="muted">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
