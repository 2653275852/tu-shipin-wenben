import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  ArrowUpRight,
  CheckCheck,
  CircleAlert,
  Database,
  Layers3,
  LoaderCircle,
  Upload,
} from "lucide-react";
import { api, errorMessage } from "../lib/api";
import type { Overview } from "../lib/types";
import { assetTypes, typeNames } from "../lib/types";
import {
  EmptyState,
  formatBytes,
  formatDate,
  Notice,
  PageHeader,
  Spinner,
  StatusBadge,
  TypeIcon,
} from "../components/ui";
export default function OverviewPage() {
  const query = useQuery({
    queryKey: ["overview"],
    queryFn: () => api.get<Overview>("/v1/overview"),
    refetchInterval: 15_000,
  });
  const data = query.data;
  return (
    <div className="section-stack">
      <PageHeader
        eyebrow="YOUR WORKSPACE AT A GLANCE"
        title="工作概览"
        description="查看素材积累与处理进度，开始今天的内容管理。"
        actions={
          <Link className="button primary" to="/upload">
            <Upload size={17} />
            上传素材
          </Link>
        }
      />
      {query.isPending ? (
        <Spinner />
      ) : query.error ? (
        <Notice tone="error">
          {errorMessage(query.error)}{" "}
          <button className="text-button" onClick={() => query.refetch()}>
            重新加载
          </button>
        </Notice>
      ) : (
        data && (
          <>
            <div className="stat-grid">
              {[
                {
                  name: "素材总量",
                  value: data.total_assets,
                  icon: Layers3,
                  tip: `原件占用 ${formatBytes(data.total_bytes)}`,
                },
                {
                  name: "可用素材",
                  value: data.ready_assets,
                  icon: CheckCheck,
                  tip: "已有可检索的发布版本",
                },
                {
                  name: "处理中",
                  value: data.processing_assets,
                  icon: LoaderCircle,
                  tip: "等待队列或模型处理",
                },
                {
                  name: "处理失败",
                  value: data.failed_assets,
                  icon: CircleAlert,
                  tip: "可在任务页查看原因",
                },
              ].map((item, i) => (
                <section className={`stat-card stat-${i}`} key={item.name}>
                  <div className="stat-top">
                    <span>{item.name}</span>
                    <item.icon size={20} />
                  </div>
                  <strong>{item.value.toLocaleString()}</strong>
                  <small>{item.tip}</small>
                </section>
              ))}
            </div>
            <div className="overview-grid">
              <section className="panel">
                <div className="panel-header">
                  <div>
                    <h2>素材分布</h2>
                    <p>按当前项目的素材类型统计</p>
                  </div>
                  <span className="subtle-icon">
                    <Database size={19} />
                  </span>
                </div>
                <div className="distribution">
                  {assetTypes.map((type) => (
                    <div key={type} className="distribution-row">
                      <TypeIcon type={type} />
                      <span>{typeNames[type]}</span>
                      <div className="bar-track">
                        <div
                          className={`bar bar-${type}`}
                          style={{
                            width: `${data.total_assets ? (data.by_type[type] / data.total_assets) * 100 : 0}%`,
                          }}
                        />
                      </div>
                      <strong>{data.by_type[type]}</strong>
                    </div>
                  ))}
                </div>
                <p className="panel-footnote">
                  可用量与处理状态独立统计，修订处理中仍可使用旧版。
                </p>
              </section>
              <section className="start-card">
                <span className="eyebrow">BUILD YOUR LIBRARY</span>
                <h2>
                  每一份素材，
                  <br />
                  都值得被再次发现。
                </h2>
                <p>
                  上传原件后，由远程 API
                  完成理解、转写与向量化。任务发布成功后即可语义检索。
                </p>
                <Link to="/upload" className="button primary">
                  上传第一份素材
                  <ArrowUpRight size={16} />
                </Link>
                <Link to="/guide" className="text-button">
                  了解 API 调用流程 <ArrowUpRight size={14} />
                </Link>
              </section>
            </div>
            <section className="panel">
              <div className="panel-header">
                <div>
                  <h2>近期处理任务</h2>
                  <p>最近创建的任务与当前执行状态</p>
                </div>
                <Link className="text-button" to="/tasks">
                  全部任务 <ArrowUpRight size={16} />
                </Link>
              </div>
              {!data.recent_jobs.length ? (
                <EmptyState
                  title="还没有处理任务"
                  description="上传素材后，任务会在这里显示。"
                />
              ) : (
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>素材名称</th>
                        <th>任务状态</th>
                        <th>当前阶段</th>
                        <th>创建时间</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.recent_jobs.map((job) => (
                        <tr key={job.job_id}>
                          <td>
                            <div className="asset-name">
                              <TypeIcon type={job.type} />
                              <div>
                                <Link to={`/assets?asset=${job.asset_id}`}>
                                  {job.title || "未命名素材"}
                                </Link>
                                <small>版本 {job.version_no}</small>
                              </div>
                            </div>
                          </td>
                          <td>
                            <StatusBadge status={job.status} />
                          </td>
                          <td>{job.current_stage || "—"}</td>
                          <td className="muted">
                            {formatDate(job.created_at)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </>
        )
      )}
    </div>
  );
}
