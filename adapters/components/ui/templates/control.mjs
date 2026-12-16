#!/usr/bin/env node
// Browser driver for UI verification. One command per call; the browser stays up between calls.
// Needs Node 18+ and the `playwright` package, which is imported only by commands that use it.
import { spawn } from "node:child_process";
import fs from "node:fs";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const EVIDENCE = path.resolve(process.cwd(), ".slop-dr", "evidence");
const STATE = path.join(EVIDENCE, ".driver.json");
const NO_BROWSER = "no browser: run launch first";
const RECONNECT = "run `control close`, then `control launch`";
// A cold dev server can take a long time to serve its first bundle.
const NAV_TIMEOUT = 60000;

const USAGE = `usage: node control.mjs <command> [args]

Run from the repository root. Settings come from control.config.json beside this script.
baseUrl is a URL (http://localhost:3000/) or, for an app opened from a file, a path
relative to the repository root (web/index.html). Optional keys:
  "playwrightFrom": "client-web"   a directory, relative to the repository root, whose
                                   node_modules has playwright (for a sub-package's dependency)
  "chromiumArgs": ["--flag", ...]  extra Chromium arguments added at launch
  "launchTimeoutMs": 60000         how long launch waits for Chromium to answer and connect
The environment variable SLOPDR_UI_PORT, when set, replaces "port" (two checkouts on one machine).
  "freshness": {"mode": "watch"}   the app rebuilds on change; doctor reports it as declared
  "freshness": {"mode": "stamp", "file": "web/dist/index.html", "sources": ["web/src"]}
                                   doctor fails when a file under a sources directory was
                                   modified after file (a build output, or a file the start
                                   command touches); paths are relative to the repository root

  launch [--headed]          start Chromium and open baseUrl; the browser keeps running
  doctor                     is the browser reachable, does baseUrl respond, is the app fresh
                             (see "freshness"), which page is open
  open <path>                go to a path or URL, resolved against baseUrl; when baseUrl is a
                             file, / opens that file and other paths are relative to its folder
  click <selector>           click an element (CSS, text=..., role=button[name="..."])
  type <selector> <text>     fill a field with text, replacing its value
  press <chord>              press a key or chord, such as Enter or Control+K
  wait-settle                wait for network idle and 500 ms without DOM changes (10 s cap)
  snapshot                   print the accessibility tree as indented text
  eval <js>                  evaluate a JS expression in the page and print the JSON result
  screenshot <file>          save a PNG; the file must be under .slop-dr/evidence/
  close                      close the browser and remove the state file
`;

class Exit extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

function config() {
  const file = path.join(HERE, "control.config.json");
  let cfg;
  try {
    cfg = JSON.parse(fs.readFileSync(file, "utf8"));
  } catch (e) {
    throw new Exit(2, `cannot read ${file}: ${e.message}`);
  }
  if (typeof cfg.baseUrl !== "string" || !cfg.baseUrl || !Number.isInteger(cfg.port)) {
    throw new Exit(2, `${file} needs {"baseUrl": URL or path relative to the repository root, "port": integer}`);
  }
  if (cfg.playwrightFrom !== undefined && (typeof cfg.playwrightFrom !== "string" || !cfg.playwrightFrom)) {
    throw new Exit(2, `${file}: "playwrightFrom" must be a directory relative to the repository root`);
  }
  const extra = cfg.chromiumArgs ?? [];
  if (!Array.isArray(extra) || !extra.every((a) => typeof a === "string")) {
    throw new Exit(2, `${file}: "chromiumArgs" must be a list of strings`);
  }
  cfg.chromiumArgs = extra;
  // A first, cold Chromium start can take most of half a minute.
  cfg.launchTimeoutMs ??= 60000;
  // Each checkout's committed config names the same port; the environment moves one without changing the tree.
  if (process.env.SLOPDR_UI_PORT) {
    const port = Number(process.env.SLOPDR_UI_PORT);
    if (!Number.isInteger(port) || port < 1 || port > 65535) {
      throw new Exit(2, `SLOPDR_UI_PORT must be a port number, not ${JSON.stringify(process.env.SLOPDR_UI_PORT)}`);
    }
    cfg.port = port;
  }
  if (!Number.isInteger(cfg.launchTimeoutMs) || cfg.launchTimeoutMs <= 0) {
    throw new Exit(2, `${file}: "launchTimeoutMs" must be a positive integer (milliseconds)`);
  }
  if (cfg.freshness !== undefined) checkFreshnessConfig(cfg.freshness, file);
  // A value with no URL scheme is a file path relative to the repository root (the working directory).
  try { new URL(cfg.baseUrl); } catch { cfg.baseUrl = pathToFileURL(path.resolve(process.cwd(), cfg.baseUrl)).href; }
  return cfg;
}

