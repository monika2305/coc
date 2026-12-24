// One box, drawn on a 2D canvas as the three sides facing us.
// Hundreds are drawn per frame while the name falls, so nothing here allocates.

const LIGHT_X = -0.45;
const LIGHT_Y = -0.75;
const LIGHT_Z = 0.48;

const from = [0, 0];
const to = [0, 0];

/** Turn a box by `a` around the upright axis and `b` around the level one, and paint each visible side. */
export function drawBox(ctx, x, y, half, a, b, paint) {
  const ca = Math.cos(a);
  const sa = Math.sin(a);
  const cb = Math.cos(b);
  const sb = Math.sin(b);

  // Where the box's own three axes point once turned. Each has a side at both ends.
  for (let axis = 0; axis < 3; axis++) {
    let nx = axis === 0 ? ca : axis === 1 ? 0 : sa;
    let ny = axis === 0 ? sa * sb : axis === 1 ? cb : -ca * sb;
    let nz = axis === 0 ? -sa * cb : axis === 1 ? sb : ca * cb;
    if (nz < 0) { nx = -nx; ny = -ny; nz = -nz; }
    if (nz <= 0.02) continue;
    // The other two axes span this side.
    const ux = axis === 0 ? 0 : ca;
    const uy = axis === 0 ? cb : sa * sb;
    const uz = axis === 0 ? sb : -sa * cb;
    const vx = axis === 2 ? 0 : sa;
    const vy = axis === 2 ? cb : -ca * sb;
    const vz = axis === 2 ? sb : ca * cb;

    ctx.beginPath();
    for (let corner = 0; corner < 4; corner++) {
      const u = corner === 0 || corner === 3 ? -1 : 1;
      const v = corner < 2 ? -1 : 1;
      const near = half * (1 + (nz + u * uz + v * vz) * 0.14);
      const px = x + (nx + u * ux + v * vx) * near;
      const py = y + (ny + u * uy + v * vy) * near;
      if (corner === 0) { from[0] = px; from[1] = py; }
      if (corner === 2) { to[0] = px; to[1] = py; }
      ctx.lineTo(px, py);
    }
    ctx.closePath();
    paint(Math.max(0, nx * LIGHT_X + ny * LIGHT_Y + nz * LIGHT_Z), from, to);
  }
}
