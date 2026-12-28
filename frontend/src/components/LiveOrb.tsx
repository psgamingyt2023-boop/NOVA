import { useEffect, useRef } from 'react';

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

  useEffect(() => {
    levelRef.current = level ?? 0;
    const send = () =>
      frame.current?.contentWindow?.postMessage(
        { state, level: levelRef.current },
        '*',
      );
    send();
    const timer = setInterval(send, 120); // the level changes with his voice
    return () => clearInterval(timer);
  }, [state, level]);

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
