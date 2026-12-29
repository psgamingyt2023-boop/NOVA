import { useRef, useEffect, useState, useCallback } from 'react';
import { useNavigate } from 'react-router';
import { LiveOrb } from '../LiveOrb';
import { MessageBubble } from './MessageBubble';
import { InputArea } from './InputArea';
import { StreamingDots } from './StreamingDots';
import { shortcut } from '../../lib/platform';
import { useAppStore } from '../../lib/store';
import { shouldAutoplayFinishedReply, useTtsStore } from '../../lib/tts';
import { stripThinkTags } from '../../lib/message-text';
import { Sparkles, PanelRightOpen, PanelRightClose, Database, MessageSquare, X, KeyRound } from 'lucide-react';
import { listConnectors } from '../../lib/connectors-api';

function getGreeting(): string {
  const hour = new Date().getHours();
  if (hour < 12) return 'Good morning';
  if (hour < 18) return 'Good afternoon';
  return 'Good evening';
}

export function ChatArea() {
  const activeId = useAppStore((s) => s.activeId);
  const messages = useAppStore((s) => s.messages);
  const streamState = useAppStore((s) => s.streamState);
  const systemPanelOpen = useAppStore((s) => s.systemPanelOpen);
  const toggleSystemPanel = useAppStore((s) => s.toggleSystemPanel);
  const navigate = useNavigate();
  const listRef = useRef<HTMLDivElement>(null);
  const shouldAutoScroll = useRef(true);
  const wasStreaming = useRef(false);
  const lastScrollTop = useRef(0);
  const isCurrentChatStreaming = streamState.isStreaming && streamState.conversationId === activeId;

  // Autoplay: speak a reply once it is finished, never while it streams -- a
  // partial sentence would be synthesized and then cut off by the next chunk.
  // autoSpokenId fences the message so re-renders cannot repeat it.
  const voiceOutputEnabled = useAppStore((s) => s.settings.voiceOutputEnabled);
  const voiceAutoplay = useAppStore((s) => s.settings.voiceAutoplay);
  // Probe the backend as soon as voice output is switched on. Without this the
  // first reply could never autoplay: `available` is only set by ensureHealth,
  // which until now ran solely from the per-message read-aloud button -- and
  // that button does not exist until a reply is already on screen.
  useEffect(() => {
    if (!voiceOutputEnabled) return;
    useTtsStore.getState().ensureHealth();
  }, [voiceOutputEnabled]);

  // Speak on the falling edge of a stream -- the moment a reply finishes -- and
  // never merely because a finished reply happens to be on screen. Opening the
  // app or switching conversations would otherwise read stale history aloud,
  // and browsers block that anyway: playback with no preceding user gesture is
  // rejected outright, so the failure would be silent in both senses.
  const streamingConversationRef = useRef<string | null>(null);
  useEffect(() => {
    const last = messages[messages.length - 1];
    const tts = useTtsStore.getState();
    const justFinished = shouldAutoplayFinishedReply(
      streamingConversationRef.current,
      activeId,
      streamState.isStreaming,
      last,
      tts.autoSpokenId,
    );
    streamingConversationRef.current = isCurrentChatStreaming ? activeId : null;

    if (!justFinished) return;
    if (!voiceOutputEnabled || !voiceAutoplay) return;

    if (!last || last.role !== 'assistant' || activeId === null) return;

    // Model loading may still be in flight when a fast reply completes. Wait
    // for the probe, then confirm that this is still the active finished reply.
    const completedConversationId = activeId;
    const completedMessageId = last.id;
    void tts.ensureHealth().then(() => {
      const app = useAppStore.getState();
      const currentTts = useTtsStore.getState();
      const currentLast = app.messages[app.messages.length - 1];
      if (app.activeId !== completedConversationId || app.streamState.isStreaming) return;
      if (!app.settings.voiceOutputEnabled || !app.settings.voiceAutoplay) return;
      if (currentLast?.id !== completedMessageId || currentTts.available !== true) return;
      if (currentTts.autoSpokenId === completedMessageId) return;

      const text = stripThinkTags(currentLast.content);
      if (!text) return;
      currentTts.markAutoSpoken(completedMessageId);
      void currentTts.speak(completedMessageId, text);
    });
  }, [activeId, messages, streamState.isStreaming, isCurrentChatStreaming, voiceOutputEnabled, voiceAutoplay]);
  const currentStreamContent = isCurrentChatStreaming ? streamState.content : '';

  // Check if any data sources are connected
  const [hasConnectedSources, setHasConnectedSources] = useState<boolean | null>(null);
  const [bannerDismissed, setBannerDismissed] = useState(false);

  useEffect(() => {
    listConnectors()
      .then((list) => setHasConnectedSources(list.some((c) => c.connected)))
      .catch(() => setHasConnectedSources(null));
  }, []);

  useEffect(() => {
    // Sending a message always pins the view to the bottom, even if the
    // user had scrolled up to read earlier messages.
    if (isCurrentChatStreaming && !wasStreaming.current) {
      shouldAutoScroll.current = true;
    }
    wasStreaming.current = isCurrentChatStreaming;
    if (shouldAutoScroll.current && listRef.current) {
      listRef.current.scrollTop = listRef.current.scrollHeight;
    }
  }, [messages, currentStreamContent, isCurrentChatStreaming]);

  const handleScroll = () => {
    if (!listRef.current) return;
    const { scrollTop, scrollHeight, clientHeight } = listRef.current;
    const distance = scrollHeight - scrollTop - clientHeight;
    const scrolledUp = scrollTop < lastScrollTop.current;
    lastScrollTop.current = scrollTop;
    if (scrolledUp && distance >= 1) {
      // Any upward scroll away from the bottom stops autoscroll immediately,
      // so streaming content never fights the user (no jitter). Sub-1px
      // upward movement (elastic bounce settling at the bottom) is ignored.
      shouldAutoScroll.current = false;
    } else if (!scrolledUp) {
      // Re-engage when scrolled back to the bottom. < 2 rather than < 1:
      // at fractional zoom levels the at-bottom residual can reach 1px,
      // which would otherwise leave autoscroll permanently disengaged.
      shouldAutoScroll.current = distance < 2;
    }
  };

  // NOVA: which brain answers, in one line at the top of the window.
  const [brain, setBrain] = useState<{ active_label: string; has_key: boolean; label: string; local_available: boolean | null } | null>(null);
  // NOVA: "checking…" must resolve to something true. If the server does not answer, the
  // line says so once instead of sitting there for the life of the window.
  const [brainDown, setBrainDown] = useState(false);
  const [build, setBuild] = useState<{ version: string; desktop: string }>({ version: '', desktop: '' });
  useEffect(() => {
    fetch('/v1/ultron/keys')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d) setBrain(d);
        else setBrainDown(true);
      })
      .catch(() => setBrainDown(true));
    fetch('/v1/version')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d && setBuild({ version: String(d.version ?? ''), desktop: String(d.desktop ?? '') }))
      .catch(() => {});
  }, []);
  const buildStale = !!build.version && !!build.desktop && build.version !== build.desktop;

  // NOVA: a long job runs in the background; the window says where it is and can stop it.
  const [job, setJob] = useState<{ id: string; title: string; current: number; total: number } | null>(null);
  useEffect(() => {
    let alive = true;
    const tick = () =>
      fetch('/v1/ultron/jobs')
        .then((r) => (r.ok ? r.json() : null))
        .then((d) => {
          if (!alive) return;
          const a = d?.active;
          setJob(a ? { id: a.id, title: a.title, current: a.current, total: a.total } : null);
        })
        .catch(() => {});
    tick();
    const timer = setInterval(tick, 4000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, []);

  const isEmpty = messages.length === 0 && !isCurrentChatStreaming;

  const PanelIcon = systemPanelOpen ? PanelRightClose : PanelRightOpen;
  // NOVA: with nothing to talk about yet, four zeroed metrics are noise. The panel is
  // there when there is a conversation to look at, and the toggle still opens it.
  const showSystemPanel = systemPanelOpen && !isEmpty;

  return (
    <div className="flex flex-col h-full">
      {/* Toggle bar */}
      <div className="flex items-center justify-between px-3 py-1.5 shrink-0">
        <span
          className="text-xs truncate"
          style={{ color: brain && !brain.has_key ? 'var(--color-accent)' : 'var(--color-text-tertiary)' }}
          title="The AI answering you. Change it in Settings > AI provider."
        >
          {brain ? `Brain: ${brain.active_label}` : brainDown ? 'Brain: not connected' : 'Brain: checking…'}
          {build.desktop ? ` · NOVA ${build.desktop}` : ''}
          {buildStale ? ` (window on ${build.version}, reopen NOVA)` : ''}
        </span>
        <button
          onClick={toggleSystemPanel}
          className="p-1.5 rounded-md transition-colors cursor-pointer"
          style={{ color: 'var(--color-text-tertiary)' }}
          title={`${systemPanelOpen ? 'Hide' : 'Show'} system panel (${shortcut('I')})`}
        >
          <PanelIcon size={16} />
        </button>
      </div>

      {/* NOVA: the job, its step, and the way to stop it */}
      {job && (
        <div
          className="mx-4 mb-2 flex items-center gap-3 px-4 py-2 rounded-lg text-xs shrink-0"
          style={{ background: 'var(--color-accent-subtle)', border: '1px solid var(--color-border)' }}
        >
          <span style={{ color: 'var(--color-text-secondary)', flex: 1 }}>
            {job.title}: step {job.current} of {job.total}
          </span>
          <button
            onClick={() => void fetch(`/v1/ultron/jobs/${job.id}/stop`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).catch(() => {})}
            className="px-2 py-1 rounded cursor-pointer"
            style={{ background: 'transparent', color: 'var(--color-text-tertiary)', border: '1px solid var(--color-border)' }}
          >
            Stop
          </button>
        </div>
      )}

      {/* NOVA: no key means no brain. Say it where he is looking, with the way out. */}
      {brain && !brain.has_key && (
        <div
          className="mx-4 mb-2 flex items-center gap-3 px-4 py-3 rounded-lg text-sm shrink-0"
          style={{ background: 'var(--color-accent-subtle)', border: '1px solid var(--color-border)' }}
        >
          <KeyRound size={16} style={{ color: 'var(--color-accent)', flexShrink: 0 }} />
          <span style={{ color: 'var(--color-text-secondary)', flex: 1 }}>
            {brain.local_available === false
              ? 'No AI key is set and no local model is installed, so NOVA has nothing to think with.'
              : 'No AI key is set, so NOVA is using the small local model on this PC.'}
          </span>
          <button
            onClick={() => navigate('/settings')}
            className="px-3 py-1 rounded text-xs font-medium cursor-pointer"
            style={{ background: 'var(--color-accent)', color: 'var(--color-on-accent)', border: 'none' }}
          >
            Add a key
          </button>
        </div>
      )}

      {/* Data sources banner */}
      {hasConnectedSources === false && !bannerDismissed && (
        <div
          className="mx-4 mb-2 flex items-center gap-3 px-4 py-3 rounded-lg text-sm shrink-0"
          style={{
            background: 'var(--color-accent-subtle)',
            border: '1px solid var(--color-border)',
          }}
        >
          <Database size={16} style={{ color: 'var(--color-accent)', flexShrink: 0 }} />
          <span style={{ color: 'var(--color-text-secondary)', flex: 1 }}>
            Connect your data sources (Gmail, iMessage, Slack, etc.) to get personalized answers.
          </span>
          <button
            onClick={() => navigate('/data-sources')}
            className="px-3 py-1 rounded text-xs font-medium cursor-pointer"
            style={{ background: 'var(--color-accent)', color: 'var(--color-on-accent)', border: 'none' }}
          >
            Connect
          </button>
          <button
            onClick={() => setBannerDismissed(true)}
            className="p-1 rounded cursor-pointer"
            style={{ color: 'var(--color-text-tertiary)', background: 'transparent', border: 'none' }}
          >
            <X size={14} />
          </button>
        </div>
      )}
      <div
        ref={listRef}
        onScroll={handleScroll}
        className="flex-1 overflow-y-auto"
      >
        {isEmpty ? (
          <div className="flex flex-col items-center justify-center h-full px-4">
            {/* NOVA: the orb and the greeting are one block, and the space belongs below
                them rather than between them. The field behind recedes so the orb is the
                brightest thing on the screen. */}
            <div className="flex flex-col items-center -translate-y-10">
              <div className="relative flex items-center justify-center">
                <div
                  aria-hidden
                  style={{
                    position: 'absolute',
                    zIndex: 0,
                    width: 520,
                    height: 520,
                    borderRadius: '50%',
                    // the field recedes behind the orb: it takes the page's own
                    // background colour, so it darkens in dark mode and lightens
                    // in light mode instead of painting a grey blob on white
                    background:
                      'radial-gradient(circle, color-mix(in srgb, var(--color-bg-primary) 86%, transparent) 0%, color-mix(in srgb, var(--color-bg-primary) 52%, transparent) 42%, transparent 72%)',
                  }}
                />
                <div
                  aria-hidden
                  style={{
                    position: 'absolute',
                    zIndex: 0,
                    width: 380,
                    height: 380,
                    borderRadius: '50%',
                    background:
                      'radial-gradient(circle, rgba(86,232,255,0.16) 0%, rgba(86,232,255,0.05) 46%, rgba(86,232,255,0) 72%)',
                  }}
                />
                {/* the field above is absolute, so the orb has to sit above it: an
                    absolutely positioned sibling paints over a static one */}
                <div style={{ position: 'relative', zIndex: 1 }}>
                  <LiveOrb state="idle" size={340} />
                </div>
              </div>
              <h2 className="text-2xl font-semibold -mt-2" style={{ color: 'var(--color-text)' }}>
                {getGreeting()}
              </h2>
              <p className="text-sm text-center max-w-sm mt-2 mb-5" style={{ color: 'var(--color-text-secondary)' }}>
                {brain?.has_key
                  ? `Ask anything. ${brain.label} answers; your files stay on this PC.`
                  : brain && brain.local_available === false
                    ? 'No AI key is set and no local model is installed. Add a key in Settings > AI provider.'
                    : 'No AI key is set yet. Add one in Settings > AI provider.'}
              </p>
            {/* Quick action hints */}
            <div className="flex gap-3">
              <button
                onClick={() => navigate('/data-sources')}
                className="flex items-center gap-2 px-4 py-2.5 rounded-lg text-xs cursor-pointer transition-colors"
                style={{
                  background: 'var(--color-bg-secondary)',
                  border: '1px solid var(--color-border)',
                  color: 'var(--color-text-secondary)',
                }}
                onMouseEnter={(e) => (e.currentTarget.style.borderColor = 'var(--color-accent)')}
                onMouseLeave={(e) => (e.currentTarget.style.borderColor = 'var(--color-border)')}
              >
                <Database size={14} style={{ color: 'var(--color-accent)' }} />
                Connect Data Sources
              </button>
              <button
                onClick={() => { navigate('/data-sources'); setTimeout(() => window.dispatchEvent(new CustomEvent('switch-tab', { detail: 'messaging' })), 100); }}
                className="flex items-center gap-2 px-4 py-2.5 rounded-lg text-xs cursor-pointer transition-colors"
                style={{
                  background: 'var(--color-bg-secondary)',
                  border: '1px solid var(--color-border)',
                  color: 'var(--color-text-secondary)',
                }}
                onMouseEnter={(e) => (e.currentTarget.style.borderColor = 'var(--color-accent)')}
                onMouseLeave={(e) => (e.currentTarget.style.borderColor = 'var(--color-border)')}
              >
                <MessageSquare size={14} style={{ color: 'var(--color-accent)' }} />
                Set Up Messaging Channels
              </button>
            </div>
            </div>
          </div>
        ) : (
          <div className="max-w-[var(--chat-max-width)] mx-auto px-4 py-6">
            {messages.map((msg, i) => {
              const isLastAssistant =
                i === messages.length - 1 && msg.role === 'assistant';
              return (
                <MessageBubble
                  key={msg.id}
                  message={msg}
                  isLive={isLastAssistant && isCurrentChatStreaming}
                />
              );
            })}
            {(() => {
              if (!isCurrentChatStreaming || streamState.content !== '') return null;
              // For research messages the ResearchTimeline handles its own
              // pre-content loading state — suppress the generic dots.
              const last = messages[messages.length - 1];
              if (last?.role === 'assistant' && last.isResearch) return null;
              return (
                <div className="flex justify-start mb-4">
                  <StreamingDots phase={streamState.phase} />
                </div>
              );
            })()}
          </div>
        )}
      </div>
      <InputArea />
    </div>
  );
}
