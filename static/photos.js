// Photo questions and answers. Adds methods to the Chat class from chat.js.
(() => {
  "use strict";

  const SG = window.SG;
  const { h, api, toast } = SG;
  const { timeLabel, uid } = SG.fmt;
  const MAX_SIDE = 1600;
  const MAX_BYTES = 5 * 1024 * 1024;

  // Phone photos are huge. Shrink them here first: it saves mobile data, keeps us
  // under the 5 MB limit, and drawing to a canvas drops the hidden location data.
  async function prepareImage(file) {
    const url = URL.createObjectURL(file);
    try {
      const img = new Image();
      img.src = url;
      await img.decode(); // browsers apply the camera's rotation when decoding an <img>
      const scale = Math.min(1, MAX_SIDE / Math.max(img.naturalWidth, img.naturalHeight));
      const canvas = document.createElement("canvas");
      canvas.width = Math.max(1, Math.round(img.naturalWidth * scale));
      canvas.height = Math.max(1, Math.round(img.naturalHeight * scale));
      const ctx = canvas.getContext("2d");
      ctx.fillStyle = "#fff";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.85));
      if (blob) return blob;
    } catch (_) {
      /* fall through to the original file */
    } finally {
      URL.revokeObjectURL(url);
    }
    if (file.size <= MAX_BYTES && /^image\/(jpeg|png|webp)$/.test(file.type)) return file;
    throw new Error("We couldn't read that photo. Try a screenshot or a different picture.");
  }

  Object.assign(SG.Chat.prototype, {
    // ---------- answering ----------
    setReply(question) {
      this.replyTo = question || null;
      if (this.replyChip) {
        this.replyChip.replaceChildren();
        this.replyChip.hidden = !question;
        if (question) {
          this.replyChip.append(
            h("span", {}, "Answering " + (question.sender_id === this.saved.memberId ? "your" : question.sender_name + "'s") + " question"),
            h("button", { class: "link", type: "button", "aria-label": "Cancel answer", onclick: () => this.setReply(null) }, "✕"));
        }
      }
      this.input.placeholder = question ? "Write an answer" : "Message";
      if (question) this.input.focus();
    },

    // ---------- showing photos ----------
    imageEl(url, alt) {
      return h("img", {
        class: "photo", src: url, alt, loading: "lazy",
        onclick: () => this.openLightbox(url),
        onload: () => { if (this.stick && this.list) this.list.scrollTop = this.list.scrollHeight; },
      });
    },

    photoCard(m) {
      const mine = m.sender_id === this.saved.memberId;
      const isQuestion = m.kind === "question";
      const answers = this.messages.filter((a) => a.kind === "answer" && a.parent_id === m.id);
      const waiting = this.pending.filter((p) => p.parentId === m.id);
      const canResolve = isQuestion && (mine || this.saved.isCreator);
      return h("article", { class: "qcard" + (m.resolved ? " resolved" : "") },
        h("div", { class: "meta" },
          mine ? null : h("span", { class: "sdot " + this.colorClass(m.sender_id) }),
          (mine ? "You" : m.sender_name) + " · " + timeLabel(new Date(m.created_at)),
          h("span", { class: "tag " + (m.resolved ? "ok" : "ask") }, m.resolved ? "Resolved ✓" : isQuestion ? "Question" : "Answer")),
        m.image_url ? this.imageEl(m.image_url, isQuestion ? "Photo question" : "Photo answer") : null,
        m.text ? h("p", { class: "caption" }, m.text) : null,
        isQuestion ? h("div", { class: "qactions" },
          m.resolved ? null : h("button", { class: "btn small primary", type: "button", onclick: () => this.setReply(m) }, "Answer"),
          canResolve ? h("button", { class: "link", type: "button", onclick: () => this.toggleResolved(m) }, m.resolved ? "Reopen" : "Mark resolved") : null) : null,
        answers.length || waiting.length
          ? h("div", { class: "answers" }, answers.map((a) => this.answerRow(a)), waiting.map((p) => this.waitingRow(p)))
          : null);
    },

    answerRow(a) {
      const mine = a.sender_id === this.saved.memberId;
      return h("div", { class: "answer" },
        h("div", { class: "meta" },
          mine ? null : h("span", { class: "sdot " + this.colorClass(a.sender_id) }),
          (mine ? "You" : a.sender_name) + " · " + timeLabel(new Date(a.created_at))),
        a.image_url ? this.imageEl(a.image_url, "Photo answer") : null,
        a.text ? h("p", { class: "answer-text" }, a.text) : null);
    },

    waitingRow(p) {
      return h("div", { class: "answer waiting" },
        p.photo ? h("img", { class: "photo", src: p.previewUrl, alt: "Photo being sent" }) : null,
        p.photo ? (p.caption ? h("p", { class: "answer-text" }, p.caption) : null) : h("p", { class: "answer-text" }, p.text),
        p.photo ? this.photoNote(p) : this.pendingNote(p));
    },

    pendingPhotoCard(p) {
      return h("article", { class: "qcard pending" },
        h("div", { class: "meta" }, "You · " + timeLabel(new Date(p.at))),
        h("img", { class: "photo", src: p.previewUrl, alt: "Photo being sent" }),
        p.caption ? h("p", { class: "caption" }, p.caption) : null,
        this.photoNote(p));
    },

    photoNote(p) {
      if (p.state === "failed") {
        return h("div", { class: "photo-fail" },
          h("span", { class: "state" }, p.error || "Not sent."),
          h("button", { class: "link retry", type: "button", onclick: () => this.uploadPhoto(p) }, "Retry"),
          h("button", { class: "link", type: "button", onclick: () => this.discardPhoto(p) }, "Discard"));
      }
      return h("span", { class: "state" }, "Sending photo…");
    },

    // ---------- choosing and sending a photo ----------
    async beginPhoto(file) {
      if (!file) return;
      const sheet = this.openSheet();
      let blob;
      try {
        blob = await prepareImage(file);
      } catch (e) {
        this.closeSheet();
        toast(e.message);
        return;
      }
      if (this.destroyed || !this.sheetEl) return;
      sheet.ready(blob);
    },

    openSheet() {
      this.closeSheet();
      const asAnswer = !!this.replyTo;
      const preview = h("img", { class: "sheet-preview", alt: "Your photo" });
      const status = h("p", { class: "state" }, "Preparing photo…");
      const caption = h("textarea", {
        class: "compose-input", rows: "2", maxlength: "500", "aria-label": "Caption",
        placeholder: asAnswer ? "Add a note (optional)" : "What do you need help with? (optional)",
      });
      const send = h("button", { class: "btn primary", type: "button", disabled: true }, asAnswer ? "Send answer" : "Ask the group");
      const cancel = h("button", { class: "btn", type: "button", onclick: () => this.closeSheet() }, "Cancel");
      this.sheetEl = h("div", { class: "sheet-backdrop", role: "dialog", "aria-modal": "true", "aria-label": asAnswer ? "Send a photo answer" : "Ask with a photo" },
        h("div", { class: "sheet" }, preview, status, caption, h("div", { class: "sheet-actions" }, cancel, send)));
      document.body.append(this.sheetEl);
      return {
        ready: (blob) => {
          this.sheetUrl = URL.createObjectURL(blob);
          preview.src = this.sheetUrl;
          status.remove();
          send.disabled = false;
          send.onclick = () => this.queuePhoto(blob, caption.value.trim(), this.sheetUrl);
        },
      };
    },

    closeSheet() {
      if (this.sheetEl) this.sheetEl.remove();
      if (this.sheetUrl) URL.revokeObjectURL(this.sheetUrl);
      this.sheetEl = null;
      this.sheetUrl = null;
    },

    queuePhoto(blob, caption, previewUrl) {
      const p = {
        clientId: uid(), photo: true, blob, caption, previewUrl, error: null,
        parentId: this.replyTo ? this.replyTo.id : null, state: "sending", at: Date.now(),
      };
      this.sheetUrl = null; // the pending photo owns the preview from here on
      this.closeSheet();
      this.pending.push(p);
      this.setReply(null);
      this.stick = true;
      this.uploadPhoto(p);
    },

    async uploadPhoto(p) {
      p.state = "sending";
      p.error = null;
      this.renderMessages();
      const headers = {
        Authorization: "Bearer " + this.saved.token,
        "Content-Type": p.blob.type || "image/jpeg",
        "X-Client-Id": p.clientId, // a retry after a lost reply won't post twice
        "X-Caption": encodeURIComponent(p.caption || ""),
      };
      if (p.parentId) headers["X-Parent-Id"] = String(p.parentId);
      let res;
      try {
        res = await fetch("/rooms/photos", { method: "POST", headers, body: p.blob });
      } catch (_) {
        this.photoFailed(p, "No connection.");
        return;
      }
      if (this.destroyed) return;
      let data = null;
      try { data = await res.json(); } catch (_) { /* no body */ }
      if (res.status === 401) { this.removed(); return; }
      if (!res.ok) {
        this.photoFailed(p, data && typeof data.detail === "string" ? data.detail : "Couldn't send that photo.");
        return;
      }
      this.discardPhoto(p, false);
      this.addMessages([data]);
    },

    photoFailed(p, message) {
      if (this.destroyed || !this.pending.includes(p)) return;
      p.state = "failed";
      p.error = message;
      this.renderMessages();
    },

    discardPhoto(p, rerender = true) {
      this.removePending(p);
      if (rerender) this.renderMessages();
    },

    // ---------- resolving and live updates ----------
    async toggleResolved(m) {
      try {
        const saved = await api("/rooms/messages/" + m.id + "/resolve", {
          method: "POST", token: this.saved.token, body: { resolved: !m.resolved },
        });
        this.applyUpdate(saved);
      } catch (e) {
        toast(e.message);
      }
    },

    applyUpdate(m) {
      const i = this.messages.findIndex((x) => x.id === m.id);
      if (i < 0) return;
      this.messages[i] = m;
      this.renderMessages();
    },

    // ---------- full-screen viewing ----------
    openLightbox(url) {
      this.closeLightbox();
      const close = () => this.closeLightbox();
      this.lightboxKey = (e) => { if (e.key === "Escape") close(); };
      document.addEventListener("keydown", this.lightboxKey);
      this.lightbox = h("div", { class: "lightbox", role: "dialog", "aria-modal": "true", "aria-label": "Photo", onclick: close },
        h("img", { src: url, alt: "Photo, full size" }),
        h("button", { class: "lightbox-close", type: "button", "aria-label": "Close", onclick: close }, "✕"));
      document.body.append(this.lightbox);
    },

    closeLightbox() {
      if (this.lightbox) this.lightbox.remove();
      if (this.lightboxKey) document.removeEventListener("keydown", this.lightboxKey);
      this.lightbox = null;
      this.lightboxKey = null;
    },

    cleanupPhotos() {
      this.closeSheet();
      this.closeLightbox();
      this.pending.forEach((p) => { if (p.previewUrl) URL.revokeObjectURL(p.previewUrl); });
    },
  });
})();
