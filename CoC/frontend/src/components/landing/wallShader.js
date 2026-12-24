// The page background: a backlit frosted glass wall with people passing behind
// it. They are applicants, seen the way a black-box screener sees them.
import { VERTEX, buildProgram } from "./webgl";

const FRAGMENT = `#version 300 es
precision highp float;
in vec2 uv;
out vec4 color;
uniform vec2 size;
uniform float time;
uniform vec2 touch;     // where the glass is being touched, in heights
uniform float touched;  // 0 to 1

float hash(vec2 p) {
  vec3 q = fract(vec3(p.xyx) * 0.1031);
  q += dot(q, q.yzx + 33.33);
  return fract((q.x + q.y) * q.z);
}
float join(float a, float b, float k) {
  float h = clamp(0.5 + 0.5 * (b - a) / k, 0.0, 1.0);
  return mix(b, a, h) - k * h * (1.0 - h);
}
// Head, neck and shoulders, with the body running off the bottom of the screen.
float person(vec2 p) {
  float head = length(p * vec2(1.0, 0.8)) - 0.062;
  vec2 b = abs(p - vec2(0.0, -0.585)) - vec2(0.070, 0.41);
  float body = length(max(b, 0.0)) + min(max(b.x, b.y), 0.0) - 0.055;
  float neck = max(abs(p.x) - 0.030, abs(p.y + 0.09) - 0.06);
  return join(join(head, neck, 0.03), body, 0.05);
}

void main() {
  float aspect = size.x / size.y;
  vec2 p = vec2(uv.x * aspect, uv.y);
  float near = touched * (1.0 - smoothstep(0.02, 0.30, distance(p, touch)));

  float grain = hash(floor(uv * size));
  float wall = 0.72 + 0.28 * smoothstep(1.15, 0.1, distance(p, vec2(aspect * 0.62, 0.62)));
  float shade = 1.0;
  float span = max(aspect, 1.3) + 0.6;
  const int PEOPLE = 9;
  for (int i = 0; i < PEOPLE; i++) {
    float n = float(i);
    float a = hash(vec2(n, 3.0)), b = hash(vec2(n, 17.0));
    float depth = (n + 0.5) / float(PEOPLE);          // 0 far, 1 against the glass
    float pace = mix(0.010, 0.024, a) * (b > 0.42 ? 1.0 : -1.0);
    float x = mod(n * 0.381 * span + a * 0.2 + time * pace, span) - 0.3;
    float scale = mix(0.72, 1.12, depth);
    float bob = 0.004 * sin(time * mix(1.5, 2.1, a) + n);
    float d = person((p - vec2(x, mix(0.60, 0.68, b) + bob)) / scale) * scale;
    float soft = mix(0.085, 0.030, depth) * mix(1.0, 0.30, near);
    shade *= 1.0 - mix(0.30, 0.74, depth) * smoothstep(soft, -soft, d);
  }

  // Panes are joined by thin seams, which is what makes it read as a wall.
  float pane = 0.62;
  float seam = abs(fract(p.x / pane + 0.31) - 0.5) * pane;
  float line = smoothstep(0.0032, 0.0010, abs(seam - 0.5 * pane + 0.002));

  float light = wall * shade * (1.0 + 0.35 * near);
  vec3 lit = vec3(0.118, 0.140, 0.133) * light;
  lit += (grain - 0.5) * 0.020 * mix(1.0, 0.3, near);
  lit *= 1.0 - 0.75 * line;
  color = vec4(vec3(0.026, 0.029, 0.028) + lit, 1.0);
}`;

const FRAME_MS = 1000 / 30;
const MAX_PIXELS = 1_300_000;

/** Draw the wall into `canvas`. Returns null without WebGL2, else { setVisible, destroy }. */
export function startGlassWall(canvas, { still = false } = {}) {
  const gl = canvas.getContext("webgl2", { alpha: false, antialias: false });
  const program = gl && buildProgram(gl, VERTEX, FRAGMENT);
  if (!program) return null;
  const at = Object.fromEntries(["size", "time", "touch", "touched"].map((name) => [name, gl.getUniformLocation(program, name)]));

  let visible = true;
  let frame = 0;
  let last = 0;
  let time = 40;
  let hand = [0, 0];
  let touched = 0;
  let reaching = 0;

  function paint() {
    gl.uniform2f(at.size, canvas.width, canvas.height);
    gl.uniform1f(at.time, time);
    gl.uniform2f(at.touch, ...hand);
    gl.uniform1f(at.touched, touched);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
  function tick(now) {
    frame = visible && !still ? requestAnimationFrame(tick) : 0;
    if (now - last < FRAME_MS - 4) return;
    const dt = Math.min(0.1, (now - last) / 1000);
    last = now;
    time += dt;
    reaching = Math.max(0, reaching - dt);
    touched += ((reaching > 0 ? 1 : 0) - touched) * Math.min(1, dt * 3);
    paint();
  }
  const wake = () => { if (visible && !still && !frame) frame = requestAnimationFrame(tick); };

  const sizes = new ResizeObserver(() => {
    const { clientWidth: w, clientHeight: h } = canvas;
    if (!w || !h) return;
    const scale = Math.min(window.devicePixelRatio || 1, 1.5, Math.sqrt(MAX_PIXELS / (w * h)));
    canvas.width = Math.round(w * scale);
    canvas.height = Math.round(h * scale);
    gl.viewport(0, 0, canvas.width, canvas.height);
    paint();
  });
  const onMove = (event) => {
    hand = [event.clientX / window.innerHeight, 1 - event.clientY / window.innerHeight];
    reaching = 1.2;
  };

  sizes.observe(canvas);
  if (!still) window.addEventListener("pointermove", onMove, { passive: true });
  wake();

  return {
    setVisible(value) {
      visible = value;
      wake();
    },
    destroy() {
      cancelAnimationFrame(frame);
      sizes.disconnect();
      window.removeEventListener("pointermove", onMove);
    },
  };
}
