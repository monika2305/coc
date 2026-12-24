import { drawBox } from "./glassBox";
import { createNameBoxes } from "./nameBoxes";

// Glass boxes adrift behind the page. The pointer pushes them, a drag throws
// them, and scrolling carries them along.

const CONTROLS = "a, button, input, label, .decide-card";
const TOP_SPEED = 1600; // px per second

const clamp = (v, low, high) => Math.min(high, Math.max(low, v));

// Where each box lives, as fractions of the screen, and its size. They stay by
// the sides, clear of the text, and wander back there after being thrown.
const LAYOUT = [[0.02, 0.62, 0.1], [0.97, 0.3, 0.12], [0.99, 0.86, 0.07], [0.05, 0.16, 0.055], [0.9, 0.62, 0.04]];

// Specks of glitter: place, phase, and how far each follows the scroll.
const GLITTER = Array.from({ length: 90 }, () => ({ x: Math.random(), y: Math.random(), phase: Math.random() * 6.3, depth: 0.1 + Math.random() * 0.25 }));

export function startFloatingBoxes(canvas, { page, still }) {
  const ctx = canvas.getContext("2d");
  if (!ctx) return { destroy() {} };

  let width = 0;
  let height = 0;
  let boxes = [];

  const resize = () => {
    const before = { width, height };
    width = canvas.clientWidth;
    height = canvas.clientHeight;
    const scale = Math.min(1.5, window.devicePixelRatio || 1);
    canvas.width = width * scale;
    canvas.height = height * scale;
    ctx.setTransform(scale, 0, 0, scale, 0, 0);
    if (!boxes.length) {
      const unit = clamp((width + height) / 2, 480, 1300);
      boxes = LAYOUT.slice(0, width < 700 ? 3 : 5).map(([x, y, size], i) => ({
        x: x * width, y: y * height, r: size * unit,
        vx: 0, vy: 0, home: x, driftY: i % 2 ? 9 : -9,
        a: i, b: i * 0.7, spin: 0,
      }));
    } else {
      boxes.forEach((box) => {
        box.x *= width / before.width;
        box.y *= height / before.height;
      });
    }
  };

  let held = null;
  const pointer = { x: 0, y: 0, at: 0 };
  const under = (x, y) => boxes.findLast((box) => Math.hypot(box.x - x, box.y - y) < box.r);

  const down = (event) => {
    if (event.button || opacity < 0.5 || event.target.closest(CONTROLS)) return;
    held = under(event.clientX, event.clientY) || null;
    if (held) page.style.cursor = "grabbing";
  };
  const move = (event) => {
    const dx = event.clientX - pointer.x;
    const dy = event.clientY - pointer.y;
    const dt = clamp((event.timeStamp - pointer.at) / 1000, 0.008, 0.1);
    const fresh = event.timeStamp - pointer.at < 200;
    Object.assign(pointer, { x: event.clientX, y: event.clientY, at: event.timeStamp });
    if (!fresh) return;
    if (held) {
      held.x += dx;
      held.y += dy;
      held.vx = dx / dt;
      held.vy = dy / dt;
      return;
    }
    const near = under(event.clientX, event.clientY);
    page.style.cursor = near && opacity > 0.5 ? "grab" : "";
    if (near && !still) {
      near.vx += dx * 3;
      near.vy += dy * 3;
    }
  };
  const release = (event) => {
    if (!held) return;
    // Held in place before letting go: drop it, don't throw it.
    if (still || event.timeStamp - pointer.at > 90) held.vx = held.vy = 0;
    held = null;
    page.style.cursor = "";
  };
  const keepFromSelecting = (event) => { if (held) event.preventDefault(); };

  let scrolled = window.scrollY;
  const scroll = () => {
    const by = clamp(window.scrollY - scrolled, -120, 120);
    scrolled = window.scrollY;
    if (!still) boxes.forEach((box) => { if (box !== held) box.vy -= by * 90 / box.r; });
  };

  const step = (dt) => {
    boxes.forEach((box) => {
      if (box === held) return;
      const settle = Math.min(1, dt * 1.1);
      box.vx += ((still ? 0 : (box.home * width - box.x) * 0.35) - box.vx) * settle;
      box.vy += ((still ? 0 : box.driftY) - box.vy) * settle;
      box.vx = clamp(box.vx, -TOP_SPEED, TOP_SPEED);
      box.vy = clamp(box.vy, -TOP_SPEED, TOP_SPEED);
      box.x += box.vx * dt;
      box.y += box.vy * dt;
      // The sides are walls. Top and bottom wrap, so scrolling never piles them up.
      if ((box.x < 0 && box.vx < 0) || (box.x > width && box.vx > 0)) box.vx *= -0.7;
      box.x = clamp(box.x, 0, width);
      if (box.y < -box.r) box.y = height + box.r;
      else if (box.y > height + box.r) box.y = -box.r;
    });

    boxes.forEach((one, i) => boxes.slice(i + 1).forEach((two) => {
      const dx = two.x - one.x;
      const dy = two.y - one.y;
      const apart = Math.hypot(dx, dy) || 1;
      const overlap = one.r + two.r - apart;
      if (overlap <= 0 || still) return;
      const nx = dx / apart;
      const ny = dy / apart;
      if (one !== held) { one.x -= nx * overlap / 2; one.y -= ny * overlap / 2; }
      if (two !== held) { two.x += nx * overlap / 2; two.y += ny * overlap / 2; }
      const closing = (one.vx - two.vx) * nx + (one.vy - two.vy) * ny;
      if (closing <= 0) return;
      if (one !== held) { one.vx -= closing * nx; one.vy -= closing * ny; }
      if (two !== held) { two.vx += closing * nx; two.vy += closing * ny; }
    }));

    if (!still) {
      boxes.forEach((box) => {
        box.a += (0.1 + box.vx / box.r * 0.5) * dt;
        box.b += (0.07 - box.vy / box.r * 0.5) * dt;
      });
    }
  };

  const draw = () => {
    ctx.lineWidth = 1;
    ctx.lineJoin = "round";
    ctx.globalAlpha = opacity;
    boxes.forEach((box) => {
      drawBox(ctx, box.x, box.y, box.r * 0.62, box.a, box.b, (light, from, to) => {
        const glass = (0.05 + light * 0.17) * (box === held ? 1.5 : 1);
        const sheen = ctx.createLinearGradient(...from, ...to);
        sheen.addColorStop(0, `rgb(255 255 255 / ${glass})`);
        sheen.addColorStop(1, `rgb(255 255 255 / ${glass * 0.35})`);
        ctx.fillStyle = sheen;
        ctx.fill();
        ctx.strokeStyle = `rgb(255 255 255 / ${glass * 0.9})`;
        ctx.stroke();
      });
    });
    ctx.globalAlpha = 1;
  };

  // Each speck flashes only when it catches the light, which time and scrolling both turn.
  const shimmer = (now) => {
    ctx.fillStyle = "#fff";
    GLITTER.forEach(({ x, y, phase, depth }) => {
      const flash = Math.sin(phase + (still ? 0 : now * 0.0005 * (0.6 + depth * 3)) + window.scrollY * 0.004) ** 8;
      if (flash < 0.05) return;
      const size = 1 + depth * 3;
      const top = (((y * height - window.scrollY * depth) % height) + height) % height;
      ctx.globalAlpha = opacity * flash * 0.8;
      ctx.fillRect(x * width, top, size, size);
    });
    ctx.globalAlpha = 1;
  };

  // The big boxes appear as the name comes apart (--fall, set by HeroReveal).
  const hero = page.querySelector(".hero-canvas");
  const name = hero && createNameBoxes(hero);
  let opacity = 0;
  let last = performance.now();
  let frame = 0;
  const tick = (now) => {
    frame = requestAnimationFrame(tick);
    const dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    const fall = Number(page.style.getPropertyValue("--fall"));
    ctx.clearRect(0, 0, width, height);
    // Swap the glass for its boxes within one frame, so the name never blinks.
    if (hero) hero.style.visibility = fall > 0 ? "hidden" : "";
    opacity = clamp(fall * 2 - 0.3, 0, 1);
    if (opacity) {
      shimmer(now);
      step(dt);
      draw();
    }
    if (name && fall > 0 && fall < 1) name.draw(ctx, fall);
  };

  resize();
  frame = requestAnimationFrame(tick);
  const listeners = [
    ["resize", resize], ["scroll", scroll], ["pointerdown", down], ["pointermove", move],
    ["pointerup", release], ["pointercancel", release], ["selectstart", keepFromSelecting],
  ];
  listeners.forEach(([name, handler]) => window.addEventListener(name, handler, name === "selectstart" ? undefined : { passive: true }));

  return {
    destroy() {
      cancelAnimationFrame(frame);
      listeners.forEach(([name, handler]) => window.removeEventListener(name, handler));
      page.style.cursor = "";
    },
  };
}
