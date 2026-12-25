/*
 * Therabody SmartGoggles card for Home Assistant.
 * Part of ha-therabody-ble (MIT). Plain ES module, no build step, no outside requests.
 */
(() => {
  const DOMAIN = "therabody_ble";
  const TAG = "therabody-goggles-card";
  const BAD = new Set(["unknown", "unavailable", "", undefined, null]);

  const PARTS = {
    battery: { d: "sensor", tk: ["battery"], s: ["_battery"], dc: "battery" },
    charging: { d: "binary_sensor", tk: ["charging"], s: ["_charging"], dc: "battery_charging" },
    running: { d: "binary_sensor", tk: ["treatment_running"], s: ["_treatment_running"], dc: "running" },
    in_range: { d: "binary_sensor", tk: ["in_bluetooth_range"], s: ["_in_bluetooth_range"], dc: "connectivity" },
    heart_rate: { d: "sensor", tk: ["heart_rate"], s: ["_heart_rate"] },
    heat_temp: { d: "sensor", tk: ["heat_temperature"], s: ["_heat_temperature"], dc: "temperature" },
    elapsed: { d: "sensor", tk: ["elapsed_time"], s: ["_elapsed_time"], dc: "duration" },
    chamber: { d: "sensor", tk: ["chamber_state"], s: ["_compression_chamber", "_chamber_state"] },
    scanner: { d: "sensor", tk: ["nearest_scanner"], s: ["_nearest_receiver", "_nearest_scanner"] },
    last_seen: { d: "sensor", tk: ["last_seen"], s: ["_last_seen"], dc: "timestamp" },
    mode: { d: "select", tk: ["mode"], s: ["_mode"] },
    heat: { d: "select", tk: ["heat_level"], s: ["_heat", "_heat_level"] },
    vibration: { d: "select", tk: ["vibration"], s: ["_vibration"] },
    duration: { d: "number", tk: ["duration"], s: ["_session_duration", "_duration"] },
    start: { d: "button", tk: ["start_session"], s: ["_start_session"] },
    stop: { d: "button", tk: ["stop_session"], s: ["_stop_session"] },
    refresh: { d: "button", tk: ["refresh_status"], s: ["_refresh_status"] },
  };

  const MODES = [
    ["smart_relax", "SmartRelax", "mdi:heart-pulse"],
    ["focus", "Focus", "mdi:bullseye-arrow"],
    ["sleep", "Sleep", "mdi:weather-night"],
  ];
  const HEATS = [
    ["off", "Off"],
    ["low", "Low"],
    ["medium", "Med"],
    ["high", "High"],
  ];
  const VIBS = [
    ["off", "Off"],
    ["low", "Low"],
    ["high", "High"],
    ["wave", "Wave"],
    ["pulse", "Pulse"],
  ];

  const esc = (v) =>
    String(v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

  function gogglesDevices(hass) {
    const ids = [];
    for (const ent of Object.values((hass && hass.entities) || {})) {
      if (ent.platform === DOMAIN && ent.device_id && !ids.includes(ent.device_id)) ids.push(ent.device_id);
    }
    return ids;
  }

  function findParts(hass, deviceId) {
    const mine = Object.values((hass && hass.entities) || {}).filter(
      (e) => e.device_id === deviceId && e.platform === DOMAIN && !e.hidden
    );
    const out = {};
    const taken = new Set();
    const pick = (key, test) => {
      if (out[key]) return;
      const spec = PARTS[key];
      const hit = mine.find((e) => !taken.has(e.entity_id) && e.entity_id.startsWith(spec.d + ".") && test(e, spec));
      if (hit) {
        out[key] = hit.entity_id;
        taken.add(hit.entity_id);
      }
    };
    const keys = Object.keys(PARTS);
    keys.forEach((k) => pick(k, (e, s) => e.translation_key && s.tk.includes(e.translation_key)));
    keys.forEach((k) => pick(k, (e, s) => s.s.some((end) => e.entity_id.endsWith(end))));
    keys.forEach((k) =>
      pick(k, (e, s) => s.dc && hass.states[e.entity_id] && hass.states[e.entity_id].attributes.device_class === s.dc)
    );
    return out;
  }

  function ago(isoStr) {
    if (BAD.has(isoStr)) return "";
    const ts = new Date(isoStr).getTime();
    if (!Number.isFinite(ts)) return "";
    const s = Math.max(0, Math.round((Date.now() - ts) / 1000));
    if (s < 90) return "just now";
    const m = Math.round(s / 60);
    if (m < 60) return `${m} min ago`;
    const h = Math.round(m / 60);
    if (h < 24) return `${h} h ago`;
    return `${Math.round(h / 24)} d ago`;
  }

  function fmtTime(sec) {
    const n = Number(sec);
    if (!Number.isFinite(n) || n <= 0) return "0:00";
    const m = Math.floor(n / 60);
    const s = Math.floor(n % 60);
    return `${m}:${String(s).padStart(2, "0")}`;
  }

  function batIcon(pct, charging) {
    if (charging) return "mdi:battery-charging";
    const n = Number(pct);
    if (!Number.isFinite(n)) return "mdi:battery-unknown";
    if (n >= 85) return "mdi:battery-high";
    if (n >= 40) return "mdi:battery-medium";
    if (n >= 15) return "mdi:battery-low";
    return "mdi:battery-alert-variant-outline";
  }

  const STYLE = `
:host { display: block; }
ha-card {
  --sg-accent: var(--primary-color, #03a9f4);
  container-type: inline-size;
  box-sizing: border-box;
  height: 100%;
  padding: var(--ha-space-4, 16px);
  display: flex;
  flex-direction: column;
  gap: var(--ha-space-3, 12px);
  font-family: var(--ha-font-family-body, inherit);
  color: var(--primary-text-color);
}
ha-card.running { --sg-accent: var(--success-color, #2e7d32); }
ha-card.charging { --sg-accent: var(--warning-color, #f59e0b); }
.head { display: flex; align-items: center; gap: var(--ha-space-3, 12px); min-width: 0; }
.icon {
  flex: none; width: 42px; height: 42px; border-radius: 50%;
  display: grid; place-items: center;
  color: var(--sg-accent);
  background: color-mix(in srgb, var(--sg-accent) 16%, transparent);
  transition: color var(--ha-animation-duration-normal, 250ms), background var(--ha-animation-duration-normal, 250ms);
}
ha-card.asleep .icon {
  color: var(--disabled-text-color, #9e9e9e);
  background: color-mix(in srgb, var(--disabled-text-color, #9e9e9e) 14%, transparent);
}
.titles { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.name {
  font-size: var(--ha-font-size-l, 16px);
  font-weight: var(--ha-font-weight-medium, 500);
  line-height: 1.25;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.status {
  font-size: var(--ha-font-size-s, 12px);
  color: var(--secondary-text-color);
  line-height: 1.4;
}
.status .em { color: var(--primary-text-color); font-weight: var(--ha-font-weight-medium, 500); }
.chips { display: flex; flex-wrap: wrap; gap: 6px; }
.chip {
  appearance: none;
  display: inline-flex; align-items: center; gap: 5px;
  height: 30px; padding: 0 10px 0 8px;
  border-radius: 15px; border: 0; cursor: pointer;
  font-family: inherit; font-size: var(--ha-font-size-s, 12px);
  font-weight: var(--ha-font-weight-medium, 500);
  font-variant-numeric: tabular-nums;
  color: var(--primary-text-color);
  background: color-mix(in srgb, var(--primary-text-color) 6%, transparent);
}
.chip ha-icon { --mdc-icon-size: 16px; color: var(--secondary-text-color); }
.chip.live { background: color-mix(in srgb, var(--sg-accent) 16%, transparent); }
.chip.live ha-icon { color: var(--sg-accent); }
.chip.warn { background: color-mix(in srgb, var(--warning-color, #f59e0b) 18%, transparent); }
.chip.warn ha-icon { color: var(--warning-color, #f59e0b); }
.controls { display: flex; flex-direction: column; gap: 10px; }
.row { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.row-label {
  font-size: var(--ha-font-size-s, 12px);
  color: var(--secondary-text-color);
  min-width: 58px;
}
.seg {
  flex: 1;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.pill {
  flex: 1;
  min-width: 54px;
  min-height: 44px;
  padding: 0 10px;
  border-radius: 10px;
  border: 1px solid color-mix(in srgb, var(--primary-text-color) 12%, transparent);
  background: transparent;
  color: var(--primary-text-color);
  font-family: inherit;
  font-size: var(--ha-font-size-s, 12px);
  font-weight: var(--ha-font-weight-medium, 500);
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  transition: background var(--ha-animation-duration-fast, 150ms), border-color var(--ha-animation-duration-fast, 150ms);
}
.pill ha-icon { --mdc-icon-size: 15px; }
.pill[aria-pressed="true"] {
  background: color-mix(in srgb, var(--sg-accent) 16%, transparent);
  border-color: var(--sg-accent);
  color: var(--primary-text-color);
}
.pill[aria-pressed="true"] ha-icon { color: var(--sg-accent); }
.pill[disabled] { opacity: 0.5; cursor: default; }
.actions { display: flex; gap: var(--ha-space-2, 8px); }
.cta {
  flex: 1;
  min-height: 44px;
  padding: 0 14px;
  border-radius: 11px;
  border: 0;
  cursor: pointer;
  font-family: inherit;
  font-size: var(--ha-font-size-m, 14px);
  font-weight: var(--ha-font-weight-medium, 500);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  color: var(--primary-text-color);
  background: color-mix(in srgb, var(--sg-accent) 16%, transparent);
}
.cta ha-icon { color: var(--sg-accent); }
.cta.primary {
  color: var(--primary-text-color);
  background: color-mix(in srgb, var(--sg-accent) 22%, transparent);
  border: 1px solid color-mix(in srgb, var(--sg-accent) 70%, transparent);
}
.cta.stop {
  flex: 0 0 auto;
  color: var(--error-color, #db4437);
  background: color-mix(in srgb, var(--error-color, #db4437) 14%, transparent);
}
.cta[disabled] { opacity: 0.55; cursor: default; }
.cta ha-icon { --mdc-icon-size: 19px; }
button:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); outline-offset: 2px; }
.note {
  display: flex; align-items: flex-start; gap: 8px;
  font-size: var(--ha-font-size-s, 12px); line-height: 1.45;
  color: var(--secondary-text-color);
  padding: 8px 12px; border-radius: 8px;
  background: color-mix(in srgb, var(--primary-text-color) 5%, transparent);
}
.note ha-icon { --mdc-icon-size: 16px; flex: none; margin-top: 1px; }
.missing {
  display: flex; align-items: flex-start; gap: 10px;
  padding: 12px; border-radius: 8px;
  font-size: var(--ha-font-size-m, 14px); line-height: 1.45;
  background: color-mix(in srgb, var(--warning-color, #f59e0b) 14%, transparent);
}
.missing ha-icon { color: var(--warning-color, #f59e0b); flex: none; }
@media (prefers-reduced-motion: no-preference) {
  ha-card.running .icon ha-icon { animation: sg-breathe 2.2s ease-in-out infinite; }
}
@keyframes sg-breathe { 50% { opacity: 0.45; } }
@container (max-width: 300px) {
  .row-label { width: 100%; }
  .pill { min-width: 46px; padding: 0 8px; }
}
`;

  class TherabodyGogglesCard extends HTMLElement {
    static getConfigForm() {
      return {
        schema: [
          { name: "device", required: true, selector: { device: { filter: { integration: DOMAIN } } } },
          { name: "name", selector: { text: {} } },
          {
            name: "layout",
            selector: {
              select: {
                mode: "dropdown",
                options: [
                  { value: "full", label: "Full controls" },
                  { value: "compact", label: "Compact status" },
                ],
              },
            },
          },
        ],
        computeLabel: (s) =>
          ({
            device: "SmartGoggles",
            name: "Card title",
            layout: "Layout",
          })[s.name],
        computeHelper: (s) =>
          ({
            name: "Leave blank to use the device name.",
            layout: "Compact hides the mode, heat and vibration pickers.",
          })[s.name],
        assertConfig: (c) => {
          if (!c.device) throw new Error("Pick your SmartGoggles.");
        },
      };
    }

    static getStubConfig(hass) {
      return {
        type: `custom:${TAG}`,
        device: gogglesDevices(hass)[0] || "",
        layout: "full",
      };
    }

    constructor() {
      super();
      this.attachShadow({ mode: "open" });
      this._config = {};
      this._hass = null;
      this._busy = ""; // The start or refresh that is still running, if any.
      this._stopping = false; // Kept apart: nothing else may ever block Stop.
      this._note = "";
      this._noteTimer = null;
      this._parts = {};
      this._entsRef = null;
      this._partsDev = null;
      this._html = "";
      this.shadowRoot.innerHTML = `<style>${STYLE}</style><div id="root"></div>`;
      this._root = this.shadowRoot.getElementById("root");
      // One listener for the life of the card, so a re-render between press and
      // release never loses a tap.
      this.shadowRoot.addEventListener("click", (ev) => this._onClick(ev));
      // Hold repaints while a finger or mouse button is down, so a tap that starts
      // during a live update still lands on the same button.
      this._held = false;
      this._pending = null;
      this.shadowRoot.addEventListener("pointerdown", () => {
        this._held = true;
      });
      const release = () => {
        this._held = false;
        if (this._pending !== null) {
          const html = this._pending;
          this._pending = null;
          setTimeout(() => this._paint(html), 0);
        }
      };
      this.shadowRoot.addEventListener("pointerup", release);
      this.shadowRoot.addEventListener("pointercancel", release);
      // A mouse press that starts inside the card can end outside it, so also
      // release on the window while the card is attached.
      this._release = release;
    }

    connectedCallback() {
      window.addEventListener("pointerup", this._release);
      window.addEventListener("pointercancel", this._release);
    }

    disconnectedCallback() {
      window.removeEventListener("pointerup", this._release);
      window.removeEventListener("pointercancel", this._release);
      this._release();
    }

    _onClick(ev) {
      const el = ev.target && ev.target.closest ? ev.target.closest("button") : null;
      if (!el || el.disabled) return;
      const p = this._parts;
      if (el.dataset.more) {
        this._moreInfo(p[el.dataset.more]);
        return;
      }
      if (el.dataset.opt) {
        const group = el.closest("[data-select]");
        if (group) this._select(p[group.dataset.select], el.dataset.opt);
        return;
      }
      const act = el.dataset.act;
      if (act === "start") this._press("start", `${el.dataset.title || "Session"} started.`);
      else if (act === "stop") this._press("stop", "Session stopped.");
      else if (act === "refresh") this._press("refresh", "Synced.");
    }

    _refreshParts() {
      const hass = this._hass;
      if (!hass) return;
      if (hass.entities !== this._entsRef || this._config.device !== this._partsDev) {
        this._entsRef = hass.entities;
        this._partsDev = this._config.device;
        this._parts = findParts(hass, this._config.device);
      }
    }

    setConfig(config) {
      if (!config || !config.device) throw new Error("Pick your SmartGoggles.");
      this._config = config;
      this._partsDev = null;
      this._refreshParts();
      this._render();
    }

    set hass(hass) {
      this._hass = hass;
      this._refreshParts();
      this._render();
    }

    getCardSize() {
      return this._config.layout === "compact" ? 4 : 8;
    }

    getGridOptions() {
      return this._config.layout === "compact"
        ? { columns: 6, rows: "auto", min_columns: 6 }
        : { columns: 12, rows: "auto", min_columns: 6 };
    }

    _setNote(msg, ms = 12000) {
      this._note = msg;
      clearTimeout(this._noteTimer);
      if (msg && ms > 0) {
        this._noteTimer = setTimeout(() => {
          this._note = "";
          this._render();
        }, ms);
      }
      this._render();
    }

    _moreInfo(eid) {
      if (!eid) return;
      const ev = new Event("hass-more-info", { bubbles: true, composed: true });
      ev.detail = { entityId: eid };
      this.dispatchEvent(ev);
    }

    async _select(eid, option) {
      if (!eid || !this._hass) return;
      try {
        await this._hass.callService("select", "select_option", { entity_id: eid, option });
      } catch (err) {
        this._setNote((err && err.message) || "Could not update setting.");
      }
    }

    async _press(key, okMsg) {
      const eid = this._parts[key];
      const stop = key === "stop";
      if (!this._hass || (stop ? this._stopping : this._busy || this._stopping)) return;
      const stObj = eid ? this._hass.states[eid] : null;
      if (!stObj || stObj.state === "unavailable") {
        this._setNote(
          stop
            ? "Stop is not available in Home Assistant right now. Press the power button on the goggles."
            : "SmartGoggles is not loaded in Home Assistant right now. Check it under Settings, Devices and services."
        );
        return;
      }
      if (stop) this._stopping = true;
      else this._busy = key;
      this._setNote("", 0);
      try {
        await this._hass.callService("button", "press", { entity_id: eid });
        if (okMsg) this._setNote(okMsg, 5000);
      } catch (err) {
        const fallback = stop
          ? "Could not confirm the stop. Press the power button on the goggles."
          : "Turn the goggles on with their power button, then try again.";
        // A stop that failed stays on screen until the next action.
        this._setNote((err && err.message) || fallback, stop ? 0 : 12000);
      } finally {
        if (stop) this._stopping = false;
        else this._busy = "";
        this._render();
      }
    }

    _render() {
      if (!this.shadowRoot || !this._hass) return;
      const p = this._parts;
      const dev = (this._hass.devices || {})[this._config.device];
      if (!p.start && !p.in_range) {
        this._paint(`
          <ha-card class="asleep">
            <div class="missing" role="alert">
              <ha-icon icon="mdi:alert-outline"></ha-icon>
              <span>SmartGoggles device not found. Edit this card and pick your SmartGoggles again.</span>
            </div>
          </ha-card>`);
        return;
      }
      const title = this._config.name || (dev && (dev.name_by_user || dev.name)) || "SmartGoggles";
      const st = (k) => (p[k] ? this._hass.states[p[k]] : null);

      const runState = st("running")?.state;
      const running = runState === "on";
      // Only "off" is a report from the mask that it is idle. Anything else may be running.
      const unsure = !running && runState !== "off";
      const lost = unsure && st("running")?.attributes?.last_known === "running";
      const inRange = st("in_range")?.state === "on";
      const charging = st("charging")?.state === "on";
      const batRaw = st("battery")?.state;
      const hasBat = !BAD.has(batRaw);
      const hrRaw = st("heart_rate")?.state;
      const hasHr = !BAD.has(hrRaw);
      const elapsedRaw = st("elapsed")?.state;
      const durRaw = Number(st("duration")?.state);
      const durMin = Number.isFinite(durRaw) && durRaw > 0 ? Math.round(durRaw) : 15;
      const usable = (k) => !!st(k) && st(k).state !== "unavailable";
      const val = (k, fb) => (BAD.has(st(k)?.state) ? fb : st(k).state);
      const scanner = st("scanner");
      const room = scanner?.attributes?.room || "";
      const seenAgo = ago(st("last_seen")?.state);

      const curMode = val("mode", "sleep");
      const curHeat = val("heat", "low");
      const curVib = val("vibration", "wave");
      const compact = this._config.layout === "compact";

      const cardCls = running ? "running" : charging ? "charging" : inRange ? "awake" : "asleep";
      const modeTitle = (MODES.find((m) => m[0] === curMode) || [0, "Session"])[1];

      let statusHtml = "";
      if (lost) {
        statusHtml = `Lost contact, last known <span class="em">running</span>${seenAgo ? ` &middot; seen ${esc(seenAgo)}` : ""}`;
      } else if (running) {
        const where = room ? ` in <span class="em">${esc(room)}</span>` : "";
        const timeTxt = BAD.has(elapsedRaw) ? "" : ` &middot; ${esc(fmtTime(elapsedRaw))}`;
        // The mask does not report a length, so this is never shown as the end of the elapsed time.
        const minutes = Number(st("running").attributes?.sent_minutes);
        const sentTxt = Number.isFinite(minutes) && minutes > 0 ? ` &middot; ${minutes} min sent` : "";
        statusHtml = `<span class="em">${esc(modeTitle)}</span> running${where}${timeTxt}${sentTxt}`;
      } else if (charging) {
        statusHtml = `<span class="em">Charging</span>${room ? ` in <span class="em">${esc(room)}</span>` : ""}`;
      } else if (inRange && unsure) {
        statusHtml = "In range, treatment state unknown";
      } else if (inRange) {
        statusHtml = room ? `Awake and ready in <span class="em">${esc(room)}</span>` : "Awake and ready";
      } else {
        const tail = seenAgo ? ` &middot; seen ${esc(seenAgo)}` : "";
        const loc = room ? ` in <span class="em">${esc(room)}</span>` : "";
        statusHtml = `Out of range or off${loc}${tail}`;
      }

      const batLow = hasBat && Number(batRaw) <= 20 && !charging;
      const chips = [];
      if (hasBat) {
        chips.push(
          `<button class="chip ${charging || batLow ? "warn" : ""}" data-more="battery" aria-label="Battery ${esc(batRaw)} percent">` +
            `<ha-icon icon="${batIcon(batRaw, charging)}"></ha-icon>` +
            `<span>${esc(batRaw)}%${charging ? " charging" : ""}</span>` +
          `</button>`
        );
      } else {
        chips.push(
          `<button class="chip" data-act="refresh" aria-label="Sync battery">` +
            `<ha-icon icon="mdi:bluetooth-connect"></ha-icon>` +
            `<span>Wake mask once to read battery</span>` +
          `</button>`
        );
      }

      if (hasHr) {
        chips.push(
          `<button class="chip live" data-more="heart_rate" aria-label="Heart rate ${esc(hrRaw)} bpm">` +
            `<ha-icon icon="mdi:heart-pulse"></ha-icon><span>${esc(hrRaw)} bpm</span>` +
          `</button>`
        );
      }
      if (running) {
        const ch = st("chamber");
        if (ch && !BAD.has(ch.state) && ch.state !== "released") {
          const n = ch.attributes?.active_chamber || "";
          chips.push(
            `<button class="chip live" data-more="chamber">` +
              `<ha-icon icon="mdi:airbag"></ha-icon><span>Chamber ${esc(n)} ${esc(ch.state)}</span>` +
            `</button>`
          );
        }
      }

      const controlsHtml = compact
        ? ""
        : `
        <div class="controls">
          <div class="row">
            <span class="row-label" id="lbl-mode">Mode</span>
            <div class="seg" data-select="mode" role="group" aria-labelledby="lbl-mode">
              ${MODES.map(([k, lbl, ic]) => `<button class="pill" data-opt="${k}" data-fk="mode-${k}" aria-pressed="${curMode === k}" ${usable("mode") ? "" : "disabled"}><ha-icon icon="${ic}"></ha-icon><span>${lbl}</span></button>`).join("")}
            </div>
          </div>
          <div class="row">
            <span class="row-label" id="lbl-heat">Heat</span>
            <div class="seg" data-select="heat" role="group" aria-labelledby="lbl-heat">
              ${HEATS.map(([k, lbl]) => `<button class="pill" data-opt="${k}" data-fk="heat-${k}" aria-pressed="${curHeat === k}" ${usable("heat") ? "" : "disabled"}>${lbl}</button>`).join("")}
            </div>
          </div>
          <div class="row">
            <span class="row-label" id="lbl-vibration">Vibration</span>
            <div class="seg" data-select="vibration" role="group" aria-labelledby="lbl-vibration">
              ${VIBS.map(([k, lbl]) => `<button class="pill" data-opt="${k}" data-fk="vib-${k}" aria-pressed="${curVib === k}" ${usable("vibration") ? "" : "disabled"}>${lbl}</button>`).join("")}
            </div>
          </div>
        </div>
      `;

      const defaultSleepHint = this._note
        ? this._note
        : lost
          ? "A treatment may still be running. To stop it, press Stop or the power button on the goggles."
          : !inRange && !running
            ? "Turn the goggles on with their power button (or plug into USB-C) and Home Assistant connects automatically."
            : "";

      this._paint(`
        <ha-card class="${cardCls}">
          <div class="head">
            <div class="icon">
              <ha-icon icon="${running ? "mdi:meditation" : "mdi:safety-goggles"}"></ha-icon>
            </div>
            <div class="titles">
              <div class="name">${esc(title)}</div>
              <div class="status">${statusHtml}</div>
            </div>
          </div>

          <div class="chips">${chips.join("")}</div>

          ${controlsHtml}

          <div class="actions">
            <button class="cta ${inRange || running ? "primary" : ""}" data-act="start" data-fk="start" data-title="${esc(modeTitle)}" aria-busy="${!!this._busy}" ${this._busy || this._stopping || !usable("start") ? "disabled" : ""}>
              <ha-icon icon="${running ? "mdi:check" : "mdi:play"}"></ha-icon>
              <span>${this._busy ? "Connecting..." : running ? `Apply (${durMin} min)` : `Start ${modeTitle} (${durMin} min)`}</span>
            </button>
            ${
              running || unsure || this._busy === "start" || this._stopping
                ? `<button class="cta stop" data-act="stop" data-fk="stop" ${this._stopping ? "disabled" : ""}><ha-icon icon="mdi:stop"></ha-icon><span>${this._stopping ? "Stopping..." : "Stop"}</span></button>`
                : ""
            }
            ${
              running
                ? ""
                : `<button class="cta" data-act="refresh" data-fk="refresh" style="flex:0 0 auto" aria-label="Sync status" ${this._busy || this._stopping || !usable("refresh") ? "disabled" : ""}><ha-icon icon="mdi:sync"></ha-icon></button>`
            }
          </div>

          ${
            defaultSleepHint
              ? `<div class="note" role="status"><ha-icon icon="mdi:information-outline"></ha-icon><span>${esc(defaultSleepHint)}</span></div>`
              : ""
          }
        </ha-card>
      `);
    }

    _paint(html) {
      // Repaint only when this card's own output changed, and keep keyboard focus.
      if (this._held) {
        this._pending = html;
        return;
      }
      if (html === this._html) return;
      this._html = html;
      const fk = this.shadowRoot.activeElement?.dataset?.fk;
      this._root.innerHTML = html;
      if (fk) this._root.querySelector(`[data-fk="${fk}"]`)?.focus();
    }
  }

  if (!customElements.get(TAG)) {
    customElements.define(TAG, TherabodyGogglesCard);
  }
  window.customCards = window.customCards || [];
  if (!window.customCards.some((c) => c.type === TAG)) {
    window.customCards.push({
      type: TAG,
      name: "SmartGoggles",
      description: "Control mode, heat and vibration and view battery and heart rate for Therabody SmartGoggles.",
      preview: true,
    });
  }
})();