function checkFreshnessConfig(f, file) {
  const bad = (key, what) => new Exit(2, `${file}: "${key}" ${what}`);
  if (!f || typeof f !== "object" || Array.isArray(f)) {
    throw bad("freshness", 'must be {"mode": "watch"} or {"mode": "stamp", "file": ..., "sources": [...]}');
  }
  if (f.mode !== "watch" && f.mode !== "stamp") throw bad("freshness.mode", 'must be "watch" or "stamp"');
  const allowed = f.mode === "watch" ? ["mode"] : ["mode", "file", "sources"];
  const extra = Object.keys(f).find((k) => !allowed.includes(k));
  if (extra) throw bad(`freshness.${extra}`, `is not a key of mode "${f.mode}"`);
  if (f.mode === "watch") return;
  if (typeof f.file !== "string" || !f.file) throw bad("freshness.file", "must be a path relative to the repository root");
  if (!Array.isArray(f.sources) || !f.sources.length || !f.sources.every((s) => typeof s === "string" && s)) {
    throw bad("freshness.sources", "must be a non-empty list of directories relative to the repository root");
  }
  const missing = f.sources.find((s) => !fs.statSync(path.resolve(process.cwd(), s), { throwIfNoEntry: false })?.isDirectory());
  if (missing !== undefined) throw bad("freshness.sources", `names ${missing}, which is not a directory`);
}

// Count the files under dir modified after `after` (ms), skipping node_modules, dot-directories and `skip`.
function newerFiles(dir, after, skip) {
  let n = 0;
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, e.name);
    if (e.isDirectory()) {
      if (e.name !== "node_modules" && !e.name.startsWith(".")) n += newerFiles(full, after, skip);
    } else if (e.isFile() && full !== skip && fs.statSync(full).mtimeMs > after) {
      n++;
    }
  }
  return n;
}

// [ok, text] for doctor's freshness line. Only counts and configured paths are printed, never the
// names of changed files.
function freshness(cfg) {
  const f = cfg.freshness;
  if (f?.mode === "watch") return [true, "not checked (declared: the app rebuilds on change)"];
  if (!f) {
    if (new URL(cfg.baseUrl).protocol === "file:") return [true, "fresh (the page is read from disk)"];
    return [true, "not checked; restart the app, or confirm it rebuilt, after the last source change"];
  }
  const stamp = path.resolve(process.cwd(), f.file);
  const st = fs.statSync(stamp, { throwIfNoEntry: false });
  if (!st) return [false, `STALE (${f.file} does not exist); rebuild or restart the app`];
  const n = f.sources.reduce((sum, s) => sum + newerFiles(path.resolve(process.cwd(), s), st.mtimeMs, stamp), 0);
  if (!n) return [true, `fresh (${f.file} is newer than every source file)`];
  return [false, `STALE (${n} source ${n === 1 ? "file" : "files"} changed after ${f.file}); rebuild or restart the app`];
}

async function answers(endpoint) {
  try {
    const res = await fetch(`${endpoint}/json/version`, { signal: AbortSignal.timeout(5000) });
    return res.ok;
  } catch {
    return false;
  }
}

function alive(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch (e) {
    return e.code === "EPERM";
  }
}

