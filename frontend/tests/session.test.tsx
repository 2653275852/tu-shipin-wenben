import { act, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SessionProvider, useSession } from "../src/lib/session";
import { api, ApiError, setApiToken } from "../src/lib/api";
import type { Identity } from "../src/lib/types";

const storageName = "asset-console-session";
const first: Identity = {
  tenant_id: "tenant-a",
  tenant_name: "组织 A",
  project_id: "project-a",
  project_name: "项目 A",
  credential_id: "cred-a",
  role: "admin",
  is_admin: true,
};
const second: Identity = {
  ...first,
  tenant_id: "tenant-b",
  project_id: "project-b",
  project_name: "项目 B",
  credential_id: "cred-b",
  role: "user",
  is_admin: false,
};
let session: ReturnType<typeof useSession>;
function Probe() {
  session = useSession();
  return (
    <div>
      <span data-testid="project">
        {session.identity?.project_id ?? "disconnected"}
      </span>
      <span data-testid="credential">{session.key}</span>
      <span data-testid="loading">{session.loading ? "loading" : "idle"}</span>
    </div>
  );
}
function renderSession() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <SessionProvider>
        <Probe />
      </SessionProvider>
    </QueryClientProvider>,
  );
  return client;
}
beforeEach(() => {
  setApiToken("");
  sessionStorage.clear();
});
afterEach(() => {
  setApiToken("");
  vi.unstubAllGlobals();
});

describe("project credential sessions", () => {
  it("validates a remembered key and restores its project identity", async () => {
    sessionStorage.setItem(storageName, "key-a");
    const get = vi.spyOn(api, "get").mockResolvedValue(first);
    renderSession();
    expect(await screen.findByText("project-a")).toBeInTheDocument();
    expect(get).toHaveBeenCalledWith("/v1/me");
    expect(session.key).toBe("key-a");
    expect(session.loading).toBe(false);
  });

  it("clears an invalid remembered key and private cache", async () => {
    sessionStorage.setItem(storageName, "invalid-key");
    vi.spyOn(api, "get").mockRejectedValue(
      new ApiError("Invalid API key", 401),
    );
    const client = renderSession();
    client.setQueryData(["assets"], {
      items: [{ title: "private old asset" }],
    });
    await waitFor(() => expect(session.loading).toBe(false));
    expect(session.identity).toBeNull();
    expect(sessionStorage.getItem(storageName)).toBeNull();
    expect(client.getQueryData(["assets"])).toBeUndefined();
  });

  it("preserves a remembered key when restoration fails due to a network error", async () => {
    sessionStorage.setItem(storageName, "key-a");
    vi.spyOn(api, "get").mockRejectedValue(
      new ApiError("无法连接后端，请检查服务与网络", 0),
    );
    renderSession();
    await waitFor(() => expect(session.loading).toBe(false));
    expect(session.identity).toBeNull();
    expect(session.key).toBe("key-a");
    expect(sessionStorage.getItem(storageName)).toBe("key-a");
  });

  it("validates a successful login only once without a second identity request", async () => {
    const get = vi.spyOn(api, "get").mockResolvedValue(first);
    renderSession();
    await act(async () => {
      await session.login("key-a");
    });
    expect(session.identity?.project_id).toBe("project-a");
    expect(session.loading).toBe(false);
    expect(get).toHaveBeenCalledExactlyOnceWith("/v1/me");
  });

  it("trims a new key, persists it in session storage and clears cached project data", async () => {
    vi.spyOn(api, "get").mockResolvedValue(first);
    const client = renderSession();
    client.setQueryData(["assets"], {
      items: [{ title: "stale private asset" }],
    });
    await act(async () => {
      await session.login("  key-a  ");
    });
    expect(session.key).toBe("key-a");
    expect(session.identity?.project_id).toBe("project-a");
    expect(sessionStorage.getItem(storageName)).toBe("key-a");
    expect(client.getQueryData(["assets"])).toBeUndefined();
  });

  it("clears prior project cache when logging in with a different credential", async () => {
    vi.spyOn(api, "get").mockResolvedValue(first);
    const client = renderSession();
    await act(async () => {
      await session.login("key-a");
    });
    client.setQueryData(["overview"], { project: "project-a", total: 99 });
    vi.mocked(api.get).mockResolvedValue(second);
    await act(async () => {
      await session.login("key-b");
    });
    expect(session.identity?.project_id).toBe("project-b");
    expect(sessionStorage.getItem(storageName)).toBe("key-b");
    expect(client.getQueryData(["overview"])).toBeUndefined();
  });

  it("clears identity, key, storage, cache and future request credentials on logout", async () => {
    const get = vi.spyOn(api, "get").mockResolvedValue(first);
    const client = renderSession();
    await act(async () => {
      await session.login("key-a");
    });
    client.setQueryData(["assets"], { items: ["private"] });
    act(() => session.logout());
    expect(session.identity).toBeNull();
    expect(session.key).toBe("");
    expect(sessionStorage.getItem(storageName)).toBeNull();
    expect(client.getQueryData(["assets"])).toBeUndefined();
    get.mockRestore();
    const fetchMock = vi
      .fn()
      .mockResolvedValue(
        new Response(JSON.stringify({ status: "ok" }), { status: 200 }),
      );
    vi.stubGlobal("fetch", fetchMock);
    await api.get("/health");
    expect(fetchMock.mock.calls[0][1].headers).toEqual({});
  });

  it("preserves the current session when a new credential fails validation", async () => {
    vi.spyOn(api, "get").mockResolvedValue(first);
    renderSession();
    await act(async () => {
      await session.login("key-a");
    });
    vi.mocked(api.get).mockRejectedValue(new Error("invalid new key"));
    await act(async () => {
      await expect(session.login("invalid-key")).rejects.toThrow(
        "invalid new key",
      );
    });
    expect(session.identity?.project_id).toBe("project-a");
    expect(session.key).toBe("key-a");
    expect(sessionStorage.getItem(storageName)).toBe("key-a");
  });
});
