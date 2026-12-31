import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Save, ShieldCheck, Settings2 } from "lucide-react";
import { api } from "../lib/api";
import { PageHeader, Notice, Spinner } from "../components/ui";

interface ConfigView {
  revision_id: number;
  values: Record<string, unknown>;
  secret_configured: Record<string, boolean>;
}

type FieldSpec = {
  key: string;
  label: string;
  kind?: "number" | "array" | "secret";
  hint?: string;
};
const groups: { title: string; description: string; fields: FieldSpec[] }[] = [
  {
    title: "BGE-M3 向量化",
    description: "将文本发送到远程向量化 API，生成检索向量。",
    fields: [
      { key: "bge_m3_api_base_url", label: "API 地址" },
      { key: "bge_m3_timeout_s", label: "请求超时（秒）", kind: "number" },
      { key: "bge_m3_max_length", label: "最大输入长度", kind: "number" },
      { key: "dense_dimension", label: "向量维度", kind: "number" },
    ],
  },
  {
    title: "Milvus 向量数据库",
    description:
      "默认连接 127.0.0.1 的 19530 端口。已有素材时更改索引参数需要先完成向量迁移。",
    fields: [
      { key: "milvus_uri", label: "连接地址" },
      { key: "milvus_collection", label: "Collection 名称" },
      { key: "milvus_token", label: "访问 Token", kind: "secret" },
    ],
  },
  {
    title: "视觉理解 API",
    description: "为图片和视频关键帧生成描述与 OCR 内容。",
    fields: [
      { key: "vision_api_base_url", label: "API 地址" },
      { key: "vision_model", label: "模型名称" },
      { key: "vision_timeout_s", label: "请求超时（秒）", kind: "number" },
      { key: "vision_api_key", label: "API Key", kind: "secret" },
    ],
  },
  {
    title: "语音转写 API",
    description: "将音频与视频中的语音转换为带时间信息的文字。",
    fields: [
      { key: "asr_api_base_url", label: "API 地址" },
      { key: "asr_model", label: "模型名称" },
      { key: "asr_timeout_s", label: "请求超时（秒）", kind: "number" },
      { key: "asr_api_key", label: "API Key", kind: "secret" },
    ],
  },
  {
    title: "音频分析 API",
    description: "分析声音特征，供音频素材管理与检索使用。",
    fields: [
      { key: "audio_analysis_api_base_url", label: "API 地址" },
      { key: "audio_analysis_model", label: "模型名称" },
      { key: "audio_analysis_path", label: "接口路径" },
      {
        key: "audio_analysis_timeout_s",
        label: "请求超时（秒）",
        kind: "number",
      },
      { key: "audio_analysis_api_key", label: "API Key", kind: "secret" },
    ],
  },
  {
    title: "存储与服务",
    description:
      "原始文件保存在后端存储目录，模型推理使用远程 API。服务监听地址变更需重启后端。",
    fields: [
      { key: "upload_root", label: "原始文件目录" },
      { key: "max_upload_bytes", label: "单文件最大字节数", kind: "number" },
      {
        key: "max_video_duration_s",
        label: "视频最长时长（秒）",
        kind: "number",
      },
      { key: "api_host", label: "服务监听地址" },
      { key: "api_port", label: "服务端口", kind: "number" },
    ],
  },
  {
    title: "任务与媒体处理",
    description: "新任务会记录提交时的配置版本，处理中任务继续使用其已有配置。",
    fields: [
      {
        key: "worker_poll_interval_s",
        label: "任务轮询间隔（秒）",
        kind: "number",
      },
      { key: "worker_lease_s", label: "任务租期（秒）", kind: "number" },
      { key: "worker_heartbeat_s", label: "心跳间隔（秒）", kind: "number" },
      { key: "max_attempts", label: "最大尝试次数", kind: "number" },
      {
        key: "retry_delays_s",
        label: "重试等待（秒，逗号分隔）",
        kind: "array",
      },
      {
        key: "video_frame_interval_s",
        label: "视频抽帧间隔（秒）",
        kind: "number",
      },
      { key: "video_max_frames", label: "视频最多抽帧数", kind: "number" },
      {
        key: "video_max_frame_dimension",
        label: "关键帧最大边长",
        kind: "number",
      },
    ],
  },
  {
    title: "文本分块",
    description: "子块长度应小于等于父块长度，重叠长度应小于子块长度。",
    fields: [
      { key: "parent_chunk_chars", label: "父块字符数", kind: "number" },
      { key: "child_chunk_chars", label: "子块字符数", kind: "number" },
      { key: "chunk_overlap_chars", label: "重叠字符数", kind: "number" },
    ],
  },
];

function textValue(value: unknown) {
  return Array.isArray(value) ? value.join(", ") : String(value ?? "");
}