// The saved state, or null when it is missing or stale (process gone or endpoint silent).
async function liveState() {
  let state;
  try {
    state = JSON.parse(fs.readFileSync(STATE, "utf8"));
  } catch {
    return null;
  }
  if (!Number.isInteger(state.pid) || typeof state.endpoint !== "string") return null;
  return alive(state.pid) && (await answers(state.endpoint)) ? state : null;
}

// Look for playwright beside the driver, then in "playwrightFrom", then in the working directory.
async function playwright(cfg) {
  try {
    return await import("playwright");
  } catch {}
  const dirs = [...(cfg.playwrightFrom ? [path.resolve(process.cwd(), cfg.playwrightFrom)] : []), process.cwd()];
  for (const dir of dirs) {
    let resolved;
    try {
      resolved = createRequire(path.join(dir, "package.json")).resolve("playwright");
    } catch {
      continue;
    }
    const mod = await import(pathToFileURL(resolved).href);
    // A CommonJS module imported this way may carry its exports on `default`.
    return mod.chromium ? mod : mod.default;
  }
  throw new Exit(2, "playwright is not installed: looked from the driver's directory, " +
    dirs.map((d) => path.join(d, "node_modules")).join(", ") + ". Run `npm install --save-dev playwright` and " +
    "`npx playwright install chromium` in the repository root, or in the sub-package that should hold it " +
    "and set \"playwrightFrom\" in control.config.json to that directory");
}

// Connect to the running browser and return the most recently opened tab.
async function connect(state, cfg, timeout = 10000) {
  const { chromium } = await playwright(cfg);
  let browser;
  try {
    browser = await chromium.connectOverCDP(state.endpoint, { timeout });
  } catch (e) {
    throw new Exit(1, `cannot connect to the browser at ${state.endpoint} (${firstLine(e)}); ${RECONNECT}`);
  }
  const context = browser.contexts()[0] ?? (await browser.newContext());
  const pages = context.pages();
  const page = pages[pages.length - 1] ?? (await context.newPage());
  page.setDefaultTimeout(10000);
  page.setDefaultNavigationTimeout(NAV_TIMEOUT);
  return { browser, page };
}

// A page that has just been opened can still be swapping documents when the driver attaches, and
// reading it then fails with "Execution context was destroyed". Wait for the document, and retry.
async function pageTitle(page) {
  for (let attempt = 0; ; attempt++) {
    try {
      await page.waitForLoadState("domcontentloaded");
      return await page.title();
    } catch (e) {
      if (attempt >= 4 || !/context was destroyed|navigation/i.test(String(e?.message))) throw e;
      await new Promise((r) => setTimeout(r, 250));
    }
  }
}

function firstLine(e) {
  return String(e?.message ?? e).split("\n")[0];
}

function resolveUrl(target, baseUrl) {
  if (new URL(baseUrl).protocol === "file:") {
    let absolute = true;
    try { new URL(target); } catch { absolute = false; }
    if (!absolute) {
      // For a file-based app, / is the entry file and other paths are relative to its folder.
      if (target === "/") return baseUrl;
      return new URL(target.replace(/^\/+/, ""), baseUrl).href;
    }
  }
  return new URL(target, baseUrl).href;
}

async function baseUrlResponds(baseUrl) {
  const url = new URL(baseUrl);
  if (url.protocol === "file:") return fs.existsSync(fileURLToPath(url)) ? "file exists" : null;
  try {
    const res = await fetch(url, { signal: AbortSignal.timeout(5000) });
    return res.status < 400 ? `HTTP ${res.status}` : null;
  } catch {
    return null;
  }
}

