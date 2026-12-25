/**
 * noVNC in reverse-proxy mode is always served from the same origin as the console
 * (`/novnc/<ws_port>/...`). Older takeover rows may still contain a loopback host
 * baked in by the backend (for example `http://127.0.0.1:10006/...`); resolving
 * those against the browser's current origin prevents the iframe from loading
 * localhost on the operator's own machine.
 */
export function resolveNoVncUrl(
  raw: string | null | undefined,
  browserOrigin?: string,
): string | null {
  if (!raw) return null;
  const origin =
    browserOrigin ?? (typeof window !== "undefined" ? window.location.origin : "");
  if (!origin) return raw;

  try {
    const url = new URL(raw, origin);
    if (url.pathname.includes("/novnc/")) {
      return `${origin}${url.pathname}${url.search}${url.hash}`;
    }
    return url.toString();
  } catch {
    return raw;
  }
}
