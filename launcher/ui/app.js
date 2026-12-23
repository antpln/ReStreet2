// ReStreet launcher page. Plain JS, no bundler: Tauri's global API (app.withGlobalTauri) is window.__TAURI__.
// Every action is a Rust command (src-tauri/src/commands.rs), which runs the `restreet` command and streams
// its events here in the command's own shape: {event: "stage" | "progress" | "log" | "error" | "result" | "done", ...}.
"use strict";

const TAURI = window.__TAURI__;
const invoke = (cmd, args) => TAURI.core.invoke(cmd, args);

const $ = (id) => document.getElementById(id);
const show = (el, on = true) => { (typeof el === "string" ? $(el) : el).hidden = !on; };
const SCREENS = ["start", "check", "setup", "home"];

function screen(name) {
  document.querySelector("main").scrollTop = 0;
  const from = document.activeElement;
  for (const s of SCREENS) show(`screen-${s}`, s === name);
  // The control that led here is gone: continue from the new title, which a screen reader then reads.
  if (from !== document.body && !from.getClientRects().length) $(`screen-${name}`).querySelector("h1")?.focus({ preventScroll: true });
}

// A disabled or replaced control loses the keyboard. Give it back, unless the player has moved on.
function refocus(...targets) {
  const now = document.activeElement;
  if (now !== document.body && now.getClientRects().length && !now.disabled) return;
  targets.find((el) => el?.isConnected && !el.disabled && (el.closest(".switch") || el).getClientRects().length)?.focus({ preventScroll: true });
}

function channel(handler) {
  const c = new TAURI.core.Channel();
  c.onmessage = handler;
  return c;
}

function errorText(outcome, fallback) {
  if (outcome && outcome.error && outcome.error.text) return outcome.error.text;
  const tail = (outcome && outcome.tail) || [];
  if (tail.length) return tail.slice(-4).join("\n");
  return fallback;
}

let toastTimer = null;
function toast(text, failed = false) {
  const t = $("toast");
  t.textContent = text;
  t.classList.toggle("failure", failed);
  show(t);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => show(t, false), failed ? 8000 : 3000);
}

const state = { info: { settings: {} }, busy: false, lastLog: null, modError: false, modCount: 0 };

// What the screens call this computer: "Mac" or "PC" (platform/*.rs, HostInfo.device).
const device = () => (state.info && state.info.host && state.info.host.device) || "computer";

// ------------------------------------------------------------------------------------------------
// Start

function controllerStatus() {
  const select = $("controller-source");
  const mode = state.info.settings.controller_source || "auto";
  const source = state.padSource;
  select.value = mode;
  $("controller-summary").textContent = select.selectedOptions[0].textContent;
  const name = { steam: "Steam Input", direct: "Direct", mixed: "Mixed" }[source];
  $("controller-status").textContent = !name ? "No controller detected."
    : mode === "auto" || mode === source ? "Active input — " + name
    : name + " is available for the launcher only. Connect the selected controller or change the setting before playing.";
}

async function changeControllerSource() {
  const source = $("controller-source").value;
  show("controller-error", false);
  busy(true);
  try {
    await invoke("set_controller_source", { source });
    state.info.settings.controller_source = source;
  } catch (e) {
    $("controller-error").textContent = "Could not save controller input. " + String(e);
    show("controller-error");
  } finally {
    controllerStatus();
    busy(false);
  }
}

async function boot() {
  try {
    state.info = await invoke("app_info");
    if (state.info.host?.os === "Linux") {
      show("controllers");
      controllerStatus();
      $("controller-source").onchange = changeControllerSource;
    }
    $("version-label").textContent = `Launcher ${state.info.launcher_version}`;
    for (const el of document.querySelectorAll(".device")) el.textContent = device();
    STAGE_LABELS.check = STAGE_LABELS.doctor = `Checking this ${device()}`;
  } catch (e) {
    console.error(e);
  }
  checkUpdate();
  await runCheck(true);
}

// ------------------------------------------------------------------------------------------------
// 1. System check

const FIX_LABEL = { "xcode-select": "Install" };

let checking = false;  // until the check has started the next step: a second click would queue the same build again
async function runCheck(auto) {
  if (checking) return;
  checking = true;
  try { await checkSystem(auto); } finally { checking = false; }
}

async function checkSystem(auto) {
  if (!auto) screen("check");
  show("check-wait", false);
  $("check-continue").disabled = true;
  $("check-list").replaceChildren(row({ id: "wait", ok: null, label: `Checking this ${device()}...` }));
  let report;
  try {
    report = await invoke("system_check");
  } catch (e) {
    report = { ok: false, items: [{ id: "restreet", ok: false, label: String(e), fix: null }], notes: [] };
  }
  renderCheck(report);
  if (report.ok && auto) return afterCheck();
  screen("check");
}

