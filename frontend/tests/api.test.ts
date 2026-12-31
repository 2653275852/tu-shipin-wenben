import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  api,
  ApiError,
  assetBlob,
  downloadAsset,
  setApiToken,
} from "../src/lib/api";
import { guideExample } from "../src/pages/GuidePage";

beforeEach(() => {
  setApiToken("session-private-key");
});
afterEach(() => {
  setApiToken("");
  vi.unstubAllGlobals();
});

describe("authenticated API transport", () => {
  it("injects the current key and serializes JSON requests", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(
        new Response(JSON.stringify({ items: [] }), { status: 200 }),
      );
    vi.stubGlobal("fetch", fetchMock);
    await api.post("/v1/assets/search", { query: "产品" });
    expect(fetchMock).toHaveBeenCalledWith(
      "/v1/assets/search",
      expect.objectContaining({
        method: "POST",
        headers: {
          Authorization: "Bearer session-private-key",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ query: "产品" }),
        credentials: "same-origin",
      }),
    );
  });

  it.each([
    "https://outside.example/v1/assets",
    "//outside.example/v1/assets",
    "/v1/../../admin",
    "/v1/../health",
    "/console",
  ])("rejects unsafe request path %s before fetching", async (path) => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    await expect(api.get(path)).rejects.toBeInstanceOf(ApiError);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("exposes validation details and HTTP status", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            detail: [
              {
                loc: ["body", "limit"],
                msg: "Input should be less than or equal to 100",
              },
            ],
          }),
          { status: 422 },
        ),
      ),
    );
    await expect(
      api.post("/v1/assets/search", { limit: 200 }),
    ).rejects.toMatchObject({
      status: 422,
      message: "limit Input should be less than or equal to 100",
    });
  });

  it("turns a network failure into a user-readable error", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new TypeError("network disconnected")),
    );
    await expect(api.get("/v1/me")).rejects.toMatchObject({
      status: 0,
      message: "无法连接后端，请检查服务与网络",
    });
  });

  it("accepts an empty 204 response", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response(null, { status: 204 })),
    );
    await expect(
      api.delete("/v1/admin/voice-authorizations/one"),
    ).resolves.toBeUndefined();
  });

  it("does not send download credentials to an external signed URL", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ url: "https://outside.example/file" }), {
        status: 200,
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    await expect(assetBlob("asset-1")).rejects.toBeInstanceOf(ApiError);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("clears the credential from future requests", async () => {
    setApiToken("");
    const fetchMock = vi
      .fn()
      .mockResolvedValue(
        new Response(JSON.stringify({ status: "ok" }), { status: 200 }),
      );
    vi.stubGlobal("fetch", fetchMock);
    await api.get("/health");
    expect(fetchMock.mock.calls[0][1].headers).toEqual({});
  });
});

describe("developer examples", () => {
  it("uses environment variable placeholders for every code example", () => {
    for (const topic of [
      "quickstart",
      "upload",
      "status",
      "search",
      "detail",
      "revision",
      "download",
    ] as const) {
      for (const language of ["python", "curl"] as const) {
        const code = guideExample(topic, language);
        expect(code).toContain("API_KEY");
        expect(code).not.toContain("session-private-key");
      }
    }
  });

  it("includes authentication and a same-origin guard in Python downloads", () => {
    const code = guideExample("download", "python");
    expect(code).toContain("urlsplit(path).netloc");
    expect(code).toContain("headers=headers, stream=True");
    expect(guideExample("download", "curl")).toContain(
      "Authorization: Bearer $API_KEY",
    );
  });
});

describe("credential generation isolation", () => {
  it("discards an old delayed response when another credential is installed", async () => {
    let resolveResponse!: (response: Response) => void;
    vi.stubGlobal(
      "fetch",
      vi.fn(
        () =>
          new Promise<Response>((resolve) => {
            resolveResponse = resolve;
          }),
      ),
    );
    const success = vi.fn();
    const pending = api.get("/v1/assets").then(success);
    const rejected = expect(pending).rejects.toMatchObject({
      status: 409,
      message: "会话已切换，此次响应已丢弃",
    });
    setApiToken("another-project-key");
    resolveResponse(
      new Response(
        JSON.stringify({ items: [{ title: "old project asset" }] }),
        { status: 200 },
      ),
    );
    await rejected;
    expect(success).not.toHaveBeenCalled();
  });

  it("does not call a configuration success handler after logout", async () => {
    let resolveResponse!: (response: Response) => void;
    vi.stubGlobal(
      "fetch",
      vi.fn(
        () =>
          new Promise<Response>((resolve) => {
            resolveResponse = resolve;
          }),
      ),
    );
    const saved = vi.fn();
    const pending = api
      .patch("/v1/admin/config", { values: { vision_model: "new" } })
      .then(saved);
    const rejected = expect(pending).rejects.toMatchObject({ status: 409 });
    setApiToken("");
    resolveResponse(
      new Response(
        JSON.stringify({ revision_id: 4, values: {}, secret_configured: {} }),
        { status: 200 },
      ),
    );
    await rejected;
    expect(saved).not.toHaveBeenCalled();
  });

  it("also discards JSON that finishes parsing after a credential switch", async () => {
    let resolveBody!: (data: unknown) => void;
    const bodyStarted = vi.fn();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: () => {
          bodyStarted();
          return new Promise((resolve) => {
            resolveBody = resolve;
          });
        },
      }),
    );
    const success = vi.fn();
    const pending = api.get("/v1/overview").then(success);
    const rejected = expect(pending).rejects.toMatchObject({ status: 409 });
    await vi.waitFor(() => expect(bodyStarted).toHaveBeenCalled());
    setApiToken("new-session-key");
    resolveBody({ total_assets: 77 });
    await rejected;
    expect(success).not.toHaveBeenCalled();
  });

  it("keeps an in-flight request valid when the same credential is reinstalled", async () => {
    let resolveResponse!: (response: Response) => void;
    vi.stubGlobal(
      "fetch",
      vi.fn(
        () =>
          new Promise<Response>((resolve) => {
            resolveResponse = resolve;
          }),
      ),
    );
    const pending = api.get("/v1/me");
    setApiToken("session-private-key");
    resolveResponse(
      new Response(JSON.stringify({ project_id: "same-project" }), {
        status: 200,
      }),
    );
    await expect(pending).resolves.toEqual({ project_id: "same-project" });
  });

  it("discards downloaded blob data after the session changes", async () => {
    let resolveBody!: (data: Blob) => void;
    const bodyStarted = vi.fn();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        blob: () => {
          bodyStarted();
          return new Promise<Blob>((resolve) => {
            resolveBody = resolve;
          });
        },
      }),
    );
    const pending = api.blob(
      "/v1/assets/asset-1/file?expires_at=1&token=example",
    );
    const rejected = expect(pending).rejects.toMatchObject({ status: 409 });
    await vi.waitFor(() => expect(bodyStarted).toHaveBeenCalled());
    setApiToken("");
    resolveBody(new Blob(["private original"]));
    await rejected;
  });
});

