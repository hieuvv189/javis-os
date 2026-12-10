/* chat-float.js - a floating Javis chat on pages that have no chat of their own.
 *
 * Pages such as Chatbot, Tasks or Files fill the whole view, so talking to Javis meant leaving them
 * for the Chat page and coming back. This adds one round button in the bottom-right corner. It
 * opens a drawer on the right that BORROWS the very chat nodes the Chat page borrows
 * (#chatArea, #hudVoice ...), the same way console.js renderChat does, so it is the same
 * conversation with the same WebSocket and streaming, not a second chat.
 *
 * Rules that keep the borrowed nodes safe:
 * - The button only shows where the chat is not already on screen: not on the home screen (the
 *   chat column), not on pages that borrow the chat themselves (body.on-chat), not on a phone
 *   (the phone layout has its own chat page one tap away).
 * - console.js calls close() before any page change or redraw, so the nodes are back in the HUD
 *   before another page can borrow them. close() is safe to call when nothing is open.
 */
(function () {
  "use strict";

  var NODE_IDS = ["callBar", "chatArea", "goalBar", "modelBar", "hudVoice"];
  var HIDE_ON = ["home", "chat", "workspace", "coding"];
  var slots = [];
  var fab = null, drawer = null, slot = null;

  function tr(key, fallback) {
    try {
      var s = window.t && window.t(key);
      if (s && s !== key) return s;
    } catch (e) {}
    return fallback;
  }

  function activePage() {
    try {
      if (window.Alpine && window.Alpine.store) {
        var s = window.Alpine.store("nav");
        if (s) return s.active || "";
      }
    } catch (e) {}
    return "";
  }

  function narrow() {
    try { return window.matchMedia("(max-width: 860px)").matches; } catch (e) { return false; }
  }

  function isOpen() { return slots.length > 0; }

  function canShow() {
    if (narrow()) return false;
    if (document.body.classList.contains("on-chat")) return false;
    var p = activePage();
    return !!p && HIDE_ON.indexOf(p) === -1;
  }

  function injectCss() {
    if (document.getElementById("chat-float-css")) return;
    var st = document.createElement("style");
    st.id = "chat-float-css";
    st.textContent =
      ".cf-fab{ position:fixed; right:22px; bottom:22px; z-index:900; width:52px; height:52px; border-radius:50%;" +
      " border:1px solid var(--glass-brd, rgba(255,255,255,.15)); background:var(--accent, #7c5cff); color:#fff;" +
      " display:flex; align-items:center; justify-content:center; cursor:pointer; box-shadow:0 6px 20px rgba(0,0,0,.35); }" +
      ".cf-fab:hover{ filter:brightness(1.1); }" +
      ".cf-fab[hidden], .cf-drawer[hidden]{ display:none; }" +
      ".cf-drawer{ position:fixed; top:64px; right:16px; bottom:16px; z-index:901; width:min(440px, calc(100vw - 32px));" +
      " display:flex; flex-direction:column; background:var(--bg2, #16161d); border:1px solid var(--border, #333);" +
      " border-radius:16px; box-shadow:0 12px 40px rgba(0,0,0,.5); overflow:hidden; }" +
      ".cf-head{ display:flex; align-items:center; gap:8px; padding:10px 12px; border-bottom:1px solid var(--border, #333); flex:none; }" +
      ".cf-title{ flex:1; font-weight:600; }" +
      ".cf-btn{ background:none; border:1px solid var(--border, #333); color:var(--text2, #aaa); border-radius:8px;" +
      " padding:4px 8px; cursor:pointer; line-height:1; display:flex; align-items:center; }" +
      ".cf-btn:hover{ color:var(--accent, #7c5cff); border-color:var(--accent, #7c5cff); }" +
      ".cf-slot{ flex:1 1 auto; min-height:0; display:flex; flex-direction:column; gap:8px; padding:8px 10px 10px; }" +
      ".cf-slot .transcript{ flex:1 1 auto; min-height:0; max-height:none; background:transparent; }" +
      ".cf-slot .hud-voice{ flex:none; background:var(--bg2); border:1px solid var(--border); border-radius:20px; }" +
      ".cf-slot .model-bar, .cf-slot .attach-bar{ flex:none; }";
    document.head.appendChild(st);
  }

  var CHAT_SVG = '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"' +
    ' stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>';
  var X_SVG = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"' +
    ' stroke-linecap="round"><path d="M18 6 6 18M6 6l12 12"/></svg>';
  var MAX_SVG = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"' +
    ' stroke-linecap="round" stroke-linejoin="round"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg>';

  function build() {
    if (fab) return;
    injectCss();
    fab = document.createElement("button");
    fab.type = "button";
    fab.className = "cf-fab";
    fab.id = "chatFloatFab";
    fab.title = tr("chatfloat.open", "Chat with Javis");
    fab.setAttribute("aria-label", fab.title);
    fab.innerHTML = CHAT_SVG;
    fab.hidden = true;
    fab.addEventListener("click", function () { open(); });

    drawer = document.createElement("div");
    drawer.className = "cf-drawer";
    drawer.id = "chatFloatDrawer";
    drawer.hidden = true;
    drawer.setAttribute("role", "dialog");
    drawer.innerHTML =
      '<div class="cf-head">' +
        '<span class="cf-title"></span>' +
        '<button type="button" class="cf-btn cf-max">' + MAX_SVG + '</button>' +
        '<button type="button" class="cf-btn cf-close">' + X_SVG + '</button>' +
      '</div>' +
      '<div class="cf-slot"></div>';
    drawer.querySelector(".cf-title").textContent = tr("chatfloat.title", "Javis");
    var maxBtn = drawer.querySelector(".cf-max");
    maxBtn.title = tr("chatfloat.full", "Open the full Chat page");
    maxBtn.addEventListener("click", function () {
      close();
      try { window.Alpine.store("nav").go("chat"); } catch (e) {}
    });
    var closeBtn = drawer.querySelector(".cf-close");
    closeBtn.title = tr("chatfloat.close", "Close");
    closeBtn.addEventListener("click", function () { close(); });
    slot = drawer.querySelector(".cf-slot");

    document.body.appendChild(fab);
    document.body.appendChild(drawer);
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && isOpen()) close();
    });
  }

  function open() {
    if (isOpen() || !canShow()) return false;
    build();
    slots = [];
    NODE_IDS.forEach(function (id) {
      var n = document.getElementById(id);
      if (!n) return;
      slots.push({ node: n, parent: n.parentNode, next: n.nextSibling });
      slot.appendChild(n);
    });
    if (!slots.length) return false;
    drawer.hidden = false;
    fab.hidden = true;
    var ca = document.getElementById("chatArea");
    if (ca) ca.scrollTop = ca.scrollHeight;
    var ci = document.getElementById("chatInput");
    if (ci) { try { ci.focus(); } catch (e) {} }
    return true;
  }

  function close() {
    for (var i = slots.length - 1; i >= 0; i--) {
      var s = slots[i];
      if (!s.parent) continue;
      if (s.next && s.next.parentNode === s.parent) s.parent.insertBefore(s.node, s.next);
      else s.parent.appendChild(s.node);
    }
    slots = [];
    if (drawer) drawer.hidden = true;
    refresh();
  }

  function refresh() {
    if (!fab) build();
    if (isOpen()) {
      if (!canShow()) close();
      return;
    }
    fab.hidden = !canShow();
  }

  function boot() {
    build();
    refresh();
    // The page can change without a click on this file (rail, links, javis_ui): re-check often and cheaply.
    setInterval(refresh, 700);
    try { window.matchMedia("(max-width: 860px)").addEventListener("change", refresh); } catch (e) {}
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();

  window.JavisChatFloat = { open: open, close: close, isOpen: isOpen, refresh: refresh };
})();