function row(item) {
  const li = document.createElement("li");
  li.dataset.id = item.id;
  const dot = document.createElement("span");
  dot.className = "dot " + (item.ok === null ? "wait" : item.ok ? "ok" : "bad");
  const label = document.createElement("span");
  label.className = "label";
  label.textContent = item.label;
  const st = document.createElement("span");
  st.className = "state";
  st.textContent = item.ok === null ? "" : item.ok ? "Ready" : "Missing";
  li.append(dot, label, st);
  if (item.ok === false) {
    if (item.fix && FIX_LABEL[item.fix]) {
      const b = document.createElement("button");
      b.className = "primary small-btn";
      b.textContent = FIX_LABEL[item.fix];
      b.addEventListener("click", () => fix(item, li, b));
      li.append(b);
    } else if (item.fix) {
      // A fix this launcher does not know yet: never ask the player to type it; offer a report instead.
      const b = document.createElement("button");
      b.className = "ghost small-btn";
      b.textContent = "Copy diagnostics";
      b.addEventListener("click", copyDiagnostics);
      li.append(b);
    }
  }
  return li;
}

function renderCheck(report) {
  $("check-list").replaceChildren(...report.items.map(row));
  $("check-continue").disabled = !report.ok;
  const notes = (report.notes || []).filter(Boolean);
  show("check-notes-box", notes.length > 0);
  $("check-notes").textContent = notes.join("\n");
}

async function fix(item, li, button) {
  if (item.fix !== "xcode-select") return;
  button.disabled = true;
  li.querySelector(".dot").className = "dot wait";
  li.querySelector(".state").textContent = "Installing";
  const wait = $("check-wait");
  wait.textContent = "Apple's installer opens in a separate window: click Install there. This can take 10 to 30 minutes; this window waits.";
  show(wait);
  try {
    const ready = await invoke("install_compiler", {
      onEvent: channel((e) => { if (e.event === "log") wait.textContent = e.text; }),
    });
    // "Check again" may have found the compiler and started a job meanwhile.
    if (ready && !$("screen-check").hidden) return await runCheck(true);
    if (!li.isConnected) return;
    wait.textContent = "The installer has not finished. Click Install to try again, or Check again once it is done.";
  } catch (e) {
    if (!li.isConnected) return;
    wait.textContent = `${e}\nClick Install to try again.`;
  }
  show(wait);
  li.querySelector(".dot").className = "dot bad";
  li.querySelector(".state").textContent = "Not installed yet";
  button.disabled = false;
  refocus(button);
}

async function afterCheck() {
  $("check-continue").disabled = true;
  const s = state.info.settings;
  if (s.setup_done) {
    let rebuild = { needed: false };
    try { rebuild = await invoke("rebuild_needed"); } catch (e) { console.error(e); }
    if (rebuild.setup_needed) {  // the extracted disc is gone: setup again with the disc image (a build cannot extract it)
      s.setup_done = false;
      if (!$("disc-path").value) $("disc-path").value = s.disc || "";
      updateStart();
    } else if (rebuild.needed) { runBuild(rebuild); return; }  // not awaited: the check ends here, the build goes on
    goHome();
    return;
  }
  if (!$("disc-path").value) $("disc-path").value = s.disc || "";
  goHome();
}

function discPath() {
  // Windows Explorer's Copy as path includes quotes.
  return $("disc-path").value.trim().replace(/^"(.+)"$/, "$1");
}

function editDisc() {
  screen("home");
  updateStart();
  $("disc-path").focus();
  $("disc-path").select();
}

async function chooseDisc() {
  if (state.busy) return;
  show("disc-error", false);
  busy(true);  // a second click would queue a second file window
  try {
    const path = await invoke("choose_disc");
    if (path) $("disc-path").value = path;
  } catch (e) {
    $("disc-error").textContent = `${e}\nYou can also paste the path of the disc image above.`;
    show("disc-error");
  } finally { busy(false); }
}

function updateStart() {
  const ready = state.info.settings.setup_done;
  const resume = !ready && discPath() && state.info.settings.disc === discPath();
  show("play-clean", ready && !state.modError && state.modCount > 0);
  $("play").disabled = state.busy || (!ready && !discPath());
  $("play").textContent = state.modError ? "Start without mods" : resume ? "Resume & play" : ready ? "Play" : "Start";
  $("play-status").textContent = state.modError ? (state.modCount ? "Fix or disable the highlighted mods, or skip all mods for this session."
    : "The mods could not be checked. Press Check to try again, or start without them.")
    : resume ? "Setup will reuse completed steps and open the game automatically."
    : ready ? "Ready to play."
    : "First start downloads build tools and prepares the game. Allow about 10 minutes and 5 GB of free space.";
}

async function start() {
  if (state.busy || $("screen-home").hidden || !$("crash").hidden || $("pad-picker").open) return;
  if (state.info.settings.setup_done) return play();
  // setup verifies the ISO before extraction. No separate multi-GB check.
  if (discPath()) await startSetup(discPath());
}

function timer(el) {
  const start = Date.now();
  function tick() {
    const seconds = Math.floor((Date.now() - start) / 1000);
    el.textContent = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")} elapsed`;
  }
  tick();
  return setInterval(tick, 1000);
}

// 3. Setup and build

