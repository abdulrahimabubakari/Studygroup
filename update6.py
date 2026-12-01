import pathlib

def w(path, text, mode="w"):
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, mode, encoding="utf-8", newline="\n") as f:
        f.write(text.lstrip("\n"))
    print("wrote" if mode == "w" else "appended to", p)

w("static/app.js", r'''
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
      if (e.status === 401) renderRemoved(saved);
      else renderRoom(saved, null, "Can't reach the server. Showing what this phone remembers.");
    }
  }

  function inviteLink(room) {
    return location.origin + "/#/join/" + room.code;
  }

  async function copyInvite(room) {
    try { await navigator.clipboard.writeText(inviteLink(room)); toast("Invite link copied"); }
    catch (_) { toast("Press and hold the code to copy it"); }
  }

  async function shareInvite(room) {
    try {
      await navigator.share({
        title: "Study Group",
        text: 'Join my study room "' + room.name + '". Code: ' + room.code,
        url: inviteLink(room),
      });
    } catch (_) { /* cancelled */ }
  }

  function renderRoom(saved, me, banner) {
    const members = me ? me.members.slice().sort((a, b) => a.id - b.id) : [];
    const taken = me ? members.length : 1;
    const max = me ? me.max_members : SEATS;
    const meId = saved.memberId;
    const canManage = saved.isCreator && !!me;

    const seats = [];
    for (let i = 0; i < max; i++) {
      seats.push(h("span", { class: "seat" + (i < taken ? " taken c" + (i % 5) : ""), "aria-hidden": "true" }));
    }

    const buttons = [h("button", { class: "btn small", type: "button", onclick: () => copyInvite(saved) }, "Copy link")];
    if (navigator.share) buttons.push(h("button", { class: "btn small primary", type: "button", onclick: () => shareInvite(saved) }, "Share"));

    setScreen(
      h("a", { class: "back", href: "#/" }, "‹ Rooms"),
      h("h1", {}, saved.name),
      banner ? h("p", { class: "banner", role: "alert" }, banner) : null,
      h("section", { class: "pass", "aria-label": "Room code" },
        h("p", { class: "pass-label" }, "Room code"),
        h("p", { class: "pass-code" }, saved.code),
        h("div", { class: "pass-cut" }),
        h("div", { class: "pass-row" },
          h("div", { class: "seats" }, seats,
            h("span", { class: "seats-text" }, me ? taken + " of " + max + " seats" : "Loading seats…")),
          h("div", { class: "pass-buttons" }, buttons))),
      h("h2", {}, "In this room"),
      me
        ? h("ul", { class: "members card" }, members.map((m, i) =>
            h("li", { class: "member" },
              h("span", { class: "avatar c" + (i % 5), "aria-hidden": "true" }, Array.from(m.display_name)[0].toUpperCase()),
              h("span", { class: "member-name" }, m.display_name,
                m.id === meId ? h("span", { class: "tag" }, "you") : null,
                m.is_creator ? h("span", { class: "tag creator" }, "creator") : null),
              canManage && m.id !== meId
                ? h("button", { class: "link danger", type: "button", onclick: () => removeMember(saved, m) }, "Remove")
                : null)))
        : h("p", { class: "sub" }, "You're " + saved.displayName + "."),
      h("div", { class: "soon" }, h("p", {}, "Chat, photo questions and the study timer are coming next. For now, send the invite and get your friends in.")),
      h("div", { class: "stack" },
        canManage ? h("button", { class: "link", type: "button", onclick: () => rotateCode(saved) }, "Get a new code") : null,
        h("button", { class: "link", type: "button", onclick: () => forgetRoom(saved) }, "Remove from this phone")));
  }

  function renderRemoved(saved) {
    setScreen(
      h("a", { class: "back", href: "#/" }, "‹ Rooms"),
      h("h1", {}, "Your seat is gone"),
      h("p", { class: "sub" }, "The room creator removed your seat in " + saved.name + ". You can join again with the code if there's room."),
      h("div", { class: "actions" },
        h("button", { class: "btn primary", type: "button", onclick: () => go("#/join/" + saved.code) }, "Join again")),
      h("div", { class: "stack" },
        h("button", { class: "link", type: "button", onclick: () => forgetRoom(saved, true) }, "Remove from this phone")));
  }

  // ---------- room actions ----------
  async function removeMember(saved, m) {
    if (!confirm("Remove " + m.display_name + "? They lose their seat.")) return;
    try {
      await api("/rooms/members/" + m.id, { method: "DELETE", token: saved.token });
      toast(m.display_name + " was removed");
      viewRoom(saved.id);
    } catch (e) { toast(e.message); }
  }

  async function rotateCode(saved) {
    if (!confirm("Get a new code? The old code and old invite links stop working. People already in the room stay in.")) return;
    try {
      const room = await api("/rooms/rotate-code", { method: "POST", token: saved.token });
      upsertRoom(Object.assign({}, saved, { code: room.code }));
      toast("New code ready");
      viewRoom(saved.id);
    } catch (e) { toast(e.message); }
  }

  function forgetRoom(saved, skipConfirm) {
    if (!skipConfirm && !confirm("Remove this room from this phone? Your seat stays held, but with no way back in on this phone you'd need the creator to free it.")) return;
    removeRoom(saved.id);
    go("#/");
  }

  // ---------- routing ----------
  function route() {
    navId++;
    window.scrollTo(0, 0);
    const [name, arg] = location.hash.replace(/^#\/?/, "").split("/");
    if (name === "create") return viewCreate();
    if (name === "join") {
      let code = "";
      try { code = decodeURIComponent(arg || ""); } catch (_) { /* bad link */ }
      return viewJoin(code);
    }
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
''', "a")

print("PART 6 OF 6 COMPLETE")