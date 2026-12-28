import { useEffect, useRef, useState } from 'react';

/**
 * NOVA: the window's orb is the same canvas the tray uses (public/orb.html).
 *
 * It runs live: state and microphone level are posted into the frame, so the orb
 * follows his voice instead of playing a fixed animation. Nothing here draws: the
 * page owns the art, this owns the wiring.
 */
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

  useEffect(() => {
    levelRef.current = level ?? 0;
    const send = () =>
      frame.current?.contentWindow?.postMessage(
        { state: shownState, level: levelRef.current },
        '*',
      );
    send();
    const timer = setInterval(send, 120); // the level changes with his voice
    return () => clearInterval(timer);
  }, [shownState, state, level]);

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
