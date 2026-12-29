// The webxdc apps end to end in headless Chrome over CDP, at a phone's width (360 px). Run by
// apps.sh, which serves each app with webxdc-standin.js. Prints one PASS/FAIL line per check.
// usage: node apps.mjs <cdpPort> <base>
const [cdpPort, base] = process.argv.slice(2);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const page = (await (await fetch(`http://127.0.0.1:${cdpPort}/json/list`)).json()).find(t => t.type === "page");
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise(r => ws.onopen = r);
let id = 0; const wait = {}; const errors = [];
ws.onmessage = e => {
  const m = JSON.parse(e.data);
  if (m.id && wait[m.id]) { wait[m.id](m); delete wait[m.id]; }
  if (m.method === "Runtime.exceptionThrown") errors.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
};
const cdp = (method, params = {}) => new Promise((res, rej) => { const i = ++id; wait[i] = m => m.error ? rej(new Error(method + ": " + JSON.stringify(m.error))) : res(m.result); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async expr => (await cdp("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true, userGesture: true })).result.value;
const results = []; let failed = 0;
const ok = (cond, name, extra) => { results.push((cond ? "PASS " : "FAIL ") + name + (extra ? "  " + extra : "")); if (!cond) failed++; };
const go = async app => { await ev("sessionStorage.clear()").catch(() => {}); await cdp("Page.navigate", { url: `${base}/${app}/index.html` }); for (let t = 0; t < 50; t++) { if (await ev("document.readyState") === "complete") break; await sleep(100); } await sleep(150); };
await cdp("Page.enable"); await cdp("Runtime.enable");
await cdp("Emulation.setDeviceMetricsOverride", { width: 360, height: 780, deviceScaleFactor: 2, mobile: true });

// ---- Questions ------------------------------------------------------------------------------
await go("questions");
ok(await ev(`document.querySelector('#list .empty')?.textContent === 'Waiting for questions…'`), "questions: waits before any question");
ok(await ev(`document.getElementById('all').hidden`), "questions: no Rest bar before questions");
const set = "680";
const state = { kind: "questions-state", set, title: "Robert, 5 decisions", note: "from SessionKit-WIN", all_rec: "yes", items: [
  { n: 1, text: "Merge the branch?", rec: "Yes, tests pass" },
  { n: 2, text: "Which approach?", options: ["A", "B", "C"], rec: "B" },
  { n: 3, text: "Which voice?", options: ["Kokoro", "Qwen3"], rec: "qwen3, it sounds best" },
  { n: 4, text: "Restart WSL tonight?" },
  { n: 5, text: "Name for the session?", options: ["Atlas", "Juno"], rec: "your call" },
] };
await ev(`window.__inject(${JSON.stringify(state)})`); await sleep(100);
ok(await ev(`document.getElementById('title').textContent`) === "Robert, 5 decisions", "questions: title shown");
const labels = await ev(`[...document.querySelectorAll('.q')].map(q => [...q.querySelectorAll('button')].map(b => b.textContent).join('|'))`);
ok(JSON.stringify(labels) === JSON.stringify(["Yes|No|Explain|Send", "A|B|C|Explain|Send", "Kokoro|Qwen3|Explain|Send", "Yes|No|Explain|Send", "Atlas|Juno|Explain|Send"]),
   "questions: Yes/No, or each item's own options, then Explain and Send", JSON.stringify(labels));
ok(await ev(`document.querySelectorAll('.q')[1].querySelector('.r').textContent`) === "Recommended: B", "questions: recommendation line");
const q = (i, label) => `[...document.querySelectorAll('.q')[${i}].querySelectorAll('button')].find(b => b.textContent === ${JSON.stringify(label)})`;
await ev(`${q(0, "No")}.click()`); await sleep(100);
let sent = await ev(`window.__sent`);
ok(JSON.stringify(sent.at(-1)?.payload) === JSON.stringify({ kind: "answer", set, n: 1, value: "no" }), "questions: a tap sends {kind:answer, set, n, value}", JSON.stringify(sent.at(-1)));
ok(await ev(`${q(0, "No")}.classList.contains('on')`), "questions: the tapped answer is marked");
await ev(`${q(4, "Explain")}.click()`); await sleep(100);
await ev(`(() => { const i = document.querySelectorAll('.q')[3].querySelector('input'); i.value = '   '; ${q(3, "Send")}.click(); })()`); await sleep(100);
ok((await ev(`window.__sent.length`)) === 2, "questions: an empty written answer sends nothing");
await ev(`(() => { const i = document.querySelectorAll('.q')[3].querySelector('input'); i.value = 'Only if nothing is running'; ${q(3, "Send")}.click(); })()`); await sleep(100);
sent = await ev(`window.__sent`);
ok(JSON.stringify(sent.at(-1)?.payload) === JSON.stringify({ kind: "answer", set, n: 4, value: "text", text: "Only if nothing is running" }), "questions: a written answer is sent as value text", JSON.stringify(sent.at(-1)?.payload));
ok(await ev(`document.querySelectorAll('.q')[3].querySelector('input').value`) === "Only if nothing is running", "questions: the written answer stays in its field");
await ev(`document.getElementById('restrec').click()`); await sleep(150);
sent = await ev(`window.__sent`);
const restSent = sent.slice(3).map(s => [s.payload.n, s.payload.value]);
ok(JSON.stringify(restSent) === JSON.stringify([[2, "B"], [3, "Qwen3"]]), "questions: Rest as recommended answers only untapped items that have a recommendation", JSON.stringify(restSent));
ok(await ev(`document.getElementById('sent').textContent`) === "Sent 2 as recommended", "questions: says what Rest sent", await ev(`document.getElementById('sent').textContent`));
ok(await ev(`['restrec','restyes','restno'].every(id => document.getElementById(id).disabled)`), "questions: Rest buttons off when every item has an answer");
ok(await ev(`${q(4, "Explain")}.classList.contains('on')`), "questions: an Explain is not overwritten by Rest");
// a reload: the messenger replays the card's updates; the page shows the same answers again
await cdp("Page.reload"); await sleep(500);
const marked = await ev(`[...document.querySelectorAll('.q')].map(q => q.querySelector('button.on')?.textContent || '')`);
ok(JSON.stringify(marked) === JSON.stringify(["No", "B", "Qwen3", "Send", "Explain"]), "questions: after a reload every answer is shown again", JSON.stringify(marked));
ok(await ev(`document.querySelectorAll('.q')[3].querySelector('input').value`) === "Only if nothing is running", "questions: after a reload the written answer is back");
await ev(`window.__sent.length = 0`);
// safety: payload text never becomes markup
await ev(`window.__inject(${JSON.stringify({ ...state, set: "681", title: "<img src=x onerror=\"window.__x=1\">", items: [{ n: 1, text: "<b>bold?</b>", options: ["<i>x</i>", "y"] }] })})`); await sleep(150);
ok(await ev(`window.__x === undefined && !document.querySelector('#list b, #list i, h1 img')`), "questions: payload text is never HTML");
ok(await ev(`document.documentElement.scrollWidth <= window.innerWidth`), "questions: no sideways scrolling at 360 px", `${await ev("document.documentElement.scrollWidth")} > ${await ev("window.innerWidth")}`);
// a new set replaces the old answers and texts
await ev(`window.__inject(${JSON.stringify({ ...state, set: "682" })})`); await sleep(100);
ok(await ev(`!document.querySelector('.q button.on') && [...document.querySelectorAll('.q input')].every(i => !i.value)`), "questions: a new set starts with nothing chosen");
await ev(`document.getElementById('restyes').click()`); await sleep(150);
sent = await ev(`window.__sent`);
ok(JSON.stringify(sent.slice(-2).map(s => [s.payload.n, s.payload.value])) === JSON.stringify([[1, "yes"], [4, "yes"]]), "questions: Rest yes skips items whose options are not yes/no",
   JSON.stringify(sent.slice(-2).map(s => [s.payload.n, s.payload.value])));
ok(errors.length === 0, "questions: no page errors", errors.join(" | "));

// ---- Guide Trail ----------------------------------------------------------------------------
errors.length = 0;
await go("guide-trail");
ok(await ev(`document.getElementById('st').textContent`) === "realtime joined", "trail: joins the realtime channel");
const rows = () => ev(`[...document.querySelectorAll('#log > div')].map(d => [d.className, d.querySelector('.who').textContent, d.children[1].textContent, !!d.querySelector('.cur')])`);
await ev(`window.__inject({partial: "hey"})`); await ev(`window.__inject({partial: "  atlas  "})`); await ev(`window.__inject({partial: "   "})`); await sleep(100);
let r = await rows();
ok(JSON.stringify(r) === JSON.stringify([["user", "USER", "hey atlas", true]]), "trail: partials grow one live line, blanks ignored", JSON.stringify(r));
await ev(`window.__inject({final: "Hey Atlas, what is two plus two?"})`); await sleep(100);
r = await rows();
ok(JSON.stringify(r) === JSON.stringify([["user", "USER", "Hey Atlas, what is two plus two?", false]]), "trail: the final replaces the live line and closes it", JSON.stringify(r));
await ev(`window.__inject({lines: [{who: "agent", name: "Atlas", text: "Two plus two is four."}, {who: "Mage", text: "older sender"}, {who: "agent", text: ""}, null]})`);
await sleep(2500);
r = await rows();
ok(JSON.stringify(r.slice(1)) === JSON.stringify([["agent", "ATLAS", "Two plus two is four.", false], ["user", "MAGE", "older sender", false]]),
   "trail: lines are typed out in order; an unknown who is a user line labelled by it; empty and bad lines skipped", JSON.stringify(r.slice(1)));
await ev(`window.__rt({partial: "realtime words"})`); await sleep(100);
ok((await rows()).at(-1)[2] === "realtime words" && await ev(`document.getElementById('st').textContent`) === "realtime 1", "trail: realtime messages arrive and are counted");
await ev(`window.__inject({final: "<img src=x onerror=\"window.__y=1\">"})`); await sleep(100);
ok(await ev(`window.__y === undefined && !document.querySelector('#log img')`), "trail: payload text is never HTML");
await ev(`for (let i = 0; i < 60; i++) window.__inject({final: "line " + i})`); await sleep(200);
ok(await ev(`document.querySelectorAll('#log > div').length`) === 40, "trail: at most 40 lines kept", String(await ev(`document.querySelectorAll('#log > div').length`)));
ok(await ev(`document.querySelector('#log > div:last-child').children[1].textContent`) === "line 59", "trail: the newest line is last");
await ev(`window.__inject({final: "x".repeat(400)})`); await sleep(100);
ok(await ev(`document.documentElement.scrollWidth <= window.innerWidth`), "trail: a long line wraps, no sideways scrolling at 360 px", `${await ev("document.documentElement.scrollWidth")}`);
ok(errors.length === 0, "trail: no page errors", errors.join(" | "));

console.log(results.join("\n"));
console.log(failed ? `${failed} FAILED` : `all ${results.length} passed`);
ws.close(); process.exit(failed ? 1 : 0);
