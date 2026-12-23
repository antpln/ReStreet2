// Keyboard, screen reader and failure paths of the page, with a stand-in for the Tauri command bridge.
const assert = require("node:assert/strict");
const { test } = require("node:test");
const { pathToFileURL } = require("node:url");
const { join } = require("node:path");
const { chromium } = require("playwright-core");

// Each command answers with its entry in `replies`: a value, or a function of its arguments (which may throw).
function installBridge(installed) {
  window.calls = [];
  const mods = [{ folder: "city", name: "City Kit", enabled: true }, { folder: "harbour", name: "Harbour", enabled: true }];
  const later = () => new Promise(resolve => { window.finish = resolve; });
  window.replies = {
    app_info: { launcher_version: "test", host: { device: "PC" }, settings: { setup_done: installed } },
    system_check: { ok: true, items: [] },
    rebuild_needed: {},
    check_update: null,
    known_mods: [],
    list_mods: () => ({ ok: true, result: { mods } }),
    toggle_mod: ({ folder, enabled }) => { mods.find(m => m.folder === folder).enabled = enabled; return { ok: true }; },
    run_setup: later, run_build: later, play: later,
    cancel: () => { window.finish({ ok: false, cancelled: true }); return true; },
    copy_diagnostics: "",
    watch_controllers: ({ onEvent }) => { window.pad = (keys = {}) => onEvent.onmessage({ connected: true, source: "direct", ...keys }); },
  };
  window.__TAURI__ = { core: { Channel: class {}, async invoke(cmd, args) {
    window.calls.push(cmd);
    if (!(cmd in window.replies)) throw Error(cmd);
    const reply = window.replies[cmd];
    // The real bridge never answers in the same frame.
    await new Promise(resolve => setTimeout(resolve, 30));
    return typeof reply === "function" ? reply(args) : reply;
  } } };
}

let browser;
test.before(async () => {
  browser = await chromium.launch(process.env.CHROME_BIN ? { executablePath: process.env.CHROME_BIN } : { channel: "chrome" });
});
test.after(() => browser.close());

async function open(t, { installed = true, prepare, wait = "#screen-home", ...options } = {}) {
  const page = await browser.newPage({ viewport: { width: 720, height: 540 }, ...options });
  page.setDefaultTimeout(4000);
  const errors = [];
  page.on("pageerror", e => errors.push(String(e)));
  t.after(async () => { await page.close(); assert.deepEqual(errors, []); });
  await page.addInitScript(installBridge, installed);
  if (prepare) await page.addInitScript(prepare);
  await page.goto(pathToFileURL(join(__dirname, "../ui/index.html")).href);
  await page.waitForSelector(wait);
  if (wait === "#screen-home") await page.waitForFunction(() => !state.busy);
  return page;
}

const focused = (page, selector) => page.waitForFunction(s => document.activeElement?.matches(s), selector);
const calls = (page, cmd) => page.evaluate(c => window.calls.filter(x => x === c).length, cmd);
async function picture(page, name) {
  if (process.env.RESTREET_UI_REVIEW) await page.screenshot({ path: join(process.env.RESTREET_UI_REVIEW, name + ".png"), animations: "disabled" });
}

test("the keyboard keeps its place when a mod is switched and when the game closes", async t => {
  const page = await open(t);
  await page.focus('input[data-folder="harbour"]');
  await page.keyboard.press("Space");
  await page.waitForFunction(() => !state.busy && document.querySelector("#mod-count").textContent.startsWith("1 of 2"));
  await focused(page, 'input[data-folder="harbour"]');
  await page.focus("#play");
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => window.finish);
  await page.evaluate(() => finish({ ok: true }));
  await page.waitForFunction(() => !state.busy);
  await focused(page, "#play");
});

test("the crash message holds the keyboard, shows its own feedback and returns to Play", async t => {
  const page = await open(t);
  await page.focus("#play");
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => window.finish);
  await page.evaluate(() => finish({ ok: false, tail: ["line"], error: { text: "First line\nSecond " + "x".repeat(200) } }));
  await page.waitForSelector("#crash");
  await focused(page, "#crash-close");
  for (let i = 0; i < 8; i++) {
    await page.keyboard.press("Tab");
    assert(await page.evaluate(() => document.activeElement === document.body || !!document.activeElement.closest("#crash")), "Tab left the crash message");
  }
  await page.click("#crash-copy");
  await page.waitForSelector("#toast");
  await picture(page, "crash");
  assert(await page.evaluate(() => {
    const r = document.querySelector("#toast").getBoundingClientRect();
    return document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)?.id === "toast";
  }), "the crash message covers its feedback");
  assert(await page.evaluate(() => { const b = document.querySelector(".modal-box"); return b.scrollWidth <= b.clientWidth; }));
  await page.keyboard.press("Escape");
  await page.waitForSelector("#crash", { state: "hidden" });
  await focused(page, "#play");
});

