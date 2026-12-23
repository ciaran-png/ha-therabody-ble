// Runs the dashboard card without a browser: just enough DOM to render and to press buttons.
// Prints one JSON object that tests/test_card_behaviour.py checks.
import { readFileSync } from "node:fs";

class FakeRoot {
  constructor() {
    this.root = { innerHTML: "", querySelector: () => null };
    this.activeElement = null;
  }
  set innerHTML(_html) {}
  getElementById() {
    return this.root;
  }
  addEventListener() {}
}
globalThis.HTMLElement = class {
  attachShadow() {
    this.shadowRoot = new FakeRoot();
    return this.shadowRoot;
  }
  dispatchEvent() {}
};
globalThis.window = globalThis;
let Card;
globalThis.customElements = { get: () => Card, define: (_tag, cls) => (Card = cls) };
new Function(readFileSync(process.argv[2], "utf8"))();

const KEYS = {
  running: ["binary_sensor", "treatment_running"],
  in_range: ["binary_sensor", "in_bluetooth_range"],
  elapsed: ["sensor", "elapsed_time"],
  duration: ["number", "duration"],
  start: ["button", "start_session"],
  stop: ["button", "stop_session"],
  refresh: ["button", "refresh_status"],
  mode: ["select", "mode"],
  heat: ["select", "heat_level"],
  vibration: ["select", "vibration"],
};

function make(states) {
  const calls = [];
  const hass = { entities: {}, states: {}, devices: {} };
  hass.callService = (domain, service, data) =>
    new Promise((resolve, reject) =>
      calls.push({ id: data.entity_id, service: `${domain}.${service}`, option: data.option, resolve, reject }));
  for (const [key, [domain, translation_key]] of Object.entries(KEYS)) {
    const entity_id = `${domain}.${translation_key}`;
    hass.entities[entity_id] = { entity_id, device_id: "d", platform: "therabody_ble", translation_key };
    const [state, attributes = {}] = [].concat(states[key] ?? "unknown");
    hass.states[entity_id] = { state, attributes };
  }
  const card = new Card();
  card.setConfig({ device: "d" });
  card.hass = hass;
  return { card, calls };
}

const html = (card) => card.shadowRoot.root.innerHTML;
const button = (card, act) => html(card).match(new RegExp(`<button[^>]*data-act="${act}" data-fk[^>]*>`))?.[0];
const look = (card) => ({
  stop: !button(card, "stop") ? "absent" : / disabled/.test(button(card, "stop")) ? "disabled" : "enabled",
  start: / disabled/.test(button(card, "start")) ? "disabled" : "enabled",
  status: html(card).match(/<div class="status">(.*?)<\/div>/s)[1].replace(/<[^>]*>/g, "").replace(/&middot;/g, "|"),
  note: html(card).match(/<div class="note".*?<span>(.*?)<\/span>/s)?.[1] ?? "",
});
// Taps each enabled button of a group through the card's own click handler, or one action.
function tap(card, { select, act }) {
  const group = select ? html(card).match(new RegExp(`data-select="${select}".*?</div>`, "s"))[0] : html(card);
  for (const [tag] of group.matchAll(/<button[^>]*>/g)) {
    const data = Object.fromEntries([...tag.matchAll(/ data-([a-z]+)="([^"]*)"/g)].map((m) => [m[1], m[2]]));
    if (/ disabled/.test(tag) || (act && data.act !== act)) continue;
    const el = { disabled: false, dataset: data };
    el.closest = (what) => (what === "button" ? el : select ? { dataset: { select } } : null);
    card._onClick({ target: el });
    if (act) return;
  }
}
const sent = (calls) => calls.map((c) => [c.service, c.id, c.option].filter(Boolean));
const tick = () => new Promise((resolve) => setTimeout(resolve, 0));

const out = {};
const on = ["on", { session_minutes: 15 }];
out.running = look(make({ running: on, in_range: "on", elapsed: "720", duration: "5" }).card);
out.maskStarted = look(make({ running: "on", in_range: "on", elapsed: "720", duration: "5" }).card);
out.idle = look(make({ running: "off", in_range: "on" }).card);
out.neverRead = look(make({ running: "unknown", in_range: "on" }).card);
out.lost = look(make({ running: ["unknown", { last_known: "running" }], in_range: "off" }).card);

{
  // Start is still connecting; Stop has to work.
  const { card, calls } = make({ running: "off", in_range: "on" });
  card._press("start", "Sleep started.");
  out.startPending = look(card);
  card._press("stop", "Session stopped.");
  out.stopPressed = look(card);
  out.calls = calls.map((c) => c.id);
  calls[0].reject(new Error("cancelled"));
  await tick();
  out.startGone = look(card);
  calls[1].resolve();
  await tick();
  out.stopped = look(card);
}
{
  // The same while a refresh runs in a session.
  const { card } = make({ running: on, in_range: "on" });
  card._press("refresh", "Synced.");
  out.refreshPending = look(card);
}
{
  const { card, calls } = make({ running: on, in_range: "on" });
  card._press("stop", "Session stopped.");
  calls[0].reject(new Error("not confirmed"));
  await tick();
  out.stopFailed = look(card);
}
{
  const { card, calls } = make({ running: "off", in_range: "on", mode: "sleep", heat: "low", vibration: "wave" });
  for (const select of ["mode", "heat", "vibration"]) tap(card, { select });
  out.pills = sent(calls);
}
{
  const { card, calls } = make({ running: on, in_range: "on", mode: "sleep" });
  tap(card, { act: "stop" });
  calls[0].resolve();
  await tick();
  tap(card, { act: "start" });
  out.actions = sent(calls);
}
{
  const gone = Object.fromEntries(Object.keys(KEYS).map((key) => [key, "unavailable"]));
  const { card, calls } = make(gone);
  for (const select of ["mode", "heat", "vibration"]) tap(card, { select });
  out.unavailablePills = sent(calls);
}
console.log(JSON.stringify(out));
process.exit(0);
