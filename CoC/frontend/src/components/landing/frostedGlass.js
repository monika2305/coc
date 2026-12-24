// Frosted glass over a word, drawn in one WebGL2 fragment shader.
//
// Real frosted glass scatters light, so each pixel samples the word at random
// nearby points. How far it scatters is the frost: scrolling lowers it
// everywhere, and wiping with the pointer lowers it along the stroke.

const VERTEX = `#version 300 es
in vec2 at;
out vec2 uv;
void main() { uv = at * 0.5 + 0.5; gl_Position = vec4(at, 0.0, 1.0); }`;

const FRAGMENT = `#version 300 es
precision highp float;
in vec2 uv;
out vec4 color;
uniform sampler2D words;   // r: Rejected, g: Selected, b: GlassBox
uniform sampler2D wiped;
uniform vec2 size;
uniform float progress;    // scroll, 0 to 1
uniform float verdict;     // 0 Rejected, 1 Selected

const vec3 REJECTED = vec3(1.0, 0.27, 0.20);
const vec3 SELECTED = vec3(0.36, 0.86, 0.56);
const vec3 NAME = vec3(0.96, 0.98, 0.97);

float hash(vec2 p) {
  vec3 q = fract(vec3(p.xyx) * 0.1031);
  q += dot(q, q.yzx + 33.33);
  return fract((q.x + q.y) * q.z);
}
float noise(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x),
             mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), f.x), f.y);
}

void main() {
  vec2 px = uv * size;
  float unit = min(size.x, size.y * 1.6);

  // The frost lifts in patches, the way breath leaves a window.
  float patches = 0.65 * noise(px / unit * 5.0) + 0.35 * noise(px / unit * 13.0);
  float lift = smoothstep(0.30, 0.66, progress) * 1.7;
  float frost = clamp(1.0 - lift + patches * 0.7 * step(0.0001, lift), 0.0, 1.0);
  float wipe = smoothstep(0.05, 0.85, texture(wiped, uv).r);
  frost *= 1.0 - 0.94 * wipe * (1.0 - smoothstep(0.08, 0.16, progress) + smoothstep(0.30, 0.36, progress));

  // At rest the verdict is just readable. The glass fogs over completely while
  // the word changes, so the two are never seen on top of each other.
  float fogged = smoothstep(0.04, 0.18, progress);
  float reach = frost * frost * unit * mix(0.026, 0.085, fogged);
  float lod = max(0.0, log2(reach / 5.0 + 0.001));
  float turn = hash(floor(px)) * 6.2832;
  vec3 seen = vec3(0.0);
  const int TAPS = 18;
  for (int i = 0; i < TAPS; i++) {
    float r = sqrt((float(i) + hash(px + float(i))) / float(TAPS)) * reach;
    float a = turn + float(i) * 2.39996;
    seen += textureLod(words, (px + r * vec2(cos(a), sin(a))) / size, lod).rgb;
  }
  seen /= float(TAPS);

  float named = smoothstep(0.17, 0.30, progress);
  vec3 light = (REJECTED * seen.r * (1.0 - verdict) + SELECTED * seen.g * verdict) * (1.0 - named)
             + NAME * seen.b * named;

  // The pane itself: a little grain and haze where it is still frosted.
  float grain = hash(floor(px) + 7.0);
  vec3 pane = vec3(0.030, 0.034, 0.033) + frost * (vec3(0.020, 0.024, 0.023) * patches + 0.022 * (grain - 0.35));
  light *= 1.0 + frost * (0.25 + 0.35 * (grain - 0.5));
  color = vec4(pane + light, 1.0);
}`;

const FONT = '"Archivo", "Arial", sans-serif';
const FLIP_EVERY = 2400;
const FLIP_MS = 500;
// The verdict changes its mind a few times and then stops on one, for no reason.
const FLIPS = 4 + Math.round(Math.random());
const MAX_PIXELS = 2_200_000;
const TRAIL = 160;

function build(gl) {
  const program = gl.createProgram();
  for (const [type, source] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]]) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
  }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return null;
  gl.useProgram(program);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const at = gl.getAttribLocation(program, "at");
  gl.enableVertexAttribArray(at);
  gl.vertexAttribPointer(at, 2, gl.FLOAT, false, 0, 0);
  gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
  return program;
}

function texture(gl, unit, minFilter) {
  gl.activeTexture(gl.TEXTURE0 + unit);
  gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, minFilter);
}

/** Draw the three words, one per colour channel, each as large as the screen allows. */
function drawWords(canvas) {
  const ctx = canvas.getContext("2d");
  const { width, height } = canvas;
  ctx.fillStyle = "#000";
  ctx.fillRect(0, 0, width, height);
  ctx.globalCompositeOperation = "lighter";
  ctx.textBaseline = "alphabetic";
  const fit = (word) => {
    ctx.font = `700 100px ${FONT}`;
    const size = Math.min((100 * width * 0.9) / ctx.measureText(word).width, height * 0.52);
    ctx.font = `700 ${size}px ${FONT}`;
    return { size, wide: ctx.measureText(word).width };
  };
  const verdict = fit("Rejected");
  const right = (width + verdict.wide) / 2;
  // Both verdicts end at the same edge, so only the letters that differ appear to change.
  ctx.textAlign = "right";
  for (const [word, fill] of [["Rejected", "#f00"], ["Selected", "#0f0"]]) {
    ctx.fillStyle = fill;
    ctx.fillText(word, right, height * 0.5 + verdict.size * 0.36);
  }
  const name = fit("GlassBox");
  ctx.textAlign = "center";
  ctx.fillStyle = "#00f";
  ctx.fillText("GlassBox", width / 2, height * 0.5 + name.size * 0.36);
  ctx.globalCompositeOperation = "source-over";
}