const STAGE_LABELS = {
  check: "Checking this Mac",
  doctor: "Checking this Mac",
  disc: "Reading your disc",
  "check-disc": "Checking your disc",
  check_disc: "Checking your disc",
  fetch_wgpu: "Fetching the graphics library",
  fetch_tools: "Downloading the compiler and libraries",
  extract: "Taking the game's files from your disc",
  files: "Taking the game's files from your disc",
  wgpu: "Fetching the graphics library",
  fetch: "Downloading what the build needs",
  translate: "Translating the game's program",
  recompile: "Translating the game's program",
  edits: "Applying ReStreet's changes",
  tools: "Building the tools",
  compile: "Compiling the game",
  build: "Compiling the game",
  mods: "Preparing mods",
};

function stageLabel(e) {
  if (e.label) return e.label;
  if (STAGE_LABELS[e.name]) return STAGE_LABELS[e.name];
  const n = String(e.name || "Working").replace(/[-_]/g, " ");
  return n.charAt(0).toUpperCase() + n.slice(1);
}

function setProgress(el, done, total) {
  const bar = el.querySelector(".bar");
  if (total && total > 0) {
    el.classList.remove("indeterminate");
    const percent = Math.min(100, Math.floor(100 * done / total));
    bar.style.width = `${percent}%`;
    el.setAttribute("aria-valuenow", percent);
  } else {
    el.classList.add("indeterminate");
    bar.style.width = "";
    el.removeAttribute("aria-valuenow");
  }
}

const job = { kind: "setup", disc: null, stage: null, clock: null, zeroBased: null, logLines: [] };

function resetJobView(kind) {
  job.kind = kind;
  job.stage = null;
  job.clock = timer($("setup-elapsed"));
  state.lastLog = null;
  job.zeroBased = null;
  job.logLines = [];
  $("stage-list").replaceChildren();
  setProgress($("setup-progress"), null, null);
  $("setup-step").textContent = "";
  $("setup-percent").textContent = "";
  $("setup-line").textContent = "";
  $("setup-log").textContent = "";
  for (const id of ["setup-error", "setup-stopped", "setup-resume", "setup-other-disc"]) show(id, false);
  show("setup-quit");
  $("setup-quit").disabled = false;
  if (kind === "build") {
    $("setup-title").textContent = "Updating the game";
    $("setup-sub").textContent = "This version of ReStreet builds the game again from your disc's files. A few minutes.";
  } else {
    $("setup-title").textContent = "Setting up";
    $("setup-sub").textContent = "The game opens automatically. Pause anytime and resume from the last completed step.";
  }
  screen("setup");
}

function onJobEvent(e) {
  switch (e.event) {
    case "stage": {
      job.stage = e.name;
      $("setup-line").textContent = "";
      if (job.zeroBased === null && typeof e.index === "number") job.zeroBased = e.index === 0;
      const list = $("stage-list");
      for (const li of list.children) if (li.classList.contains("active")) { li.classList.remove("active"); li.classList.add("done"); li.removeAttribute("aria-current"); }
      let li = [...list.children].find((x) => x.dataset.name === e.name);
      if (!li) {
        li = document.createElement("li");
        li.dataset.name = e.name;
        li.textContent = stageLabel(e);
        list.append(li);
      }
      li.classList.remove("done");
      li.classList.add(e.skipped ? "done" : "active");
      if (!e.skipped) li.setAttribute("aria-current", "step");
      if (typeof e.index === "number" && e.count) {
        const n = e.index + (job.zeroBased ? 1 : 0);
        $("setup-step").textContent = `Step ${n} of ${e.count} · ${stageLabel(e)}`;
      } else {
        $("setup-step").textContent = stageLabel(e);
      }
      setProgress($("setup-progress"), null, null);
      $("setup-percent").textContent = "";
      break;
    }
    case "progress":
      setProgress($("setup-progress"), e.done, e.total);
      if (e.total) {
        const bytes = ["check_disc", "extract", "fetch_tools", "fetch_wgpu"].includes(job.stage);
        const counts = bytes && e.total >= 1048576 ? `${Math.ceil(e.done / 1048576)} / ${Math.ceil(e.total / 1048576)} MiB` : `${e.done} / ${e.total}`;
        $("setup-percent").textContent = `${counts} · ${Math.floor(100 * e.done / e.total)}%`;
      }
      break;
    case "log":
      if (e.text) {
        if (job.stage === "fetch_tools" || job.stage === "fetch_wgpu") {
          $("setup-line").textContent = e.text;
          setProgress($("setup-progress"));
          $("setup-percent").textContent = "";
        }
        job.logLines.push(e.text);
        if (job.logLines.length > 400) job.logLines.splice(0, job.logLines.length - 400);
        $("setup-log").textContent = job.logLines.join("\n");
      }
      break;
    case "error":
      $("setup-error").textContent = e.text;
      show("setup-error");
      break;
    default:
      break;
  }
}

