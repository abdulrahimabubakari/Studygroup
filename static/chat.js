(() => {
  "use strict";

  const SG = window.SG;
  const { h, api, toast, getRoom, app } = SG;
  const BACKOFF = [500, 1000, 2000, 4000, 8000, 15000]; // reconnect delays in ms
  const HEARTBEAT = 20000;    // ping every 20s while connected
  const STALE_AFTER = 45000;  // no frame for 45s means the connection is dead
  const SEND_TIMEOUT = 8000;  // no echo after 8s means "not sent"
  const GROUP_GAP = 5 * 60 * 1000;
  let active = null;

  function uid() { return Date.now().toString(36) + Math.random().toString(36).slice(2, 10); }
  function sameDay(a, b) {
    return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
  }
  function timeLabel(d) { return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }); }
  function dayLabel(d) {
    const now = new Date();
    const yesterday = new Date();
    yesterday.setDate(now.getDate() - 1);
    if (sameDay(d, now)) return "Today";
    if (sameDay(d, yesterday)) return "Yesterday";
    return d.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
  }

  class Chat {
    constructor(saved) {
      this.saved = saved;
      this.messages = [];      // server messages, oldest first
      this.ids = new Set();
      this.pending = [];       // my messages not yet confirmed: {clientId, text, state, lastId, at}
      this.members = [];       // sorted by id; the index picks the colour
      this.online = new Set();
      this.hasMore = false;    // older messages exist on the server
      this.loaded = false;
      this.status = "connecting";
      this.ws = null;
      this.ready = false;
      this.gen = 0;            // bumped on every connect so stale sockets are ignored
      this.attempt = 0;
      this.timers = {};
      this.lastSeen = Date.now();
      this.stick = true;       // keep following the newest message
      this.replyTo = null;     // the question an answer is being written for
      this.bannerOn = false;
      this.syncError = false;
      this.destroyed = false;
    }

    start() {
      this.buildShell();
      this.bindEnvironment();
      this.refreshMembers();
      this.sync();
      this.connect();
    }

    destroy() {
      this.destroyed = true;
      this.gen++;
      Object.values(this.timers).forEach((t) => { clearTimeout(t); clearInterval(t); });
      this.pending.forEach((p) => clearTimeout(p.timer));
      if (this.cleanupPhotos) this.cleanupPhotos();
      try { this.ws && this.ws.close(); } catch (_) { /* already closed */ }
      document.removeEventListener("visibilitychange", this.onWake);
      window.removeEventListener("pageshow", this.onWake);
      window.removeEventListener("online", this.onOnline);
      if (this.vv) {
        this.vv.removeEventListener("resize", this.onViewport);
        this.vv.removeEventListener("scroll", this.onViewport);
      }
      const root = document.documentElement;
      root.classList.remove("chat-open", "kb-open");
      root.style.removeProperty("--vvh");
      root.style.removeProperty("--vvt");
    }

    // ---------- screen ----------
    buildShell() {
      this.titleEl = h("span", { class: "chat-name" }, this.saved.name);
      this.subEl = h("span", { class: "chat-sub" }, "Connecting…");
      this.whoEl = h("div", { class: "who" });
      this.bannerEl = h("div", { class: "chat-banner", role: "status", hidden: true });
      this.list = h("div", { class: "msgs", role: "log", "aria-live": "polite", onscroll: () => this.onScroll() });
      this.jump = h("button", { class: "jump", type: "button", hidden: true, onclick: () => this.toBottom() }, "New messages ↓");
      this.input = h("textarea", {
        class: "compose-input", rows: "1", maxlength: "2000", placeholder: "Message",
        "aria-label": "Message", enterkeyhint: "send",
        oninput: () => this.onInput(), onkeydown: (e) => this.onKey(e),
      });
      this.sendBtn = h("button", { class: "send", type: "submit", "aria-label": "Send", disabled: true }, "↑");
      this.sendBtn.addEventListener("pointerdown", (e) => e.preventDefault()); // keep the keyboard open
      this.replyChip = h("div", { class: "reply-chip", hidden: true });
      this.fileInput = h("input", {
        type: "file", accept: "image/*", hidden: true,
        onchange: (e) => { const f = e.target.files[0]; e.target.value = ""; this.beginPhoto(f); },
      });
      this.cameraBtn = h("button", { class: "camera", type: "button", "aria-label": "Send a photo", onclick: () => this.fileInput.click() }, "📷");

      app.replaceChildren(h("div", { class: "chat" },
        h("header", { class: "chat-top" },
          h("a", { class: "chat-back", href: "#/", "aria-label": "All rooms" }, "‹"),
          h("a", { class: "chat-title", href: "#/room/" + this.saved.id }, this.titleEl, this.subEl),
          this.whoEl),
        this.bannerEl,
        h("div", { class: "msgs-wrap" }, this.list, this.jump),
        this.replyChip,
        h("form", { class: "compose", onsubmit: (e) => { e.preventDefault(); this.submit(); } }, this.cameraBtn, this.input, this.sendBtn, this.fileInput)));
      this.renderHeader();
      this.renderMessages();
    }

    renderHeader() {
      const n = this.online.size;
      this.subEl.textContent = this.status === "online" ? n + " online" : this.status === "connecting" ? "Connecting…" : "Offline";
      this.whoEl.replaceChildren(...this.members.map((m, i) =>
        h("span", { class: "who-dot c" + (i % 5) + (this.online.has(m.id) ? " on" : ""), title: m.display_name },
          Array.from(m.display_name)[0].toUpperCase())));
    }

    renderBanner() {
      const el = this.bannerEl;
      el.replaceChildren();
      if (this.syncError) {
        el.append("Couldn't load messages. ", h("button", { class: "link", type: "button", onclick: () => this.sync() }, "Try again"));
        el.hidden = false;
      } else if (this.bannerOn) {
        el.append("Reconnecting…");
        el.hidden = false;
      } else {
        el.hidden = true;
      }
    }

    colorClass(id) {
      const i = this.members.findIndex((m) => m.id === id);
      return i < 0 ? "cx" : "c" + (i % 5);
    }

    renderMessages() {
      const box = this.list;
      if (!box) return;
      const stick = this.stick;
      const kids = [];
      if (this.hasMore) kids.push(h("button", { class: "link older", type: "button", onclick: () => this.loadOlder() }, "Load earlier messages"));
      if (!this.loaded) kids.push(h("p", { class: "chat-note" }, "Loading messages…"));
      else if (!this.messages.length && !this.pending.length) kids.push(h("p", { class: "chat-note" }, "No messages yet. Say hi!"));

      // Answers sit under their question card, so they leave the main flow.
      const underCard = (p) => !!p.parentId && this.ids.has(p.parentId);
      const items = this.messages
        .filter((m) => !(m.kind === "answer" && this.ids.has(m.parent_id)))
        .map((m) => ({ m }))
        .concat(this.pending.filter((p) => !underCard(p)).map((p) => ({ p })));
      let prev = null;
      let group = null;
      for (const it of items) {
        if ((it.m && (it.m.kind === "question" || it.m.image_url)) || (it.p && it.p.photo)) {
          const taken = new Date(it.p ? it.p.at : it.m.created_at);
          if (!prev || !sameDay(prev.when, taken)) kids.push(h("p", { class: "day" }, dayLabel(taken)));
          kids.push(it.p ? this.pendingPhotoCard(it.p) : this.photoCard(it.m));
          group = null;
          prev = { key: "card", when: taken };
          continue;
        }
        const mine = !!it.p || it.m.sender_id === this.saved.memberId;
        const when = new Date(it.p ? it.p.at : it.m.created_at);
        const key = mine ? "me" : "u" + it.m.sender_id + ":" + it.m.sender_name;
        if (!prev || !sameDay(prev.when, when)) {
          kids.push(h("p", { class: "day" }, dayLabel(when)));
          group = null;
        }
        if (!group || prev.key !== key || when - prev.when > GROUP_GAP) {
          group = h("div", { class: "group " + (mine ? "mine" : "theirs") }, this.metaLine(it, mine, when));
          kids.push(group);
        }
        group.append(h("div", { class: "bubble" + (it.p ? " pending" : "") + (it.p && it.p.state === "failed" ? " failed" : "") }, it.p ? it.p.text : it.m.text));
        const note = it.p && this.pendingNote(it.p);
        if (note) group.append(note);
        prev = { key, when };
      }
      box.replaceChildren(...kids);
      if (stick) box.scrollTop = box.scrollHeight;
    }

    metaLine(it, mine, when) {
      if (mine) return h("div", { class: "meta" }, timeLabel(when));
      return h("div", { class: "meta" }, h("span", { class: "sdot " + this.colorClass(it.m.sender_id) }), it.m.sender_name, " · " + timeLabel(when));
    }

    pendingNote(p) {
      if (p.state === "failed") return h("button", { class: "link retry", type: "button", onclick: () => this.retry(p) }, "Not sent. Tap to retry");
      if (p.state === "queued") return h("span", { class: "state" }, "Waiting for connection…");
      return null;
    }

    onScroll() {
      const box = this.list;
      this.stick = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
      if (this.stick) this.jump.hidden = true;
    }

    toBottom() {
      this.stick = true;
      this.list.scrollTop = this.list.scrollHeight;
      this.jump.hidden = true;
    }

    // ---------- composer ----------
    onInput() {
      const el = this.input;
      el.style.height = "auto";
      el.style.height = Math.min(el.scrollHeight, 120) + "px";
      this.sendBtn.disabled = !el.value.trim();
    }

    onKey(e) {
      // Desktop: Enter sends, Shift+Enter adds a line. Phones: Enter always adds a line.
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing && window.matchMedia("(pointer: fine)").matches) {
        e.preventDefault();
        this.submit();
      }
    }

    submit() {
      const text = this.input.value.trim();
      if (!text) return;
      this.input.value = "";
      this.onInput();
      this.input.focus();
      this.stick = true;
      this.send(text);
      this.setReply(null);
    }

    // ---------- sending ----------
    send(text) {
      const p = { clientId: uid(), text, state: "queued", lastId: this.lastId(), at: Date.now(), parentId: this.replyTo ? this.replyTo.id : null };
      this.pending.push(p);
      this.transmit(p);
      this.renderMessages();
    }

    transmit(p) {
      if (!this.ready || !this.isOpen()) { p.state = "queued"; return; }
      p.state = "sending";
      p.gen = this.gen;
      try {
        this.ws.send(JSON.stringify({ type: "message", text: p.text, client_id: p.clientId, parent_id: p.parentId || null }));
      } catch (_) {
        p.state = "queued";
        return;
      }
      clearTimeout(p.timer);
      p.timer = setTimeout(() => {
        if (this.pending.includes(p) && p.state === "sending") { p.state = "failed"; this.renderMessages(); }
      }, SEND_TIMEOUT);
    }

    // Called once a fresh connection is ready and the sync has removed anything that
    // actually got through. What is left was never delivered, so send it now: both
    // messages queued while offline and ones sent on a connection that has since died.
    flush() {
      this.pending.filter((p) => !p.photo && (p.state === "queued" || p.gen !== this.gen)).forEach((p) => this.transmit(p));
      this.renderMessages();
    }

    removePending(p) {
      clearTimeout(p.timer);
      if (p.previewUrl) URL.revokeObjectURL(p.previewUrl);
      const i = this.pending.indexOf(p);
      if (i >= 0) this.pending.splice(i, 1);
    }

    async retry(p) {
      if (!this.pending.includes(p)) return;
      p.state = "queued";
      this.renderMessages();
      if (this.ready) {
        await this.sync(); // it may have arrived after all; the sync clears it if so
        if (this.pending.includes(p)) this.transmit(p);
        this.renderMessages();
      } else {
        this.connectNow();
      }
    }

    // A message we sent but never saw echoed: if the server has a newer message of
    // mine with the same text, that was it.
    reconcileOwn(m) {
      const p = this.pending.find((x) => !x.photo && x.text === m.text && (x.parentId || null) === (m.parent_id || null) && m.id > x.lastId);
      if (p) this.removePending(p);
    }

    // ---------- loading and merging messages ----------
    lastId() { return this.messages.length ? this.messages[this.messages.length - 1].id : 0; }

    addMessages(list, opts) {
      const reconcile = !opts || opts.reconcile !== false;
      let added = false;
      let unknown = false;
      for (const m of list) {
        if (this.ids.has(m.id)) continue;
        this.ids.add(m.id);
        this.messages.push(m);
        added = true;
        if (reconcile && m.sender_id === this.saved.memberId) this.reconcileOwn(m);
        if (m.sender_id && !this.members.some((x) => x.id === m.sender_id)) unknown = true;
      }
      if (!added) return;
      this.messages.sort((a, b) => a.id - b.id);
      if (unknown) this.refreshMembers();
      this.renderMessages();
    }

    sync() {
      this.again = true;
      if (!this.syncing) {
        this.syncing = this.runSync().finally(() => {
          this.syncing = null;
          if (this.again && !this.destroyed) this.sync();
        });
      }
      return this.syncing;
    }

    async runSync() {
      while (this.again && !this.destroyed) {
        this.again = false;
        try {
          if (!this.loaded) await this.loadLatest(); else await this.catchUp();
          this.syncError = false;
          this.renderBanner();
        } catch (e) {
          if (e.status === 401) { this.removed(); return; }
          this.syncError = true;
          this.renderBanner();
          return;
        }
      }
    }

    async loadLatest() {
      const r = await api("/rooms/messages?limit=50", { token: this.saved.token });
      if (this.destroyed) return;
      this.loaded = true;
      this.hasMore = r.has_more;
      this.addMessages(r.messages);
      this.renderMessages();
    }

    async catchUp() {
      for (let i = 0; i < 20; i++) {
        const r = await api("/rooms/messages?limit=100&after=" + this.lastId(), { token: this.saved.token });
        if (this.destroyed) return;
        this.addMessages(r.messages);
        if (!r.has_more || !r.messages.length) break;
      }
    }

    async loadOlder() {
      const first = this.messages[0];
      if (!first || this.loadingOlder) return;
      this.loadingOlder = true;
      try {
        const r = await api("/rooms/messages?limit=50&before=" + first.id, { token: this.saved.token });
        if (this.destroyed) return;
        const box = this.list;
        const prevHeight = box.scrollHeight;
        const prevTop = box.scrollTop;
        this.hasMore = r.has_more;
        this.stick = false;
        this.addMessages(r.messages, { reconcile: false });
        this.renderMessages();
        box.scrollTop = prevTop + (box.scrollHeight - prevHeight);
      } catch (e) {
        if (e.status === 401) this.removed(); else toast(e.message);
      } finally {
        this.loadingOlder = false;
      }
    }

    async refreshMembers() {
      if (this.refreshing) return;
      this.refreshing = true;
      try {
        const me = await api("/rooms/me", { token: this.saved.token });
        if (this.destroyed) return;
        this.members = me.members.slice().sort((a, b) => a.id - b.id);
        this.titleEl.textContent = me.room.name;
        this.renderHeader();
        this.renderMessages();
      } catch (e) {
        if (e.status === 401) this.removed();
      } finally {
        this.refreshing = false;
      }
    }

    removed() {
      if (this.destroyed) return;
      const saved = this.saved;
      SG.leave();
      SG.renderRemoved(saved);
    }

    // ---------- the connection ----------
    isOpen() { return !!this.ws && this.ws.readyState === 1; }

    setStatus(s) {
      this.status = s;
      if (s === "online") {
        clearTimeout(this.timers.banner);
        this.timers.banner = null;
        this.bannerOn = false;
      } else if (!this.timers.banner && !this.bannerOn) {
        // Only nag after 2 seconds, so a quick reconnect doesn't flash a banner.
        this.timers.banner = setTimeout(() => {
          this.timers.banner = null;
          this.bannerOn = true;
          this.renderBanner();
        }, 2000);
      }
      this.renderHeader();
      this.renderBanner();
    }

    connect() {
      if (this.destroyed) return;
      clearTimeout(this.timers.retry);
      const gen = ++this.gen;
      this.setStatus("connecting");
      let ws;
      try {
        ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws");
      } catch (_) {
        this.setStatus("offline");
        this.scheduleReconnect();
        return;
      }
      this.ws = ws;
      this.ready = false;
      ws.onopen = () => {
        if (gen !== this.gen) return;
        this.lastSeen = Date.now();
        ws.send(JSON.stringify({ type: "auth", token: this.saved.token }));
      };
      ws.onmessage = (ev) => {
        if (gen !== this.gen) return;
        this.lastSeen = Date.now();
        let frame;
        try { frame = JSON.parse(ev.data); } catch (_) { return; }
        this.onFrame(frame);
      };
      ws.onclose = (ev) => { if (gen === this.gen) this.onClosed(ev.code); };
      ws.onerror = () => { /* onclose follows */ };
    }

    scheduleReconnect() {
      if (this.destroyed) return;
      const base = BACKOFF[Math.min(this.attempt, BACKOFF.length - 1)];
      this.attempt++;
      clearTimeout(this.timers.retry);
      this.timers.retry = setTimeout(() => this.connect(), base * (0.8 + Math.random() * 0.4));
    }

    connectNow() {
      if (this.destroyed || this.isOpen() || (this.ws && this.ws.readyState === 0)) return;
      this.attempt = 0;
      this.connect();
    }

    forceReconnect() {
      try { this.ws && this.ws.close(); } catch (_) { /* already closed */ }
      this.ready = false;
      this.online.clear();
      this.stopHeartbeat();
      this.attempt = 0;
      this.connect();
    }

    onClosed(code) {
      this.ready = false;
      this.online.clear();
      this.stopHeartbeat();
      if (code === 4403) { this.removed(); return; }
      this.setStatus("offline");
      if (code === 4401) {
        // Bad token, or removed while we were away. Ask the server which.
        api("/rooms/me", { token: this.saved.token })
          .then(() => this.scheduleReconnect())
          .catch((e) => { if (e.status === 401) this.removed(); else this.scheduleReconnect(); });
        return;
      }
      this.scheduleReconnect();
    }

    onFrame(f) {
      switch (f.type) {
        case "ready":
          this.ready = true;
          this.attempt = 0;
          this.online = new Set(f.online);
          this.setStatus("online");
          this.startHeartbeat();
          this.sync().then(() => this.flush());
          break;
        case "presence":
          this.online = new Set(f.online);
          this.renderHeader();
          if (f.online.some((id) => !this.members.some((m) => m.id === id))) this.refreshMembers();
          break;
        case "message":
          this.onLive(f);
          break;
        case "update":
          this.applyUpdate(f.message);
          break;
        case "removed":
          this.removed();
          break;
        case "error": {
          const p = this.pending.find((x) => x.state === "sending" && !x.photo);
          if (p) { clearTimeout(p.timer); p.state = "failed"; this.renderMessages(); }
          toast(f.detail || "Something went wrong.");
          break;
        }
        default:
          break; // pong and anything newer than this client
      }
    }

    onLive(f) {
      const m = f.message;
      const mine = m.sender_id === this.saved.memberId;
      let matched = false;
      if (f.client_id) {
        const p = this.pending.find((x) => x.clientId === f.client_id);
        if (p) { this.removePending(p); matched = true; }
      }
      if (mine) this.stick = true;
      const wasNew = !this.ids.has(m.id);
      this.addMessages([m], { reconcile: !matched });
      if (wasNew && !mine && !this.stick) this.jump.hidden = false;
    }

    // ---------- keeping the connection honest (phones are cruel) ----------
    startHeartbeat() {
      this.stopHeartbeat();
      this.timers.hb = setInterval(() => this.heartbeat(), HEARTBEAT);
    }

    stopHeartbeat() {
      clearInterval(this.timers.hb);
      clearTimeout(this.timers.alive);
    }

    heartbeat() {
      if (!this.isOpen()) return;
      if (Date.now() - this.lastSeen > STALE_AFTER) { this.forceReconnect(); return; }
      try { this.ws.send(JSON.stringify({ type: "ping" })); } catch (_) { this.forceReconnect(); }
    }

    // After the phone wakes up the socket often looks open but is dead. Ping it and
    // if nothing comes back within 4 seconds, start over.
    checkAlive() {
      if (!this.isOpen()) { this.connectNow(); return; }
      const before = this.lastSeen;
      try { this.ws.send(JSON.stringify({ type: "ping" })); } catch (_) { this.forceReconnect(); return; }
      clearTimeout(this.timers.alive);
      this.timers.alive = setTimeout(() => { if (this.lastSeen === before) this.forceReconnect(); }, 4000);
    }

    bindEnvironment() {
      this.onWake = () => { if (!document.hidden) this.checkAlive(); };
      this.onOnline = () => this.connectNow();
      document.addEventListener("visibilitychange", this.onWake);
      window.addEventListener("pageshow", this.onWake);
      window.addEventListener("online", this.onOnline);

      // The on-screen keyboard shrinks the *visual* viewport. Track it so the
      // composer stays above the keyboard instead of hiding behind it.
      const root = document.documentElement;
      root.classList.add("chat-open");
      this.vv = window.visualViewport;
      this.onViewport = () => {
        if (this.vv.scale > 1.01) return; // pinch-zoomed in on a photo: leave the layout alone
        root.style.setProperty("--vvh", this.vv.height + "px");
        root.style.setProperty("--vvt", this.vv.offsetTop + "px");
        root.classList.toggle("kb-open", window.innerHeight - this.vv.height > 120);
        if (this.stick && this.list) this.list.scrollTop = this.list.scrollHeight;
      };
      if (this.vv) {
        this.vv.addEventListener("resize", this.onViewport);
        this.vv.addEventListener("scroll", this.onViewport);
        this.onViewport();
      }
    }
  }

  SG.Chat = Chat;
  SG.fmt = { timeLabel, uid };

  SG.leave = () => {
    if (active) { active.destroy(); active = null; }
  };

  SG.openChat = (id) => {
    const saved = getRoom(id);
    if (!saved) { location.hash = "#/"; return; }
    active = new Chat(saved);
    active.start();
  };
})();
