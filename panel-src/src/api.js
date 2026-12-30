// Talks to the app's JSON API. All URLs are relative, so the page works under the ingress path.
import { fieldError } from "./i18n.js";

const base = new URL(".", location.href.split("#")[0]);

export const url = (path) => new URL(path, base).href;

/** A file the server puts together for this request, offered to the user as a download. */
export async function download(path, body) {
  let response;
  try {
    response = await fetch(url(path), { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch {
    throw new ApiError(0, { error: "network error" });
  }
  if (!response.ok) throw new ApiError(response.status, await response.json().catch(() => null));
  const link = document.createElement("a");
  link.href = URL.createObjectURL(await response.blob());
  link.download = /filename="([^"]+)"/.exec(response.headers.get("content-disposition") || "")?.[1] || "download";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);
}

export class ApiError extends Error {
  constructor(status, data) {
    super(fieldError((data && data.error) || `HTTP ${status}`));
    this.status = status;
    this.data = data || {};
  }
}

export async function api(path, { method = "GET", body, timeout } = {}) {
  let response;
  const file = typeof Blob === "function" && body instanceof Blob;  // sent as it is
  try {
    response = await fetch(url(path), {
      method,
      credentials: "same-origin",
      headers: body === undefined ? {} : { "Content-Type": file ? "text/plain" : "application/json" },
      body: body === undefined || file ? body : JSON.stringify(body),
      signal: timeout ? AbortSignal.timeout(timeout) : undefined,  // an app that hangs counts as gone
    });
  } catch {
    throw new ApiError(0, { error: "network error" });  // the app is not reachable (restarting)
  }
  const type = response.headers.get("content-type") || "";
  const text = await response.text();
  let data = text;
  if (type.includes("json")) {
    // e.g. an error page of the ingress proxy with a JSON type: an ApiError all the same,
    // whose data every caller can read
    try { data = JSON.parse(text); } catch { throw new ApiError(response.status, { error: `invalid answer (HTTP ${response.status})` }); }
  }
  if (!response.ok) throw new ApiError(response.status, data && typeof data === "object" ? data : { error: String(data) });
  return data;
}

// What the status adds to a connection; dropped before the connection is saved again.
const STATUS_KEYS = ["alias", "present", "tty", "usb", "running", "pending", "clients", "kept_open", "bytes_from_device",
  "bytes_to_device", "rate_from_device", "rate_to_device", "data_rate", "bytes_seen", "packet_rate", "packets_from_device", "last_data", "line_errors", "line_errors_seen", "moved_to", "exclusive", "latency", "addresses", "modbus", "enocean", "test", "recording"];

export const toConnection = (status) => Object.fromEntries(Object.entries(status).filter(([k]) => !STATUS_KEYS.includes(k)));

/** A missing device's adapter found on another port: the connection takes its name. */
export const useMovedDevice = (status, device) => saveConnection({ ...toConnection(status), device: device.stable });

export const saveConnection = (connection) =>
  connection.id
    ? api(`api/connections/${connection.id}`, { method: "PUT", body: { connection } })
    : api("api/connections", { method: "POST", body: { connection } });