async function finishJob(out) {
  clearInterval(job.clock);
  show("setup-quit", false);
  state.lastLog = out && out.log_path;
  const active = $("stage-list").querySelector(".active");
  if (out.ok) {
    for (const li of $("stage-list").children) { li.classList.remove("active"); li.classList.add("done"); }
    setProgress($("setup-progress"), 1, 1);
    $("setup-percent").textContent = "100%";
    $("setup-step").textContent = job.kind === "build" ? "Updated." : "Ready to play.";
    if (job.kind === "setup") {
      state.info.settings.setup_done = true;
      state.info.settings.disc = job.disc;
      screen("home");
      show("disc-panel", false);
      if (state.modCount && !state.modError) {
        $("play-status").textContent = "Checking mods against your disc…";
        await loadMods();
        if (state.modError) return;
      }
      return play();
    }
    await goHome();
    return;
  }
  if (!out.cancelled && job.kind === "setup" && ["no_file", "wrong_disc"].includes(out.error?.code)) {
    state.info.settings.disc = null;
    $("disc-error").textContent = errorText(out, "Choose another ISO.");
    show("disc-error");
    return editDisc();
  }
  if (out.cancelled) {
    if (active) active.classList.remove("active");
    show("setup-stopped");
  } else {
    if (active) { active.classList.remove("active"); active.classList.add("failed"); }
    $("setup-error").textContent = errorText(out, "Setup stopped with an error. Show log has the details.");
    show("setup-error");
  }
  // After a failed update, home still offers repair, rollback and diagnostics.
  $("setup-other-disc").textContent = job.kind === "setup" ? "Back to setup" : "Back to home";
  show("setup-other-disc");
  $("setup-resume").textContent = out.cancelled ? "Resume" : "Try again";
  show("setup-resume");
  $("setup-progress").classList.remove("indeterminate");
  refocus($("setup-resume"));
}

async function startSetup(disc) {
  show("disc-error", false);
  job.disc = disc;
  state.info.settings.disc = disc;
  resetJobView("setup");
  let out;
  try {
    out = await invoke("run_setup", { path: job.disc, onEvent: channel(onJobEvent) });
  } catch (e) {
    out = { ok: false, error: { code: "launcher", text: String(e) } };
  }
  await finishJob(out);
}

async function runBuild(info) {
  job.kind = "build";
  resetJobView("build");
  if (info && info.reasons && info.reasons.length) $("setup-line").textContent = `Building again: ${info.reasons.join("; ")}`;
  else if (info && info.bundled) $("setup-line").textContent = `ReStreet ${info.built_with || "?"} -> ${info.bundled}`;
  let out;
  try {
    out = await invoke("run_build", { onEvent: channel(onJobEvent) });
  } catch (e) {
    out = { ok: false, error: { code: "launcher", text: String(e) } };
  }
  await finishJob(out);
}

async function quitJob() {
  $("setup-quit").disabled = true;
  try {
    if (!await invoke("cancel")) $("setup-quit").disabled = false;
  } catch (e) {
    $("setup-error").textContent = String(e);
    show("setup-error");
    $("setup-quit").disabled = false;
  }
}

function resumeJob() {
  $("setup-title").focus({ preventScroll: true });  // same screen, but this button goes away
  if (job.kind === "build") runBuild(null);
  else startSetup(job.disc);
}

// ------------------------------------------------------------------------------------------------
// 4. Home: play (6), mods (7), diagnostics (9)

let opener = null;
function crash(on) {
  // Like a native dialog: the page behind it does not take the keyboard, and Play gets it back.
  for (const el of document.querySelectorAll("header, #update-banner, main")) el.inert = on;
  if (on) opener = document.activeElement;
  show("crash", on);
  if (on) $("crash-close").focus();
  else refocus(opener, $("play"));
}

async function goHome() {
  show("disc-panel", !state.info.settings.setup_done);
  screen("home");
  await Promise.all([loadMods(), loadKnownMods()]);
}

async function play(withoutMods = state.modError) {
  busy(true);
  $("play").textContent = "Starting…";
  $("play-status").textContent = "Starting the game…";
  show("mod-add-status", false);
  const meter = $("play-meter").querySelector(".progress");
  setProgress(meter);
  show("play-meter");
  const clock = timer($("play-detail"));
  let out;
  try {
    out = await invoke("play", { withoutMods, onEvent: channel((e) => {
      if (e.event === "stage") {
        const playing = e.name === "game";
        $("play-status").textContent = stageLabel(e);
        $("play").textContent = playing ? "Playing" : "Starting…";
        show("play-meter", !playing);
        setProgress(meter);
      } else if (e.event === "progress" && e.total) {
        setProgress(meter, e.done, e.total);
        $("play").textContent = `${Math.floor(100 * e.done / e.total)}%`;
      }
    }) });
  } catch (e) {
    out = { ok: false, error: { text: String(e) }, tail: [] };
  }
  clearInterval(clock);
  show("play-meter", false);
  state.lastLog = out.mentioned_log || out.log_path || null;
  await loadMods();
  if (out.ok || out.cancelled) return;
  $("play-status").textContent = "The game stopped with an error.";
  $("crash-text").textContent = errorText(out, "Could not start the game.");
  $("crash-tail").textContent = (out.tail || []).slice(-15).join("\n") || "(no output)";
  crash(true);
}