/**
 * Start drawing into `canvas`. Returns null when WebGL2 is unavailable,
 * otherwise { setProgress, destroy }. Frames are drawn only while something moves.
 */
export function startFrostedGlass(canvas, { onReady } = {}) {
  const gl = canvas.getContext("webgl2", { alpha: false, antialias: false });
  const program = gl && build(gl);
  if (!program) return null;

  const uniform = (name) => gl.getUniformLocation(program, name);
  const at = { size: uniform("size"), progress: uniform("progress"), verdict: uniform("verdict") };
  gl.uniform1i(uniform("words"), 0);
  gl.uniform1i(uniform("wiped"), 1);
  texture(gl, 0, gl.LINEAR_MIPMAP_LINEAR);
  texture(gl, 1, gl.LINEAR);

  const words = document.createElement("canvas");
  const trail = document.createElement("canvas");
  const wipe = trail.getContext("2d");
  let progress = 0;
  let frame = 0;
  let started = 0;
  let last = 0;
  let fogging = 0; // seconds until the last stroke has fogged over again
  let from = null;
  let visible = true;
  let ready = false;
  let gone = false;

  const wake = () => { if (ready && visible && !frame) frame = requestAnimationFrame(draw); };

  function resize() {
    const { clientWidth: w, clientHeight: h } = canvas;
    if (!w || !h) return;
    const scale = Math.min(window.devicePixelRatio || 1, 2, Math.sqrt(MAX_PIXELS / (w * h)));
    canvas.width = words.width = Math.round(w * scale);
    canvas.height = words.height = Math.round(h * scale);
    trail.width = TRAIL;
    trail.height = Math.max(1, Math.round((TRAIL * h) / w));
    from = null;
    drawWords(words);
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.activeTexture(gl.TEXTURE0);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, words);
    gl.generateMipmap(gl.TEXTURE_2D);
    fogging = Math.max(fogging, 0.1);
    wake();
  }

  function draw(now) {
    frame = 0;
    started = started || now;
    const dt = Math.min(0.05, (now - (last || now)) / 1000);
    last = now;

    const step = Math.min(FLIPS, Math.floor((now - started) / FLIP_EVERY));
    const eased = step ? Math.min(1, (now - started - step * FLIP_EVERY) / FLIP_MS) : 1;
    const target = step % 2;
    const verdict = target ? eased : 1 - eased;

    if (fogging > 0) {
      fogging -= dt;
      wipe.fillStyle = fogging > 0 ? `rgb(0 0 0 / ${Math.min(1, dt * 1.6)})` : "#000";
      wipe.fillRect(0, 0, trail.width, trail.height);
      gl.activeTexture(gl.TEXTURE1);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, trail);
    }
    gl.uniform2f(at.size, canvas.width, canvas.height);
    gl.uniform1f(at.progress, progress);
    gl.uniform1f(at.verdict, step ? verdict : 0);
    gl.drawArrays(gl.TRIANGLES, 0, 3);

    const undecided = progress < 0.45 && (step < FLIPS || eased < 1);
    if (undecided || fogging > 0) wake();
    else last = 0;
  }

  function onMove(event) {
    if (!ready || progress > 0.62) return;
    const box = canvas.getBoundingClientRect();
    const scale = trail.width / box.width;
    const to = [(event.clientX - box.left) * scale, (event.clientY - box.top) * scale];
    wipe.strokeStyle = "#fff";
    wipe.lineCap = "round";
    wipe.lineWidth = Math.max(trail.height * 0.17, trail.width * 0.07);
    wipe.filter = "blur(3px)";
    wipe.beginPath();
    wipe.moveTo(...(from || to));
    wipe.lineTo(...to);
    wipe.stroke();
    wipe.filter = "none";
    from = to;
    fogging = 4;
    wake();
  }
  const onLeave = () => { from = null; };

  const sizes = new ResizeObserver(resize);
  const sight = new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    wake();
  });
  const stage = canvas.parentElement;
  stage.addEventListener("pointermove", onMove);
  stage.addEventListener("pointerdown", onMove);
  stage.addEventListener("pointerleave", onLeave);
  sight.observe(canvas);

  // The words must be drawn in the real typeface, but never wait long for it.
  Promise.race([
    document.fonts.load(`700 100px ${FONT}`, "GlassBox"),
    new Promise((resolve) => setTimeout(resolve, 1500)),
  ]).catch(() => {}).then(() => {
    if (gone) return;
    ready = true;
    sizes.observe(canvas);
    resize();
    onReady?.();
  });

  return {
    setProgress(value) {
      if (value === progress) return;
      progress = value;
      wake();
    },
    destroy() {
      gone = true;
      cancelAnimationFrame(frame);
      sizes.disconnect();
      sight.disconnect();
      stage.removeEventListener("pointermove", onMove);
      stage.removeEventListener("pointerdown", onMove);
      stage.removeEventListener("pointerleave", onLeave);
    },
  };
}
