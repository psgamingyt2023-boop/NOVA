import { useEffect, useRef, useState } from 'react';
import { mountOrb, type OrbHandle } from '../lib/orb-art';

/**
 * NOVA: the window's orb is the same drawing the tray and the standalone page use.
 *
 * It used to be an iframe. A frame always shows its own edge, because the surface
 * behind it has a grid and a tint the frame cannot reproduce, so it read as a
 * rectangle around the orb. It now draws on a canvas inside the page, where the
 * background is already right.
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
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const orbRef = useRef<OrbHandle | null>(null);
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
    const el = canvasRef.current;
    if (!el) return;
    const orb = mountOrb(el, { state: shownState, level: levelRef.current, size });
    orbRef.current = orb;
    return () => {
      orb.destroy();
      orbRef.current = null;
    };
    // size is the canvas geometry: a new size is a new mount
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [size]);

  useEffect(() => {
    orbRef.current?.setState(shownState);
  }, [shownState]);

  useEffect(() => {
    levelRef.current = level ?? 0;
    orbRef.current?.setLevel(levelRef.current);
  }, [level]);

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      title="NOVA"
      style={{ width: size, height: size, display: 'block', pointerEvents: 'none' }}
    />
  );
}