let returnFocus = null;

function busy(on) {
  if (on && !state.busy) {
    const el = document.activeElement;
    returnFocus = el === document.body ? null : { el, folder: el.dataset.folder, group: el.closest("details")?.querySelector("summary") };
  }
  state.busy = on;
  for (const el of document.querySelectorAll("#screen-home button, #screen-home select, #mod-list input, #releases input")) el.disabled = on;
  if (!on) {
    $("mod-known").disabled = $("mod-known").options.length < 2;
    $("mod-add-known").disabled = !$("mod-known").value;
  }
  updateStart();
  if (!on && returnFocus) {
    const { el, folder, group } = returnFocus;
    returnFocus = null;
    // A mod refresh replaces its checkbox, and a finished review hides its buttons.
    refocus(el, folder && [...$("mod-list").querySelectorAll("input")].find((x) => x.dataset.folder === folder), group);
  }
}

async function loadMods() {
  busy(true);
  $("play-status").textContent = "Checking mods…";
  let out;
  try { out = await invoke("list_mods"); } catch (e) { out = { ok: false, error: { text: String(e) } }; }
  const mods = out.result?.mods || [];
  state.modCount = mods.filter((m) => m.enabled).length;
  state.modError = !out.ok;
  $("mod-count").textContent = mods.length ? `${state.modCount} of ${mods.length} enabled` : "Optional";
  $("mod-list").replaceChildren(...mods.map(modRow));
  show("mods-empty", mods.length === 0 && !!out.result);
  const errors = out.result ? (out.result.errors || []).join("\n") : errorText(out, "Could not check the mods.");
  $("mods-error").textContent = errors;
  show("mods-error", !!errors);
  busy(false);
}

function modRow(m) {
  const li = document.createElement("li");
  const main = document.createElement("div");
  main.className = "mod-main";
  const name = document.createElement("div");
  name.className = "mod-name";
  const folder = m.folder || (m.path || "").split("/").pop();
  name.textContent = m.name || folder;
  main.append(name);
  if (m.version || m.compatibility) {
    const detail = document.createElement("div");
    detail.className = "small muted";
    detail.textContent = [m.version, m.compatibility?.replaceAll("_", " ")].filter(Boolean).join(" · ");
    detail.title = m.compatibility_reason || "";
    main.append(detail);
  }
  if (m.release) {
    const versions = document.createElement("button");
    versions.className = "ghost small-btn";
    versions.textContent = "Versions";
    versions.setAttribute("aria-label", `Versions of ${name.textContent}`);
    versions.onclick = () => findReleases(m.release.repo, m.release.manifest.id);
    main.append(versions);
  }
  const errors = Array.isArray(m.errors) ? m.errors : [];
  if (errors.length) {
    const ul = document.createElement("ul");
    ul.className = "mod-errors";
    for (const err of errors) {
      const e = document.createElement("li");
      e.textContent = typeof err === "string" ? err : JSON.stringify(err);
      ul.append(e);
    }
    main.append(ul);
  }
  const label = document.createElement("label");
  label.className = "switch";
  label.title = m.enabled === false ? "Off" : "On";
  const input = document.createElement("input");
  input.type = "checkbox";
  input.dataset.folder = folder || "";
  input.checked = m.enabled !== false;
  input.setAttribute("aria-label", `${name.textContent} on or off`);
  input.disabled = !folder;
  input.addEventListener("change", async () => {
    busy(true);
    try {
      const out = await invoke("toggle_mod", { folder, enabled: input.checked });
      if (!out.ok) throw errorText(out, "The mod could not be switched.");
    } catch (e) {
      toast(String(e), true);
    }
    loadMods();
  });
  const span = document.createElement("span");
  label.append(input, span);
  li.append(main, label);
  return li;
}

let knownFailed = false;
async function loadKnownMods() {
  const select = $("mod-known");
  let known = [];
  try {
    known = await invoke("known_mods");
    if (knownFailed) show("mod-add-status", false);
    knownFailed = false;
  } catch (e) {
    knownFailed = true;
    $("mod-add-status").textContent = `The list of available mods could not be read. Press Check to try again.\n${e}`;
    show("mod-add-status");
  }
  const first = select.options[0];
  select.replaceChildren(first);
  for (const k of known) {
    const o = document.createElement("option");
    o.value = k.name;
    if (!k.pinned && k.source) o.dataset.repo = k.source;
    o.textContent = k.name;
    select.append(o);
  }
  select.disabled = state.busy || known.length === 0;
}

async function addMod(kind, path = null) {
  const status = $("mod-add-status");
  const name = kind === "known" ? $("mod-known").value : null;
  busy(true);
  knownFailed = false;
  status.textContent = "Adding...";
  show(status);
  let out;
  try {
    out = await invoke("add_mod", {
      kind,
      name,
      path,
      onEvent: channel((e) => { if (e.event === "log" && e.text) status.textContent = e.text; }),
    });
  } catch (e) {
    out = { ok: false, error: { text: String(e) } };
  }
  if (out === null) { show(status, false); busy(false); return; }
  state.lastLog = out.log_path || state.lastLog;
  if (!out.ok) status.textContent = errorText(out, "The mod could not be added.");
  else if (!out.result?.setup_script) show(status, false);
  loadMods();
}

