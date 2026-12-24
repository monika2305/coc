// Glass boxes adrift behind the page. The pointer pushes them, a drag throws
// them, and scrolling carries them along.

const CORNERS = [[-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1], [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]];
const FACES = [[0, 1, 2, 3], [4, 5, 6, 7], [0, 1, 5, 4], [2, 3, 7, 6], [1, 2, 6, 5], [0, 3, 7, 4]];
const CONTROLS = "a, button, input, label, .decide-card";
const TOP_SPEED = 1600; // px per second

const clamp = (v, low, high) => Math.min(high, Math.max(low, v));

// Fixed places and sizes, as fractions of the screen, so it never opens on a pile-up.
const LAYOUT = [
  [0.07, 0.3, 0.075], [0.93, 0.22, 0.1], [0.5, 0.86, 0.06], [0.88, 0.8, 0.07],
  [0.12, 0.82, 0.1], [0.55, 0.14, 0.05], [0.4, 0.5, 0.045],
];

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
    const scale = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = width * scale;
    canvas.height = height * scale;
    ctx.setTransform(scale, 0, 0, scale, 0, 0);
    if (!boxes.length) {
      const unit = clamp((width + height) / 2, 480, 1300);
      boxes = LAYOUT.slice(0, width < 700 ? 5 : 7).map(([x, y, size], i) => ({
        x: x * width, y: y * height, r: size * unit,
        vx: 0, vy: 0, driftX: Math.cos(i * 2.4) * 16, driftY: Math.sin(i * 2.4) * 16,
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
      box.vx += ((still ? 0 : box.driftX) - box.vx) * settle;
      box.vy += ((still ? 0 : box.driftY) - box.vy) * settle;
      box.vx = clamp(box.vx, -TOP_SPEED, TOP_SPEED);
      box.vy = clamp(box.vy, -TOP_SPEED, TOP_SPEED);
      box.x += box.vx * dt;
      box.y += box.vy * dt;
      // The sides are walls. Top and bottom wrap, so scrolling never piles them up.
      if ((box.x < 0 && box.vx < 0) || (box.x > width && box.vx > 0)) {
        box.vx *= -0.7;
        box.driftX = Math.abs(box.driftX) * Math.sign(box.vx);
      }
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
    ctx.clearRect(0, 0, width, height);
    ctx.lineWidth = 1.5;
    ctx.lineJoin = "round";
    boxes.forEach((box) => {
      const half = box.r * 0.62;
      const [ca, sa, cb, sb] = [Math.cos(box.a), Math.sin(box.a), Math.cos(box.b), Math.sin(box.b)];
      const corners = CORNERS.map(([x, y, z]) => {
        const x1 = x * ca + z * sa;
        const z1 = z * ca - x * sa;
        const near = 1 + (y * sb + z1 * cb) * 0.14;
        return [box.x + x1 * half * near, box.y + (y * cb - z1 * sb) * half * near];
      });
      const lit = box === held ? 2 : 1;
      ctx.fillStyle = `rgb(255 255 255 / ${0.035 * lit})`;
      ctx.strokeStyle = `rgb(255 255 255 / ${0.13 * lit})`;
      FACES.forEach((face) => {
        ctx.beginPath();
        face.forEach((corner) => ctx.lineTo(...corners[corner]));
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
      });
    });
  };

  // Hidden until the opening glass has cleared.
  let opacity = 0;
  let last = performance.now();
  let frame = 0;
  const tick = (now) => {
    frame = requestAnimationFrame(tick);
    const dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    opacity = clamp((Number(page.style.getPropertyValue("--p")) - 0.8) * 6, 0, 1);
    canvas.style.opacity = opacity;
    if (!opacity) return;
    step(dt);
    draw();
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
