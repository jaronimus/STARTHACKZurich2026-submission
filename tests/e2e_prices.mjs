// End-to-end: the app in a real (headless) browser shows the BAG price and the release date.
// node tests/e2e_prices.mjs <app URL> <browser exe (Edge or Chrome)> <check request JSON>
// Run by tests/test_prices_e2e.py, which starts the server with a test price file.
// No packages needed: Chrome DevTools Protocol over Node's built-in WebSocket and fetch.
import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const [url, exe, checkJson] = process.argv.slice(2);
const profile = mkdtempSync(join(tmpdir(), "e2e-prices-"));
const browser = spawn(exe, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`,
  "--no-first-run", "--no-default-browser-check", "--disable-gpu", "about:blank"], { stdio: "ignore" });
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function until(what, test, ms = 15000) {
  for (const end = Date.now() + ms; Date.now() < end; await sleep(100)) {
    const value = await test();
    if (value) return value;
  }
  const page = typeof run === "function" ? await run(`JSON.stringify({ error: document.getElementById("error")?.textContent, source: document.querySelector(".price-source")?.textContent, title: document.title })`).catch(e => String(e)) : "";
  throw new Error(`timed out waiting for ${what} ${page}`);
}

let ws, run;   // run(expression): evaluates in the page
try {
  const portFile = join(profile, "DevToolsActivePort");
  const port = await until("the browser", () => existsSync(portFile) && readFileSync(portFile, "utf8").split("\n")[0]);
  const target = await until("a page", async () => {
    try { return (await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()).find(t => t.type === "page"); }
    catch { return null; }
  });
  ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((ok, fail) => { ws.onopen = ok; ws.onerror = fail; });
  let id = 0;
  const pending = new Map();
  ws.onmessage = event => {
    const msg = JSON.parse(event.data);
    if (pending.has(msg.id)) { pending.get(msg.id)(msg); pending.delete(msg.id); }
  };
  const send = (method, params = {}) => new Promise(ok => { pending.set(++id, ok); ws.send(JSON.stringify({ id, method, params })); });
  run = async expression => {
    const { result } = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || "page error");
    return result.result.value;
  };

  await send("Page.navigate", { url });
  // 1. Price list: source and release date, a product with its BAG price
  const source = await until("the price source line",
    () => run(`document.querySelector("#price-dialog .price-source")?.textContent || ""`).then(text => text.includes("2026") && text));
  await run(`setLanguage("en"); document.getElementById("open-prices").click()`);
  const options = await run(`[...document.querySelectorAll("#choice-influenza option")].map(o => o.textContent)`);
  const fluChoice = await run(`document.getElementById("choice-influenza").value`);
  await run(`(() => { const fee = document.getElementById("service-fee");
    fee.value = "15.00"; fee.dispatchEvent(new Event("input")); })()`);

  // 2. A person vaccinated against influenza today. Nothing chosen yet: no price (brand neutral)
  await run(`document.getElementById("close-prices").click();
    (async () => { result = await (await fetch("/api/check", { method: "POST", body: ${JSON.stringify(checkJson)} })).json(); show(); })()`);
  const line = () => run(`(() => {
    const box = document.getElementById("estimate");
    if (!box || box.hidden) return null;
    let request;
    try { request = JSON.stringify(readEstimate()); } catch (missing) { request = missing.message; }
    return { price: document.getElementById("price-influenza").value,
             line: document.querySelector("#estimate-lines .what").textContent,
             note: document.getElementById("estimate-note").textContent,
             source: box.querySelector(".price-source").textContent, request };
  })()`);
  const unchosen = await until("the estimate", line);

  // 3. The pharmacy chooses a product in the price list: the estimate is filled from it
  await run(`(() => { document.getElementById("open-prices").click();
    const choice = document.getElementById("choice-influenza");
    choice.value = "7680000000011"; choice.dispatchEvent(new Event("change"));
    document.getElementById("close-prices").click(); })()`);
  const estimate = await until("the chosen price", () => line().then(l => l?.price && l));
  // 4. Choosing the vaccine for a person with a neomycin allergy (process.argv[5]: the check request)
  const pickerCheck = process.argv[5];
  await run(`(async () => { const body = ${JSON.stringify(pickerCheck)};
    groups = JSON.parse(body).groups;
    result = await (await fetch("/api/check", { method: "POST", body })).json(); show(); })()`);
  const pickerState = () => run(`(() => {
    const flu = document.getElementById("vaccine-Influenza");
    if (!flu) return null;
    const opts = id => [...document.getElementById(id).options].map(o => ({ value: o.value, disabled: o.disabled, text: o.textContent }));
    return { flu: opts("vaccine-Influenza"), zoster: opts("vaccine-Herpes zoster (shingles)"), value: flu.value,
             button: document.getElementById("given-Influenza").disabled,
             facts: flu.parentNode.querySelector(".facts").textContent };
  })()`);
  const before = await until("the vaccine picker", pickerState);
  await run(`(() => { const s = document.getElementById("vaccine-Influenza"); s.value = "Efluelda"; s.dispatchEvent(new Event("change")); })()`);
  const after = await until("the chosen vaccine", () => pickerState().then(p => p?.value === "Efluelda" && p));
  const matching = await run(`[brandWord("FSME-Immun CC") === brandWord("FSME Immun CC Inj Susp"),
    brandWord("VaxigripTetra").startsWith(brandWord("Vaxigrip Inj Susp")), brandWord("Efluelda") === brandWord("Grippovax")]`);
  console.log(JSON.stringify({ source, options, fluChoice, unchosen, estimate, picker: { before, after, matching } }));
} finally {
  ws?.close();
  browser.kill();
  await sleep(300);
  try { rmSync(profile, { recursive: true, force: true }); } catch { /* the browser may still hold files */ }
}
