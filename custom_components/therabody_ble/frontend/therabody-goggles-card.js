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
  color: var(--sg-accent);
}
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
  color: var(--sg-accent);
  background: color-mix(in srgb, var(--sg-accent) 16%, transparent);
}
.cta.primary {
  color: var(--sg-accent);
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
      this._busy = false;
      this._note = "";
      this._noteTimer = null;
    }

    setConfig(config) {
      if (!config || !config.device) throw new Error("Pick your SmartGoggles.");
      this._config = config;
      this._render();
    }

    set hass(hass) {
      this._hass = hass;
      this._render();
    }

    getCardSize() {
      return this._config.layout === "compact" ? 2 : 4;
    }

    getGridOptions() {
      return this._config.layout === "compact"
        ? { columns: 6, rows: 2, min_columns: 6, min_rows: 2 }
        : { columns: 12, rows: 4, min_columns: 6, min_rows: 3 };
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

    async _press(eid, okMsg) {
      if (!eid || !this._hass || this._busy) return;
      this._busy = true;
      this._setNote("", 0);
      try {
        await this._hass.callService("button", "press", { entity_id: eid });
        if (okMsg) this._setNote(okMsg, 5000);
      } catch (err) {
        this._setNote(
          (err && err.message) ||
            "Hold the power button on the goggles for 2 seconds to wake Bluetooth, then try again."
        );
      } finally {
        this._busy = false;
        this._render();
      }
    }

    _render() {
      if (!this.shadowRoot || !this._hass) return;
      const p = findParts(this._hass, this._config.device);
      const dev = (this._hass.devices || {})[this._config.device];
      const title = this._config.name || (dev && (dev.name_by_user || dev.name)) || "SmartGoggles";
      const st = (k) => (p[k] ? this._hass.states[p[k]] : null);

      const running = st("running")?.state === "on";
      const inRange = st("in_range")?.state === "on";
      const charging = st("charging")?.state === "on";
      const batRaw = st("battery")?.state;
      const hasBat = !BAD.has(batRaw);
      const hrRaw = st("heart_rate")?.state;
      const hasHr = !BAD.has(hrRaw);
      const elapsedRaw = st("elapsed")?.state;
      const durMin = Math.round(Number(st("duration")?.state || 15));
      const scanner = st("scanner");
      const room = scanner?.attributes?.room || "";
      const seenAgo = ago(st("last_seen")?.state);

      const curMode = st("mode")?.state || "sleep";
      const curHeat = st("heat")?.state || "low";
      const curVib = st("vibration")?.state || "wave";
      const compact = this._config.layout === "compact";

      const cardCls = running ? "running" : charging ? "charging" : inRange ? "awake" : "asleep";
      const modeTitle = (MODES.find((m) => m[0] === curMode) || [0, "Session"])[1];

      let statusHtml = "";
      if (running) {
        const where = room ? ` in <span class="em">${esc(room)}</span>` : "";
        statusHtml = `<span class="em">${esc(modeTitle)}</span> running${where} &middot; ${esc(fmtTime(elapsedRaw))} / ${durMin}:00`;
      } else if (charging) {
        statusHtml = `<span class="em">Charging</span>${room ? ` in <span class="em">${esc(room)}</span>` : ""}`;
      } else if (inRange) {
        statusHtml = room ? `Awake and ready in <span class="em">${esc(room)}</span>` : "Awake and ready";
      } else {
        const tail = seenAgo ? ` &middot; seen ${esc(seenAgo)}` : "";
        const loc = room ? ` in <span class="em">${esc(room)}</span>` : "";
        statusHtml = `Powered off${loc}${tail}`;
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
            <span class="row-label">Mode</span>
            <div class="seg" data-select="mode">
              ${MODES.map(([k, lbl, ic]) => `<button class="pill" data-opt="${k}" aria-pressed="${curMode === k}"><ha-icon icon="${ic}"></ha-icon><span>${lbl}</span></button>`).join("")}
            </div>
          </div>
          <div class="row">
            <span class="row-label">Heat</span>
            <div class="seg" data-select="heat">
              ${HEATS.map(([k, lbl]) => `<button class="pill" data-opt="${k}" aria-pressed="${curHeat === k}">${lbl}</button>`).join("")}
            </div>
          </div>
          <div class="row">
            <span class="row-label">Vibration</span>
            <div class="seg" data-select="vibration">
              ${VIBS.map(([k, lbl]) => `<button class="pill" data-opt="${k}" aria-pressed="${curVib === k}">${lbl}</button>`).join("")}
            </div>
          </div>
        </div>
      `;

      const defaultSleepHint =
        !inRange && !running && !this._note
          ? "Press the power button on the goggles for 2 seconds (or plug into USB-C) and Home Assistant connects automatically."
          : this._note;

      this.shadowRoot.innerHTML = `
        <style>${STYLE}</style>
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
            <button class="cta ${inRange || running ? "primary" : ""}" data-act="start" ${this._busy ? "disabled" : ""}>
              <ha-icon icon="${running ? "mdi:check" : "mdi:play"}"></ha-icon>
              <span>${this._busy ? "Connecting..." : running ? `Apply (${durMin} min)` : `Start ${modeTitle} (${durMin} min)`}</span>
            </button>
            ${
              running
                ? `<button class="cta stop" data-act="stop" ${this._busy ? "disabled" : ""}><ha-icon icon="mdi:stop"></ha-icon><span>Stop</span></button>`
                : `<button class="cta" data-act="refresh" style="flex:0 0 auto" aria-label="Sync status" ${this._busy ? "disabled" : ""}><ha-icon icon="mdi:sync"></ha-icon></button>`
            }
          </div>

          ${
            defaultSleepHint
              ? `<div class="note" role="status"><ha-icon icon="mdi:information-outline"></ha-icon><span>${esc(defaultSleepHint)}</span></div>`
              : ""
          }
        </ha-card>
      `;

      for (const el of this.shadowRoot.querySelectorAll("[data-more]")) {
        el.addEventListener("click", () => this._moreInfo(p[el.dataset.more]));
      }
      for (const group of this.shadowRoot.querySelectorAll("[data-select]")) {
        const key = group.dataset.select;
        for (const pill of group.querySelectorAll("[data-opt]")) {
          pill.addEventListener("click", () => this._select(p[key], pill.dataset.opt));
        }
      }
      this.shadowRoot.querySelector('[data-act="start"]')?.addEventListener("click", () =>
        this._press(p.start, `${modeTitle} started.`)
      );
      this.shadowRoot.querySelector('[data-act="stop"]')?.addEventListener("click", () =>
        this._press(p.stop, "Session stopped.")
      );
      for (const btn of this.shadowRoot.querySelectorAll('[data-act="refresh"]')) {
        btn.addEventListener("click", () => this._press(p.refresh, "Synced."));
      }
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
