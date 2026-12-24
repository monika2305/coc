import { drawBox } from "./glassBox";
import { drawName } from "./frostedGlass";

const NAME = "#f5faf7";
// Side colours from shadow to full light.
const SHADES = Array.from({ length: 32 }, (_, i) => `rgb(${[0, 0, 0].fill(Math.min(245, 120 + 8 * i)).join(" ")})`);
/** 0 before `start`, 1 after `end`, easing in and out between. */
const ease = (v, start, end) => {
  const t = Math.min(1, Math.max(0, (v - start) / (end - start)));
  return t * t * (3 - 2 * t);
};

/**
 * The name breaking into boxes that fall down the page. Everything follows
 * `fall` (0 to 1), which comes from scrolling, so scrolling back rebuilds it.
 */
export function createNameBoxes(stage) {
  let word = null;
  let boxes = [];
  let size = 0;

  /** Cover the name, exactly where the glass draws it, with a grid of boxes. */
  const build = (width, height) => {
    word = document.createElement("canvas");
    word.width = width * 2;
    word.height = height * 2;
    const ctx = word.getContext("2d", { willReadFrequently: true });
    const columns = drawName(ctx, word.width, word.height, NAME);
    const cell = (width * 0.88) / columns;
    const { data } = ctx.getImageData(0, 0, word.width, word.height);
    const inked = (x, y) => data[(Math.floor(y * 2) * word.width + Math.floor(x * 2)) * 4 + 3] > 128;

    size = cell;
    boxes = [];
    for (let y = cell / 2; y < height; y += cell) {
      for (let x = width * 0.06 + cell / 2; x < width * 0.94; x += cell) {
        let covered = 0;
        for (let i = 0; i < 9; i++) covered += inked(x + ((i % 3) - 1) * cell * 0.33, y + (Math.floor(i / 3) - 1) * cell * 0.33);
        if (covered >= 5) boxes.push({ x, y, luck: Math.random(), side: Math.random() - 0.5, spin: Math.random() - 0.5 });
      }
    }
    const top = Math.min(...boxes.map((box) => box.y));
    const tall = Math.max(...boxes.map((box) => box.y)) - top || 1;
    // The lowest boxes have nothing under them, so they go first.
    boxes.forEach((box) => { box.waits = 0.18 + 0.15 * (1 - (box.y - top) / tall) + 0.17 * box.luck; });
  };

  return {
    draw(ctx, fall) {
      const paint = (light) => {
        ctx.fillStyle = SHADES[Math.min(SHADES.length - 1, Math.round(light * SHADES.length))];
        ctx.fill();
      };
      const { clientWidth: width, clientHeight: height } = stage;
      if (!word || word.width !== width * 2 || word.height !== height * 2) build(width, height);
      const lifted = stage.getBoundingClientRect().top; // 0 while pinned, then negative

      // The boxes fade in over the letters with no gaps, then the letters go and the gaps open.
      const boxed = ease(fall, 0, 0.1);
      const loose = ease(fall, 0.05, 0.2);
      if (loose < 1) {
        ctx.globalAlpha = 1 - loose;
        ctx.drawImage(word, 0, lifted, width, height);
      }
      const half = size * (0.44 - 0.04 * loose);
      boxes.forEach((box) => {
        const t = Math.min(1, Math.max(0, (fall - box.waits) / 0.5));
        const y = box.y + lifted * (1 - ease(t, 0, 0.5)) + t * t * height * 1.5;
        if (t === 1 || y > height * 1.2) return;
        // White like the letters at first, faint by the time it reaches the text.
        ctx.globalAlpha = boxed * (1 - 0.88 * ease(t, 0.05, 0.6));
        const turned = t * t * 16; // starts still, so nothing jerks loose
        drawBox(ctx, box.x + box.side * t * t * width * 0.3, y, half, box.spin * turned, box.side * turned, paint);
      });
      ctx.globalAlpha = 1;
    },
  };
}
