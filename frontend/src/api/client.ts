// Thin API client. All network logic lives here; components never call fetch directly.

let csrfToken = "";
export const setCsrf = (t: string) => { csrfToken = t; };

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function request<T>(method: string, url: string, body?: unknown, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { ...(init.headers as Record<string, string>) };
  if (method !== "GET") headers["X-CSRF-Token"] = csrfToken;
  if (body !== undefined && !(body instanceof Blob)) headers["Content-Type"] = "application/json";
  const res = await fetch(url, {
    method, credentials: "same-origin", ...init, headers,
    body: body === undefined ? undefined : body instanceof Blob ? body : JSON.stringify(body),
  });
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const j = await res.json();
      msg = typeof j.detail === "string" ? j.detail : Array.isArray(j.detail) ? j.detail.map((d: any) => `${d.loc?.slice(-1)[0]}: ${d.msg}`).join("; ") : msg;
    } catch { /* not json */ }
    if (res.status === 401 && !url.endsWith("/auth/login")) window.dispatchEvent(new Event("pip:unauthorised"));
    throw new ApiError(res.status, msg);
  }
  const ct = res.headers.get("content-type") || "";
  return (ct.includes("application/json") ? res.json() : (res.blob() as unknown)) as T;
}

export const api = {
  get: <T>(url: string, params?: Record<string, string | number | boolean | undefined | null>) => {
    const q = params ? Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== "")
      .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`).join("&") : "";
    return request<T>("GET", q ? `${url}?${q}` : url);
  },
  post: <T>(url: string, body?: unknown) => request<T>("POST", url, body ?? {}),
  patch: <T>(url: string, body: unknown) => request<T>("PATCH", url, body),
  put: <T>(url: string, body: unknown) => request<T>("PUT", url, body),
  del: <T>(url: string) => request<T>("DELETE", url),
};

/** Streaming evidence upload with progress (XHR gives upload progress events; fetch does not). */
export function uploadEvidence(caseId: string, file: File, params: Record<string, string>,
  onProgress: (fraction: number) => void): Promise<any> {
  return new Promise((resolve, reject) => {
    const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString();
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `/api/cases/${caseId}/evidence${q ? "?" + q : ""}`);
    xhr.withCredentials = true;
    xhr.setRequestHeader("X-CSRF-Token", csrfToken);
    xhr.setRequestHeader("X-Filename", encodeURIComponent(file.name));
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onload = () => {
      let data: any = {};
      try { data = JSON.parse(xhr.responseText); } catch { /* ignore */ }
      xhr.status >= 200 && xhr.status < 300 ? resolve(data) : reject(new ApiError(xhr.status, data.detail || xhr.statusText));
    };
    xhr.onerror = () => reject(new ApiError(0, "Network error during upload"));
    xhr.send(file);
  });
}
