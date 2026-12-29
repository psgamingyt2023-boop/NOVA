// @ts-nocheck
/* The orb's drawing, lifted from public/orb.html so the window and the standalone
 * page cannot draw two different orbs. It mounts on a canvas inside the page: no
 * frame, so there is no rectangle and no seam around it. */
export interface OrbHandle {
  setState(state: string): void;
  setLevel(level: number): void;
  destroy(): void;
}

export function mountOrb(
  el: HTMLCanvasElement,
  initial: { state?: string; level?: number; size?: number } = {},
): OrbHandle {
  const orbApi: any = {};
  const rafIds: number[] = [];
  const _raf = (cb: FrameRequestCallback) => {
    const id = requestAnimationFrame(cb);
    rafIds.push(id);
    return id;
  };

/* NOVA's orb: an atom, not a spinner.
 *
 * A hot nucleus and five orbits tilted on different axes. Each orbit carries a small
 * bright ball with a trail that fades out behind it, so the eye follows something moving
 * around something. The orbit lines themselves stay faint: they are the path, the balls
 * are the motion.
 *
 * The motion is orbital, never tumbling: each orbit has its own radius and its own
 * speed, chosen so the five never fall into a repeating pattern. A ball flares as it
 * crosses in front of the nucleus and dims as it goes behind, which is what makes the
 * depth read as circling rather than as flat rings.
 *
 * It is also the reaction: voice level drives the balls' speed and their trail length, a
 * peak throws an extra ball off the nucleus onto an orbit, listening pulls the orbits in
 * and speeds them up, speaking flares them, thinking sends one ball wide out of
 * formation, working walks a highlight round the orbits in sequence, an error breaks
 * them into pink arcs. Idle still moves, just slowly.
 *
 * Query parameters let the build render stills, sheets and the motion capture from this
 * same code, so the checked-in art and the live thing can never drift apart:
 *   ?state=speaking&level=0.6&size=110&t=0.3&still=1
 *   ?state=idle&level=0&size=192&sheet=12&loop=1      (one screenshot, N frames)
 *   ?demo=1&size=110&sheet=24&fps=20&t=2.4            (the motion capture timeline)
 */
const params = new URLSearchParams('');
let STATE = initial.state || 'idle';
const LEVEL = initial.level || 0;
const SIZE = initial.size || 110;
const STILL = params.get('still') === '1';
const DEMO = params.get('demo') === '1';
const FPS = parseFloat(params.get('fps') || '20');
const T0 = parseFloat(params.get('t') || '0');

const canvas = el;
const dpr = Math.min(2, window.devicePixelRatio || 1);
const CSS = SIZE;
canvas.width = Math.round(CSS * dpr);
canvas.height = Math.round(CSS * dpr);
canvas.style.width = CSS + 'px';
canvas.style.height = CSS + 'px';
let ctx = canvas.getContext('2d');
ctx.scale(dpr, dpr);

/* NOVA's colour is its own: an electric cyan that is the only hue on the face, with a
 * violet second voice for depth and a hot white core. Mint is gone - it diluted the
 * signature - and pink stays reserved for error alone. */
const CYAN = [86, 232, 255];
const VIOLET = [150, 120, 255];
const MINT = [86, 232, 255];
const PINK = [255, 74, 120];      // error only: the one colour outside the family

/* Five orbits: [tilt about x, tilt about y, radius, speed, direction, colour, ball size].
 * The speeds are deliberately incommensurate (no two share a simple ratio), so the balls
 * never line up the same way twice. */
const ORBITS = [
  { ax: 0.30, ay: 0.90, r: 0.92, sp: 0.62, dir: 1, col: CYAN, ball: 1.00 },
  { ax: 1.15, ay: -0.35, r: 0.76, sp: 0.87, dir: -1, col: VIOLET, ball: 0.92 },
  { ax: -0.55, ay: 0.45, r: 0.60, sp: 1.13, dir: 1, col: MINT, ball: 0.86 },
  { ax: 0.85, ay: 0.15, r: 0.44, sp: 1.41, dir: -1, col: CYAN, ball: 0.80 },
  { ax: -0.95, ay: -0.60, r: 0.32, sp: 1.73, dir: 1, col: VIOLET, ball: 0.74 },
];

const INNER_RINGS = [
  { ax: 0.40, ay: -0.70, r: 0.26, sp: 2.40, dir: 1, col: CYAN, ball: 0.55 },
  { ax: 0.90, ay: -0.30, r: 0.20, sp: 2.75, dir: -1, col: VIOLET, ball: 0.50 },
  { ax: -0.30, ay: 0.60, r: 0.32, sp: 3.10, dir: 1, col: CYAN, ball: 0.45 },
];

/* How each state moves. spin scales every orbit's speed, glow every brightness, tight
 * pulls the orbits in (negative pushes them out), trail lengthens the tails, wob
 * deforms the radii with the waveform. */
/* Each state is a different animal, not a different brightness:
 *   idle      - a slow wide atom, core small, rings open, almost no trail
 *   hearing   - rings pulled in tight and bright, core held still, dust drawn inward
 *   speaking  - core swollen and pulsing with his voice, rings pushed out, long tails
 *   thinking  - fast spin, a second inner ring set, one satellite thrown wide
 *   acting    - a highlight walks the rings, the whole atom tilts toward the viewer
 *   error     - rings break and offset, core pink and shaking
 * tight is how far the rings are pulled in (negative = pushed out), open adds a second
 * ring set, tilt turns the whole atom toward the camera. */
const MODES = {
  idle:     { spin: 0.55, glow: 0.72, tight: 0.00,  trail: 0.55, wob: 0.000, open: 0,    tilt: 0,    core: 1.00, look: 'drift' },
  hearing:  { spin: 1.70, glow: 1.00, tight: 0.30,  trail: 1.00, wob: 0.010, open: 0,    tilt: 0.10, core: 0.86, look: 'inward' },
  speaking: { spin: 1.15, glow: 1.10, tight: -0.14, trail: 1.90, wob: 0.030, open: 0,    tilt: -0.06, core: 1.45, look: 'flare' },
  thinking: { spin: 2.90, glow: 0.95, tight: 0.06,  trail: 1.30, wob: 0.008, open: 0.34, tilt: 0.18, core: 0.90, look: 'breaker' },
  acting:   { spin: 0.95, glow: 0.95, tight: 0.00,  trail: 1.05, wob: 0.004, open: 0,    tilt: 0.30, core: 1.05, look: 'sweep' },
  error:    { spin: 0.40, glow: 1.00, tight: -0.30, trail: 0.35, wob: 0.055, open: 0.16, tilt: 0,    core: 1.15, look: 'break' },
};

/* ---------- springs ----------
 * A state change does not snap: every number the drawing uses is pulled toward its new
 * target by a critically damped spring, so listening eases in, speaking overshoots
 * slightly and settles, and an error shakes itself out. The spring is integrated with the
 * frame time, so it behaves the same at 30 and 144 frames a second. */
const SPRING = { k: 120, d: 21 };     // stiffness, damping: settles in ~0.4 s, one small overshoot
const SPR = { spin: 0.55, glow: 0.72, tight: 0, trail: 0.55, wob: 0, open: 0, tilt: 0, core: 1 };
const SPRV = { spin: 0, glow: 0, tight: 0, trail: 0, wob: 0, open: 0, tilt: 0, core: 0 };
let IMPULSE = 0;                       // a scale kick, decays on the same spring
let IMPULSE_V = 0;
let SHAKE = 0, SHAKE_V = 0;            // error only

function springStep(dt, state) {
  const target = MODES[state] || MODES.idle;
  const keys = ['spin', 'glow', 'tight', 'trail', 'wob', 'open', 'tilt', 'core'];
  for (let i = 0; i < keys.length; i++) {
    const k = keys[i];
    const a = (target[k] - SPR[k]) * SPRING.k - SPRV[k] * SPRING.d;
    SPRV[k] += a * dt;
    SPR[k] += SPRV[k] * dt;
  }
  IMPULSE_V += (0 - IMPULSE) * SPRING.k * dt - IMPULSE_V * SPRING.d * dt;
  IMPULSE += IMPULSE_V * dt;
  SHAKE_V += (0 - SHAKE) * 90 * dt - SHAKE_V * 16 * dt;
  SHAKE += SHAKE_V * dt;
}

/* A state change is an event: give the nucleus a small push, and for an error a shake. */
let LAST_STATE = STATE;
function onState(state) {
  if (state === LAST_STATE) return;
  LAST_STATE = state;
  IMPULSE_V += state === 'speaking' ? 2.6 : state === 'thinking' ? 1.8 : 1.2;
  if (state === 'error') SHAKE_V += 26;
}

/* ---------- depth: the space behind the atom ----------
 * Three parallax layers of dust, seeded so a still and the live loop show the same sky.
 * They drift slowly and brighten with the atom's glow, which is what gives the orb a
 * foreground and a background instead of a flat disc. */
function seeded(seed) {
  let s = seed >>> 0;
  return function () { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; };
}
const DUST = (function () {
  const rnd = seeded(20261229);
  const layers = [{ n: 14, r: [0.6, 1.1], a: [0.10, 0.20], sp: 0.10 },
                  { n: 10, r: [0.9, 1.6], a: [0.07, 0.14], sp: 0.16 },
                  { n: 6,  r: [1.4, 2.4], a: [0.05, 0.10], sp: 0.24 }];
  const out = [];
  layers.forEach((L, li) => {
    for (let i = 0; i < L.n; i++) {
      out.push({
        x: rnd(), y: rnd(),
        r: L.r[0] + rnd() * (L.r[1] - L.r[0]),
        a: L.a[0] + rnd() * (L.a[1] - L.a[0]),
        sp: L.sp * (0.6 + rnd() * 0.8),
        ph: rnd() * Math.PI * 2,
        layer: li
      });
    }
  });
  return out;
})();

function drawDust(t, glow, cx, cy) {
  const n = CSS < 60 ? 0 : DUST.length;
  for (let i = 0; i < n; i++) {
    const d = DUST[i];
    const ang = t * d.sp * 0.35 + d.ph;
    const px = cx + Math.cos(ang) * (d.x - 0.5) * CSS * 0.92;
    const py = cy + Math.sin(ang * 0.8 + d.ph) * (d.y - 0.5) * CSS * 0.92;
    const a = d.a * 1.7 * (0.55 + 0.75 * glow);
    if (a < 0.01) continue;
    ctx.fillStyle = rgba(CYAN, a);
    ctx.beginPath(); ctx.arc(px, py, d.r * (CSS / 110) * 1.05, 0, Math.PI * 2); ctx.fill();
  }
}

function clamp(v) { return Math.max(0, Math.min(1, v)); }
function rgba(c, a) { return `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a})`; }
function mix(a, b, f) {
  return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f];
}

