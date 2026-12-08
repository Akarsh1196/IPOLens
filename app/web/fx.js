/* IPOLens motion effects. Plain JavaScript, no libraries, no external requests.
   Everything here is decoration: if this file fails to load, the app still works.
   If the operating system asks for reduced motion, every effect is skipped. */
"use strict";
(() => {
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const FX = { reduce };
  window.FX = FX;
  const raf = requestAnimationFrame;
  const easeOut = t => 1 - Math.pow(1 - t, 4);

  // --------------------------------------------- decode/scramble a heading
  const GLYPHS = "<>/\\[]{}=+*#_-01";
  FX.scramble = el => {
    if (reduce || !el || el.dataset.fxDone) return;
    const final = el.textContent;
    el.dataset.fxDone = "1";
    let frame = 0;
    const end = 10 + final.length * 1.4;
    const tick = () => {
      let out = "";
      for (let i = 0; i < final.length; i++) {
        const ch = final[i];
        out += ch === " " || frame >= 6 + i * 1.4 ? ch : GLYPHS[(Math.random() * GLYPHS.length) | 0];
      }
      el.textContent = out;
      if (++frame <= end && !stop) raf(tick); else el.textContent = final;
    };
    let stop = false;
    // Safety net: background tabs pause animation frames; the real text must always come back.
    setTimeout(() => { stop = true; el.textContent = final; }, end * 16 + 400);
    tick();
  };

  // ------------------------------------------------------ count numbers up
  FX.countUp = (el, ms = 1100) => {
    const target = Number(el.textContent);
    if (reduce || !Number.isFinite(target) || target === 0 || !/^\d+$/.test(el.textContent.trim())) return;
    const t0 = performance.now();
    const tick = now => {
      const p = Math.min(1, (now - t0) / ms);
      if (stop) return;
      el.textContent = Math.round(target * easeOut(p));
      if (p < 1) raf(tick);
    };
    let stop = false;
    el.textContent = "0";
    raf(tick);
    setTimeout(() => { stop = true; el.textContent = String(target); }, ms + 400);
  };

  // ------------------------------------------------------------ typewriter
  FX.type = (el, ms = 1100) => {
    if (reduce || !el) return;
    const text = el.textContent;
    const perFrame = Math.max(1, Math.ceil(text.length / (ms / 16)));
    let i = 0;
    el.textContent = "";
    el.classList.add("typing");
    const tick = () => {
      if (i >= text.length) return;
      i = Math.min(text.length, i + perFrame);
      el.textContent = text.slice(0, i);
      if (i < text.length) raf(tick); else el.classList.remove("typing");
    };
    raf(tick);
    setTimeout(() => { if (i < text.length) { i = text.length; el.textContent = text; el.classList.remove("typing"); } }, ms + 500);
  };

  // ------------------------------------------------ page leave / page enter
  FX.leave = el => {
    if (reduce || !el.firstChild || !el.animate) return Promise.resolve();
    return el.animate([{ opacity: 1, transform: "none", filter: "none" }, { opacity: 0, transform: "translateY(-8px)", filter: "blur(4px)" }],
      { duration: 160, easing: "ease-in" }).finished.catch(() => {});
  };
  FX.enter = el => {
    FX.scramble(el.querySelector("h1"));
    el.querySelectorAll(".stat .num").forEach(n => FX.countUp(n));
  };

  // Scroll the highlighted passage into view inside the source drawer.
  FX.focusMark = () => {
    const m = document.querySelector("#drawer mark");
    if (m) m.scrollIntoView({ block: "center", behavior: reduce ? "auto" : "smooth" });
  };

  if (reduce) return;

  // ------------------------- stagger index (--i) for things added to the page
  const STAGGER = ".grid > *, .cards > *, tr, .checks > label, .chip, details, nav a, .answer > *";
  const indexNode = n => {
    if (!n.parentElement) return;
    const sibs = [...n.parentElement.children].filter(c => c.matches(STAGGER));
    n.style.setProperty("--i", Math.min(sibs.indexOf(n), 24));
  };
  const scan = root => {
    if (root.nodeType !== 1) return;
    if (root.matches(STAGGER)) indexNode(root);
    root.querySelectorAll(STAGGER).forEach(indexNode);
  };
  new MutationObserver(muts => muts.forEach(m => m.addedNodes.forEach(scan)))
    .observe(document.body, { childList: true, subtree: true });
  document.addEventListener("DOMContentLoaded", () => scan(document.body));

  // ------------------- cursor glow, card spotlight + tilt, magnetic buttons
  const glow = document.createElement("div");
  glow.className = "fx-glow";
  glow.setAttribute("aria-hidden", "true");
  let gx = innerWidth / 2, gy = innerHeight / 3, tx = gx, ty = gy, glowing = false;
  const moveGlow = () => {
    gx += (tx - gx) * 0.12; gy += (ty - gy) * 0.12;
    glow.style.transform = `translate(${gx}px, ${gy}px)`;
    if (Math.abs(tx - gx) + Math.abs(ty - gy) > 0.5) raf(moveGlow); else glowing = false;
  };
  let tilted = null, magnet = null;
  const resetTilt = () => { if (tilted) { tilted.style.setProperty("--rx", "0deg"); tilted.style.setProperty("--ry", "0deg"); tilted = null; } };
  const resetMagnet = () => { if (magnet) { magnet.style.setProperty("--tx", "0px"); magnet.style.setProperty("--ty", "0px"); magnet = null; } };

  document.addEventListener("pointermove", e => {
    tx = e.clientX; ty = e.clientY;
    if (!glowing) { glowing = true; raf(moveGlow); }

    const spot = e.target.closest?.(".stat, .card-link, .panel");
    if (spot) {
      const r = spot.getBoundingClientRect();
      spot.style.setProperty("--mx", `${e.clientX - r.left}px`);
      spot.style.setProperty("--my", `${e.clientY - r.top}px`);
    }
    const tilt = e.target.closest?.(".stat, .card-link");
    if (tilt !== tilted) resetTilt();
    if (tilt) {
      const r = tilt.getBoundingClientRect();
      const px = (e.clientX - r.left) / r.width - 0.5, py = (e.clientY - r.top) / r.height - 0.5;
      tilt.style.setProperty("--rx", `${(-py * 7).toFixed(2)}deg`);
      tilt.style.setProperty("--ry", `${(px * 9).toFixed(2)}deg`);
      tilted = tilt;
    }
    const mag = e.target.closest?.(".btn.primary");
    if (mag !== magnet) resetMagnet();
    if (mag && !mag.disabled) {
      const r = mag.getBoundingClientRect();
      mag.style.setProperty("--tx", `${((e.clientX - r.left - r.width / 2) * 0.18).toFixed(1)}px`);
      mag.style.setProperty("--ty", `${((e.clientY - r.top - r.height / 2) * 0.3).toFixed(1)}px`);
      magnet = mag;
    }
  }, { passive: true });
  document.addEventListener("pointerleave", () => { resetTilt(); resetMagnet(); });

  // ------------------------------------------------------------- ripples
  document.addEventListener("pointerdown", e => {
    const host = e.target.closest?.(".btn, .chip, nav a");
    if (!host || host.disabled) return;
    const r = host.getBoundingClientRect(), size = Math.max(r.width, r.height) * 2.2;
    const dot = document.createElement("span");
    dot.className = "fx-ripple";
    dot.style.width = dot.style.height = `${size}px`;
    dot.style.left = `${e.clientX - r.left - size / 2}px`;
    dot.style.top = `${e.clientY - r.top - size / 2}px`;
    host.append(dot);
    dot.addEventListener("animationend", () => dot.remove());
  });

  // ------------------------------------------------ boot sequence (once)
  const boot = () => {
    document.body.prepend(glow);
    let seen = false;
    try { seen = sessionStorage.getItem("ipolens-booted") === "1"; sessionStorage.setItem("ipolens-booted", "1"); } catch (e) { seen = true; }
    if (seen) return;
    const lines = ["mounting filing store", "loading vector index", "arming prompt-injection guard", "calibrating GMP backtest", "ready: information only, not advice"];
    const wrap = document.createElement("div");
    wrap.className = "fx-boot";
    wrap.setAttribute("aria-hidden", "true");
    const inner = document.createElement("div");
    inner.className = "fx-boot-inner";
    const logo = document.createElement("div");
    logo.className = "fx-boot-logo";
    const b = document.createElement("b");
    b.textContent = "Lens";
    logo.append("IPO", b);
    const bar = document.createElement("div");
    bar.className = "fx-boot-bar";
    const fill = document.createElement("div");
    bar.append(fill);
    inner.append(logo);
    wrap.append(inner);
    document.body.append(wrap);
    let done = false;
    const finish = () => {
      if (done) return;
      done = true;
      wrap.classList.add("done");
      setTimeout(() => wrap.remove(), 550);
    };
    wrap.addEventListener("click", finish);
    document.addEventListener("keydown", finish, { once: true });
    lines.forEach((text, i) => setTimeout(() => {
      if (done) return;
      const ln = document.createElement("div");
      ln.className = "fx-boot-line";
      const ok = document.createElement("span");
      ok.className = "ok";
      ok.textContent = i === lines.length - 1 ? "  >" : "  [ok]";
      ln.append(`> ${text}`, ok);
      inner.insertBefore(ln, bar.parentNode === inner ? bar : null);
      if (!bar.parentNode) inner.append(bar);
      fill.style.width = `${((i + 1) / lines.length) * 100}%`;
    }, 180 + i * 190));
    setTimeout(finish, 180 + lines.length * 190 + 380);
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})();
