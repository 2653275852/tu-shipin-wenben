let token = "";
let generation = 0;
export function setApiToken(value: string) {
  if (token !== value) generation++;
  token = value;
}
function assertSession(start: number) {
  if (start !== generation)
    throw new ApiError("会话已切换，此次响应已丢弃", 409);
}
export class ApiError extends Error {
  status: number;
  constructor(message: string, status = 0) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}
function safePath(path: string) {
  if (!path.startsWith("/v1/") && path !== "/health")
    throw new ApiError("请求路径不在允许范围内");
  const url = new URL(path, window.location.origin);
  if (
    url.origin !== window.location.origin ||
    !url.pathname.startsWith(path === "/health" ? "/health" : "/v1/")
  )
    throw new ApiError("请求地址无效");
  return url.pathname + url.search;
}
function detailMessage(data: unknown, fallback: string): string {
  if (typeof data !== "object" || !data) return fallback;
  const detail = (data as { detail?: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail))
    return detail
      .map(
        (item) =>
          `${(item.loc || []).filter((x: string) => x !== "body").join(".")} ${item.msg}`,
      )
      .join("；");
  return fallback;
}
async function responseError(response: Response): Promise<never> {
  let body: unknown;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  throw new ApiError(
    detailMessage(body, `请求失败（HTTP ${response.status}）`),
    response.status,
  );
}
async function request<T>(
  method: string,
  path: string,
  body?: unknown,
): Promise<T> {
  const start = generation;
  let response: Response;
  try {
    response = await fetch(safePath(path), {
      method,
      headers: {
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
      },
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
      credentials: "same-origin",
    });
  } catch (error) {
    throw error instanceof ApiError
      ? error
      : new ApiError("无法连接后端，请检查服务与网络");
  }
  assertSession(start);
  if (!response.ok) return responseError(response);
  if (response.status === 204) return undefined as T;
  const data = await response.json();
  assertSession(start);
  return data as T;
}
function safeFilename(value: string): string | null {
  const basename = value.split(/[\\/]/).pop() ?? "";
  const name = basename
    .replace(/[\u0000-\u001f\u007f<>:"|?*]/g, "_")
    .trim()
    .replace(/[. ]+$/, "");
  return name && name !== "." && name !== ".." ? name : null;
}
function responseFilename(header: string | null): string | null {
  if (!header) return null;
  const extended = /(?:^|;)\s*filename\*\s*=\s*(?:"([^"]*)"|([^;]*))/i.exec(
    header,
  );
  const encoded =
    extended && /^UTF-8'[^']*'(.*)$/i.exec((extended[1] ?? extended[2]).trim());
  if (encoded) {
    try {
      const name = safeFilename(decodeURIComponent(encoded[1]));
      if (name) return name;
    } catch {
      // A malformed extended parameter can still have a valid plain filename.
    }
  }
  const plain =
    /(?:^|;)\s*filename\s*=\s*(?:"((?:\\.|[^"\\])*)"|([^;]*))/i.exec(header);
  return plain
    ? safeFilename(
        plain[1] !== undefined
          ? plain[1].replace(/\\(["\\])/g, "$1")
          : plain[2].trim(),
      )
    : null;
}
async function requestFile(path: string, start = generation) {
  assertSession(start);
  let response: Response;
  try {
    response = await fetch(safePath(path), {
      headers: { Authorization: `Bearer ${token}` },
      credentials: "same-origin",
    });
  } catch (error) {
    throw error instanceof ApiError
      ? error
      : new ApiError("文件读取失败，请检查网络");
  }
  assertSession(start);
  if (!response.ok) return responseError(response);
  const blob = await response.blob();
  assertSession(start);
  return {
    blob,
    filename: responseFilename(
      response.headers?.get("content-disposition") ?? null,
    ),
  };
}
export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body),
  patch: <T>(path: string, body: unknown) => request<T>("PATCH", path, body),
  delete: (path: string) => request<void>("DELETE", path),
  upload: <T>(
    form: FormData,
    onProgress: (percent: number) => void,
    signal?: AbortSignal,
  ): Promise<T> =>
    new Promise((resolve, reject) => {
      const start = generation;
      const xhr = new XMLHttpRequest();
      xhr.open("POST", safePath("/v1/assets"));
      if (token) xhr.setRequestHeader("Authorization", `Bearer ${token}`);
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable)
          onProgress(Math.round((event.loaded / event.total) * 100));
      };
      const abort = () => xhr.abort();
      signal?.addEventListener("abort", abort, { once: true });
      xhr.onloadend = () => signal?.removeEventListener("abort", abort);
      xhr.onload = () => {
        try {
          assertSession(start);
        } catch (error) {
          reject(error);
          return;
        }
        let data: unknown;
        try {
          data = JSON.parse(xhr.responseText);
        } catch {
          reject(new ApiError("服务响应无法解析，上传结果待确认", xhr.status));
          return;
        }
        if (xhr.status >= 200 && xhr.status < 300) resolve(data as T);
        else
          reject(
            new ApiError(
              detailMessage(data, `上传失败（HTTP ${xhr.status}）`),
              xhr.status,
            ),
          );
      };
      xhr.onerror = () => reject(new ApiError("传输连接中断，上传结果待确认"));
      xhr.onabort = () => reject(new ApiError("传输已中止，上传结果待确认"));
      xhr.timeout = 600_000;
      xhr.ontimeout = () => reject(new ApiError("上传超时，上传结果待确认"));
      if (signal?.aborted) {
        signal.removeEventListener("abort", abort);
        reject(new ApiError("传输已取消"));
        return;
      }
      xhr.send(form);
    }),
  blob: async (path: string) => (await requestFile(path)).blob,
};
export function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "操作失败，请稍后重试";
}
export async function assetBlob(id: string) {
  const start = generation;
  const result = await api.post<{ url: string }>(
    `/v1/assets/${encodeURIComponent(id)}/download-url`,
  );
  return (await requestFile(result.url, start)).blob;
}
export async function downloadAsset(id: string, name: string) {
  const start = generation;
  const result = await api.post<{ url: string }>(
    `/v1/assets/${encodeURIComponent(id)}/download-url`,
  );
  const { blob, filename } = await requestFile(result.url, start);
  assertSession(start);
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename || safeFilename(name) || "download";
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