/* The motion capture's script: idle, then listening with the level climbing, then
 * speaking in syllables. Pure in t, so a frame rendered at any offset is identical to
 * the same moment in the live loop. */
function demoAt(t) {
  if (t < 2.0) {
    return { state: 'idle', level: 0.04 + 0.02 * Math.sin(t * 1.7) };
  }
  if (t < 4.4) {
    const u = (t - 2.0) / 2.4;
    const syl = Math.max(0, Math.sin((t - 2.0) * 7.4));
    return { state: 'hearing', level: clamp(0.10 + u * 0.70 + syl * 0.18 * u) };
  }
  const s = t - 4.4;
  const syl = Math.abs(Math.sin(s * 3.1)) * (0.65 + 0.35 * Math.sin(s * 1.7));
  return { state: 'speaking', level: clamp(0.30 + 0.70 * syl) };
}

/* A voice peak throws an extra ball off the nucleus onto an orbit. In the capture the
 * peaks are found by sampling the script, so the same frames always carry the same
 * balls; live, they come from the incoming level in the frame loop. */
function demoPulses(t) {
  const out = [];
  const step = 1 / 30;
  let prev = demoAt(Math.max(0, t - 0.9)).level;
  for (let s = Math.max(0, t - 0.9) + step; s <= t; s += step) {
    const now = demoAt(s).level;
    if (now - prev > 0.085 && now > 0.22) out.push({ age: t - s, power: clamp((now - prev) * 4) });
    prev = now;
  }
  return out;
}

