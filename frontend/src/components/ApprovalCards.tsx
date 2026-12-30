// NOVA: the approval card.
//
// When NOVA wants to do something while Poorav is away, it has to ask, and the
// card names the exact path, address or app - never a paraphrase. The card
// carries its own ten-minute clock; when the clock runs out the card goes away
// and the action has to be asked for again.

import { useCallback, useEffect, useState } from 'react';
import { ShieldQuestion } from 'lucide-react';
import { clockLeft, decideApproval, fetchApprovals, type ApprovalCard } from '../lib/autonomy';

const WHAT: Record<string, string> = {
  read: 'read this file',
  write: 'write this file',
  delete: 'delete this file',
  open: 'open this app',
  // NOVA: the six things NOVA can do on the screen. Each one is its own card, and
  // the card names the exact action: a different app, key or point is a new card.
  open_app: 'open this app',
  focus_window: 'bring this window to the front',
  type_text: 'type this text',
  press_keys: 'press these keys',
  click_at: 'click at this point',
  screenshot: 'take a screenshot',
};

/** Actions that happen on the screen, so the card does not say "while you are away". */
const ON_SCREEN = new Set(['open_app', 'focus_window', 'type_text', 'press_keys', 'click_at', 'screenshot']);

export function ApprovalCards() {
  const [cards, setCards] = useState<ApprovalCard[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [recent, setRecent] = useState('');
  const [tick, setTick] = useState(() => Date.now());

  const load = useCallback(() => {
    fetchApprovals()
      .then((next) => setCards(next))
      .catch(() => setCards([])); // a server that cannot answer must not put an error on his screen
  }, []);

  useEffect(() => {
    load();
    const timer = setInterval(load, 5000);
    return () => clearInterval(timer);
  }, [load]);

  useEffect(() => {
    if (cards.length === 0) return;
    const timer = setInterval(() => setTick(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [cards.length]);

  const answer = useCallback(
    async (id: string, decision: 'allow' | 'deny') => {
      setBusy(id);
      setError('');
      const card = cards.find((c) => c.id === id);
      try {
        const answer = await decideApproval(id, decision);
        setCards((current) => current.filter((c) => c.id !== id));
        setRecent(
          card
            ? decision === 'allow'
              ? `Allowed once: ${card.target}`
              : `Said no: ${card.target}`
            : 'Answer saved',
        );
        // A screen action runs as soon as it is allowed. If it could not be done,
        // say why here rather than letting the card vanish as if it worked.
        if (decision === 'allow' && answer?.outcome && answer.outcome.done === false) {
          setError(answer.outcome.detail || 'That could not be done.');
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : 'That answer was not saved');
      } finally {
        setBusy(null);
      }
    },
    [cards],
  );

  useEffect(() => {
    if (!recent) return;
    const timer = setTimeout(() => setRecent(''), 5000);
    return () => clearTimeout(timer);
  }, [recent]);

  if (cards.length === 0 && !recent) return null;

  return (
    <div
      className="fixed z-50 flex flex-col gap-2"
      style={{ width: 440, maxWidth: 'calc(100vw - 2rem)', bottom: 92, left: 'calc(50% + 100px)', transform: 'translateX(-50%)' }}
    >
      {cards.map((card) => {
        // The server sends seconds_left with the card; count down from it locally
        // so the clock moves without another request.
        const elapsed = Math.floor((tick - Date.parse(card.ts)) / 1000);
        const left = Number.isFinite(elapsed) ? Math.max(0, card.seconds_left - elapsed) : card.seconds_left;
        return (
          <div
            key={card.id}
            role="dialog"
            aria-label="NOVA is asking to do something"
            className="rounded-xl p-4 shadow-lg"
            style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
          >
            <div className="flex items-center gap-2">
              <ShieldQuestion size={16} style={{ color: 'var(--color-accent)' }} />
              <span className="text-sm font-medium" style={{ color: 'var(--color-text)' }}>
                NOVA wants to {WHAT[card.kind] ?? card.kind}{' '}
                {ON_SCREEN.has(card.kind) ? 'on your screen' : 'while you are away'}
              </span>
              <span className="ml-auto whitespace-nowrap text-[11px] tabular-nums" style={{ color: 'var(--color-text-tertiary)' }}>
                {clockLeft(left)} left
              </span>
            </div>
            <div
              className="mt-2 rounded-lg px-2.5 py-2 font-mono text-[11px] break-all"
              style={{ background: 'var(--color-bg-secondary)', border: '1px solid var(--color-border)', color: 'var(--color-text)' }}
            >
              {card.target}
            </div>
            {card.summary && (
              <div className="mt-2 text-xs" style={{ color: 'var(--color-text-secondary)' }}>{card.summary}</div>
            )}
            {card.reason && (
              <div className="mt-1 text-xs" style={{ color: 'var(--color-text-tertiary)' }}>{card.reason}</div>
            )}
            {error && (
              <div className="mt-2 text-xs" style={{ color: 'var(--color-error)' }}>{error}</div>
            )}
            <div className="mt-3 flex gap-2">
              <button
                type="button"
                onClick={() => answer(card.id, 'allow')}
                disabled={busy === card.id}
                className="px-3 py-1.5 rounded-lg text-xs font-medium cursor-pointer disabled:opacity-50"
                style={{ background: 'var(--color-accent)', color: 'var(--color-on-accent)' }}
              >
                {busy === card.id ? 'Saving...' : 'Allow once'}
              </button>
              <button
                type="button"
                onClick={() => answer(card.id, 'deny')}
                disabled={busy === card.id}
                className="px-3 py-1.5 rounded-lg text-xs cursor-pointer disabled:opacity-50"
                style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
              >
                No
              </button>
              <span className="ml-auto self-center text-[10px]" style={{ color: 'var(--color-text-tertiary)' }}>
                {ON_SCREEN.has(card.kind) ? 'once only, this exact action' : 'once only, this exact path'}
              </span>
            </div>
          </div>
        );
      })}
      {recent && (
        <div
          className="rounded-lg px-3 py-2 text-xs font-mono break-all"
          style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-secondary)' }}
        >
          {recent}
        </div>
      )}
    </div>
  );
}
