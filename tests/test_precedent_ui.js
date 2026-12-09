"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

// Exercise the actual calibration renderer without network requests or wallet state.
class Element {
  constructor(value = "") { this.value = value; this.children = []; this.listeners = {}; }
  set value(value) { this.selectedValue = String(value); }
  get value() { return this.selectedValue; }
  get options() { return this.children; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) {
    this.children = children;
    if (children[0]?.isOption) this.value = children[0].value;
  }
  setAttribute() {}
  addEventListener(name, callback) { this.listeners[name] = callback; }
}
const elements = new Map();
const byId = (id) => {
  if (!elements.has(id)) elements.set(id, new Element());
  return elements.get(id);
};
const source = fs.readFileSync(require("node:path").join(__dirname, "../web/precedents.js"), "utf8");
const context = vm.createContext({
  byId, Date, Number, Math, Set,
  numbers: new Intl.NumberFormat("en-US", {maximumFractionDigits: 1}),
  signed: new Intl.NumberFormat("en-US", {maximumFractionDigits: 1, signDisplay: "exceptZero"}),
  calibrationHorizon: byId("precedent-calibration-horizon"),
  Option: class extends Element { constructor(label, value) { super(value); this.textContent = label; this.isOption = true; } },
  el(tag, text) { const element = new Element(); element.textContent = text; return element; },
  horizonLabel: (seconds) => `H−${seconds / 3600}`,
});
vm.runInContext(source.slice(source.indexOf("function calibrationBands("), source.indexOf("function syncScope(")), context);
const run = (script) => vm.runInContext(script, context);
context.report = {
  target: {context: {state: "open", prices: {yes: .62, no: .38}, scheduled_end: Date.now() / 1000 + 4000}},
  horizons: [{seconds: 3600, count: 3}, {seconds: 86400, count: 1}],
  cases: [
    {event: "a", outcome: 1, prices: {3600: {price: .6}, 86400: {price: .2}}},
    {event: "a", outcome: 0, prices: {3600: {price: .7}}},
    {event: "b", outcome: 1, prices: {3600: {price: .8}}},
    {event: "c", outcome: 0, prices: {3600: {missing: "No price"}}},
  ],
};
run("setupCalibration(true)");
assert.equal(byId("precedent-calibration-band").value, "60");
assert.equal(byId("precedent-calibration-horizon").value, "3600");
const answer = () => byId("precedent-calibration-answer").children.map((child) => child.textContent).join(" ");
assert.match(answer(), /Yes won 1 of 2 markets \(50%\)/);
assert.match(answer(), /65%/);
assert.match(answer(), /2 markets across 1 events/);
assert.match(answer(), /3\/4 markets have a quote/);
assert.match(answer(), /Very small sample/);
// Boundary .8 belongs to the 80% band; for No, 1-.8 belongs to 20%, despite floating point.
assert.equal(run('calibrationBands(report.cases, 3600, "yes")[4].count'), 1);
assert.equal(run('calibrationBands(report.cases, 3600, "no")[1].count'), 2);
byId("precedent-calibration-side").value = "no";
byId("precedent-calibration-band").value = "20";
run("renderCalibration()");
assert.match(answer(), /No won 1 of 2 markets \(50%\)/);
byId("precedent-calibration-horizon").value = "86400";
run("renderCalibration()");
assert.match(answer(), /No comparable prices/);
assert.doesNotMatch(answer(), /won/);
// Other probability buttons update the main answer and one-sided samples stay explicit.
byId("precedent-bands").children[4].listeners.click();
assert.match(answer(), /No won 0 of 1 markets \(0%\)/);
assert.match(answer(), /Only one final outcome/);
run("setupCalibration(false)");
assert.equal(byId("precedent-calibration-side").value, "no");
assert.equal(byId("precedent-calibration-band").value, "80");
assert.equal(byId("precedent-calibration-horizon").value, "86400");
// Both terminal prices are retained, each market counted exactly once.
context.report.cases = [0, .2, .4, .6, .8, 1].map((price) => ({event: "x", outcome: 1, prices: {3600: {price}}}));
for (const side of ["yes", "no"]) {
  assert.equal(run(`calibrationBands(report.cases, 3600, "${side}").reduce((n, band) => n + band.count, 0)`), 6);
}
context.report.horizons = [];
run("setupCalibration(false)");
assert.match(answer(), /No historical horizons/);
console.log("Calibration UI checks passed");