let LIVE_PULSES = [];

function project(orbit, a, R, scale) {
  const x0 = Math.cos(a) * orbit.r * scale;
  const y0 = Math.sin(a) * orbit.r * scale;
  const z0 = 0;
  const cy = Math.cos(orbit.ay), sy = Math.sin(orbit.ay);
  const x1 = x0 * cy + z0 * sy, z1 = -x0 * sy + z0 * cy;
  const cx = Math.cos(orbit.ax), sx = Math.sin(orbit.ax);
  const y1 = y0 * cx - z1 * sx, z2 = y0 * sx + z1 * cx;
  return { x: CSS / 2 + x1 * R, y: CSS / 2 + y1 * R, z: z2 };
}

function ball(x, y, r, col, alpha) {
  if (alpha <= 0.01 || r <= 0) return;
  const g = ctx.createRadialGradient(x, y, 0, x, y, r);
  g.addColorStop(0, `rgba(255,255,255,${clamp(alpha)})`);
  g.addColorStop(0.35, rgba(col, alpha * 0.9));
  g.addColorStop(1, rgba(col, 0));
  ctx.fillStyle = g;
  ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = `rgba(255,255,255,${clamp(alpha * 0.95)})`;
  ctx.beginPath(); ctx.arc(x, y, Math.max(0.4, r * 0.30), 0, Math.PI * 2); ctx.fill();
}

