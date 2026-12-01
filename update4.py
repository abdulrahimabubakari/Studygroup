import pathlib

def w(path, text, mode="w"):
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, mode, encoding="utf-8", newline="\n") as f:
        f.write(text.lstrip("\n"))
    print("wrote" if mode == "w" else "appended to", p)

w("static/style.css", r'''
:root {
  --bg: #E3F4FF;
  --surface: #FFFFFF;
  --text: #1E3A5F;
  --muted: #4A6785;
  --edge: #C6DFF0;
  --edge-deep: #A5C8E1;
  --blue: #0E8CD8;
  --blue-deep: #0A6FAE;
  --error: #B71C1C;
  --error-bg: #FFE6E6;
  --c0: #FF4B4B;
  --c1: #1CB0F6;
  --c2: #FFC800;
  --c3: #58CC02;
  --c4: #CE82FF;
  color-scheme: light;
}

* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }

body {
  margin: 0;
  min-height: 100vh;
  min-height: 100dvh;
  background: var(--bg);
  color: var(--text);
  font-family: "Nunito", ui-rounded, "SF Pro Rounded", system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  font-size: 1.0625rem;
  font-weight: 600;
  line-height: 1.5;
}

.screen {
  max-width: 30rem;
  margin: 0 auto;
  padding:
    max(1.25rem, env(safe-area-inset-top))
    max(1.25rem, env(safe-area-inset-right))
    max(2rem, env(safe-area-inset-bottom))
    max(1.25rem, env(safe-area-inset-left));
}

h1 {
  margin: 0.25rem 0 0.375rem;
  font-size: clamp(2rem, 9vw, 2.5rem);
  line-height: 1.1;
  font-weight: 900;
  letter-spacing: -0.01em;
}
h1:focus { outline: none; }
h2 { margin: 1.75rem 0 0.625rem; font-size: 1.25rem; font-weight: 800; }
p { margin: 0 0 0.75rem; }
.sub { color: var(--muted); margin-bottom: 1.25rem; }
a { color: var(--blue-deep); }
:focus-visible { outline: 3px solid var(--text); outline-offset: 3px; }

/* ---------- cards ---------- */
.card {
  padding: 1.25rem;
  background: var(--surface);
  border: 2px solid var(--edge);
  border-bottom-width: 5px;
  border-radius: 1.25rem;
}

/* ---------- buttons: chunky, they press down ---------- */
.btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  min-height: 3.25rem;
  padding: 0 1.25rem;
  background: var(--surface);
  color: var(--text);
  border: 2px solid var(--edge-deep);
  border-bottom-width: 5px;
  border-radius: 1rem;
  font: inherit;
  font-weight: 800;
  text-decoration: none;
  cursor: pointer;
}
.btn.primary { background: var(--blue); color: #fff; border-color: var(--blue-deep); }
.btn.small { width: auto; min-height: 2.75rem; padding: 0 1rem; font-size: 1rem; }
.btn:active:not([disabled]) { transform: translateY(3px); border-bottom-width: 2px; }
.btn[disabled] { opacity: 0.6; cursor: default; }

.link {
  background: none;
  border: 0;
  padding: 0.5rem 0;
  color: var(--muted);
  font: inherit;
  font-size: 1rem;
  font-weight: 700;
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}
.link.danger { color: var(--error); }
.back { display: inline-block; padding: 0.5rem 0; color: var(--muted); text-decoration: none; font-weight: 800; }

.actions { display: grid; gap: 0.875rem; margin: 1.5rem 0; }
.foot { margin-top: 1.25rem; text-align: center; color: var(--muted); }

/* ---------- room list ---------- */
.rooms { list-style: none; margin: 0 0 0.5rem; padding: 0; display: grid; gap: 0.875rem; }
.room-link {
  display: block;
  padding: 0.875rem 1.125rem;
  background: var(--surface);
  color: var(--text);
  border: 2px solid var(--edge);
  border-bottom-width: 5px;
  border-radius: 1.25rem;
  text-decoration: none;
}
.room-link:active { transform: translateY(3px); border-bottom-width: 2px; }
.room-name { display: block; font-size: 1.1875rem; font-weight: 800; }
.room-meta { display: block; color: var(--muted); font-size: 0.9375rem; }

/* ---------- forms ---------- */
.field { margin-bottom: 1.125rem; }
.field label { display: block; margin-bottom: 0.375rem; font-weight: 800; }
.field input {
  width: 100%;
  min-height: 3.25rem;
  padding: 0 1rem;
  background: var(--surface);
  color: var(--text);
  border: 2px solid var(--edge);
  border-radius: 1rem;
  font: inherit;
  font-size: 1.0625rem; /* 16px+ stops iOS from zooming on focus */
  font-weight: 700;
}
.field input:focus { outline: none; border-color: var(--blue); box-shadow: 0 0 0 4px rgba(14, 140, 216, 0.2); }
.field input::placeholder { color: #7C93AB; font-weight: 600; }
.field input.code { font-size: 1.375rem; font-weight: 900; letter-spacing: 0.08em; text-align: center; text-transform: uppercase; }
.field input.code::placeholder { letter-spacing: 0.04em; font-size: 1.125rem; }
.hint { margin: 0.375rem 0 0; color: var(--muted); font-size: 0.9375rem; }
.error { margin: 0 0 0.75rem; color: var(--error); font-weight: 800; }
.error:empty { display: none; }

/* ---------- the room pass: a ticket with one colour per seat ---------- */
.pass {
  position: relative;
  margin: 1rem 0 0.5rem;
  padding: 1.125rem 1.25rem 1.125rem;
  background: var(--surface);
  border: 2px solid var(--edge);
  border-bottom-width: 5px;
  border-radius: 1.25rem;
}
.pass-label { margin: 0; color: var(--muted); font-size: 0.9375rem; }
.pass-code {
  margin: 0.125rem 0 0;
  color: var(--blue-deep);
  font-size: clamp(1.125rem, 6.6vw, 2rem);
  font-weight: 900;
  letter-spacing: 0.06em;
  white-space: nowrap;
  user-select: all;
}
.pass-cut { position: relative; height: 0; margin: 1rem -1.25rem; border-top: 3px dashed var(--edge); }
.pass-cut::before, .pass-cut::after {
  content: "";
  position: absolute;
  top: -1rem;
  width: 2rem;
  height: 2rem;
  border-radius: 50%;
  background: var(--bg);
}
.pass-cut::before { left: -1rem; }
.pass-cut::after { right: -1rem; }
.pass-row { display: flex; align-items: center; justify-content: space-between; gap: 0.75rem; flex-wrap: wrap; }
.seats { display: flex; align-items: center; gap: 0.4375rem; }
.seat { width: 1.25rem; height: 1.25rem; border-radius: 50%; background: var(--bg); border: 3px solid var(--edge); }
.seat.taken { border-color: transparent; box-shadow: inset 0 -3px 0 rgba(0, 0, 0, 0.16); }
.seat.c0, .avatar.c0 { background: var(--c0); }
.seat.c1, .avatar.c1 { background: var(--c1); }
.seat.c2, .avatar.c2 { background: var(--c2); }
.seat.c3, .avatar.c3 { background: var(--c3); }
.seat.c4, .avatar.c4 { background: var(--c4); }
.seats-text { margin-left: 0.375rem; color: var(--muted); font-size: 0.9375rem; font-weight: 700; }
.pass-buttons { display: flex; gap: 0.5rem; }

/* ---------- members ---------- */
.members { list-style: none; margin: 0; padding: 0.25rem 1.125rem; }
.member { display: flex; align-items: center; gap: 0.75rem; padding: 0.625rem 0; border-bottom: 2px solid var(--bg); }
.member:last-child { border-bottom: 0; }
.avatar {
  flex: none;
  display: grid;
  place-items: center;
  width: 2.75rem;
  height: 2.75rem;
  border-radius: 50%;
  color: #12263F;
  font-weight: 900;
  box-shadow: inset 0 -3px 0 rgba(0, 0, 0, 0.16);
}
.member-name { flex: 1; min-width: 0; overflow-wrap: anywhere; font-weight: 800; }
.tag {
  margin-left: 0.5rem;
  padding: 0.0625rem 0.625rem;
  border-radius: 999px;
  background: var(--bg);
  color: var(--muted);
  font-size: 0.8125rem;
  font-weight: 800;
  white-space: nowrap;
}
.tag.creator { background: #FFF1B8; color: #6B4E00; }

.soon { margin: 1.5rem 0; padding: 1rem 1.125rem; border: 2px dashed var(--edge-deep); border-radius: 1.25rem; color: var(--muted); }
.soon p { margin: 0; }
.banner { margin: 0.5rem 0 0; padding: 0.625rem 0.875rem; background: var(--error-bg); border: 2px solid #FFB4B4; border-radius: 1rem; color: var(--error); font-weight: 800; }
.stack { display: grid; gap: 0.25rem; margin-top: 1.25rem; justify-items: start; }

/* ---------- toast ---------- */
#toast {
  position: fixed;
  left: 50%;
  bottom: calc(1.5rem + env(safe-area-inset-bottom));
  transform: translateX(-50%);
  max-width: calc(100vw - 2.5rem);
  padding: 0.75rem 1.125rem;
  background: var(--text);
  color: #fff;
  border-radius: 1rem;
  font-weight: 800;
  opacity: 0;
  pointer-events: none;
}
#toast.show { opacity: 1; }
@media (prefers-reduced-motion: no-preference) {
  #toast { transition: opacity 0.2s ease; }
  .btn, .room-link { transition: transform 0.05s ease; }
}

.noscript { padding: 1.5rem; }
''')

print("PART 4 OF 6 COMPLETE")