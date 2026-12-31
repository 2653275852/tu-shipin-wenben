import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { RefreshCw } from "lucide-react";
import { api, errorMessage } from "../lib/api";
import { useSession } from "../lib/session";
import type { Job, Page } from "../lib/types";
import {
  EmptyState,
  formatDate,
  Notice,
  PageHeader,
  Pagination,
  Spinner,
  StatusBadge,
  TypeIcon,
} from "../components/ui";
export default function TasksPage() {
  const [status, setStatus] = useState(""),
    [page, setPage] = useState(1),
    [message, setMessage] = useState("");
  const { identity } = useSession(),
    cache = useQueryClient();
  const query = useQuery({
    queryKey: ["jobs", status, page],
    queryFn: () =>
      api.get<Page<Job>>(
        `/v1/jobs?page=${page}&page_size=20${status ? `&status=${status}` : ""}`,
      ),
    refetchInterval: 5000,
  });
  const retry = useMutation({
    mutationFn: (id: string) =>
      api.post(`/v1/assets/${encodeURIComponent(id)}/retry`),
    onSuccess: () => {
      setMessage("已安排重试，Worker 将继续处理。");
      cache.invalidateQueries({ queryKey: ["jobs"] });
      cache.invalidateQueries({ queryKey: ["assets"] });
    },
  });
  return (
    <div className="section-stack">
      <PageHeader
        eyebrow="PROCESSING PIPELINE"
        title="处理任务"
        description="上传完成后，跟踪远程模型调用、向量化与发布进度。"
        actions={
          <button
            className="button"
            onClick={() => query.refetch()}
            disabled={query.isFetching}
          >
            <RefreshCw size={16} />
            刷新
          </button>
        }
      />
      {message && <Notice tone="success">{message}</Notice>}
      {retry.error && <Notice tone="error">{errorMessage(retry.error)}</Notice>}
      <section className="panel">
        <div className="toolbar">
          <div className="segmented">
            {[
              ["", "全部任务"],
              ["queued", "等待处理"],
              ["running", "处理中"],
              ["retry_wait", "等待重试"],
              ["succeeded", "已完成"],
              ["failed", "失败"],
            ].map(([value, label]) => (
              <button
                key={value}
                aria-pressed={status === value}
                className={status === value ? "active" : ""}
                onClick={() => {
                  setStatus(value);
                  setPage(1);
                }}
              >
                {label}
              </button>
            ))}
          </div>
          <span className="muted small-text">每 5 秒更新</span>
        </div>
        {query.isPending ? (
          <Spinner />
        ) : query.error ? (
          <Notice tone="error">{errorMessage(query.error)}</Notice>
        ) : !query.data?.items.length ? (
          <EmptyState
            title="暂无符合条件的任务"
            description="上传素材或调整筛选条件后查看。"
          />
        ) : (
          <>
            <div className="table-wrap">
              <table className="data-table tasks-table">
                <thead>
                  <tr>
                    <th>素材 / 版本</th>
                    <th>处理状态</th>
                    <th>当前进度</th>
                    <th>执行信息</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.items.map((job) => (
                    <tr key={job.job_id}>
                      <td>
                        <div className="asset-name">
                          <TypeIcon type={job.type} />
                          <div>
                            <Link to={`/assets?asset=${job.asset_id}`}>
                              {job.title || "未命名素材"}
                            </Link>
                            <small>
                              V{job.version_no} ·{" "}
                              {job.operation_type === "reindex"
                                ? "内容修订"
                                : "原件入库"}
                              {!job.is_latest ? " · 历史任务" : ""}
                            </small>
                          </div>
                        </div>
                      </td>
                      <td>
                        <StatusBadge status={job.status} />
                        {job.active_version_id &&
                          job.status !== "succeeded" && (
                            <small className="cell-subtitle">
                              已有发布版本可用
                            </small>
                          )}
                      </td>
                      <td>
                        <div className="job-progress">
                          <progress
                            max="1"
                            value={Math.min(1, Math.max(0, job.progress))}
                            aria-label="任务进度"
                          />
                          <span>{Math.round(job.progress * 100)}%</span>
                        </div>
                        <small className="cell-subtitle">
                          {job.current_stage || "等待执行"}
                        </small>
                        {job.error && (
                          <details className="error-details">
                            <summary>查看错误</summary>
                            <pre>{JSON.stringify(job.error, null, 2)}</pre>
                          </details>
                        )}
                      </td>
                      <td>
                        <small>已执行 {job.attempt_count} 次</small>
                        <small className="cell-subtitle">
                          {job.next_attempt_at
                            ? `下次尝试 ${formatDate(job.next_attempt_at)}`
                            : formatDate(job.created_at)}
                        </small>
                      </td>
                      <td>
                        {identity?.is_admin &&
                        job.status === "failed" &&
                        job.is_latest ? (
                          <button
                            className="button small"
                            disabled={retry.isPending}
                            onClick={() => retry.mutate(job.asset_id)}
                          >
                            重新处理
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
            <Pagination
              page={page}
              pageSize={20}
              total={query.data.total}
              onChange={setPage}
            />
          </>
        )}
      </section>
    </div>
  );
}