function draw(t, level, state) {
  ctx.clearRect(0, 0, CSS, CSS);
  const S = { spin: SPR.spin, glow: SPR.glow, tight: SPR.tight, trail: SPR.trail, wob: SPR.wob,
              open: SPR.open, tilt: SPR.tilt, core: SPR.core,
              look: (MODES[state] || MODES.idle).look };
  const kick = 1 + IMPULSE * 0.035;
  const L = clamp(level);
  const R = CSS * 0.445;
  const spinMul = 0.62 + 1.20 * L;             // level drives the balls' speed
  const glow = Math.min(1.3, S.glow * (0.95 + 0.35 * L));  // and their brightness
  const scale = 1 - S.tight * L;               // listening pulls in, speaking opens
  const trailLen = S.trail * (0.70 + 0.7 * L); // and the tails get longer as he talks
  const pulses = DEMO ? demoPulses(t) : LIVE_PULSES;
  const small = CSS < 60;
  const isError = state === 'error';
  const shakeX = SHAKE * Math.sin(t * 47) * 0.6;
  const shakeY = SHAKE * Math.cos(t * 41) * 0.6;
  const cx = CSS / 2 + shakeX, cy = CSS / 2 + shakeY;
  const coreR = R * 0.19 * kick * (0.75 + 0.45 * (S.core || 1));

  ctx.globalCompositeOperation = 'lighter';
  drawDust(t, glow, CSS / 2, CSS / 2);

  // the light the whole atom sits in
  const halo = ctx.createRadialGradient(cx, cy, coreR * 0.4, cx, cy, R * 1.5);
  halo.addColorStop(0, rgba(CYAN, 0.13 * glow));
  halo.addColorStop(0.45, rgba(VIOLET, 0.07 * glow));
  halo.addColorStop(1, rgba(CYAN, 0));
  ctx.fillStyle = halo;
  ctx.beginPath(); ctx.arc(cx, cy, R * 1.5, 0, Math.PI * 2); ctx.fill();

  const tilt = S.tilt || 0;
  const OPEN = S.open || 0;
  // the inner set: tighter, faster, fainter - it reads as more machinery working
  const rings = OPEN > 0.08 ? ORBITS.concat(INNER_RINGS) : ORBITS;
  for (let i = 0; i < rings.length; i++) {
    const base = rings[i];
    const orbit = tilt ? { ...base, ax: base.ax + tilt, ay: base.ay + tilt * 0.6 } : base;
    const col = isError ? mix(orbit.col, PINK, 0.8) : orbit.col;
    let wob = 1 + S.wob * L * Math.sin(t * (7.5 + i * 0.5) + i * 1.7);
    if (S.look === 'inward') wob *= 1 + 0.03 * L * Math.sin(t * 3.2 - orbit.r * 6);
    const orbitScale = scale * wob;
    const orbitR = orbit.r * orbitScale * R;
    const spin = t * orbit.sp * spinMul * orbit.dir;

    // working: a highlight walks the orbits in sequence
    let sweep = 0;
    if (S.look === 'sweep') {
      const phase = (t * 0.75 - i * 0.16) % 1;
      sweep = phase < 0.26 ? Math.sin((phase / 0.26) * Math.PI) * 0.9 : 0;
    }

    // the faint path: what the ball is travelling along
    const SEGS = small ? 20 : 40;
    for (let b = 0; b < SEGS; b++) {
      const a0 = spin + (b / SEGS) * Math.PI * 2;
      const a1 = spin + ((b + 1) / SEGS) * Math.PI * 2;
      const p = project(orbit, a0, R, orbitScale);
      const q = project(orbit, a1, R, orbitScale);
      const z = (p.z + q.z) / 2;
      const depth = clamp((z + 1) / 2);
      // behind the nucleus it fades out, in front of it it is a little brighter
      const behind = z < 0 && Math.hypot((p.x - cx), (p.y - cy)) < coreR * 2.2 ? 0.35 : 1;
      const alpha = (isError ? 0.20 : 0.30) * glow * (0.35 + 0.65 * depth) * behind;
      if (alpha < 0.008) continue;
      // the bloom under the line: what makes a ring look like it is made of light
      ctx.strokeStyle = rgba(col, alpha * 0.30);
      ctx.lineWidth = Math.max(1.2, CSS * 0.028);
      ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.lineTo(q.x, q.y); ctx.stroke();
      ctx.strokeStyle = rgba(mix(col, [255, 255, 255], 0.35), Math.min(1, alpha * 1.5));
      ctx.lineWidth = Math.max(0.45, CSS * 0.008);
      ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.lineTo(q.x, q.y); ctx.stroke();
    }

    // the ball, and the trail fading out behind it
    const head = spin;
    const tailSteps = small ? 8 : 16;
    const tail = trailLen * (0.9 + 0.5 * (1 - L));
    for (let k = tailSteps; k >= 1; k--) {
      const f = k / tailSteps;                    // 1 at the far end of the tail
      const a0 = head - tail * f;
      const a1 = head - tail * (f - 1 / tailSteps);
      const p = project(orbit, a0, R, orbitScale);
      const q = project(orbit, a1, R, orbitScale);
      const z = (q.z + p.z) / 2;
      const depth = clamp((z + 1) / 2);
      const a = (1 - f) * (1 - f) * 0.85 * glow * (0.35 + 0.75 * depth) * (0.55 + 0.45 * L);
      if (a < 0.01) continue;
      ctx.strokeStyle = rgba(col, a);
      ctx.lineWidth = Math.max(0.4, CSS * 0.013 * (1 - f) * (0.55 + 0.45 * L));
      ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.lineTo(q.x, q.y); ctx.stroke();
    }

    // the ball itself: a small sphere of light, flaring in front of the nucleus
    const hp = project(orbit, head, R, orbitScale);
    const inFront = hp.z > 0;
    const crosses = Math.hypot(hp.x - cx, hp.y - cy) < coreR * 1.9;
    let flare = 1;
    if (inFront && crosses) flare = 1.55;          // passing in front of the nucleus
    else if (!inFront && crosses) flare = 0.55;   // passing behind it
    if (S.look === 'breaker' && i === 0) flare *= 1.5;  // the one that leaves formation
    const br = Math.max(small ? 1.1 : 1.4, CSS * 0.030 * orbit.ball * (0.85 + 0.5 * L)) * flare;
    ball(hp.x, hp.y, br * 2.4, col, clamp(0.20 * glow * flare + sweep));
    ball(hp.x, hp.y, br, col, clamp(0.85 * glow * (inFront ? 1 : 0.72)));
    if (sweep > 0.05) ball(hp.x, hp.y, br * 1.6, [255, 255, 255], sweep * 0.5);

    // thinking: this orbit's ball rides wide, out of formation
    if (S.look === 'breaker' && i === 0) {
      const wide = project(orbit, head + 0.5, R, orbitScale * 1.30);
      ball(wide.x, wide.y, Math.max(1.2, CSS * 0.026), col, 0.75 * glow);
    }
  }

  // the nucleus: hot white, pulsing on its own rhythm, brighter when he talks
  const pulse = 1 + 0.07 * Math.sin(t * 2.3) + 0.06 * L;
  const stateGrow = state === 'speaking' ? 1.16 : state === 'thinking' ? 0.94 : state === 'error' ? 1.08 : 1;
  const nr = coreR * pulse * stateGrow;
  const coreCol = isError ? mix(CYAN, PINK, 0.75) : CYAN;
  // the corona: wide, faint, and it is what makes the point read as a light source
  const core = ctx.createRadialGradient(cx, cy, 0, cx, cy, nr * 1.85);
  core.addColorStop(0, rgba([255, 255, 255], clamp(0.62 + 0.22 * L)));
  core.addColorStop(0.16, rgba([236, 250, 255], 0.40 * glow));
  core.addColorStop(0.42, rgba(coreCol, 0.14 * glow));
  core.addColorStop(1, rgba(coreCol, 0));
  ctx.fillStyle = core;
  ctx.beginPath(); ctx.arc(cx, cy, nr * 1.85, 0, Math.PI * 2); ctx.fill();
  // a hot point, small enough to stay a point: the eye reads a bright centre, not a blob
  const dot = Math.max(0.9, nr * 0.26);
  const hot = ctx.createRadialGradient(cx, cy, 0, cx, cy, dot);
  hot.addColorStop(0, 'rgba(255,255,255,1)');
  hot.addColorStop(0.55, rgba([255, 255, 255], 0.85));
  hot.addColorStop(1, rgba(coreCol, 0));
  ctx.fillStyle = hot;
  ctx.beginPath(); ctx.arc(cx, cy, dot, 0, Math.PI * 2); ctx.fill();
  // a thin ring just outside the point: structure at the centre instead of a smear
  ctx.strokeStyle = rgba(isError ? PINK : [225, 248, 255], clamp(0.22 * glow + 0.10 * L));
  ctx.lineWidth = Math.max(0.5, CSS * 0.0035);
  ctx.beginPath(); ctx.arc(cx, cy, nr * 0.62, 0, Math.PI * 2); ctx.stroke();

  // a peak throws an extra ball off the nucleus onto an orbit; it joins the circulation
  // and fades as it goes
  const newest = pulses.slice(-2);   // only the last two peaks throw a ball
  for (let k = 0; k < newest.length; k++) {
    const p = newest[k];
    const life = 1.35;
    if (p.age > life) continue;
    const orbit = ORBITS[(k + 1) % ORBITS.length];
    const fade = clamp(1 - p.age / life);
    const grow = clamp(p.age / 0.25);                    // it leaves the nucleus, not pops
    const rr = orbit.r * scale * (0.15 + 0.85 * grow);
    const a = t * orbit.sp * spinMul * orbit.dir * 0.6 + k;
    const q = project({ ...orbit, r: orbit.r * (0.15 + 0.85 * grow) }, a, R, scale);
    ball(q.x, q.y, Math.max(1.3, CSS * 0.032) * (0.6 + 0.6 * fade), CYAN, 0.9 * fade * (0.5 + 0.5 * p.power));
    void rr;
  }

  ctx.globalCompositeOperation = 'source-over';
}

