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
uniform sampler2D words;   // r: Rejected, g: GlassBox
uniform sampler2D wiped;
uniform vec2 size;
uniform float progress;    // scroll, 0 to 1
uniform float unit;        // letter scale, in pixels

const vec3 REJECTED = vec3(1.0, 0.27, 0.20);
const vec3 PAGE = vec3(0.031, 0.035, 0.035);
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
  vec3 light = mix(REJECTED * seen.r, NAME * seen.g, named);

  // The pane itself: a little grain and haze where it is still frosted.
  float grain = hash(floor(px) + 7.0);
  vec3 pane = PAGE + frost * (vec3(0.012) + vec3(0.020, 0.024, 0.023) * patches + 0.022 * (grain - 0.35));
  light *= 1.0 + frost * (0.25 + 0.35 * (grain - 0.5));
  color = vec4(pane + light * (1.0 - PAGE), 1.0);
}`;

const FONT = '"Dela Gothic One", "Arial Black", sans-serif';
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

/** Stack `lines` inside a box, each as wide as the box, stretched a little to fill its height. */
function drawStack(ctx, lines, box, fill) {
  ctx.textAlign = "left";
  const rows = lines.map((text) => {
    ctx.font = `400 100px ${FONT}`;
    const ink = ctx.measureText(text);
    const size = (100 * box.width) / (ink.actualBoundingBoxLeft + ink.actualBoundingBoxRight);
    const k = size / 100;
    return { text, size, left: ink.actualBoundingBoxLeft * k, up: ink.actualBoundingBoxAscent * k, down: ink.actualBoundingBoxDescent * k };
  });
  const gap = lines.length > 1 ? box.width * 0.05 : 0;
  const tall = rows.reduce((sum, row) => sum + row.up + row.down, gap * (rows.length - 1));
  const fits = box.height / tall;
  const scaleX = Math.min(1, fits);
  const scaleY = Math.min(lines.length > 1 ? 1.3 : 1, fits);

  ctx.save();
  ctx.translate(box.x + (box.width * (1 - scaleX)) / 2, box.y + (box.height - tall * scaleY) / 2);
  ctx.scale(scaleX, scaleY);
  ctx.fillStyle = fill;
  let y = 0;
  for (const row of rows) {
    ctx.font = `400 ${row.size}px ${FONT}`;
    ctx.fillText(row.text, row.left, y + row.up);
    y += row.up + row.down + gap;
  }
  ctx.restore();
}

const area = (width, height, top, bottom) => ({ x: width * 0.06, width: width * 0.88, y: height * top, height: height * (bottom - top) });
const isPortrait = (width, height) => width / height < 0.8;

/** Draw the product name as large as the screen allows. Returns how many boxes wide it should break into. */
export function drawName(ctx, width, height, fill) {
  if (isPortrait(width, height)) {
    // Leaves room for the header above and the text below.
    drawStack(ctx, ["Glass", "Box"], area(width, height, 0.12, 0.68), fill);
    return 34;
  }
  drawStack(ctx, ["GlassBox"], area(width, height, 0.15, 0.8), fill);
  return 84;
}

/** Draw both words, one per colour channel, each as large as the screen allows. */
function drawWords(canvas) {
  const ctx = canvas.getContext("2d");
  const { width, height } = canvas;
  ctx.fillStyle = "#000";
  ctx.fillRect(0, 0, width, height);
  ctx.globalCompositeOperation = "lighter";
  if (isPortrait(width, height)) drawStack(ctx, ["Rej", "ect", "ed"], area(width, height, 0.05, 0.89), "#f00");
  else drawStack(ctx, ["Rejected"], area(width, height, 0.15, 0.85), "#f00");
  drawName(ctx, width, height, "#0f0");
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
  const at = { size: uniform("size"), progress: uniform("progress"), unit: uniform("unit") };
  gl.uniform1i(uniform("words"), 0);
  gl.uniform1i(uniform("wiped"), 1);
  texture(gl, 0, gl.LINEAR_MIPMAP_LINEAR);
  texture(gl, 1, gl.LINEAR);

  const words = document.createElement("canvas");
  const trail = document.createElement("canvas");
  const wipe = trail.getContext("2d");
  let progress = 0;
  let unit = 1;
  let frame = 0;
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
    unit = isPortrait(w, h) ? canvas.width * 1.9 : Math.min(canvas.width, canvas.height * 1.6);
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
    const dt = Math.min(0.05, (now - (last || now)) / 1000);
    last = now;

    if (fogging > 0) {
      fogging -= dt;
      wipe.fillStyle = fogging > 0 ? `rgb(0 0 0 / ${Math.min(1, dt * 1.6)})` : "#000";
      wipe.fillRect(0, 0, trail.width, trail.height);
      gl.activeTexture(gl.TEXTURE1);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, trail);
    }
    gl.uniform2f(at.size, canvas.width, canvas.height);
    gl.uniform1f(at.progress, progress);
    gl.uniform1f(at.unit, unit);
    gl.drawArrays(gl.TRIANGLES, 0, 3);

    if (fogging > 0) wake();
    else last = 0;
  }

  function onMove(event) {
    if (!ready || progress > 0.62) return;
    const box = canvas.getBoundingClientRect();
    const scale = trail.width / box.width;
    const to = [(event.clientX - box.left) * scale, (event.clientY - box.top) * scale];
    wipe.strokeStyle = "#fff";
    wipe.lineCap = "round";
    wipe.lineWidth = Math.min(trail.width, trail.height) * 0.17;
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
    document.fonts.load(`400 100px ${FONT}`, "GlassBox"),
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
