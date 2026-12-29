import { useEffect, useRef, useState } from 'react';

/**
 * NOVA: the window's orb is the same canvas the tray uses (public/orb.html).
 *
 * It runs live: state and microphone level are posted into the frame, so the orb
 * follows his voice instead of playing a fixed animation. Nothing here draws: the
 * page owns the art, this owns the wiring.
 */

/** The colour actually painted behind the orb, so the frame can match it exactly.
 * A near-black guess leaves a visible rectangle on any surface that is not that
 * exact shade; this reads the first ancestor that paints a background. */
function surfaceColour(from: HTMLElement | null): string {
  let el: HTMLElement | null = from;
  while (el) {
    const c = getComputedStyle(el).backgroundColor;
    if (c && c !== 'transparent' && c !== 'rgba(0, 0, 0, 0)') return c;
    el = el.parentElement;
  }
  return document.documentElement.classList.contains('dark') ? '#0b0b0f' : '#ffffff';
}

export function LiveOrb({
  state = 'idle',
  size = 110,
  level,
}: {
  state?: string;
  size?: number;
  level?: number;
}) {
  const frame = useRef<HTMLIFrameElement>(null);
  const levelRef = useRef(level ?? 0);
  // NOVA: a background job is "acting" on the PC, so the window's orb shows it even
  // when the chat is idle.
  const [jobActive, setJobActive] = useState(false);
  useEffect(() => {
    let alive = true;
    const tick = () =>
      fetch('/v1/ultron/jobs')
        .then((r) => (r.ok ? r.json() : null))
        .then((d) => alive && setJobActive(!!d?.active))
        .catch(() => {});
    tick();
    const timer = setInterval(tick, 3000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, []);
  const shownState = jobActive && state === 'idle' ? 'acting' : state;
  // NOVA: if orb.html is missing, the server answers with the app's own index page, and
  // the frame would show the whole interface shrunk into a 110 px circle. Ask once, and
  // fall back to a plain dot rather than that.
  const [orbOk, setOrbOk] = useState(true);
  useEffect(() => {
    let alive = true;
    fetch('/orb.html', { method: 'HEAD' })
      .then((r) => {
        const type = r.headers.get('content-type') || '';
        if (alive) setOrbOk(r.ok && type.includes('html'));
      })
      .catch(() => alive && setOrbOk(false));
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    levelRef.current = level ?? 0;
    const send = () =>
      frame.current?.contentWindow?.postMessage(
        {
          state: shownState,
          level: levelRef.current,
          bg: surfaceColour(frame.current),
          // the frame paints this, so it never shows as a square on the page
        },
        '*',
      );
    send();
    const timer = setInterval(send, 120); // the level changes with his voice
    return () => clearInterval(timer);
  }, [shownState, state, level]);

  if (!orbOk) {
    return (
      <div
        title="NOVA"
        style={{
          width: size,
          height: size,
          borderRadius: '50%',
          background:
            'radial-gradient(circle at 50% 45%, rgba(255,120,90,0.95), rgba(200,40,30,0.55) 55%, rgba(120,0,0,0) 72%)',
        }}
      />
    );
  }

  return (
    <iframe
      ref={frame}
      src={`/orb.html?state=${encodeURIComponent(state)}&size=${size}`}
      title="NOVA"
      style={{
        width: size,
        height: size,
        border: 'none',
        background: 'transparent',
        pointerEvents: 'none',
      }}
    />
  );
}
