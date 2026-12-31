import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import SettingsPage from "../src/pages/SettingsPage";
import AuthorizationsPage from "../src/pages/AuthorizationsPage";
import { api } from "../src/lib/api";

function renderWithQuery(element: React.ReactNode) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>{element}</QueryClientProvider>,
  );
}
const config = {
  revision_id: 3,
  values: {
    bge_m3_api_base_url: "https://embed.example.test",
    bge_m3_timeout_s: 120,
    bge_m3_max_length: 8192,
    dense_dimension: 1024,
    milvus_uri: "http://127.0.0.1:19530",
    milvus_collection: "asset_vectors",
    vision_api_base_url: "",
    vision_model: "",
    vision_timeout_s: 120,
    asr_api_base_url: "",
    asr_model: "",
    asr_timeout_s: 300,
    audio_analysis_api_base_url: "",
    audio_analysis_model: "",
    audio_analysis_path: "/audio/analysis",
    audio_analysis_timeout_s: 300,
    upload_root: "data/uploads",
    max_upload_bytes: 536870912,
    max_video_duration_s: 21600,
    api_host: "0.0.0.0",
    api_port: 8000,
    worker_poll_interval_s: 1,
    worker_lease_s: 120,
    worker_heartbeat_s: 30,
    max_attempts: 4,
    retry_delays_s: [30, 120, 600],
    video_frame_interval_s: 5,
    video_max_frames: 48,
    video_max_frame_dimension: 1280,
    parent_chunk_chars: 3600,
    child_chunk_chars: 1200,
    chunk_overlap_chars: 180,
  },
  secret_configured: {
    milvus_token: true,
    vision_api_key: true,
    asr_api_key: true,
    audio_analysis_api_key: true,
  },
};

beforeEach(() => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
});

describe("instance configuration", () => {
  beforeEach(() => {
    vi.spyOn(api, "get").mockResolvedValue(structuredClone(config));
  });

  it("does not submit unchanged values or blank secrets", async () => {
    const patch = vi.spyOn(api, "patch").mockResolvedValue(config);
    renderWithQuery(<SettingsPage />);
    await screen.findByDisplayValue("asset_vectors");
    expect(
      document.querySelector<HTMLInputElement>("#vision_api_key")?.value,
    ).toBe("");
    fireEvent.click(screen.getByRole("button", { name: "保存配置" }));
    expect(
      await screen.findByText("尚未修改配置。密钥留空会保留原值。"),
    ).toBeInTheDocument();
    expect(patch).not.toHaveBeenCalled();
    expect(window.confirm).not.toHaveBeenCalled();
  });

  it("submits only the changed setting and preserves existing secrets", async () => {
    const patch = vi.spyOn(api, "patch").mockResolvedValue({
      ...config,
      revision_id: 4,
      values: { ...config.values, vision_model: "vision-new" },
    });
    renderWithQuery(<SettingsPage />);
    await screen.findByDisplayValue("asset_vectors");
    fireEvent.change(document.querySelector("#vision_model")!, {
      target: { value: "vision-new" },
    });
    fireEvent.click(screen.getByRole("button", { name: "保存配置" }));
    await waitFor(() =>
      expect(patch).toHaveBeenCalledWith("/v1/admin/config", {
        values: { vision_model: "vision-new" },
      }),
    );
    expect(
      await screen.findByText("配置已保存，当前版本为 4。"),
    ).toBeInTheDocument();
  });

  it("requires an explicit selection to clear a secret and sends null", async () => {
    const patch = vi.spyOn(api, "patch").mockResolvedValue(config);
    renderWithQuery(<SettingsPage />);
    await screen.findByDisplayValue("asset_vectors");
    const key = document.querySelector<HTMLInputElement>("#vision_api_key")!;
    fireEvent.click(
      within(key.closest(".field") as HTMLElement).getByRole("checkbox", {
        name: "明确清除此密钥",
      }),
    );
    expect(key).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "保存配置" }));
    await waitFor(() =>
      expect(patch).toHaveBeenCalledWith("/v1/admin/config", {
        values: { vision_api_key: null },
      }),
    );
  });

  it("does not save when instance-level change confirmation is declined", async () => {
    vi.mocked(window.confirm).mockReturnValue(false);
    const patch = vi.spyOn(api, "patch").mockResolvedValue(config);
    renderWithQuery(<SettingsPage />);
    await screen.findByDisplayValue("asset_vectors");
    fireEvent.change(document.querySelector("#vision_model")!, {
      target: { value: "new" },
    });
    fireEvent.click(screen.getByRole("button", { name: "保存配置" }));
    expect(window.confirm).toHaveBeenCalled();
    expect(patch).not.toHaveBeenCalled();
  });
});

describe("voice authorizations", () => {
  const row = {
    id: "consent-1",
    reference: "voice-001",
    evidence_reference: "contract-001",
    is_active: true,
    expires_at: null,
  };
  beforeEach(() => {
    vi.spyOn(api, "get").mockResolvedValue([row]);
  });

  it("converts a local expiration time to an ISO timestamp before creating", async () => {
    const post = vi.spyOn(api, "post").mockResolvedValue(row);
    renderWithQuery(<AuthorizationsPage />);
    await screen.findByText("voice-001");
    fireEvent.change(screen.getByLabelText("授权引用"), {
      target: { value: "voice-002" },
    });
    fireEvent.change(screen.getByLabelText("证据引用"), {
      target: { value: "contract-002" },
    });
    fireEvent.change(screen.getByLabelText("到期时间"), {
      target: { value: "2099-01-02T12:30" },
    });
    fireEvent.click(screen.getByRole("button", { name: "登记授权" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/v1/admin/voice-authorizations", {
        reference: "voice-002",
        evidence_reference: "contract-002",
        expires_at: new Date("2099-01-02T12:30").toISOString(),
      }),
    );
  });

  it("rejects an expiration date in the past", async () => {
    const post = vi.spyOn(api, "post").mockResolvedValue(row);
    renderWithQuery(<AuthorizationsPage />);
    await screen.findByText("voice-001");
    fireEvent.change(screen.getByLabelText("授权引用"), {
      target: { value: "voice-002" },
    });
    fireEvent.change(screen.getByLabelText("证据引用"), {
      target: { value: "contract-002" },
    });
    fireEvent.change(screen.getByLabelText("到期时间"), {
      target: { value: "2000-01-02T12:30" },
    });
    fireEvent.click(screen.getByRole("button", { name: "登记授权" }));
    expect(
      await screen.findByText("到期时间必须晚于当前时间。"),
    ).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
  });

  it("does not revoke without confirmation, then revokes after consent", async () => {
    const revoke = vi.spyOn(api, "delete").mockResolvedValue(undefined);
    vi.mocked(window.confirm).mockReturnValue(false);
    renderWithQuery(<AuthorizationsPage />);
    await screen.findByText("voice-001");
    fireEvent.click(screen.getByRole("button", { name: "撤销" }));
    expect(revoke).not.toHaveBeenCalled();
    vi.mocked(window.confirm).mockReturnValue(true);
    fireEvent.click(screen.getByRole("button", { name: "撤销" }));
    await waitFor(() =>
      expect(revoke).toHaveBeenCalledWith(
        "/v1/admin/voice-authorizations/consent-1",
      ),
    );
  });
});
