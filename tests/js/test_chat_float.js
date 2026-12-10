/* Floating Javis chat (dashboard/chat-float.js).

       node tests/js/test_chat_float.js

   The drawer borrows the same chat nodes the Chat page borrows. The danger is two borrowers at
   once: if another page borrowed while the drawer held the nodes, it would record the drawer as
   their home and the chat would vanish on the way back. So console.js must call close() before
   every page change and redraw, and the drawer must give every node back to its exact place. */
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const root = path.join(__dirname, "..", "..");
const read = (p) => fs.readFileSync(path.join(root, p), "utf8");
const src = read("dashboard/chat-float.js");
const con = read("dashboard/console.js");
const html = read("dashboard/index.html");

let fails = [];
function check(name, cond) {
  console.log((cond ? "ok   " : "FAIL ") + name);
  if (!cond) fails.push(name);
}

// ---- 1. Wiring ----
check("index.html loads chat-float.js after load (outside the start-up budget)", /s\.src="\/static\/chat-float\.js\?v=\d+"/.test(html) && !/<script src="\/static\/chat-float/.test(html));
const swapAt = con.indexOf("const swap = () => {");
check("navigateTo closes the floating chat BEFORE the old page leaves",
  swapAt > -1 && con.indexOf("JavisChatFloat.close()", swapAt) > -1 &&
  con.indexOf("JavisChatFloat.close()", swapAt) < con.indexOf("const leave = _pageLeave", swapAt));
const rpAt = con.indexOf("async function renderPage(id)");
check("renderPage closes the floating chat before replacing the page",
  rpAt > -1 && con.indexOf("JavisChatFloat.close()", rpAt) > -1 &&
  con.indexOf("JavisChatFloat.close()", rpAt) < con.indexOf("parkQuickSet();", rpAt));
for (const lang of ["vi", "en"]) {
  const d = JSON.parse(read("dashboard/i18n/" + lang + ".json"));
  check(lang + ".json has the chatfloat strings",
    ["chatfloat.open", "chatfloat.title", "chatfloat.full", "chatfloat.close"].every((k) => typeof d[k] === "string" && d[k]));
}

// ---- 2. Behaviour on a tiny fake DOM ----
function makeNode(id) {
  const n = { id, children: [], parentNode: null, hidden: false, className: "", title: "", textContent: "",
    scrollTop: 0, scrollHeight: 100, attrs: {}, listeners: {},
    appendChild(c) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.children.push(c); return c; },
    insertBefore(c, ref) { if (c.parentNode) c.parentNode.removeChild(c); const i = this.children.indexOf(ref);
      c.parentNode = this; if (i < 0) this.children.push(c); else this.children.splice(i, 0, c); return c; },
    removeChild(c) { const i = this.children.indexOf(c); if (i > -1) this.children.splice(i, 1); c.parentNode = null; },
    get nextSibling() { if (!this.parentNode) return null; const s = this.parentNode.children;
      return s[s.indexOf(this) + 1] || null; },
    setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); },
    focus() {},
    set innerHTML(v) { this._html = v; this._q = {}; },
    querySelector(sel) { this._q = this._q || {}; if (!this._q[sel]) { this._q[sel] = makeNode(sel);
      if (sel === ".cf-slot") this._q[sel] = makeNode("slot"); } return this._q[sel]; },
  };
  return n;
}
const hudRight = makeNode("hudRight");
const ids = ["callBar", "chatArea", "goalBar", "modelBar", "hudVoice"];
const byId = {};
for (const id of ids) { byId[id] = makeNode(id); hudRight.appendChild(byId[id]); }
const tail = makeNode("tail"); hudRight.appendChild(tail);
const bodyCls = new Set();
const body = makeNode("body");
body.classList = { contains: (c) => bodyCls.has(c) };
const doc = {
  readyState: "complete", body, head: makeNode("head"),
  getElementById: (id) => byId[id] || null,
  createElement: () => makeNode("el"),
  addEventListener() {},
};
let active = "conversations";
const win = {
  Alpine: { store: () => ({ active, go: (id) => { active = id; } }) },
  matchMedia: () => ({ matches: false, addEventListener() {} }),
  t: (k) => k,
};
const ctx = { window: win, document: doc, setInterval: () => 0 };
vm.createContext(ctx);
vm.runInContext(src, ctx);
const F = win.JavisChatFloat;
const fab = body.children.find((c) => c.id === "chatFloatFab");

check("button shows on the Chatbot (conversations) page", fab && fab.hidden === false);
check("open() borrows every chat node", F.open() === true && F.isOpen() &&
  ids.every((id) => byId[id].parentNode && byId[id].parentNode.id === "slot"));
check("open() twice does nothing", F.open() === false);
F.close();
check("close() puts every node back in its exact place",
  !F.isOpen() && hudRight.children.map((c) => c.id).join(",") === ids.concat("tail").join(","));
F.close();
check("close() when nothing is open is harmless", hudRight.children.length === 6);

for (const p of ["home", "chat", "workspace", "coding"]) {
  active = p; F.refresh();
  check("no button on the " + p + " page (chat already on screen)", fab.hidden === true && F.open() === false);
}
active = "tasks"; bodyCls.add("on-chat"); F.refresh();
check("no button while a page borrows the chat (body.on-chat)", fab.hidden === true);
bodyCls.delete("on-chat");
F.open(); active = "home"; F.refresh();
check("moving to a page with its own chat gives the nodes back", !F.isOpen() &&
  ids.every((id) => byId[id].parentNode === hudRight));

if (fails.length) { console.log("\n" + fails.length + " FAIL"); process.exit(1); }
console.log("\nall ok");