async function copyDiagnostics() {
  try {
    await invoke("copy_diagnostics");
    toast("Diagnostics copied. Paste them into your report.");
  } catch (e) {
    toast(`Could not copy: ${e}`, true);
  }
}

async function showLog(path) {
  try { await invoke("show_log", { path: path || state.lastLog || null, console: false }); } catch (e) { toast(String(e), true); }
}

// ------------------------------------------------------------------------------------------------
// Updates

let update = null;
async function checkUpdate() {
  try { update = await invoke("check_update"); } catch (e) { console.warn("update check:", e); return; }
  if (!update || !update.newer || update.skipped) return;
  $("update-text").textContent = `ReStreet Launcher ${update.latest} is available (you have ${update.current}).`;
  show("update-banner");
}

// ------------------------------------------------------------------------------------------------

// The manager owns the review token. The page never builds a download URL or
// infers compatibility from version strings.
let runtimeState, available, review, modVersions = [];
let choices = Object.create(null);

function resetReview() {
  review = null;
  choices = Object.create(null);
  show("runtime-review", false);
  show("runtime-apply", false);
}

async function versionJob(statusId, action) {
  if (state.busy) return;
  busy(true);
  const status = $(statusId);
  status.classList.remove("failure");
  status.textContent = "Checking…";
  const request = async (args, cmd = "runtimes") => {
    const out = await invoke(cmd, { args, onEvent: channel(e => {
      if (e.event === "log" && e.text) status.textContent = e.text;
      if (e.event === "stage") status.textContent = e.label || e.name;
      if (e.event === "progress" && e.total) status.textContent = `Preparing… ${Math.floor(100 * e.done / e.total)}%`;
    }) });
    state.lastLog = out.log_path || state.lastLog;
    if (!out.ok || !out.result) throw Error(errorText(out, "The operation failed."));
    return out.result;
  };
  try { status.textContent = await action(request) || ""; }
  catch (e) {
    status.classList.add("failure");
    status.textContent = e.message || String(e);
  } finally { busy(false); }
}

const runtimeJob = action => versionJob("runtime-status", action);
const modJob = action => versionJob("release-status", action);
const prereleases = () => $("mod-pre").checked ? ["prereleases"] : [];
const compatible = v => ["compatible", "verified"].includes(v.status);
const releaseLabel = v => `${v.manifest.id} · ${v.manifest.version} (${v.manifest.tag}) · ${v.status}${v.manifest.manual_setup ? " · manual setup" : ""}`;

function runtimeOptions() {
  resetReview();
  if (!runtimeState) return;
  const mode = $("runtime-channel").value;
  const selected = available?.channels[mode] || (mode === "pinned" && runtimeState.pinned) || runtimeState.running;
  const ids = new Set([...(available?.releases || []).map(r => r.id), available?.main?.id,
    ...runtimeState.installed.map(r => r.id), runtimeState.pinned, "bundled"]);
  const target = $("runtime-target");
  target.replaceChildren();
  for (const id of ids) {
    if (!id || (mode === "pinned" && id === "bundled")) continue;
    const label = id.startsWith("main-") ? "main @ " + id.slice(5, 17) : id;
    target.add(new Option(label + (id === runtimeState.running ? " · active" : ""), id));
  }
  if ([...target.options].some(o => o.value === selected)) target.value = selected;
}

async function readRuntime(request) {
  runtimeState = await request(["state"]);
  const current = runtimeState.installed.find(r => r.id === runtimeState.running) || runtimeState.bundled;
  const v = current.components || {};
  $("runtime-channel").value = runtimeState.channel;
  $("runtime-summary").textContent = `${current.label} · Engine ${v.engine} · SDK ${v.sdk}`;
  $("runtime-current").textContent = `Runtime ${v.runtime} · Game ${v.game} · Launcher ${state.info.launcher_version}\n${current.commit || ""}`;
  show("runtime-rollback", !!runtimeState.previous);
  const previous = runtimeState.installed.find(r => r.id === runtimeState.previous);
  $("runtime-rollback").textContent = "Roll back to " + (previous?.label || runtimeState.previous);
  if (available) available.channels.pinned = runtimeState.pinned;
  runtimeOptions();
}

function findReleases(repo, id) {
  $("releases").open = true;
  $("mod-repo").value = repo;
  $("releases").scrollIntoView({ block: "nearest" });
  show("mod-options", false);
  modJob(async request => {
    const result = await request(["list", repo, ...prereleases()], "mod_releases");
    const options = result.versions.filter(v => !id || v.manifest.id === id);
    modVersions = options.filter(compatible);
    $("mod-version").replaceChildren(...modVersions.map((v, i) => new Option(releaseLabel(v), String(i))));
    show("mod-options", !!modVersions.length);
    describeRelease();
    return [modVersions.length ? "" : "No compatible published releases found.",
      ...options.filter(v => !compatible(v)).map(v => `${v.manifest.version} — ${v.why}`), ...result.warnings].filter(Boolean).join("\n");
  });
}

