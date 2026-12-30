import { getApiBaseUrl } from "./api-base";
import { activationHeaders } from "./activation";
import { ApiError } from "./errors";
import { getStoredAccessToken, getStoredRefreshToken, storeTokens, clearStoredTokens } from "./auth-tokens";

class ApiClient {
  private async request<T>(path: string, options: RequestInit = {}): Promise<T> {
    const apiUrl = getApiBaseUrl();
    const accessToken = getStoredAccessToken();
    // Read the current usage preference on every attempt, including retries.
    const send = (token: string | null) => fetch(`${apiUrl}${path}`, {
      ...options,
      headers: {
        ...(options.body != null ? { "Content-Type": "application/json" } : {}),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...activationHeaders(options.method, path),
        ...(options.headers as Record<string, string>),
      },
      credentials: "include",
    });
    let response = await send(accessToken);

    if (response.status === 401) {
      // Auth endpoints never need a refresh — surface the real error directly.
      const isAuthEndpoint = path.startsWith("/api/auth/login") || path.startsWith("/api/auth/register");
      if (isAuthEndpoint || !accessToken) {
        const body = await response.json().catch(() => ({}));
        const detail = body.detail;
        const message = typeof detail === "string" && detail !== "Invalid credentials"
          ? detail
          : "Incorrect email or password";
        throw new Error(message);
      }
      const refreshed = await this.tryRefresh();
      if (refreshed) {
        response = await send(getStoredAccessToken());
      } else {
        if (typeof window !== "undefined") {
          window.location.href = `/login?next=${encodeURIComponent(window.location.pathname + window.location.search)}`;
        }
        throw new Error("Session expired");
      }
    }

    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      const detail = body.detail;
      const message = Array.isArray(detail)
        ? detail.map((e: { msg?: string }) => e.msg ?? String(e)).join("; ")
        : typeof detail === "string"
        ? detail
        : "Something went wrong. Please try again.";
      throw new ApiError(response.status, message);
    }

    if (response.status === 204) {
      return undefined as T;
    }

    return response.json();
  }

  private async tryRefresh(): Promise<boolean> {
    const apiUrl = getApiBaseUrl();
    try {
      const response = await fetch(`${apiUrl}/api/auth/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: getStoredRefreshToken() }),
        credentials: "include",
      });
      if (response.ok) {
        const tokens = await response.json();
        storeTokens(tokens);
        return true;
      }
      clearStoredTokens();
      return response.ok;
    } catch {
      return false;
    }
  }

  get<T>(path: string) {
    return this.request<T>(path);
  }

  post<T>(path: string, body?: unknown, init?: { signal?: AbortSignal }) {
    return this.request<T>(path, {
      method: "POST",
      body: body ? JSON.stringify(body) : undefined,
      ...(init?.signal ? { signal: init.signal } : {}),
    });
  }

  put<T>(path: string, body: unknown) {
    return this.request<T>(path, { method: "PUT", body: JSON.stringify(body) });
  }

  delete<T>(path: string) {
    return this.request<T>(path, { method: "DELETE" });
  }
}

export const api = new ApiClient();
export const fetcher = <T>(path: string): Promise<T> => api.get<T>(path);