async function launch(cfg, headed) {
  if (await liveState()) {
    console.log("browser already running; use close first to restart it");
    return 0;
  }
  const endpoint = `http://127.0.0.1:${cfg.port}`;
  if (await answers(endpoint)) {
    throw new Exit(2, `port ${cfg.port} is already in use by another browser (another checkout's driver, perhaps); ` +
      "use another port for this checkout: set SLOPDR_UI_PORT=<free port> in this shell, or change \"port\" in " +
      "control.config.json");
  }
  const { chromium } = await playwright(cfg);
  const exe = chromium.executablePath();
  if (!fs.existsSync(exe)) {
    throw new Exit(2, `Chromium is not installed where this Playwright version expects it: ${exe}. ` +
      "Run `npx playwright install chromium` from the directory that holds playwright");
  }
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), "slopdr-chromium-"));
  const args = [`--remote-debugging-port=${cfg.port}`, `--user-data-dir=${profile}`,
    "--no-first-run", "--no-default-browser-check", "--no-sandbox"];
  // Headless needs no GPU. Where none can start (a server, a container, WSL with no display) Chromium's GPU
  // process fails over and over and the DevTools connection never answers.
  if (!headed) args.push("--headless=new", "--disable-gpu");
  args.push(...cfg.chromiumArgs);
  // Open a blank page first, so the browser is ready before a slow first page load starts.
  args.push("about:blank");
  const child = spawn(exe, args, { detached: true, stdio: "ignore" });
  let exited = false;
  child.on("exit", () => { exited = true; });
  child.on("error", () => { exited = true; });
  child.unref();
  const deadline = Date.now() + cfg.launchTimeoutMs;
  while (!(await answers(endpoint))) {
    if (exited || Date.now() > deadline) {
      for (const target of [-child.pid, child.pid]) { try { process.kill(target, "SIGKILL"); break; } catch {} }
      fs.rmSync(profile, { recursive: true, force: true });
      throw new Exit(1, `Chromium did not answer within ${cfg.launchTimeoutMs / 1000} s. A first launch on a cold machine ` +
        "can be slow: run launch again. A sandboxed agent session " +
        "can stop Chromium from starting; run the browser outside the sandbox. On a slow machine raise " +
        "\"launchTimeoutMs\" in control.config.json. If neither helps, try `npx playwright install chromium`");
    }
    await new Promise((r) => setTimeout(r, 200));
  }
  fs.mkdirSync(EVIDENCE, { recursive: true });
  const state = { endpoint, pid: child.pid, profile };
  fs.writeFileSync(STATE, JSON.stringify(state, null, 2) + "\n");
  const { browser, page } = await connect(state, cfg, cfg.launchTimeoutMs);
  try {
    await page.goto(cfg.baseUrl);
  } catch (e) {
    throw new Exit(1, `browser running at ${endpoint} (pid ${child.pid}), but ${cfg.baseUrl} did not load ` +
      `(${firstLine(e)}); start the app or wait for its first build, then run \`control open /\``);
  } finally {
    await browser.close(); // disconnects; the browser keeps running
  }
  console.log(`browser running at ${endpoint} (pid ${child.pid}), opened ${cfg.baseUrl}`);
  return 0;
}

async function doctor(cfg) {
  const state = await liveState();
  const base = await baseUrlResponds(cfg.baseUrl);
  console.log(state ? `browser: reachable at ${state.endpoint} (pid ${state.pid})` : `browser: not reachable (${NO_BROWSER})`);
  console.log(base ? `baseUrl: ${cfg.baseUrl} responds (${base})` : `baseUrl: ${cfg.baseUrl} does not respond; is the app running?`);
  const [fresh, freshText] = freshness(cfg);
  console.log(`freshness: ${freshText}`);
  let connected = true;
  if (state) {
    try {
      const { browser, page } = await connect(state, cfg);
      try {
        console.log(`page: ${page.url()} "${await pageTitle(page)}"`);
        // Chromium's own error page: the app did not answer when the page was opened.
        if (page.url().startsWith("chrome-error://")) {
          console.log("page: the browser shows its error page; open the app again (launch, or navigate to baseUrl)");
          connected = false;
        }
      } finally {
        await browser.close(); // disconnects; the browser keeps running
      }
    } catch (e) {
      console.log(`page: ${e instanceof Exit ? e.message : firstLine(e)}`);
      connected = false;
    }
  }
  return state && base && fresh && connected ? 0 : 1;
}