function describeRelease() {
  const v = modVersions[$("mod-version").selectedIndex];
  if (!v) return;
  const m = v.manifest;
  $("mod-detail").textContent = [v.repo, m.commit, `Engine ${m.requires.engine} · SDK ${m.requires.sdk} · format ${m.sdk}`,
    `SHA-256 ${m.sha256}`, m.manual_setup ? "Manual setup required. The mod will remain off." : ""].filter(Boolean).join("\n");
}

function choiceRow(mod) {
  const row = document.createElement("div");
  row.className = "small";
  const label = document.createElement("div");
  const choice = choices[mod.mod];
  label.textContent = `${mod.mod} · ${mod.version || "local"} · ${choice === "disable" ? "will disable" :
    !mod.enabled ? "off" : choice ? "switch to " + choice.tag : mod.status} — ${mod.why}`;
  if (mod.enabled && mod.status === "incompatible") label.classList.add("blocked");
  row.append(label);
  if (!mod.enabled && !choice) return row;
  const controls = document.createElement("div");
  controls.className = "version-row";
  const change = (title, action) => {
    const button = document.createElement("button");
    button.className = "ghost small-btn";
    button.textContent = title;
    button.setAttribute("aria-label", `${title}: ${mod.mod}`);
    button.onclick = action;
    controls.append(button);
  };
  const setChoice = value => {
    if (value) choices[mod.mod] = value;
    else delete choices[mod.mod];
    previewSwitch();
  };
  if (choice) change("Keep installed", () => setChoice(null));
  if (mod.enabled) change("Disable", () => setChoice("disable"));
  if (mod.repo) change("Compatible versions", () => runtimeJob(async request => {
    const r = await request(["mod-list", mod.repo, review.id, ...prereleases()]);
    const options = r.versions.filter(v => v.manifest.id === mod.id && compatible(v) && !v.manifest.manual_setup);
    if (!options.length) return ["No compatible replacement ready to use.", ...r.warnings].join("\n");
    const select = document.createElement("select");
    select.setAttribute("aria-label", "Replacement for " + mod.mod);
    select.add(new Option("Choose a version…", ""));
    options.forEach((v, i) => select.add(new Option(releaseLabel(v), String(i))));
    select.onchange = () => {
      if (!select.value) return;
      const { tag, sha256 } = options[select.value].manifest;
      setChoice({ tag, sha256 });
    };
    controls.querySelector("select")?.remove();
    controls.append(select);
    return r.warnings.join("\n");
  }));
  row.append(controls);
  return row;
}

function previewSwitch() {
  const target = $("runtime-target").value;
  review = null;
  show("runtime-review", false);
  show("runtime-apply", false);
  runtimeJob(async request => {
    if (!target) throw Error("Check for updates and select a runtime first.");
    const p = await request(["plan", target, JSON.stringify(choices)]);
    review = p;
    const changes = [...p.components, ...p.formats].filter(c => c.name !== "launcher" && (c.change !== "same" || ["sdk", "engine"].includes(c.name)));
    const short = id => id.startsWith("main-") ? "main @ " + id.slice(5, 17) : id;
    const heading = document.createElement("strong");
    heading.textContent = short(p.from) + " → " + short(p.id);
    const commit = document.createElement("code");
    commit.textContent = p.target.commit || "";
    const names = { sdk: "SDK", engine: "Engine", game: "Game", runtime: "Runtime" };
    const details = [
      p.target.checks?.why,
      ...(p.log?.commits || []).map(c => c.sha.slice(0, 8) + " " + c.message),
      ...changes.map(c => (names[c.name] || c.name.replaceAll("_", " ")) + "   " +
        (c.from === c.to ? c.to + " (unchanged)" : c.from + " → " + c.to)),
      "Build · " + p.build.why,
      `Disc · ${p.disc}   /   Source · ${p.verify}`,
      p.save_backup.required ? "Card backup required — " + p.save_backup.why.join(", ") : "No card backup required.",
      ...p.refused,
    ].filter(Boolean).join("\n");
    $("runtime-changes").replaceChildren(heading, commit, document.createTextNode(details));
    $("runtime-mods").replaceChildren(...p.mods.map(choiceRow));
    const blocked = p.mods.some(m => m.enabled && m.status === "incompatible");
    show("runtime-review");
    show("runtime-apply", p.installable && !blocked && (p.from !== p.id || Object.keys(choices).length > 0));
    $("runtime-review").scrollIntoView({ block: "nearest" });
    return blocked ? "Select compatible replacements or disable the affected mods." : "";
  });
}

async function refreshVersions(request) {
  state.info = await invoke("app_info");
  await readRuntime(request);
  show("disc-panel", !state.info.settings.setup_done);
  show("mod-options", false);
  await Promise.all([loadKnownMods(), loadMods()]);
}