describe("original download filenames", () => {
  let clicked: HTMLAnchorElement | null;
  beforeEach(() => {
    clicked = null;
    const OriginalURL = globalThis.URL;
    class DownloadURL extends OriginalURL {
      static createObjectURL = vi.fn(() => "blob:download-test");
      static revokeObjectURL = vi.fn();
    }
    vi.stubGlobal("URL", DownloadURL);
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      clicked = this;
    });
  });
  function mockDownload(header?: string) {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            url: "/v1/assets/asset-1/file?expires_at=1&token=example",
          }),
          { status: 200 },
        ),
      )
      .mockResolvedValueOnce(
        new Response("original content", {
          status: 200,
          headers: header ? { "Content-Disposition": header } : {},
        }),
      );
    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  }
  it("prefers an encoded UTF-8 original filename over the plain parameter and title", async () => {
    const fetchMock = mockDownload(
      "attachment; filename=preview.txt; filename*=UTF-8''%E4%BA%A7%E5%93%81%E8%AF%B4%E6%98%8E.txt",
    );
    await downloadAsset("asset-1", "changed-title");
    expect(clicked?.download).toBe("产品说明.txt");
    expect(fetchMock.mock.calls[1][1].headers).toEqual({
      Authorization: "Bearer session-private-key",
    });
  });
  it("preserves a normal quoted filename including its original extension", async () => {
    mockDownload('attachment; filename="original photo.png"');
    await downloadAsset("asset-1", "renamed asset");
    expect(clicked?.download).toBe("original photo.png");
  });
  it("falls back to the caller name when no content disposition is provided", async () => {
    mockDownload();
    await downloadAsset("asset-1", "fallback.txt");
    expect(clicked?.download).toBe("fallback.txt");
  });
  it("falls back to the plain filename when an encoded filename is malformed", async () => {
    mockDownload("attachment; filename=original.txt; filename*=UTF-8''bad%ZZ");
    await downloadAsset("asset-1", "fallback.txt");
    expect(clicked?.download).toBe("original.txt");
  });
  it("removes directory components from a server-provided filename", async () => {
    mockDownload(
      "attachment; filename*=UTF-8''..%2F..%2Fprivate%2Freport%3F.txt",
    );
    await downloadAsset("asset-1", "fallback.txt");
    expect(clicked?.download).toBe("report_.txt");
  });
  it("sanitizes a fallback name containing directory components", async () => {
    mockDownload();
    await downloadAsset("asset-1", "../folder/fallback.txt");
    expect(clicked?.download).toBe("fallback.txt");
  });
  it("rejects an external download URL before requesting or clicking it", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ url: "https://outside.example/file" }), {
        status: 200,
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    await expect(
      downloadAsset("asset-1", "fallback.txt"),
    ).rejects.toBeInstanceOf(ApiError);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(clicked).toBeNull();
  });
  it("does not trigger a download when the session changes during file transfer", async () => {
    let resolveFile!: (response: Response) => void;
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            url: "/v1/assets/asset-1/file?expires_at=1&token=example",
          }),
          { status: 200 },
        ),
      )
      .mockImplementationOnce(
        () =>
          new Promise<Response>((resolve) => {
            resolveFile = resolve;
          }),
      );
    vi.stubGlobal("fetch", fetchMock);
    const pending = downloadAsset("asset-1", "fallback.txt");
    const rejected = expect(pending).rejects.toMatchObject({ status: 409 });
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    setApiToken("new-project-key");
    resolveFile(
      new Response("private original", {
        status: 200,
        headers: { "Content-Disposition": "attachment; filename=original.txt" },
      }),
    );
    await rejected;
    expect(clicked).toBeNull();
  });
});
