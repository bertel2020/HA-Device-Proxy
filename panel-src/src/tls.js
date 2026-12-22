// HTTPS of a network device (kind "tcp"): the certificates card, and accepting a changed certificate.
import { html } from "lit";
import { api, url } from "./api.js";
import { lang, t } from "./i18n.js";
import { confirmDialog } from "./ui.js";

/** The certificate the app refused and the user can accept, or undefined. */
export const offered = (c) => (c.kind === "tcp" ? c.tcp?.tls?.offered : undefined);

/** Changed: another one than remembered. Else nothing usable is remembered (lost, damaged file). */
const changed = (c) => !!c.tcp.tls.pinned && c.tcp.tls.pinned.fingerprint !== c.tcp.tls.offered.fingerprint;
export const offeredText = (c) => t(changed(c) ? "tlsChanged" : "tlsUnknown");
export const offeredShort = (c) => t(changed(c) ? "tlsChangedShort" : "tlsUnknownShort");

const day = (ts) => new Date(ts * 1000).toLocaleDateString(lang, { day: "2-digit", month: "2-digit", year: "numeric" });
const fingerprint = (fp) => html`<span class="mono" style="display:block;overflow-wrap:anywhere;font-size:max(10.5px, calc(12px * var(--fs, 1)))">${fp}</span>`;

export const acceptButton = (page, c, cls = "btn-s") => html`<button class="btn ${cls}" aria-label="${c.name}: ${t("tlsAccept")}" @click=${() => accept(page, c)}>${t("tlsAccept")}</button>`;

async function accept(page, c) {
  const { pinned, offered: next } = c.tcp.tls;
  // with a damaged pins file the other connections' certificates are gone too (certs.py Pins.reset)
  const damaged = /cannot read .*tls_pins/.test(c.tcp.last_error || "");
  const one = (label, cert) => html`<span style="display:block;margin-top:12px"><b style="font-weight:500">${label}</b>${cert ? html`${fingerprint(cert.fingerprint)}<span class="hint">${t("tlsUntil", { d: day(cert.not_after) })}</span>` : html`<span class="hint" style="display:block">${t("tlsNone")}</span>`}</span>`;
  const message = html`<b style="display:block;font-weight:500">${t("tlsAcceptAsk")}</b><span style="display:block">${c.name} · ${c.tcp.target}</span>${one(t("tlsOld"), changed(c) ? pinned : null)}${one(t("tlsNew"), next)}${damaged ? html`<span class="note warn" style="display:block;margin-top:12px">${t("tlsDamaged")}</span>` : ""}`;
  if (!(await confirmDialog(page, message, t("tlsAcceptBtn")))) return;
  try {
    await api(`api/connections/${c.id}/certificate`, { method: "POST", body: { fingerprint: next.fingerprint } });
    page.toast(t("tlsAccepted"));
  } catch (err) { page.toast(`${t("error")}: ${err.message}`); }
  page.refresh();
}

async function renew(page) {
  if (!(await confirmDialog(page, t("tlsRenewAsk"), t("tlsRenew")))) return;
  try {
    await api("api/tls/certificate", { method: "POST" });
    page.toast(t("tlsRenewed"));
    page.refresh();
  } catch (err) { page.toast(`${t("error")}: ${err.message}`); }
}

const entry = (title, cert, missing, extra = "") => html`<div class="well"><b style="font-weight:500">${title}</b>
  ${cert ? html`${fingerprint(cert.fingerprint)}<span class="hint" style=${cert.not_after * 1000 < Date.now() ? "color:var(--warn)" : ""}>${t("tlsUntil", { d: day(cert.not_after) })}</span>` : html`<p class="hint" style="margin:0">${missing}</p>`}
  ${extra}</div>`;

/** The card on the overview tab of a connection whose device speaks HTTPS. */
export function certificatesCard(page, c, s) {
  if (c.kind !== "tcp" || !c.tls_device) return "";
  const tls = c.tcp?.tls || {};
  // the app's own certificate is null without one (and without openssl): then nothing to fetch or renew
  const own = c.tls_app && c.tls_cert === "own" ? s.tls_own : null;
  const stale = own && s.lan_ip && !own.names.includes(s.lan_ip);
  return html`<section class="card" aria-labelledby="t-certs">
    <h2 id="t-certs">${t("tlsCerts")}</h2>
    ${offered(c) ? html`<div class="note bad acts" role="status"><span>${offeredText(c)}</span>${acceptButton(page, c)}</div>` : ""}
    ${entry(t("tlsVerify"), tls.pinned, t(offered(c) ? "tlsUnknownShort" : "tlsNoContact"))}
    ${c.tls_app ? entry(t("tlsCert"), tls.app || own, t("tlsNone"), own ? html`
      ${stale ? html`<div class="note warn" style="margin-top:8px">${t("tlsStale", { a: s.lan_ip })}</div>` : ""}
      <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:8px"><a class="btn btn-s" href=${url("api/tls/certificate")} download="device-proxy.crt">${t("download")}</a>
        ${stale ? html`<button type="button" class="btn btn-s" @click=${() => renew(page)}>${t("tlsRenew")}</button>` : ""}</div>` : "") : ""}
  </section>`;
}
