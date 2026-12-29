import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router';
import { Sparkles, KeyRound, Mic, Fingerprint, Settings as SettingsIcon, ArrowRight, CheckCircle2 } from 'lucide-react';
import { useAppStore } from '../lib/store';

/**
 * NOVA: "Get started" inside the installed app.
 *
 * It used to be the upstream developer page: clone the repo, uv sync, ultron serve,
 * docker compose, "double-click Start NOVA.cmd". He is already inside the installed
 * app, in a window with no terminal, so every word of that was wrong for him.
 * What is left is what a finished app can actually ask for: a key, a microphone, a
 * voice. Everything else lives in Settings.
 */

type Brain = {
  provider: string;
  has_key: boolean;
  label?: string;
  active_label?: string;
  local_available?: boolean | null;
};

export function GetStartedPage() {
  const navigate = useNavigate();
  const [brain, setBrain] = useState<Brain | null>(null);
  const honorific = useAppStore((s) => s.settings.honorific);
  const [voiceMsg, setVoiceMsg] = useState('');

  useEffect(() => {
    fetch('/v1/ultron/keys')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d && setBrain(d))
      .catch(() => {});
  }, []);

  const card = (props: {
    icon: React.ReactNode;
    title: string;
    body: string;
    action: string;
    onClick: () => void;
    done?: boolean;
  }) => (
    <button
      onClick={props.onClick}
      className="text-left rounded-xl px-5 py-4 transition-colors cursor-pointer flex items-start gap-3 w-full"
      style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
    >
      <span style={{ color: props.done ? 'var(--color-accent)' : 'var(--color-text-tertiary)' }}>
        {props.done ? <CheckCircle2 size={18} /> : props.icon}
      </span>
      <span className="flex-1">
        <span className="block text-sm font-medium mb-0.5" style={{ color: 'var(--color-text)' }}>
          {props.title}
        </span>
        <span className="block text-xs leading-relaxed" style={{ color: 'var(--color-text-secondary)' }}>
          {props.body}
        </span>
      </span>
      <ArrowRight size={16} style={{ color: 'var(--color-text-tertiary)', marginTop: 2 }} />
    </button>
  );

  return (
    <div className="flex-1 overflow-y-auto">
      <div className="max-w-2xl mx-auto px-6 py-16">
        <div className="text-center mb-10">
          <div
            className="w-16 h-16 rounded-2xl flex items-center justify-center mx-auto mb-5"
            style={{ background: 'var(--color-accent-subtle)', color: 'var(--color-accent)' }}
          >
            <Sparkles size={32} />
          </div>
          <h1 className="text-3xl font-bold mb-2" style={{ color: 'var(--color-text)' }}>
            You're in
          </h1>
          <p
            className="text-sm leading-relaxed max-w-md mx-auto"
            style={{ color: 'var(--color-text-secondary)' }}
          >
            NOVA is installed and running on this PC. Two things make it yours: the AI
            that answers, and your voice.
          </p>
        </div>

        {/* NOVA: how it addresses him, asked once at the start next to the key and the
            mic. Skipping is fine: the question says what happens if he does. */}
        <div
          className="rounded-xl p-4 mb-6"
          style={{ background: 'var(--color-bg-secondary)', border: '1px solid var(--color-border)' }}
        >
          <p className="text-sm font-medium mb-1" style={{ color: 'var(--color-text)' }}>
            What should NOVA call you?
          </p>
          <div className="flex flex-wrap items-center gap-2 mt-2">
            {['sir', "ma'am"].map((option) => (
              <button
                key={option}
                onClick={() => useAppStore.getState().updateSettings({ honorific: option })}
                className="px-3 py-1.5 rounded-lg text-sm cursor-pointer"
                style={{
                  background:
                    (honorific || 'sir') === option
                      ? 'var(--color-accent-subtle)'
                      : 'transparent',
                  border: '1px solid var(--color-border)',
                  color: (honorific || 'sir') === option ? 'var(--color-accent)' : 'var(--color-text-secondary)',
                }}
              >
                {option}
              </button>
            ))}
            <input
              value={honorific === 'sir' || honorific === "ma'am" ? '' : honorific}
              onChange={(e) => useAppStore.getState().updateSettings({ honorific: e.target.value })}
              placeholder="or type what you like"
              aria-label="What should NOVA call you"
              className="px-3 py-1.5 rounded-lg text-sm flex-1 min-w-[10rem]"
              style={{
                background: 'var(--color-bg)',
                border: '1px solid var(--color-border)',
                color: 'var(--color-text)',
              }}
            />
          </div>
          <p className="text-xs mt-2" style={{ color: 'var(--color-text-tertiary)' }}>
            If you skip this, NOVA will call you sir. You can change it later in Settings.
          </p>
        </div>

        <div className="flex flex-col gap-3 mb-8">
          {card({
            icon: <KeyRound size={18} />,
            title: brain?.has_key ? `AI: ${brain.label ?? brain.provider}` : 'Add your AI key',
            body: brain?.has_key
              ? `${brain.active_label ?? brain.label ?? brain.provider} answers. Change it in Settings > AI provider.`
              : brain && brain.local_available === false
                ? 'No key yet, and no local model on this PC, so NOVA has nothing to think with. A free NVIDIA key takes a minute.'
                : 'No key yet. Add a free NVIDIA key so NOVA can think.',
            action: 'Settings',
            done: !!brain?.has_key,
            onClick: () => navigate('/settings'),
          })}
          {card({
            icon: <Mic size={18} />,
            title: 'Check the microphone',
            body: 'NOVA listens for the wake word and for push-to-talk. The microphone test is in Settings > Voice.',
            action: 'Settings',
            onClick: () => navigate('/settings'),
          })}
          {card({
            icon: <Fingerprint size={18} />,
            title: 'Learn my voice',
            body: 'NOVA reads a few lines back to you and remembers your voice, so it answers only you.',
            action: 'Learn',
            onClick: () => {
              void fetch('/v1/ultron/voice/learn', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: '{}',
              }).catch(() => {});
              setVoiceMsg('The window is opening. Read the lines it shows you.');
            },
          })}
          {card({
            icon: <SettingsIcon size={18} />,
            title: 'Everything else',
            body: 'Memory, the tray, push-to-talk keys, the phone app, updates: all in Settings.',
            action: 'Settings',
            onClick: () => navigate('/settings'),
          })}
        </div>

        {voiceMsg && (
          <p className="text-xs text-center mb-6" style={{ color: 'var(--color-text-secondary)' }}>
            {voiceMsg}
          </p>
        )}

        <div
          className="rounded-xl px-6 py-5"
          style={{ background: 'var(--color-bg-secondary)', border: '1px solid var(--color-border)' }}
        >
          <h3
            className="text-xs font-semibold uppercase tracking-wide mb-3"
            style={{ color: 'var(--color-text-tertiary)' }}
          >
            Keys
          </h3>
          <div className="grid grid-cols-2 gap-3 text-xs" style={{ color: 'var(--color-text-secondary)' }}>
            <div>
              <kbd className="font-mono px-1.5 py-0.5 rounded" style={{ background: 'var(--color-bg-tertiary)' }}>
                Ctrl+N
              </kbd>{' '}
              New chat
            </div>
            <div>
              <kbd className="font-mono px-1.5 py-0.5 rounded" style={{ background: 'var(--color-bg-tertiary)' }}>
                Ctrl+I
              </kbd>{' '}
              System panel
            </div>
            <div>
              <kbd className="font-mono px-1.5 py-0.5 rounded" style={{ background: 'var(--color-bg-tertiary)' }}>
                Right Alt
              </kbd>{' '}
              Push to talk
            </div>
            <div>
              <kbd className="font-mono px-1.5 py-0.5 rounded" style={{ background: 'var(--color-bg-tertiary)' }}>
                Tray
              </kbd>{' '}
              Everything else
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