function wireVersions() {
  $("versions").ontoggle = () => {
    if ($("versions").open && !runtimeState) runtimeJob(readRuntime);
  };
  $("runtime-channel").onchange = runtimeOptions;
  $("runtime-target").onchange = resetReview;
  $("runtime-check").onclick = () => runtimeJob(async request => {
    if (!runtimeState) await readRuntime(request);
    available = await request(["list"]);
    runtimeOptions();
    const id = available.channels[$("runtime-channel").value];
    return id ? `Offered version · ${id}` : "No release offered on this channel.";
  });
  $("runtime-save").onclick = () => runtimeJob(async request => {
    const mode = $("runtime-channel").value;
    const id = $("runtime-target").value;
    if (mode === "pinned" && !id) throw Error("Select a release to pin first.");
    await request(["channel", mode, ...(mode === "pinned" ? [id] : [])]);
    await readRuntime(request);
    return "Preference saved. Review a switch to change the active runtime.";
  });
  $("runtime-preview").onclick = previewSwitch;
  $("runtime-cancel").onclick = () => { resetReview(); $("runtime-status").textContent = ""; refocus($("runtime-preview")); };
  $("runtime-apply").onclick = () => runtimeJob(async request => {
    if (!review) return;
    const args = ["use", review.id, review.confirmation, JSON.stringify(choices)];
    resetReview();
    await request(args);
    await refreshVersions(request);
    return "Runtime and mods validated. Ready to play.";
  });
  $("runtime-repair").onclick = () => runtimeJob(async request => {
    resetReview();
    const result = await request(undefined, "repair");
    await refreshVersions(request);
    if (!result.playable) throw Error("The runtime still needs setup. Check your disc and the log.");
    return "Installation checked. Ready to play.";
  });
  $("runtime-rollback").onclick = () => runtimeJob(async request => {
    resetReview();
    await request(["rollback"]);
    await refreshVersions(request);
    return "Previous runtime restored.";
  });
  $("mod-repo").oninput = () => show("mod-options", false);
  $("mod-pre").onchange = () => { resetReview(); show("mod-options", false); };
  $("mod-find").onclick = () => findReleases($("mod-repo").value);
  $("mod-version").onchange = describeRelease;
  $("mod-install").onclick = () => modJob(async request => {
    const v = modVersions[$("mod-version").selectedIndex];
    if (!v) return;
    const m = v.manifest;
    const result = await request(["install", v.repo, m.tag, m.sha256], "mod_releases");
    resetReview();
    show("mod-options", false);
    await loadMods();
    return `Installed ${m.id} ${result.version}.` + (result.setup_script ? ` Review the setup script before running it manually.\n${result.setup_script}` : "");
  });
}

function wire() {
  wireVersions();
  $("check-again").addEventListener("click", () => runCheck(true));
  $("check-continue").addEventListener("click", afterCheck);
  $("disc-path").addEventListener("input", () => { show("disc-error", false); updateStart(); });
  $("disc-path").addEventListener("keydown", (e) => { if (e.key === "Enter") start(); });
  $("disc-choose").addEventListener("click", chooseDisc);
  $("setup-quit").addEventListener("click", quitJob);
  $("setup-resume").addEventListener("click", resumeJob);
  $("setup-other-disc").addEventListener("click", () => (job.kind === "setup" ? editDisc() : goHome()));
  $("setup-showlog").addEventListener("click", () => showLog());
  $("play").addEventListener("click", start);
  $("play-clean").addEventListener("click", () => play(true));
  $("mods-refresh").addEventListener("click", () => Promise.all([loadMods(), loadKnownMods()]));
  $("mods-folder").addEventListener("click", () => invoke("show_data_folder", { sub: "mods" }).catch((e) => toast(String(e), true)));
  $("mod-add-folder").addEventListener("click", () => addMod("folder"));
  $("mod-add-zip").addEventListener("click", () => addMod("zip"));
  $("mod-known").addEventListener("change", () => { $("mod-add-known").disabled = !$("mod-known").value; });
  $("mod-add-known").addEventListener("click", () => {
    const repo = $("mod-known").selectedOptions[0]?.dataset.repo;
    if (repo) findReleases(repo);
    else addMod("known");
  });
  $("copy-diag").addEventListener("click", copyDiagnostics);
  $("home-showlog").addEventListener("click", () => showLog());
  $("home-data").addEventListener("click", () => invoke("show_data_folder", { sub: null }).catch((e) => toast(String(e), true)));
  $("home-recheck").addEventListener("click", () => runCheck(false));
  $("crash-copy").addEventListener("click", copyDiagnostics);
  $("crash-log").addEventListener("click", () => showLog());
  $("crash-close").addEventListener("click", () => crash(false));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("crash").hidden) crash(false); });
  $("update-download").addEventListener("click", () => {
    if (update) invoke("open_download", { url: update.download_url || update.url }).catch((e) => toast(String(e), true));
  });
  $("update-skip").addEventListener("click", () => {
    show("update-banner", false);
    refocus($("play"), $("disc-path"));
    if (update && update.latest) invoke("skip_update", { tag: update.latest }).catch(console.error);
  });
}

if (TAURI && TAURI.core) {
  wire();
  boot();
} else {
  document.body.textContent = "This page runs inside the ReStreet app.";
}
