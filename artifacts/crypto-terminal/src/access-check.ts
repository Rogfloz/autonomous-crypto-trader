export async function checkOwnerAccess(url: string, fetcher: typeof fetch = fetch, retryDelay = 600) {
  for (let attempt = 0; attempt < 3; attempt++) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 6000);
    try {
      const res = await fetcher(url, { credentials: "include", cache: "no-store", signal: controller.signal });
      if (res.status === 401) return "unauth" as const;
      if (res.status === 403) return "denied" as const;
      if (res.ok) {
        const body = await res.json();
        return body?.authorized === true ? "ok" as const : "denied" as const;
      }
      if (attempt === 2) return res.status === 503 ? "setup" as const : "error" as const;
    } catch {
      if (attempt === 2) return "error" as const;
    } finally {
      clearTimeout(timer);
    }
    await new Promise(resolve => setTimeout(resolve, retryDelay * (attempt + 1)));
  }
  return "error" as const;
}