/* ---------- capture paths: still, sheet, motion capture, live ---------- */
const SHEET = parseInt(params.get('sheet') || '0', 10);
if (SHEET > 0) {
  // One screenshot, N frames: the build captures a whole loop, or a slice of the
  // motion capture, at once.
  const sheet = document.createElement('canvas');
  sheet.width = Math.round(CSS * SHEET * dpr);
  sheet.height = Math.round(CSS * dpr);
  sheet.style.width = CSS * SHEET + 'px';
  sheet.style.height = CSS + 'px';
  const sctx = sheet.getContext('2d');
  const off = document.createElement('canvas');
  off.width = canvas.width;
  off.height = canvas.height;
  const offCtx = off.getContext('2d');
  offCtx.scale(dpr, dpr);
  const realCtx = ctx;
  const loop = parseFloat(params.get('loop') || '1');
  for (let f = 0; f < SHEET; f++) {
    const t = T0 + (DEMO ? f / FPS : (f / SHEET) * loop);
    let st = STATE, lv = LEVEL;
    if (DEMO) { const d = demoAt(t); st = d.state; lv = d.level; }
    ctx = offCtx;
    offCtx.clearRect(0, 0, CSS, CSS);
    onState(st);
    springStep(1 / 60, st);
    draw(t, lv, st);
    ctx = realCtx;
    sctx.drawImage(off, 0, 0, off.width, off.height,
                   Math.round(f * CSS * dpr), 0, off.width, off.height);
  }
  canvas.replaceWith(sheet);
  document.body.style.width = CSS * SHEET + 'px';
  document.body.style.height = CSS + 'px';
} else if (STILL) {
  // settle the spring before the still, so a screenshot shows the state arrived, not mid-transition
  for (let i = 0; i < 90; i++) springStep(1 / 60, STATE);
  draw(T0, LEVEL, STATE);
} else {
  // live: the window posts state and level into this frame, the tray plays the frames
  let target = LEVEL;
  let level = LEVEL;
  let lastLevel = LEVEL;
  let last = performance.now();
  window.setOrbLevel = (v) => { target = clamp(v); };
  window.setOrbState = (v) => { if (MODES[v]) STATE = v; };
  window.addEventListener('message', (e) => {
    const d = e.data || {};
    if (typeof d.level === 'number') target = clamp(d.level);
    if (typeof d.state === 'string' && MODES[d.state]) STATE = d.state;
  });
  const start = performance.now();
  function frame(now) {
    const dt = Math.min(0.1, (now - last) / 1000);
    last = now;
    const t = (now - start) / 1000;
    onState(STATE);
    springStep(dt, STATE);
    level += (target - level) * 0.18;   // a loud syllable swells instead of snapping
    if (level - lastLevel > 0.055 && level > 0.2) {
      LIVE_PULSES.push({ age: 0, power: clamp((level - lastLevel) * 4) });
    }
    lastLevel = level;
    LIVE_PULSES = LIVE_PULSES.filter((p) => (p.age += dt) < 1.4);
    draw(t, level, STATE);
    _raf(frame);
  }
  _raf(frame);

  orbApi.setState = (next) => { if (MODES[next]) STATE = next; };
  orbApi.setLevel = (v) => { target = clamp(v); };
}

  return {
    setState: (next: string) => orbApi.setState?.(next),
    setLevel: (v: number) => orbApi.setLevel?.(v),
    destroy: () => { rafIds.forEach((id) => cancelAnimationFrame(id)); rafIds.length = 0; },
  };
}
