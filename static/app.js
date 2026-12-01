(() => {
  "use strict";

  const STORE_KEY = "sg.rooms";
  const SEATS = 5;
  const app = document.getElementById("app");
  let navId = 0;
  let prefill = {};

  // ---------- saved rooms (live on this device only) ----------
  function loadRooms() {
    try {
      const v = JSON.parse(localStorage.getItem(STORE_KEY) || "[]");
      return Array.isArray(v) ? v : [];
    } catch (_) {
      return [];
    }
  }
  function saveRooms(list) {
    try {
      localStorage.setItem(STORE_KEY, JSON.stringify(list));
      return true;
    } catch (_) {
      return false;
    }
  }
  function upsertRoom(entry) {
    const list = loadRooms().filter((r) => r.id !== entry.id);
    list.unshift(entry);
    return saveRooms(list);
  }
  function removeRoom(id) {
    saveRooms(loadRooms().filter((r) => r.id !== id));
  }
  function getRoom(id) {
    return loadRooms().find((r) => r.id === id);
  }

  // ---------- talking to the server ----------
  class ApiError extends Error {
    constructor(status, message) {
      super(message);
      this.status = status;
    }
  }

  function friendly(status, data) {
    const d = data && data.detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) return "Check what you entered. A PIN needs 4 to 8 digits, and names can't be blank.";
    return "Something went wrong (" + status + ").";
  }

  async function api(path, opts) {
    const { method = "GET", body, token } = opts || {};
    const headers = {};
    if (body) headers["Content-Type"] = "application/json";
    if (token) headers["Authorization"] = "Bearer " + token;
    let res;
    try {
      res = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });
    } catch (_) {
      throw new ApiError(0, "Can't reach the server. Check your connection.");
    }
    if (res.status === 204) return null;
    let data = null;
    try { data = await res.json(); } catch (_) { /* no body */ }
    if (!res.ok) throw new ApiError(res.status, friendly(res.status, data));
    return data;
  }

  // ---------- tiny DOM helper (text is always set as text, never HTML) ----------
  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else if (v === true) el.setAttribute(k, "");
      else el.setAttribute(k, v);
    }
    for (const kid of kids.flat()) {
      if (kid == null || kid === false) continue;
      el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    }
    return el;
  }

  function setScreen(...kids) {
    app.replaceChildren(h("div", { class: "screen" }, ...kids));
    const title = app.querySelector("h1");
    if (title) { title.setAttribute("tabindex", "-1"); title.focus({ preventScroll: true }); }
  }

  let toastTimer;
  function toast(msg) {
    const t = document.getElementById("toast");
    t.textContent = msg;
    t.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.remove("show"), 2600);
  }

  function go(hash) {
    if (location.hash === hash) route();
    else location.hash = hash;
  }

  // ---------- forms ----------
  function field(id, label, attrs, hint) {
    return h("div", { class: "field" },
      h("label", { for: id }, label),
      h("input", Object.assign({ id, name: id }, attrs)),
      hint ? h("p", { class: "hint" }, hint) : null);
  }

  function wireForm(form, errEl, btn, action) {
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      errEl.textContent = "";
      const label = btn.textContent;
      btn.disabled = true;
      btn.textContent = "One moment…";
      try {
        await action(Object.fromEntries(new FormData(form)));
      } catch (err) {
        errEl.textContent = err.message || "Something went wrong.";
        btn.disabled = false;
        btn.textContent = label;
      }
    });
  }

  function finishSession(s) {
    const ok = upsertRoom({
      id: s.room.id,
      name: s.room.name,
      code: s.room.code,
      displayName: s.member.display_name,
      memberId: s.member.id,
      isCreator: s.member.is_creator,
      token: s.token,
    });
    if (!ok) toast("This browser is blocking storage, so you'll lose your seat when you close it.");
    go("#/room/" + s.room.id);
  }

  const nameAttrs = { type: "text", required: true, maxlength: 40, autocomplete: "nickname", autocapitalize: "words" };
  const pinAttrs = { type: "password", inputmode: "numeric", pattern: "[0-9]{4,8}", minlength: 4, maxlength: 8, required: true, autocomplete: "off" };

  // ---------- views ----------
  function viewHome() {
    const rooms = loadRooms();
    setScreen(
      h("h1", {}, "Study Group"),
      h("p", { class: "sub" }, "A study room for up to five friends."),
      rooms.length
        ? h("ul", { class: "rooms" }, rooms.map((r) =>
            h("li", {}, h("a", { class: "room-link", href: "#/room/" + r.id },
              h("span", { class: "room-name" }, r.name),
              h("span", { class: "room-meta" }, "You're " + r.displayName)))))
        : h("div", { class: "empty" },
            h("p", {}, "No rooms on this phone yet."),
            h("p", {}, "Start one and send the code to your friends, or join with a code someone sent you.")),
      h("div", { class: "actions" },
        h("a", { class: "btn primary", href: "#/create" }, "Start a room"),
        h("a", { class: "btn", href: "#/join" }, "Join with a code")),
      h("p", { class: "foot" }, h("a", { href: "#/reclaim" }, "On a new phone? Get your seat back")));
  }

  function viewCreate() {
    const err = h("p", { class: "error", role: "alert" });
    const btn = h("button", { class: "btn primary", type: "submit" }, "Start room");
    const form = h("form", { novalidate: false },
      field("room_name", "Room name", { type: "text", required: true, maxlength: 80, placeholder: "MATH 156 crew", autocomplete: "off" }),
      field("display_name", "Your name", nameAttrs, "This is how your friends will see you."),
      field("pin", "Your PIN", pinAttrs, "4 to 8 digits. You'll need it to get your seat back on a new phone."),
      err, btn);
    wireForm(form, err, btn, async (v) => {
      finishSession(await api("/rooms", { method: "POST", body: { room_name: v.room_name, display_name: v.display_name, pin: v.pin } }));
    });
    setScreen(h("a", { class: "back", href: "#/" }, "‹ Rooms"), h("h1", {}, "Start a room"),
      h("p", { class: "sub" }, "You'll get a code to share. The room holds up to five people."), form);
  }

  function viewCode(mode) {
    const reclaim = mode === "reclaim";
    const pf = prefill; prefill = {};
    const err = h("p", { class: "error", role: "alert" });
    const btn = h("button", { class: "btn primary", type: "submit" }, reclaim ? "Get my seat back" : "Join room");
    const form = h("form", {},
      field("code", "Room code", { type: "text", required: true, maxlength: 32, class: "code", autocomplete: "off", autocapitalize: "characters", spellcheck: "false", placeholder: "BISON-XXXXXXXX", value: pf.code || "" }),
      field("display_name", reclaim ? "Your name in the room" : "Your name", Object.assign({ value: pf.name || "" }, nameAttrs)),
      field("pin", reclaim ? "Your PIN" : "Choose a PIN", pinAttrs,
        reclaim ? null : "4 to 8 digits. You'll need it to get your seat back on a new phone."),
      err, btn);
    wireForm(form, err, btn, async (v) => {
      const path = reclaim ? "/rooms/reclaim" : "/rooms/join";
      finishSession(await api(path, { method: "POST", body: { code: v.code, display_name: v.display_name, pin: v.pin } }));
    });
    setScreen(
      h("a", { class: "back", href: "#/" }, "‹ Rooms"),
      h("h1", {}, reclaim ? "Get your seat back" : "Join a room"),
      h("p", { class: "sub" }, reclaim
        ? "Use the same name and PIN you picked when you joined. Your other phone will be signed out."
        : "Ask a friend in the room for the code."),
      h("nav", { class: "tabs", "aria-label": "Join options" },
        h("a", { class: "tab", href: "#/join", "aria-current": reclaim ? null : "page" }, "I'm new here"),
        h("a", { class: "tab", href: "#/reclaim", "aria-current": reclaim ? "page" : null }, "I was here before")),
      form);
  }

  async function viewRoom(id) {
    const my = navId;
    const saved = getRoom(id);
    if (!saved) return go("#/");
    renderRoom(saved, null, null);
    try {
      const me = await api("/rooms/me", { token: saved.token });
      const fresh = Object.assign({}, saved, {
        name: me.room.name, code: me.room.code,
        displayName: me.member.display_name, isCreator: me.member.is_creator,
      });
      upsertRoom(fresh);
      if (my !== navId) return;
      renderRoom(fresh, me, null);
    } catch (e) {
      if (my !== navId) return;
      if (e.status === 401) renderSignedOut(saved);
      else renderRoom(saved, null, "Can't reach the server. Showing what this phone remembers.");
    }
  }

  async function copyCode(code) {
    try { await navigator.clipboard.writeText(code); toast("Code copied"); }
    catch (_) { toast("Press and hold the code to copy it"); }
  }

  async function shareInvite(room) {
    const text = 'Join my study room "' + room.name + '". Code: ' + room.code + "\n" + location.origin;
    try { await navigator.share({ title: "Study Group", text }); } catch (_) { /* cancelled */ }
  }

  function renderRoom(saved, me, banner) {
    const members = me ? me.members : [];
    const taken = me ? members.length : 1;
    const max = me ? me.max_members : SEATS;
    const meId = saved.memberId;
    const canManage = saved.isCreator && !!me;

    const seats = [];
    for (let i = 0; i < max; i++) seats.push(h("span", { class: "seat" + (i < taken ? " taken" : ""), "aria-hidden": "true" }));

    const buttons = [h("button", { class: "btn small", type: "button", onclick: () => copyCode(saved.code) }, "Copy code")];
    if (navigator.share) buttons.push(h("button", { class: "btn small", type: "button", onclick: () => shareInvite(saved) }, "Share"));

    setScreen(
      h("a", { class: "back", href: "#/" }, "‹ Rooms"),
      h("h1", {}, saved.name),
      banner ? h("p", { class: "banner", role: "alert" }, banner) : null,
      h("section", { class: "pass", "aria-label": "Room code" },
        h("p", { class: "pass-label" }, "Room code"),
        h("p", { class: "pass-code" }, saved.code),
        h("hr", { class: "pass-rule" }),
        h("div", { class: "pass-row" },
          h("div", { class: "seats" }, seats,
            h("span", { class: "seats-text" }, me ? taken + " of " + max + " seats" : "Loading seats…")),
          h("div", { class: "pass-buttons" }, buttons))),
      h("h2", {}, "In this room"),
      me
        ? h("ul", { class: "members" }, members.map((m) =>
            h("li", { class: "member" },
              h("span", { class: "avatar", "aria-hidden": "true" }, Array.from(m.display_name)[0].toUpperCase()),
              h("span", { class: "member-name" }, m.display_name,
                m.id === meId ? h("span", { class: "tag" }, "you") : null,
                m.is_creator ? h("span", { class: "tag" }, "creator") : null),
              canManage && m.id !== meId
                ? h("button", { class: "link danger", type: "button", onclick: () => removeMember(saved, m) }, "Remove")
                : null)))
        : h("p", { class: "sub" }, "You're " + saved.displayName + "."),
      h("div", { class: "soon" }, h("p", {}, "Chat, photo questions and the study timer are coming next. For now, get your friends into the room.")),
      h("div", { class: "stack" },
        canManage ? h("button", { class: "link", type: "button", onclick: () => rotateCode(saved) }, "Get a new code") : null,
        h("button", { class: "link", type: "button", onclick: () => forgetRoom(saved) }, "Remove from this phone")));
  }

  function renderSignedOut(saved) {
    setScreen(
      h("a", { class: "back", href: "#/" }, "‹ Rooms"),
      h("h1", {}, "You're signed out of " + saved.name),
      h("p", { class: "sub" }, "This happens if you got your seat back on another phone, or the room creator removed you."),
      h("div", { class: "actions" },
        h("button", { class: "btn primary", type: "button", onclick: () => { prefill = { code: saved.code, name: saved.displayName }; go("#/reclaim"); } }, "Get my seat back")),
      h("div", { class: "stack" },
        h("button", { class: "link", type: "button", onclick: () => forgetRoom(saved, true) }, "Remove from this phone")));
  }

  // ---------- room actions ----------
  async function removeMember(saved, m) {
    if (!confirm("Remove " + m.display_name + "? They lose their seat and can't get it back.")) return;
    try {
      await api("/rooms/members/" + m.id, { method: "DELETE", token: saved.token });
      toast(m.display_name + " was removed");
      viewRoom(saved.id);
    } catch (e) { toast(e.message); }
  }

  async function rotateCode(saved) {
    if (!confirm("Get a new code? The old code stops working. People already in the room stay in.")) return;
    try {
      const room = await api("/rooms/rotate-code", { method: "POST", token: saved.token });
      upsertRoom(Object.assign({}, saved, { code: room.code }));
      toast("New code ready");
      viewRoom(saved.id);
    } catch (e) { toast(e.message); }
  }

  function forgetRoom(saved, skipConfirm) {
    if (!skipConfirm && !confirm("Remove this room from this phone? Your seat stays held. You can get it back with your name and PIN.")) return;
    removeRoom(saved.id);
    go("#/");
  }

  // ---------- routing ----------
  function route() {
    navId++;
    window.scrollTo(0, 0);
    const [name, arg] = location.hash.replace(/^#\/?/, "").split("/");
    if (name === "create") return viewCreate();
    if (name === "join") return viewCode("join");
    if (name === "reclaim") return viewCode("reclaim");
    if (name === "room" && Number.isInteger(Number(arg))) return viewRoom(Number(arg));
    return viewHome();
  }

  window.addEventListener("hashchange", route);
  route();

  // Service workers only run on HTTPS or localhost, so skip quietly elsewhere.
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    });
  }
})();