async function settle(page) {
  const cap = 10000;
  const start = Date.now();
  try {
    await page.waitForLoadState("networkidle", { timeout: cap });
  } catch {
    return false;
  }
  return page.evaluate(({ quiet, left }) => new Promise((resolve) => {
    let timer;
    const done = (ok) => { observer.disconnect(); clearTimeout(timer); clearTimeout(limit); resolve(ok); };
    const observer = new MutationObserver(() => { clearTimeout(timer); timer = setTimeout(() => done(true), quiet); });
    observer.observe(document, { subtree: true, childList: true, attributes: true, characterData: true });
    timer = setTimeout(() => done(true), quiet);
    const limit = setTimeout(() => done(false), left);
  }), { quiet: 500, left: Math.max(cap - (Date.now() - start), 500) });
}

function evidencePath(file) {
  const abs = path.resolve(process.cwd(), file);
  const rel = path.relative(EVIDENCE, abs);
  if (!rel || rel.startsWith("..") || path.isAbsolute(rel)) {
    throw new Exit(2, `screenshot path must be inside .slop-dr/evidence/ (got ${file})`);
  }
  return abs;
}

async function pageCommand(cmd, args, cfg) {
  const need = { open: 1, click: 1, type: 2, press: 1, eval: 1, screenshot: 1, snapshot: 0, "wait-settle": 0 }[cmd];
  if (args.length < need) throw new Exit(2, `${cmd} needs ${need} argument(s); see --help`);
  const shot = cmd === "screenshot" ? evidencePath(args[0]) : null;
  const state = await liveState();
  if (!state) throw new Exit(2, NO_BROWSER);
  const { browser, page } = await connect(state, cfg);
  try {
    switch (cmd) {
      case "open": await page.goto(resolveUrl(args[0], cfg.baseUrl)); console.log(page.url()); break;
      case "click": await page.click(args[0]); break;
      case "type": await page.fill(args[0], args[1]); break;
      case "press": await page.keyboard.press(args[0]); break;
      case "wait-settle":
        if (!(await settle(page))) throw new Exit(1, "page did not settle within 10 s");
        console.log("settled");
        break;
      case "snapshot": console.log(await page.locator(":root").ariaSnapshot()); break;
      case "eval": console.log(JSON.stringify(await page.evaluate(args[0]) ?? null)); break;
      case "screenshot":
        fs.mkdirSync(path.dirname(shot), { recursive: true });
        await page.screenshot({ path: shot });
        console.log(path.relative(process.cwd(), shot));
        break;
    }
    return 0;
  } finally {
    await browser.close(); // disconnects; the browser keeps running
  }
}

async function close() {
  const state = await liveState();
  if (!state) {
    fs.rmSync(STATE, { force: true });
    throw new Exit(2, NO_BROWSER);
  }
  for (const target of [-state.pid, state.pid]) {
    try { process.kill(target, "SIGTERM"); break; } catch {}
  }
  for (let i = 0; i < 50 && alive(state.pid); i++) await new Promise((r) => setTimeout(r, 100));
  if (alive(state.pid)) try { process.kill(state.pid, "SIGKILL"); } catch {}
  if (state.profile) fs.rmSync(state.profile, { recursive: true, force: true });
  fs.rmSync(STATE, { force: true });
  console.log("browser closed");
  return 0;
}

async function main(argv) {
  const [cmd, ...args] = argv;
  if (!cmd || cmd === "--help" || cmd === "-h" || cmd === "help") {
    process.stdout.write(USAGE);
    return cmd ? 0 : 2;
  }
  if (cmd === "close") return close();
  const cfg = config();
  if (cmd === "launch") return launch(cfg, args.includes("--headed"));
  if (cmd === "doctor") return doctor(cfg);
  if (["open", "click", "type", "press", "wait-settle", "snapshot", "eval", "screenshot"].includes(cmd)) {
    return pageCommand(cmd, args, cfg);
  }
  throw new Exit(2, `unknown command ${cmd}; see --help`);
}

main(process.argv.slice(2)).then(
  (code) => process.exit(code),
  (e) => {
    console.error(e instanceof Exit ? e.message : `error: ${e.message}`);
    process.exit(e instanceof Exit ? e.code : 1);
  },
);
