import { drawBox } from "./glassBox";
import { drawName } from "./frostedGlass";

const NAME = "#f5faf7";
// Side colours from shadow to full light.
const SHADES = Array.from({ length: 32 }, (_, i) => `rgb(${[0, 0, 0].fill(Math.min(245, 120 + 8 * i)).join(" ")})`);
const REACH = 120; // px around the pointer that boxes keep clear of

const mix = (from, to, t) => from + (to - from) * t;
/** 0 before `start`, 1 after `end`, easing in and out between. */
const ease = (v, start, end) => {
  const t = Math.min(1, Math.max(0, (v - start) / (end - start)));
  return t * t * (3 - 2 * t);
};

/**
 * The name comes apart into boxes that sink down and stay as the page's
 * background: some as boxes, the rest shrunk to specks that shimmer. `fall`
 * (0 to 1) comes from scrolling, so scrolling back rebuilds the name.
 *
 * `stage` is the canvas showing the name, or null to start already settled.
 */
export function createNameBoxes(stage, { still }) {
  let word = null;
  let boxes = [];
  let size = 14;
  let built = "";

  /** Cover the name, exactly where the glass draws it, with a grid of boxes. */
  const cover = (width, height) => {
    word = document.createElement("canvas");
    word.width = width * 2;
    word.height = height * 2;
    const ctx = word.getContext("2d", { willReadFrequently: true });
    size = (width * 0.88) / drawName(ctx, word.width, word.height, NAME);
    const { data } = ctx.getImageData(0, 0, word.width, word.height);
    const inked = (x, y) => data[(Math.floor(y * 2) * word.width + Math.floor(x * 2)) * 4 + 3] > 128;
    const found = [];
    for (let y = size / 2; y < height; y += size) {
      for (let x = width * 0.06 + size / 2; x < width * 0.94; x += size) {
        let covered = 0;
        for (let i = 0; i < 9; i++) covered += inked(x + ((i % 3) - 1) * size * 0.33, y + (Math.floor(i / 3) - 1) * size * 0.33);
        if (covered >= 5) found.push({ x, y });
      }
    }
    return found;
  };

  /** Give every box a place to settle, all of them on screen or just below it. */
  const build = (width, height) => {
    const found = stage ? cover(width, height) : Array.from({ length: 300 }, () => ({ x: width / 2, y: height / 2 }));
    const top = Math.min(...found.map((box) => box.y));
    const tall = Math.max(...found.map((box) => box.y)) - top || 1;
    const kept = (width < 700 ? 45 : 120) / found.length;
    boxes = found.map(({ x, y }) => {
      const luck = Math.random();
      const solid = Math.random() < kept;
      // Boxes mostly settle by the sides, where there is no text.
      const aside = solid && Math.random() < 0.65;
      const homeX = aside ? (Math.random() < 0.5 ? luck * 0.14 : 1 - luck * 0.14) : mix(x / width, Math.random(), 0.7);
      const depth = Math.random();
      return {
        x, y, solid, depth, homeX,
        homeY: 0.3 + Math.random() * 0.8,
        half: solid ? size * mix(0.3, 0.85, depth * depth) : mix(0.5, 1, depth),
        faint: Math.abs(homeX - 0.5) > 0.36 ? mix(0.2, 0.42, depth) : 0.13,
        // The lowest boxes have nothing under them, so they go first.
        waits: 0.14 + 0.14 * (1 - (y - top) / tall) + 0.16 * luck,
        spin: (Math.random() - 0.5) * 9, tilt: (Math.random() - 0.5) * 9,
        phase: Math.random() * 6.3, awayX: 0, awayY: 0,
      };
    });
  };

  return {
    /** `past` is how far the page has scrolled since the boxes settled, in px. */
    draw(ctx, { fall, now, dt, past, pointer, width: fieldWidth, height: fieldHeight }) {
      const width = stage?.clientWidth || fieldWidth;
      const height = stage?.clientHeight || fieldHeight;
      if (built !== `${width}x${height}`) {
        built = `${width}x${height}`;
        build(width, height);
      }
      const lifted = stage ? stage.getBoundingClientRect().top : 0; // 0 while pinned, then negative
      const time = still ? 0 : now * 0.0004;
      const paint = (light) => {
        ctx.fillStyle = SHADES[Math.min(SHADES.length - 1, Math.round(light * SHADES.length))];
        ctx.fill();
      };

      // The boxes fade in over the letters with no gaps, then the letters go and the gaps open.
      const boxed = ease(fall, 0, 0.09);
      const loose = ease(fall, 0.05, 0.18);
      if (word && loose < 1) {
        ctx.globalAlpha = 1 - loose;
        ctx.drawImage(word, 0, lifted, width, height);
      }
      const packed = size * (0.44 - 0.04 * loose);

      boxes.forEach((box) => {
        const t = ease(fall, box.waits, box.waits + 0.56);
        // Nearer boxes follow the scroll more. They leave at the top and return at the bottom.
        const span = fieldHeight * 1.2;
        const settled = box.homeY * fieldHeight - past * mix(0.06, 0.3, box.depth) + fieldHeight * 0.1;
        const homeY = (((settled % span) + span) % span) - fieldHeight * 0.1 + Math.sin(time + box.phase) * 14;
        const homeX = box.homeX * width + Math.cos(time * 0.8 + box.phase) * 14;
        let x = mix(box.x, homeX, t);
        let y = mix(box.y + lifted, homeY, t);

        if (!box.solid && t > 0.97) {
          // A speck: it flashes only when it catches the light.
          ctx.globalAlpha = 0.8 * Math.sin(box.phase * 7 + time * mix(1, 2.2, box.depth) + past * 0.004) ** 8;
          if (ctx.globalAlpha < 0.04) return;
          ctx.fillStyle = "#fff";
          ctx.fillRect(x - box.half, y - box.half, box.half * 2, box.half * 2);
          return;
        }

        if (box.solid) {
          const dx = x + box.awayX - pointer.x;
          const dy = y + box.awayY - pointer.y;
          const apart = Math.hypot(dx, dy) || 1;
          const push = still ? 0 : Math.max(0, REACH - apart) * t;
          const follow = 1 - Math.exp(-dt * (push ? 9 : 1.6)); // quick to move away, slow to come back
          box.awayX += ((dx / apart) * push + (push ? box.awayX : 0) - box.awayX) * follow;
          box.awayY += ((dy / apart) * push + (push ? box.awayY : 0) - box.awayY) * follow;
          x += box.awayX;
          y += box.awayY;
        }
        ctx.globalAlpha = boxed * mix(1, box.solid ? box.faint : 0, ease(t, 0, 0.9));
        const half = mix(packed, box.half, ease(t, 0.1, 1));
        const sway = Math.sin(time * 0.7 + box.phase) * 0.8;
        drawBox(ctx, x, y, half, t * (box.spin + sway), t * (box.tilt + sway), paint);
      });
      ctx.globalAlpha = 1;
    },
  };
}