export default function SettingsPage() {
  const queryClient = useQueryClient();
  const config = useQuery({
    queryKey: ["config"],
    queryFn: () => api.get<ConfigView>("/v1/admin/config"),
  });
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [clearSecrets, setClearSecrets] = useState<string[]>([]);
  const [feedback, setFeedback] = useState("");
  const [validation, setValidation] = useState("");
  const save = useMutation({
    mutationFn: (values: Record<string, unknown>) =>
      api.patch<ConfigView>("/v1/admin/config", { values }),
    onSuccess: (result) => {
      queryClient.setQueryData(["config"], result);
      setDraft({});
      setClearSecrets([]);
      setFeedback(`配置已保存，当前版本为 ${result.revision_id}。`);
      setValidation("");
    },
  });

  function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!config.data) return;
    setValidation("");
    setFeedback("");
    const values: Record<string, unknown> = {};
    for (const field of groups.flatMap((group) => group.fields)) {
      if (field.kind === "secret") {
        if (clearSecrets.includes(field.key)) values[field.key] = null;
        else if (draft[field.key]?.trim())
          values[field.key] = draft[field.key].trim();
      } else if (
        field.key in draft &&
        draft[field.key] !== textValue(config.data.values[field.key])
      ) {
        const raw = draft[field.key].trim();
        if (field.kind === "number") {
          if (!raw || !Number.isFinite(Number(raw))) {
            setValidation(`${field.label}需要填写有效数字。`);
            return;
          }
          values[field.key] = Number(raw);
        } else if (field.kind === "array") {
          const parts = raw.split(/[,，]/).map((part) => Number(part.trim()));
          if (
            !raw ||
            parts.some((part) => !Number.isInteger(part) || part <= 0)
          ) {
            setValidation("重试等待需要填写正整数，使用逗号分隔。");
            return;
          }
          values[field.key] = parts;
        } else values[field.key] = raw;
      }
    }
    if (!Object.keys(values).length) {
      setValidation("尚未修改配置。密钥留空会保留原值。");
      return;
    }
    if (
      window.confirm(
        `将修改 ${Object.keys(values).length} 项实例级配置，影响当前后端实例和后续任务。确认保存？`,
      )
    )
      save.mutate(values);
  }

  return (
    <div className="section-stack">
      <PageHeader
        eyebrow="ADMINISTRATION"
        title="模型与运行配置"
        description="集中管理远程模型 API、向量数据库和任务参数。"
        actions={
          <span className="badge">
            <Settings2 size={14} />
            实例级配置
          </span>
        }
      />
      <Notice tone="warning">
        此处配置对当前后端实例生效。修改向量模型、维度或 Milvus
        索引前，需要检查已有素材的迁移要求。
      </Notice>
      {config.isPending && <Spinner />}
      {config.error && (
        <Notice tone="error">
          {config.error.message}
          <button className="button small" onClick={() => config.refetch()}>
            重新加载
          </button>
        </Notice>
      )}
      {config.data && (
        <form onSubmit={submit} className="section-stack">
          <div className="toolbar">
            <span className="muted">
              数据库配置版本 <strong>#{config.data.revision_id}</strong>
            </span>
            <span className="muted">
              <ShieldCheck size={15} /> 密钥不回显，留空保留原值
            </span>
          </div>
          {groups.map((group) => (
            <section className="panel" key={group.title}>
              <div className="panel-header">
                <div>
                  <h2>{group.title}</h2>
                  <p className="muted">{group.description}</p>
                </div>
              </div>
              <div className="form-grid">
                {group.fields.map((field) => (
                  <div className="field" key={field.key}>
                    <label htmlFor={field.key}>{field.label}</label>
                    <input
                      id={field.key}
                      type={
                        field.kind === "secret"
                          ? "password"
                          : field.kind === "number"
                            ? "number"
                            : "text"
                      }
                      step="any"
                      autoComplete={
                        field.kind === "secret" ? "new-password" : "off"
                      }
                      disabled={
                        save.isPending || clearSecrets.includes(field.key)
                      }
                      value={
                        draft[field.key] ??
                        (field.kind === "secret"
                          ? ""
                          : textValue(config.data.values[field.key]))
                      }
                      placeholder={
                        field.kind === "secret"
                          ? config.data.secret_configured[field.key]
                            ? "已配置 · 输入新值以替换"
                            : "尚未配置"
                          : undefined
                      }
                      onChange={(event) => {
                        setDraft({ ...draft, [field.key]: event.target.value });
                        setFeedback("");
                      }}
                    />
                    {field.kind === "secret" && (
                      <label className="checkbox-label">
                        <input
                          type="checkbox"
                          checked={clearSecrets.includes(field.key)}
                          disabled={save.isPending}
                          onChange={(event) =>
                            setClearSecrets(
                              event.target.checked
                                ? [...clearSecrets, field.key]
                                : clearSecrets.filter(
                                    (key) => key !== field.key,
                                  ),
                            )
                          }
                        />
                        明确清除此密钥
                      </label>
                    )}
                    {field.hint && (
                      <small className="muted">{field.hint}</small>
                    )}
                  </div>
                ))}
              </div>
            </section>
          ))}
          {validation && <Notice tone="warning">{validation}</Notice>}
          {save.error && (
            <Notice tone="error">保存失败。{save.error.message}</Notice>
          )}
          {feedback && <Notice tone="success">{feedback}</Notice>}
          <div className="toolbar">
            <p className="muted">
              仅提交已修改字段。密钥保存成功后会立即清空输入框。
            </p>
            <div className="inline-actions">
              <button
                className="button"
                type="button"
                disabled={save.isPending}
                onClick={() => {
                  setDraft({});
                  setClearSecrets([]);
                  setValidation("");
                  setFeedback("");
                }}
              >
                放弃修改
              </button>
              <button className="button primary" disabled={save.isPending}>
                <Save size={16} />
                {save.isPending ? "正在保存…" : "保存配置"}
              </button>
            </div>
          </div>
        </form>
      )}
    </div>
  );
}