test("setup moves the keyboard to each new screen and to Resume", async t => {
  const page = await open(t, { installed: false });
  await page.fill("#disc-path", "/Games/street.iso");
  await page.keyboard.press("Enter");
  await focused(page, "#setup-title");
  await page.waitForFunction(() => window.finish);
  await page.focus("#setup-quit");
  await page.keyboard.press("Enter");
  await page.waitForSelector("#setup-resume");
  await focused(page, "#setup-resume");
  await page.keyboard.press("Enter");
  await focused(page, "#setup-title");
});

test("a failed game update can be left for repair and rollback", async t => {
  const page = await open(t, { wait: "#screen-setup", prepare: () => { replies.rebuild_needed = { needed: true }; } });
  await page.waitForFunction(() => window.finish);
  await page.evaluate(() => finish({ ok: false, error: { text: "Compiler failed" } }));
  await page.waitForSelector("#setup-error");
  await page.click("#setup-other-disc");
  await page.waitForSelector("#screen-home #versions");
  await page.waitForFunction(() => !state.busy);
  await page.click("#home-recheck");
  await page.waitForSelector("#screen-check");
  await page.evaluate(() => { window.finish = null; });
  await page.dblclick("#check-continue");
  await page.waitForFunction(() => window.finish);
  await page.waitForTimeout(100);
  assert.equal(await calls(page, "run_build"), 2);
});

test("double clicks start one job", async t => {
  const page = await open(t, { wait: "#check-list button", prepare: () => {
    replies.system_check = { ok: false, items: [{ id: "x", ok: false, label: "Something", fix: "unknown" }] };
    replies.rebuild_needed = { needed: true };
  } });
  await page.evaluate(() => { replies.system_check = { ok: true, items: [] }; });
  await page.dblclick("#check-again");
  await page.waitForSelector("#screen-setup");
  await page.waitForTimeout(150);
  assert.equal(await calls(page, "run_build"), 1);
  await page.evaluate(() => finish({ ok: false, error: { text: "Stopped" } }));
  await page.waitForSelector("#setup-resume");
  await page.dblclick("#setup-resume");
  await page.waitForTimeout(150);
  assert.equal(await calls(page, "run_build"), 2);
  assert.equal(await calls(page, "cancel"), 0);
});

test("the system check shows feedback and forgets an old installer error", async t => {
  const page = await open(t, { wait: "#check-list button", prepare: () => {
    replies.system_check = { ok: false, items: [
      { id: "compiler", ok: false, label: "Compiler", fix: "xcode-select" },
      { id: "other", ok: false, label: "/Users/player/" + "long".repeat(60), fix: "unknown" }] };
    replies.install_compiler = () => { throw "Could not open the installer"; };
  } });
  assert(await page.evaluate(() => { const m = document.querySelector("main"); return m.scrollWidth <= m.clientWidth; }), "a long check name scrolls sideways");
  await page.getByRole("button", { name: "Copy diagnostics" }).click();
  await page.waitForSelector("#toast");
  await page.getByRole("button", { name: "Install", exact: true }).click();
  await page.getByText("Could not open the installer").waitFor();
  await picture(page, "check");
  assert.equal(await page.textContent('[data-id="compiler"] .state'), "Not installed yet");
  await page.click("#check-again");
  await page.waitForSelector("#check-wait", { state: "hidden" });
});

test("a finished installer does not pull the player out of a running job", async t => {
  const page = await open(t, { wait: "#check-list button", prepare: () => {
    replies.system_check = { ok: false, items: [{ id: "compiler", ok: false, label: "Compiler", fix: "xcode-select" }] };
    replies.install_compiler = () => new Promise(resolve => { window.installedCompiler = resolve; });
  } });
  await page.getByRole("button", { name: "Install", exact: true }).click();
  await page.waitForFunction(() => window.installedCompiler);
  await page.evaluate(() => { replies.system_check = { ok: true, items: [] }; replies.rebuild_needed = { needed: true }; });
  await page.click("#check-again");
  await page.waitForSelector("#screen-setup");
  await page.evaluate(() => { replies.rebuild_needed = {}; installedCompiler(true); });
  await page.waitForTimeout(200);
  assert(await page.isVisible("#screen-setup"));
});

test("unreadable mods explain what to do", async t => {
  const page = await open(t, { prepare: () => {
    replies.list_mods = () => { throw "Permission denied"; };
    replies.known_mods = () => { throw "Bad list"; };
  } });
  assert.match(await page.textContent("#mods-error"), /Permission denied/);
  assert.doesNotMatch(await page.textContent("#play-status"), /highlighted/);
  assert.match(await page.textContent("#mod-add-status"), /Bad list/);
  await page.evaluate(() => { replies.list_mods = { ok: true, result: { mods: [] } }; replies.known_mods = [{ name: "Kit", pinned: true }]; });
  await page.click("#mods-refresh");
  await page.waitForFunction(() => !state.busy && !document.querySelector("#mod-known").disabled);
  assert(await page.isHidden("#mod-add-status"));
});

for (const colorScheme of ["light", "dark"]) {
  test(`long names fit, focus stays visible and text is readable (${colorScheme})`, async t => {
    const page = await open(t, { colorScheme, prepare: () => {
      const name = "LongModName".repeat(20);
      replies.check_update = { newer: true, latest: "9".repeat(150), current: "1" };
      replies.known_mods = [{ name, pinned: true }];
      replies.list_mods = { ok: false, result: { errors: ["/path/" + name], mods: [
        { folder: "a", name, enabled: true, errors: [name], version: name }, { folder: "b", name: "Off", enabled: false },
        ...Array.from({ length: 6 }, (_, i) => ({ folder: "m" + i, name: "Mod " + i, enabled: true, release: { repo: "o/r", manifest: { id: "m" } } }))] } };
    } });
    const wide = await page.evaluate(() => ["body", "main"].filter(s => { const e = document.querySelector(s); return e.scrollWidth > e.clientWidth; }));
    await picture(page, "long-" + colorScheme);
    assert.deepEqual(wide, []);
    // Tab through the page: the launch bar stays at the bottom and must not cover the focused control.
    const covered = [];
    for (let i = 0; i < 60; i++) {
      await page.keyboard.press("Tab");
      const name = await page.evaluate(() => {
        const el = document.activeElement;
        if (el === document.body) return "end";
        const target = el.closest(".switch") || el, bar = document.querySelector(".launch-row");
        if (bar.contains(el)) return "";
        const r = target.getBoundingClientRect(), b = bar.getBoundingClientRect();
        return r.bottom > b.top + 1 && r.top < b.bottom - 1 ? el.id || el.dataset.folder || el.textContent : "";
      });
      if (name === "end") break;
      if (name) covered.push(name);
    }
    assert.deepEqual(covered, []);
    await page.click("#copy-diag");
    await page.waitForSelector("#toast");
    await picture(page, "toast-" + colorScheme);
    const low = await page.evaluate(() => {
      const rgb = c => c.match(/[\d.]+/g).map(Number);
      const light = c => { const [r, g, b] = rgb(c).map(v => (v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
      const ratio = (a, b) => { const [x, y] = [light(a), light(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
      const behind = el => { for (; el; el = el.parentElement) { const c = getComputedStyle(el).backgroundColor; if (rgb(c)[3] !== 0) return c; } return getComputedStyle(document.documentElement).backgroundColor; };
      const found = [];
      for (const el of document.querySelectorAll("#toast, .muted, .mod-name, .mod-errors, button:enabled, summary, .error-box")) {
        if (!el.getClientRects().length || el.closest(".hero")) continue;
        const r = ratio(getComputedStyle(el).color, behind(el));
        if (r < 4.5) found.push(`${el.id || el.className} ${r.toFixed(1)}`);
      }
      for (const span of document.querySelectorAll(".switch span")) {
        const r = ratio(getComputedStyle(span).backgroundColor, getComputedStyle(span, "::after").backgroundColor);
        if (r < 3) found.push(`switch ${span.previousElementSibling.checked} ${r.toFixed(1)}`);
      }
      return [...new Set(found)];
    });
    assert.deepEqual(low, []);
  });
}

test("reduced motion stops the endless animations", async t => {
  const page = await open(t, { installed: false, reducedMotion: "reduce" });
  await page.fill("#disc-path", "/Games/street.iso");
  await page.click("#play");
  await page.waitForSelector("#setup-progress.indeterminate");
  assert.equal(await page.evaluate(() => document.getAnimations().length), 0);
});

test("the controller reaches every control on the home screen", async t => {
  const page = await open(t, { prepare: () => {
    replies.check_update = { newer: true, latest: "2", current: "1" };
    replies.known_mods = [{ name: "Kit", pinned: true }];
  } });
  await page.evaluate(() => pad());
  const seen = await page.evaluate(() => {
    const press = key => { pad({ [key]: true }); pad(); };
    for (let i = 0; i < 40; i++) press("previous");
    const ids = new Set();
    for (let i = 0; i < 40; i++) { ids.add(document.activeElement); press("next"); }
    return [...document.querySelectorAll("button:enabled, select:enabled, input:enabled, summary")]
      .filter(el => (el.closest(".switch") || el).getClientRects().length && (!el.closest("details:not([open])") || el.tagName === "SUMMARY") && !ids.has(el))
      .map(el => el.id || el.textContent);
  });
  assert.deepEqual(seen, []);
});
