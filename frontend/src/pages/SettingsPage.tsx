// NOVA: changed from Open Ultron by Poorav Solanki, 26 December 2026
// (the About section names NOVA and its author, and credits the upstream work).
import { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { AboutSection } from '../components/About';
import {
  Palette,
  Globe,
  Cpu,
  Database,
  Info,
  Check,
  Sun,
  Moon,
  Monitor,
  Download,
  Upload,
  Trash2,
  Mic,
  Key,
  Search,
  Brain,
  RefreshCw,
  Folder,
} from 'lucide-react';
import { useAppStore, type ThemeMode } from '../lib/store';
import { authHeaders, getBase } from '../lib/api';
import { fetchEnvironment, pagePort, type EnvironmentView } from '../lib/environment';
import {
  addSchedule,
  deleteSchedule,
  fetchSchedules,
  stopRun,
  actionVerb,
  actionWhen,
  fetchAutonomyActions,
  fetchAutonomySettings,
  runGateSelfcheck,
  saveAutonomySettings,
  undoAutonomyAction,
  type AutonomyAction,
  type AutonomySchedule,
  type RunStateView,
} from '../lib/autonomy';
import { deviceTimeZone, listTimeZones, resolveTimeZone, utcOffsetLabel } from '../lib/timezone';
import {
  approveAction,
  denyAction,
  fetchPendingApprovals,
  type PendingApproval,
  checkHealth,
  fetchSpeechHealth,
  fetchTtsHealth,
  getMemoryStats,
  getInferenceSource,
  setInferenceSource,
  getCloudKeyStatus,
  saveCloudKey,
  fetchToolCredentialStatus,
  saveToolCredentials,
  deleteToolCredential,
  isTauri,
  type InferenceSource,
  type MemoryStats,
} from '../lib/api';
import { isAutoUpdateDisabled, setAutoUpdateDisabled } from '../components/Desktop/UpdateChecker';

const CLOUD_KEY_STATUS_CHANGED = 'openjarvis-cloud-key-status-changed';

function OllamaModelList() {
  const [models, setModels] = useState<Array<{ name: string; size: number }>>([]);
  useEffect(() => {
    fetch('http://localhost:11434/api/tags')
      .then(r => r.json())
      .then(data => setModels((data.models || []).map((m: any) => ({ name: m.name, size: m.size }))))
      .catch(() => setModels([]));
  }, []);
  if (models.length === 0) return <span className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>No models loaded</span>;
  return (
    <div className="flex flex-wrap gap-1">
      {models.map(m => (
        <span key={m.name} className="flex items-center gap-1 px-2 py-0.5 rounded text-[10px]"
          style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text)' }}>
          <span style={{ width: 6, height: 6, borderRadius: '50%', background: 'var(--color-success)', display: 'inline-block' }} />
          {m.name} ({(m.size / 1e9).toFixed(1)} GB)
        </span>
      ))}
    </div>
  );
}

function ApiKeyInput({
  keyName,
  placeholder,
  toolName,
}: {
  keyName: string;
  placeholder: string;
  toolName?: string;
}) {
  const [value, setValue] = useState('');
  const [saved, setSaved] = useState(false);
  const [hasKey, setHasKey] = useState(false);
  const [error, setError] = useState('');
  const desktopKeyStorage = isTauri();
  const serverToolStorage = !desktopKeyStorage && !!toolName;
  const canManage = desktopKeyStorage || serverToolStorage;

  const refresh = useCallback(async () => {
    if (!canManage) {
      setHasKey(false);
      return;
    }
    try {
      const status = desktopKeyStorage
        ? await getCloudKeyStatus()
        : await fetchToolCredentialStatus(toolName!);
      setHasKey(!!status[keyName]);
    } catch {
      setHasKey(false);
    }
  }, [canManage, desktopKeyStorage, keyName, toolName]);

  useEffect(() => {
    void refresh();
    window.addEventListener(CLOUD_KEY_STATUS_CHANGED, refresh);
    return () => window.removeEventListener(CLOUD_KEY_STATUS_CHANGED, refresh);
  }, [refresh]);

  const save = async (v: string) => {
    const next = v.trim();
    if (!next) return;
    setError('');
    try {
      if (desktopKeyStorage) {
        await saveCloudKey(keyName, next);
      } else if (toolName) {
        await saveToolCredentials(toolName, { [keyName]: next });
      } else {
        return;
      }
      setValue('');
      setHasKey(true);
      setSaved(true);
      window.dispatchEvent(new Event(CLOUD_KEY_STATUS_CHANGED));
      setTimeout(() => setSaved(false), 2000);
    } catch (e: any) {
      setError(e?.message || 'Failed to save API key');
    }
  };

  const remove = async () => {
    setError('');
    try {
      if (desktopKeyStorage) {
        await saveCloudKey(keyName, '');
      } else if (toolName) {
        await deleteToolCredential(toolName, keyName);
      } else {
        return;
      }
      setValue('');
      setHasKey(false);
      setSaved(true);
      window.dispatchEvent(new Event(CLOUD_KEY_STATUS_CHANGED));
      setTimeout(() => setSaved(false), 2000);
    } catch (e: any) {
      setError(e?.message || 'Failed to remove API key');
    }
  };

  return (
    <div className="flex items-center gap-2">
      <input
        type="password"
        value={value}
        onChange={e => setValue(e.target.value)}
        onBlur={() => { if (value.trim()) void save(value); }}
        placeholder={hasKey ? (desktopKeyStorage ? 'Saved in secure storage' : 'Saved by local server') : placeholder}
        disabled={!canManage}
        className="w-48 px-2 py-1 rounded text-xs"
        style={{ background: 'var(--color-bg)', border: '1px solid var(--color-border)', color: 'var(--color-text)' }} />
      {hasKey && (
        <button
          onClick={() => void remove()}
          className="px-2 py-1 rounded text-[10px] cursor-pointer"
          style={{ color: 'var(--color-error)', border: '1px solid var(--color-error)' }}
        >
          Remove
        </button>
      )}
      {saved && <span className="text-[10px]" style={{ color: 'var(--color-success)' }}>Saved</span>}
      {error && <span className="text-[10px]" style={{ color: 'var(--color-error)' }}>{error}</span>}
    </div>
  );
}

function CloudProviderStatus({ label, keyName }: { label: string; keyName: string }) {
  const [hasKey, setHasKey] = useState(false);
  const desktopKeyStorage = isTauri();

  const refresh = useCallback(async () => {
    if (!desktopKeyStorage) {
      setHasKey(false);
      return;
    }
    try {
      const status = await getCloudKeyStatus();
      setHasKey(!!status[keyName]);
    } catch {
      setHasKey(false);
    }
  }, [desktopKeyStorage, keyName]);

  useEffect(() => {
    void refresh();
    window.addEventListener(CLOUD_KEY_STATUS_CHANGED, refresh);
    return () => window.removeEventListener(CLOUD_KEY_STATUS_CHANGED, refresh);
  }, [refresh]);

  return (
    <span className="flex items-center gap-1 text-xs" style={{ color: 'var(--color-text-secondary)' }}>
      <span style={{
        width: 6, height: 6, borderRadius: '50%', display: 'inline-block',
        background: hasKey ? 'var(--color-success)' : 'var(--color-text-tertiary)',
      }} />
      {label}
    </span>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div
      className="rounded-xl p-5"
      style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
    >
      <h3 className="text-sm font-semibold mb-4" style={{ color: 'var(--color-text)' }}>
        {title}
      </h3>
      {children}
    </div>
  );
}

function SettingRow({ label, description, children }: { label: string; description?: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between py-3" style={{ borderBottom: '1px solid var(--color-border-subtle)' }}>
      <div className="min-w-0">
        <div className="text-sm" style={{ color: 'var(--color-text)' }}>{label}</div>
        {description && (
          <div className="text-xs mt-0.5 break-words" style={{ color: 'var(--color-text-tertiary)' }}>{description}</div>
        )}
      </div>
      <div>{children}</div>
    </div>
  );
}

type MemoryStatus =
  | { kind: 'loading' }
  | { kind: 'ready'; stats: MemoryStats }
  | { kind: 'error'; message: string };

export function MemoryStatusRow({
  status,
  onRetry,
}: {
  status: MemoryStatus;
  onRetry: () => void;
}) {
  const stats = status.kind === 'ready' ? status.stats : null;
  // NOVA: never print the word "undefined" here. A missing field means the
  // backend did not report it, and the row says that instead.
  const description = status.kind === 'error'
    ? status.message
    : status.kind === 'loading' || !stats
      ? 'Checking memory backend...'
      : stats.backend === 'none'
        ? 'Memory is not configured'
        : !stats.backend
          ? 'Memory is on, but the server did not report which backend or how many entries.'
          : `${stats.backend} backend — ${typeof stats.entries === 'number' ? stats.entries : 'an unreported number of'} entries`;
  const label = status.kind === 'loading'
    ? 'Checking...'
    : stats?.backend === 'none'
      ? 'Not configured'
      : stats && stats.backend && typeof stats.entries === 'number'
        ? `${stats.entries} entries`
        : 'Unavailable';

  return (
    <SettingRow label="Memory status" description={description}>
      <div className="flex items-center gap-2">
        <Brain size={14} style={{ color: stats && stats.backend !== 'none' ? 'var(--color-accent)' : 'var(--color-text-tertiary)' }} />
        <span className="text-xs whitespace-nowrap" style={{ color: 'var(--color-text-secondary)' }}>
          {label}
        </span>
        {status.kind === 'error' && (
          <button
            type="button"
            onClick={onRetry}
            className="text-xs underline cursor-pointer whitespace-nowrap"
            style={{ color: 'var(--color-accent)' }}
          >
            Retry
          </button>
        )}
      </div>
    </SettingRow>
  );
}

const themeOptions: { value: ThemeMode; label: string; icon: typeof Sun }[] = [
  { value: 'light', label: 'Light', icon: Sun },
  { value: 'dark', label: 'Dark', icon: Moon },
  { value: 'system', label: 'System', icon: Monitor },
];

export function SettingsPage() {
  const settings = useAppStore((s) => s.settings);
  const timeZones = useMemo(listTimeZones, []);
  const updateSettings = useAppStore((s) => s.updateSettings);
  const [avatar, setAvatar] = useState('orb');
  useEffect(() => {
    fetch('/v1/ultron/presence', { headers: authHeaders() })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d?.look && setAvatar(d.look))
      .catch(() => {});
  }, []);
  const switchAvatar = (look: string) => {
    setAvatar(look);
    fetch(`/v1/ultron/sentinel?on=${look === 'humanoid'}`, { method: 'POST', headers: authHeaders() }).catch(() => {});
    showSaved();
  };
  const conversations = useAppStore((s) => s.conversations);
  const serverInfo = useAppStore((s) => s.serverInfo);
  const [healthy, setHealthy] = useState<boolean | null>(null);
  const [speechBackendAvailable, setSpeechBackendAvailable] = useState<boolean | null>(null);
  const [ttsBackend, setTtsBackend] = useState<{ available: boolean; backend?: string; voice_id?: string } | null>(null);
  const [saved, setSaved] = useState(false);

  const [autoUpdateEnabled, setAutoUpdateEnabled] = useState(() => !isAutoUpdateDisabled());
  const [updateCheckState, setUpdateCheckState] = useState<'idle' | 'checking' | 'available' | 'latest'>('idle');

  const handleAutoUpdateToggle = useCallback((enabled: boolean) => {
    setAutoUpdateEnabled(enabled);
    setAutoUpdateDisabled(!enabled);
  }, []);

  const handleCheckNow = useCallback(async () => {
    if (!(window as any).__TAURI_INTERNALS__) return;
    setUpdateCheckState('checking');
    try {
      const { check } = await import('@tauri-apps/plugin-updater');
      const update = await check();
      setUpdateCheckState(update ? 'available' : 'latest');
      setTimeout(() => setUpdateCheckState('idle'), 4000);
    } catch {
      setUpdateCheckState('idle');
    }
  }, []);

  const [memoryStatus, setMemoryStatus] = useState<MemoryStatus>({ kind: 'loading' });
  const memoryRequestId = useRef(0);
  const [memoryEnabled, setMemoryEnabled] = useState(() => {
    try { return localStorage.getItem('openjarvis-memory-enabled') !== 'false'; } catch { return true; }
  });
  const [memoryBackend, setMemoryBackend] = useState(() => {
    try { return localStorage.getItem('openjarvis-memory-backend') || 'sqlite'; } catch { return 'sqlite'; }
  });
  const [memoryTopK, setMemoryTopK] = useState(() => {
    try { return parseInt(localStorage.getItem('openjarvis-memory-top-k') || '5'); } catch { return 5; }
  });
  const [memoryMinScore, setMemoryMinScore] = useState(() => {
    try { return parseFloat(localStorage.getItem('openjarvis-memory-min-score') || '0.1'); } catch { return 0.1; }
  });
  const [memoryMaxTokens, setMemoryMaxTokens] = useState(() => {
    try { return parseInt(localStorage.getItem('openjarvis-memory-max-tokens') || '2048'); } catch { return 2048; }
  });

  // NOVA: which AI actually answers, and the key box in the place he looks for it.
  const [aiKey, setAiKey] = useState('');
  const [aiProvider, setAiProvider] = useState('nvidia');
  const [aiState, setAiState] = useState<{
    provider: string;
    has_key: boolean;
    model: string;
    label?: string;
    active_label?: string;
    local_available?: boolean | null;
    models?: { id: string; label: string }[];
  } | null>(null);
  const [aiTest, setAiTest] = useState<{ ok: boolean; answer: string; model: string; error: string } | null>(null);
  const [aiMsg, setAiMsg] = useState('');
  // NOVA: the action log. Read when the screen opens, and after every undo.
  const [autonomyLog, setAutonomyLog] = useState<
    { state: 'loading' } | { state: 'ready'; actions: AutonomyAction[] } | { state: 'error'; message: string }
  >({ state: 'loading' });
  const [undoingId, setUndoingId] = useState<string | null>(null);
  // NOVA: the switch is not a local preference. It lives in the server's
  // settings file, and turning it on runs the gate check on this PC first.
  const [gateLine, setGateLine] = useState<{ state: 'idle' | 'checking' | 'ok' | 'failed'; text: string }>({
    state: 'idle',
    text: '',
  });
  const [autonomyError, setAutonomyError] = useState('');
  // NOVA: the real paths, and whether each one is on this PC. A missing folder
  // stays on the list, marked, rather than silently leaving the scope.
  const [autonomyFolderPaths, setAutonomyFolderPaths] = useState<{ name: string; path: string; exists: boolean }[]>([]);
  // NOVA: the schedules he owns, and whether a run is going right now.
  const [schedules, setSchedules] = useState<AutonomySchedule[]>([]);
  const [runState, setRunState] = useState<RunStateView | null>(null);
  const [newScheduleFolder, setNewScheduleFolder] = useState('');
  const [newScheduleMinutes, setNewScheduleMinutes] = useState(60);
  const [scheduleError, setScheduleError] = useState('');
  // NOVA: proposals the proactive agent queued for him, and his answer to each.
  const [proposals, setProposals] = useState<PendingApproval[]>([]);
  const [pcTest, setPcTest] = useState<{ ok: boolean; detail: string } | null>(null);
  const [proactive, setProactive] = useState<{ enabled: boolean; channel: string; can_enable: boolean } | null>(null);
  const [proactiveError, setProactiveError] = useState('');
  // NOVA: what this PC's NOVA is, kept when it stops answering so the panel can say
  // "not answering" with the last facts it had instead of going blank.
  const [env, setEnv] = useState<EnvironmentView | null>(null);
  const [envAt, setEnvAt] = useState(0);
  const [envDown, setEnvDown] = useState(false);
  // NOVA: what it remembers about him, so he can read it, correct it and take it back.
  const [facts, setFacts] = useState<{ text: string; created_at: number }[]>([]);
  const [factDraft, setFactDraft] = useState<{ text: string; draft: string } | null>(null);
  const [factError, setFactError] = useState('');
  const loadFacts = useCallback(() => {
    fetch(`${getBase()}/v1/memory/facts`, { headers: authHeaders() })
      .then((r) => (r.ok ? r.json() : { facts: [] }))
      .then((d: { facts?: { text: string; created_at: number }[] }) => setFacts(d.facts ?? []))
      .catch(() => setFacts([]));
  }, []);
  useEffect(() => {
    loadFacts();
  }, [loadFacts]);
  const factAction = useCallback(
    (path: string, body: Record<string, string>) => {
      setFactError('');
      void fetch(`${getBase()}${path}`, {
        method: 'POST',
        headers: { ...authHeaders(), 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      })
        .then(async (r) => {
          if (!r.ok) {
            const detail = await r.json().catch(() => null);
            throw new Error(detail?.detail || `That did not work (HTTP ${r.status})`);
          }
          setFactDraft(null);
          loadFacts();
        })
        .catch((err: unknown) => setFactError(err instanceof Error ? err.message : 'That did not work'));
    },
    [loadFacts],
  );
  useEffect(() => {
    let alive = true;
    const tick = () => {
      fetchEnvironment()
        .then((view) => {
          if (!alive) return;
          setEnv(view);
          setEnvAt(Date.now());
          setEnvDown(false);
        })
        .catch(() => {
          if (alive) setEnvDown(true);
        });
    };
    tick();
    const timer = setInterval(tick, 3000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, []);
  const loadAutonomyLog = useCallback(() => {
    fetchAutonomyActions(20)
      .then((actions) => setAutonomyLog({ state: 'ready', actions }))
      .catch((err: unknown) => setAutonomyLog({ state: 'error', message: err instanceof Error ? err.message : 'Could not read the action log' }));
  }, []);
  const onUndo = useCallback(
    async (id: string) => {
      setUndoingId(id);
      try {
        await undoAutonomyAction(id);
      } catch (err) {
        setAutonomyLog({ state: 'error', message: err instanceof Error ? err.message : 'Undo failed' });
        setUndoingId(null);
        return;
      }
      setUndoingId(null);
      loadAutonomyLog();
    },
    [loadAutonomyLog],
  );
  const [voice, setVoice] = useState<{ has_print: boolean; enabled: boolean; active: boolean } | null>(null);
  const [voiceMsg, setVoiceMsg] = useState('');
  const [mic, setMic] = useState<{ tested: boolean; peak: number; device: string; heard: boolean } | null>(null);
  const [micMsg, setMicMsg] = useState('');

  const loadAutonomySettings = useCallback(() => {
    fetchAutonomySettings()
      .then((remote) =>
        {
          updateSettings({
            autonomyEnabled: remote.enabled,
            autonomyMode: remote.mode === 'allowed' ? 'allowed' : 'ask',
            autonomyFolders: remote.folders,
          });
          setAutonomyFolderPaths(remote.folder_paths ?? []);
        },
      )
      .catch(() => {
        /* an older server without the endpoint keeps the stored defaults */
      });
  }, [updateSettings]);

  const onAutonomyToggle = useCallback(async () => {
    const next = !settings.autonomyEnabled;
    setAutonomyError('');
    try {
      const saved = await saveAutonomySettings({ enabled: next });
      updateSettings({ autonomyEnabled: saved.enabled });
    } catch (err) {
      setAutonomyError(err instanceof Error ? err.message : 'Could not save the switch');
      return;
    }
    if (!next) {
      setGateLine({ state: 'idle', text: '' });
      return;
    }
    setGateLine({ state: 'checking', text: 'Checking the gate on this PC before it may run...' });
    try {
      const report = await runGateSelfcheck();
      if (report.ok) {
        setGateLine({ state: 'ok', text: report.line });
      } else {
        setGateLine({ state: 'failed', text: report.line });
        updateSettings({ autonomyEnabled: false });
      }
    } catch (err) {
      setGateLine({
        state: 'failed',
        text: `The gate check could not run, so the switch stays off: ${err instanceof Error ? err.message : 'unknown error'}`,
      });
      updateSettings({ autonomyEnabled: false });
    }
  }, [settings.autonomyEnabled, updateSettings]);

  const onAutonomyMode = useCallback(
    async (mode: 'ask' | 'allowed') => {
      setAutonomyError('');
      try {
        const saved = await saveAutonomySettings({ mode });
        updateSettings({ autonomyMode: saved.mode === 'allowed' ? 'allowed' : 'ask' });
      } catch (err) {
        setAutonomyError(err instanceof Error ? err.message : 'Could not save the mode');
      }
    },
    [updateSettings],
  );

  const loadProactive = useCallback(() => {
    fetch(`${getBase()}/v1/autonomy/proactive`, { headers: authHeaders() })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d && setProactive(d))
      .catch(() => setProactive(null));
  }, []);

  const loadProposals = useCallback(() => {
    fetchPendingApprovals()
      .then((rows) => setProposals(rows))
      .catch(() => setProposals([]));
  }, []);

  const loadSchedules = useCallback(() => {
    fetchSchedules()
      .then(({ schedules: rows, state }) => {
        setSchedules(rows);
        setRunState(state);
      })
      .catch(() => {
        /* an older server without schedules keeps the section empty */
      });
  }, []);

  useEffect(() => {
    if (!runState?.running) return;
    const timer = setInterval(loadSchedules, 250);
    return () => clearInterval(timer);
  }, [runState?.running, loadSchedules]);

  const loadMic = useCallback(() => {
    fetch('/v1/ultron/voice/mic-test')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d && setMic(d))
      .catch(() => {});
  }, []);
  const [update, setUpdate] = useState<{
    current: string;
    desktop: string;
    latest: string;
    available: boolean;
    log_tail: string;
  } | null>(null);
  const [updateMsg, setUpdateMsg] = useState('');
  const [jobList, setJobList] = useState<
    { id: string; title: string; status: string; current: number; total: number; done_count: number; note: string; took?: number; steps?: { n: number; text: string; status: string; result?: string }[] }[]
  >([]);

  const loadJobs = useCallback(() => {
    fetch('/v1/ultron/jobs')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d && setJobList(d.jobs || []))
      .catch(() => {});
  }, []);

  // NOVA: he looks in Settings for everything, so the PC check lives here too, not only
  // in the tray. The window cannot touch the microphone or the tray itself, so it asks
  // the desktop app and reads the report it writes back.
  const [pcReport, setPcReport] = useState('');
  const [pcAt, setPcAt] = useState(0);
  const [pcBusy, setPcBusy] = useState(false);
  const [pcCopied, setPcCopied] = useState(false);
  const [logName, setLogName] = useState('desktop');
  const [logLines, setLogLines] = useState<string[]>([]);
  const [logPath, setLogPath] = useState('');
  const [logAt, setLogAt] = useState(0);
  const [logCopied, setLogCopied] = useState(false);
  const [showAllJobs, setShowAllJobs] = useState(false);

  const loadLog = useCallback((which: string) => {
    setLogName(which);
    fetch(`/v1/ultron/logs?name=${which}&lines=40`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (!d) return;
        setLogLines(d.lines || []);
        setLogPath(d.path || '');
        setLogAt(d.modified || 0);
      })
      .catch(() => {});
  }, []);

  const [didSay, setDidSay] = useState('');
  const [didFacts, setDidFacts] = useState<{ jobs_finished?: string[]; jobs_open?: string[]; reminders_fired?: string[]; actions?: string[] } | null>(null);

  const loadWhatIDid = useCallback(() => {
    fetch('/v1/ultron/what-i-did?hours=24')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (!d) return;
        setDidSay(d.say || '');
        setDidFacts(d.facts || null);
      })
      .catch(() => {});
  }, []);
  const [pcNoAnswer, setPcNoAnswer] = useState(false);

  const loadPcReport = useCallback(() => {
    fetch('/v1/ultron/pc-check')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (!d) return;
        setPcReport(d.report || '');
        setPcAt(d.at || 0);
        return d.at || 0;
      })
      .catch(() => {});
  }, []);

  const runPcCheck = useCallback(async () => {
    setPcBusy(true);
    setPcNoAnswer(false);
    const asked = Date.now() / 1000;
    await fetch('/v1/ultron/pc-check', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    }).catch(() => {});
    // The desktop app answers within a couple of seconds; give it four before saying so.
    for (let i = 0; i < 8; i += 1) {
      await new Promise((r) => setTimeout(r, 500));
      const d = await fetch('/v1/ultron/pc-check')
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null);
      if (d && d.at && d.at >= asked - 1) {
        setPcReport(d.report || '');
        setPcAt(d.at);
        setPcBusy(false);
        return;
      }
    }
    setPcBusy(false);
    setPcNoAnswer(true);
    loadPcReport();
  }, [loadPcReport]);

  const loadUpdate = useCallback(() => {
    fetch('/v1/ultron/update')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d && setUpdate(d))
      .catch(() => {});
  }, []);

  useEffect(() => {
    loadUpdate();
    loadMic();
    loadJobs();
    loadAutonomyLog();
    loadAutonomySettings();
    loadSchedules();
    loadProposals();
    loadProactive();
    // NOVA: the last check is worth seeing without pressing anything; "not run yet" is
    // information too, and an empty box read as a broken section.
    loadPcReport();
  }, [loadUpdate, loadMic, loadJobs, loadPcReport]);

  // NOVA: while a job is running the list has to move by itself; a stale "step 1 of 5"
  // is what makes a long job look stuck.
  useEffect(() => {
    if (!jobList.some((j) => j.status === 'running')) return;
    const timer = setInterval(loadJobs, 3000);
    return () => clearInterval(timer);
  }, [jobList, loadJobs]);

  useEffect(() => {
    fetch('/v1/ultron/voice')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d && setVoice(d))
      .catch(() => {});
  }, []);

  const loadAi = useCallback(() => {
    fetch('/v1/ultron/keys')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (!d) return;
        setAiState(d);
        if (d.provider && d.provider !== 'none') setAiProvider(d.provider);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    loadAi();
  }, [loadAi]);

  const saveAiKey = useCallback(async () => {
    setAiMsg('');
    try {
      const r = await fetch('/v1/ultron/keys', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ provider: aiProvider, key: aiKey.trim() }),
      });
      if (!r.ok) {
        const d = await r.json().catch(() => ({}));
        setAiMsg(d.detail || 'That key was not accepted.');
        return;
      }
      const d = await r.json();
      setAiState({ provider: d.provider, has_key: true, model: d.model });
      setAiKey('');
      setAiMsg('Saved. NOVA answers with this from now on.');
    } catch (e: any) {
      setAiMsg(e?.message ?? 'Could not save it.');
    }
  }, [aiProvider, aiKey]);

  const [srcKind, setSrcKind] = useState<InferenceSource['kind']>('ollama');
  const [customHost, setCustomHost] = useState('http://localhost:1234/v1');
  const [customModel, setCustomModel] = useState('');
  const [customEngine, setCustomEngine] = useState('lmstudio');
  const [customKey, setCustomKey] = useState('');
  const [srcMsg, setSrcMsg] = useState('');

  useEffect(() => {
    getInferenceSource().then((s) => {
      setSrcKind(s.kind);
      if (s.host) setCustomHost(s.host);
      if (s.model) setCustomModel(s.model);
      if (s.engine) setCustomEngine(s.engine);
    }).catch(() => {});
  }, []);

  const saveSource = useCallback(async () => {
    try {
      if (srcKind === 'custom') {
        await setInferenceSource({ kind: 'custom', host: customHost, model: customModel, engine: customEngine, apiKey: customKey || undefined });
      } else {
        await setInferenceSource({ kind: 'ollama' });
      }
      setSrcMsg('Saved — restart the app to apply.');
    } catch (e: any) {
      setSrcMsg(e?.message ?? 'Failed to save.');
    }
  }, [srcKind, customHost, customModel, customEngine, customKey]);

  const refreshMemoryStatus = useCallback(async () => {
    const requestId = ++memoryRequestId.current;
    setMemoryStatus({ kind: 'loading' });
    try {
      const stats = await getMemoryStats();
      if (requestId === memoryRequestId.current) {
        setMemoryStatus({ kind: 'ready', stats });
      }
    } catch (error) {
      if (requestId === memoryRequestId.current) {
        setMemoryStatus({
          kind: 'error',
          message: error instanceof Error ? error.message : String(error),
        });
      }
    }
  }, []);

  useEffect(() => {
    void refreshMemoryStatus();
    const onFocus = () => { void refreshMemoryStatus(); };
    window.addEventListener('focus', onFocus);
    return () => {
      window.removeEventListener('focus', onFocus);
      ++memoryRequestId.current;
    };
  }, [refreshMemoryStatus, settings.apiUrl]);

  useEffect(() => {
    checkHealth().then(setHealthy);
    fetchSpeechHealth()
      .then((h) => setSpeechBackendAvailable(h.available))
      .catch(() => setSpeechBackendAvailable(false));
    fetchTtsHealth()
      .then((h) => setTtsBackend(h))
      .catch(() => setTtsBackend({ available: false }));
  }, []);

  const showSaved = () => {
    setSaved(true);
    setTimeout(() => setSaved(false), 1500);
  };

  const handleExport = () => {
    const data = localStorage.getItem('openjarvis-conversations') || '{}';
    const blob = new Blob([data], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `openjarvis-export-${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleImport = () => {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = '.json';
    input.onchange = (e) => {
      const file = (e.target as HTMLInputElement).files?.[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = (ev) => {
        try {
          const data = JSON.parse(ev.target?.result as string);
          if (data.version === 1) {
            localStorage.setItem('openjarvis-conversations', JSON.stringify(data));
            useAppStore.getState().loadConversations();
            showSaved();
          }
        } catch {}
      };
      reader.readAsText(file);
    };
    input.click();
  };

  const [confirmClear, setConfirmClear] = useState(false);
  const handleClear = () => {
    if (!confirmClear) {
      setConfirmClear(true);
      setTimeout(() => setConfirmClear(false), 3000);
      return;
    }
    localStorage.removeItem('openjarvis-conversations');
    useAppStore.getState().loadConversations();
    setConfirmClear(false);
    showSaved();
  };

  return (
    <div className="flex-1 overflow-y-auto px-6 py-10">
      <div className="max-w-2xl mx-auto">
        <header className="mb-6">
          <div className="flex items-center justify-between gap-3">
            <h1 className="text-lg font-semibold" style={{ color: 'var(--color-text)' }}>
              Settings
            </h1>
            {saved && (
              <span className="flex items-center gap-1 text-xs px-2 py-1 rounded-full" style={{
                background: 'var(--color-accent-subtle)',
                color: 'var(--color-success)',
              }}>
                <Check size={12} /> Saved
              </span>
            )}
          </div>
          <p className="text-sm mt-2 max-w-2xl" style={{ color: 'var(--color-text-secondary)' }}>
            App preferences — appearance, model defaults, keyboard shortcuts, and data management.
          </p>
        </header>

        <div className="flex flex-col gap-4">
          {/* Appearance */}
          <Section title="Appearance">
            <SettingRow label="NOVA's look" description="The orb, or the humanoid 3D hologram (Sentinel mode). Shown in the NOVA window. You can also just say “change to humanoid” or “back to the orb”.">
              <div className="flex gap-1 p-0.5 rounded-lg" style={{ background: 'var(--color-bg-secondary)' }}>
                {[['orb', 'Orb'], ['humanoid', 'Humanoid']].map(([value, label]) => (
                  <button
                    key={value}
                    onClick={() => switchAvatar(value)}
                    className="px-3 py-1.5 rounded-md text-xs font-medium transition-colors cursor-pointer"
                    style={{
                      background: avatar === value ? 'var(--color-surface)' : 'transparent',
                      color: avatar === value ? 'var(--color-text)' : 'var(--color-text-tertiary)',
                      boxShadow: avatar === value ? 'var(--shadow-sm)' : 'none',
                    }}
                  >
                    {label}
                  </button>
                ))}
                {logLines.length > 0 && (
                  <button
                    onClick={() => {
                      navigator.clipboard?.writeText(logLines.join('\n')).then(
                        () => setLogCopied(true),
                        () => setLogCopied(false),
                      );
                    }}
                    className="text-sm px-3 py-1.5 rounded-lg"
                    style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
                  >
                    {logCopied ? 'Copied' : 'Copy'}
                  </button>
                )}
              </div>
            </SettingRow>
            <SettingRow label="Theme" description="Choose how NOVA looks">
              <div className="flex gap-1 p-0.5 rounded-lg" style={{ background: 'var(--color-bg-secondary)' }}>
                {themeOptions.map((opt) => {
                  const isActive = settings.theme === opt.value;
                  return (
                    <button
                      key={opt.value}
                      onClick={() => { updateSettings({ theme: opt.value }); showSaved(); }}
                      className="flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium transition-colors cursor-pointer"
                      style={{
                        background: isActive ? 'var(--color-surface)' : 'transparent',
                        color: isActive ? 'var(--color-text)' : 'var(--color-text-tertiary)',
                        boxShadow: isActive ? 'var(--shadow-sm)' : 'none',
                      }}
                    >
                      <opt.icon size={14} />
                      {opt.label}
                    </button>
                  );
                })}
              </div>
            </SettingRow>
            <SettingRow label="Font size">
              <select
                value={settings.fontSize}
                onChange={(e) => { updateSettings({ fontSize: e.target.value as any }); showSaved(); }}
                className="text-sm px-3 py-1.5 rounded-lg outline-none cursor-pointer"
                style={{
                  background: 'var(--color-bg-secondary)',
                  color: 'var(--color-text)',
                  border: '1px solid var(--color-border)',
                }}
              >
                <option value="small">Small</option>
                <option value="default">Default</option>
                <option value="large">Large</option>
              </select>
            </SettingRow>
            <SettingRow
              label="What NOVA calls you"
              description="Used in replies, spoken and written. Leave it empty and NOVA calls you sir."
            >
              <input
                aria-label="What NOVA calls you"
                value={settings.honorific}
                onChange={(e) => { updateSettings({ honorific: e.target.value }); showSaved(); }}
                placeholder="sir"
                className="text-sm px-3 py-1.5 rounded-lg outline-none max-w-[14rem]"
                style={{
                  background: 'var(--color-bg-secondary)',
                  color: 'var(--color-text)',
                  border: '1px solid var(--color-border)',
                }}
              />
            </SettingRow>
            <SettingRow
              label="Time zone"
              description={`Dates and times in answers use this zone. Now: ${resolveTimeZone(settings.timeZone)} (${utcOffsetLabel(resolveTimeZone(settings.timeZone))})`}
            >
              <select
                aria-label="Time zone"
                value={settings.timeZone}
                onChange={(e) => { updateSettings({ timeZone: e.target.value }); showSaved(); }}
                className="text-sm px-3 py-1.5 rounded-lg outline-none cursor-pointer max-w-[14rem]"
                style={{
                  background: 'var(--color-bg-secondary)',
                  color: 'var(--color-text)',
                  border: '1px solid var(--color-border)',
                }}
              >
                <option value="">Automatic ({deviceTimeZone()})</option>
                {timeZones.map((zone) => (
                  <option key={zone} value={zone}>{zone}</option>
                ))}
              </select>
            </SettingRow>
          </Section>

          {/* NOVA: the autonomy switch. It ships off, and nothing runs in the background
              until he turns it on here. Mode starts at "ask first" so the first thing it
              does is show him a card rather than act. */}
          <Section title="Autonomy">
            <SettingRow
              label="Let NOVA work while I am away"
              description="Off means NOVA starts nothing on its own: no scheduled reads, no tidy-ups, nothing in the background. What you ask for yourself still happens. On, it may only do the work below, and only while you are not using the PC."
            >
              <button
                role="switch"
                aria-checked={settings.autonomyEnabled}
                aria-label="Let NOVA work while I am away"
                onClick={() => { void onAutonomyToggle(); }}
                className="cursor-pointer rounded-full transition-colors"
                style={{
                  width: 44,
                  height: 24,
                  background: settings.autonomyEnabled ? 'var(--color-accent)' : 'var(--color-bg-secondary)',
                  border: '1px solid var(--color-border)',
                  position: 'relative',
                }}
              >
                <span
                  style={{
                    position: 'absolute',
                    top: 2,
                    left: settings.autonomyEnabled ? 22 : 2,
                    width: 18,
                    height: 18,
                    borderRadius: 9,
                    background: settings.autonomyEnabled ? 'var(--color-on-accent)' : 'var(--color-text-tertiary)',
                    transition: 'left 140ms ease-out',
                  }}
                />
              </button>
            </SettingRow>
            <SettingRow
              label="When it wants to do something"
              description={
                settings.autonomyEnabled
                  ? 'Ask first shows you a card with the exact file, address or app before NOVA does anything on its own. Allowed work only skips the card for reads inside the folders below and still never writes without asking. Either way, a screen action NOVA decides to take for itself is always a card, and one you ask for yourself is not.'
                  : `The switch above is off, so nothing reads this yet. It is remembered as "${settings.autonomyMode === 'ask' ? 'Ask first' : 'Allowed work only'}", which is what it will use the moment you turn it on.`
              }
            >
              {settings.autonomyEnabled ? (
                <div className="flex gap-1 p-0.5 rounded-lg" style={{ background: 'var(--color-bg-secondary)', border: '1px solid var(--color-border)' }}>
                  {([['ask', 'Ask first'], ['allowed', 'Allowed work only']] as const).map(([value, label]) => {
                    const chosen = settings.autonomyMode === value;
                    return (
                      <button
                        key={value}
                        onClick={() => { void onAutonomyMode(value); }}
                        aria-pressed={chosen}
                        className="px-3 py-1.5 rounded-md text-xs font-medium transition-colors flex items-center gap-1.5 cursor-pointer whitespace-nowrap"
                        style={{
                          background: chosen ? 'var(--color-surface)' : 'transparent',
                          color: chosen ? 'var(--color-text)' : 'var(--color-text-tertiary)',
                          border: `1px solid ${chosen ? 'var(--color-border)' : 'transparent'}`,
                        }}
                      >
                        {chosen && <Check size={12} />}
                        {label}
                      </button>
                    );
                  })}
                </div>
              ) : (
                <div className="flex flex-col items-end gap-1">
                  <span
                    className="px-2.5 py-1 rounded-md text-xs whitespace-nowrap"
                    style={{ border: '1px dashed var(--color-border)', color: 'var(--color-text-tertiary)' }}
                  >
                    {settings.autonomyMode === 'ask' ? 'Ask first' : 'Allowed work only'}
                  </span>
                  <span className="text-[10px] whitespace-nowrap" style={{ color: 'var(--color-text-tertiary)' }}>
                    remembered, not active
                  </span>
                </div>
              )}
            </SettingRow>
            <SettingRow
              label="Folders it may read while you are away"
              description="Reading only. It cannot write here without asking. Saved passwords, browser profiles, .ssh keys, .env files and wallet files are never read, whichever folders are listed."
            >
              <div
                className="rounded-lg overflow-hidden"
                style={{ background: 'var(--color-bg-secondary)', border: '1px solid var(--color-border)', minWidth: 250 }}
              >
                {(autonomyFolderPaths.length
                  ? autonomyFolderPaths
                  : settings.autonomyFolders.map((name) => ({ name, path: name, exists: true }))
                ).map((folder, i) => (
                  <div
                    key={folder.path}
                    className="flex items-center gap-2 px-2.5 py-1.5 text-xs"
                    style={{
                      borderTop: i ? '1px solid var(--color-border)' : 'none',
                      color: 'var(--color-text-secondary)',
                    }}
                  >
                    <Folder size={12} style={{ color: 'var(--color-text-tertiary)', flex: 'none' }} />
                    <span className="truncate" title={folder.path}>{folder.path}</span>
                    <span
                      className="ml-auto whitespace-nowrap text-[10px]"
                      style={{ color: folder.exists ? 'var(--color-text-tertiary)' : 'var(--color-error)' }}
                    >
                      {folder.exists ? 'read only' : 'not on this PC'}
                    </span>
                  </div>
                ))}
              </div>
            </SettingRow>
            {(gateLine.text || autonomyError) && (
              <div
                className="mb-3 rounded-lg px-2.5 py-2 text-xs"
                style={{
                  background: 'var(--color-bg-secondary)',
                  border: '1px solid var(--color-border)',
                  color: gateLine.state === 'failed' || autonomyError ? 'var(--color-error)' : 'var(--color-text-secondary)',
                }}
              >
                {autonomyError || gateLine.text}
              </div>
            )}
            <SettingRow
              label="Let NOVA propose things to do"
              description={
                proactive === null
                  ? 'Checking whether it has somewhere to send them...'
                  : proactive.can_enable
                    ? `Proposals go to ${proactive.channel}. Nothing happens until you answer one.`
                    : 'Off, and it cannot be turned on yet: NOVA needs somewhere to send its proposals first, otherwise they would sit in a queue nobody sees. Set a notification channel, then come back.'
              }
            >
              <button
                role="switch"
                aria-checked={proactive?.enabled ?? false}
                aria-label="Let NOVA propose things to do"
                disabled={!proactive?.can_enable}
                onClick={() => {
                  if (!proactive) return;
                  setProactiveError('');
                  void fetch(`${getBase()}/v1/autonomy/proactive`, {
                    method: 'POST',
                    headers: { ...authHeaders(), 'Content-Type': 'application/json' },
                    body: JSON.stringify({ enabled: !proactive.enabled }),
                  })
                    .then(async (r) => {
                      const body = await r.json().catch(() => null);
                      if (!r.ok) throw new Error(body?.detail || `Could not change it (HTTP ${r.status})`);
                      setProactive(body);
                    })
                    .catch((err: unknown) => setProactiveError(err instanceof Error ? err.message : 'Could not change it'));
                }}
                className="rounded-full transition-colors"
                style={{
                  width: 44,
                  height: 24,
                  cursor: proactive?.can_enable ? 'pointer' : 'not-allowed',
                  opacity: proactive?.can_enable ? 1 : 0.45,
                  background: proactive?.enabled ? 'var(--color-accent)' : 'var(--color-bg-secondary)',
                  border: '1px solid var(--color-border)',
                  position: 'relative',
                }}
              >
                <span
                  style={{
                    position: 'absolute',
                    top: 2,
                    left: proactive?.enabled ? 22 : 2,
                    width: 18,
                    height: 18,
                    borderRadius: 9,
                    background: proactive?.enabled ? 'var(--color-on-accent)' : 'var(--color-text-tertiary)',
                    transition: 'left 140ms ease-out',
                  }}
                />
              </button>
            </SettingRow>
            {proactiveError && (
              <div className="mb-2 text-xs" style={{ color: 'var(--color-error)' }}>{proactiveError}</div>
            )}
            <div className="py-3">
              <div className="text-sm" style={{ color: 'var(--color-text)' }}>Proposals waiting for you</div>
              <div className="text-xs mt-0.5" style={{ color: 'var(--color-text-tertiary)' }}>
                Things the proactive agent wants to do. Nothing here has happened yet, and nothing sends without your answer.
              </div>
              <div className="rounded-lg overflow-hidden mt-2" style={{ background: 'var(--color-bg-secondary)', border: '1px solid var(--color-border)' }}>
                {proposals.length === 0 ? (
                  <div className="px-2.5 py-2 text-xs" style={{ color: 'var(--color-text-tertiary)' }}>Nothing waiting.</div>
                ) : (
                  proposals.map((proposal, i) => (
                    <div key={proposal.id} className="px-2.5 py-2 text-xs" style={{ borderTop: i ? '1px solid var(--color-border)' : 'none' }}>
                      <div className="flex items-center gap-2">
                        <span style={{ color: 'var(--color-text)' }}>{proposal.description || proposal.action_type}</span>
                        <span className="ml-auto whitespace-nowrap text-[10px]" style={{ color: 'var(--color-text-tertiary)' }}>{proposal.action_type}</span>
                      </div>
                      <div className="font-mono text-[10px] mt-1 break-all" style={{ color: 'var(--color-text-secondary)' }}>
                        {JSON.stringify(proposal.payload)}
                      </div>
                      <div className="flex gap-2 mt-1.5">
                        <button
                          type="button"
                          onClick={() => { void approveAction(proposal.id).then(loadProposals); }}
                          className="px-2 py-0.5 rounded text-[11px] cursor-pointer"
                          style={{ background: 'var(--color-accent)', color: 'var(--color-on-accent)' }}
                        >
                          Approve once
                        </button>
                        <button
                          type="button"
                          onClick={() => { void denyAction(proposal.id).then(loadProposals); }}
                          className="px-2 py-0.5 rounded text-[11px] cursor-pointer"
                          style={{ background: 'var(--color-surface)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
                        >
                          No
                        </button>
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
            <div className="py-3">
              <div className="flex items-center gap-2">
                <div className="text-sm" style={{ color: 'var(--color-text)' }}>Scheduled reads</div>
                {runState?.running ? (
                  <button
                    type="button"
                    onClick={() => { void stopRun().then(loadSchedules).catch((err: unknown) => setScheduleError(err instanceof Error ? err.message : 'Stop failed')); }}
                    className="ml-auto px-2.5 py-1 rounded-md text-xs font-medium cursor-pointer"
                    style={{ background: 'var(--color-error)', color: 'var(--color-on-accent)' }}
                  >
                    Stop now ({runState.files_read} read)
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => {
                      const folder = schedules[0]?.folder || autonomyFolderPaths[0]?.path || '';
                      setScheduleError('');
                      void fetch(`${getBase()}/v1/autonomy/run-now`, {
                        method: 'POST',
                        headers: { ...authHeaders(), 'Content-Type': 'application/json' },
                        body: JSON.stringify({ folder }),
                      })
                        .then((r) => (r.ok ? r.json() : r.json().then((b) => {
                          const detail = typeof b?.detail === 'string' ? b.detail : 'Could not start the run';
                          throw new Error(detail);
                        })))
                        .then(() => loadSchedules())
                        .catch((err: unknown) => setScheduleError(err instanceof Error ? err.message : 'Could not start'));
                    }}
                    disabled={schedules.length === 0}
                    className="ml-auto px-2.5 py-1 rounded-md text-xs cursor-pointer disabled:opacity-50"
                    style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
                  >
                    Run now
                  </button>
                )}
              </div>
              <div className="text-xs mt-0.5" style={{ color: 'var(--color-text-tertiary)' }}>
                Each one reads a folder while you are away and writes a digest. It never writes in your folders.
              </div>
              {/* NOVA: how the last run ended, so a stopped run does not look like one that finished. */}
              {runState && !runState.running && (runState.stopped_by || runState.last_result) && (
                <div className="text-xs mt-0.5" style={{ color: runState.stopped_by ? 'var(--color-error)' : 'var(--color-text-tertiary)' }}>
                  {runState.stopped_by
                    ? `Last run stopped: ${runState.stopped_by}, after ${runState.files_read} file${runState.files_read === 1 ? '' : 's'}. Nothing was written.`
                    : `Last run read ${runState.last_result?.files ?? 0} file${(runState.last_result?.files ?? 0) === 1 ? '' : 's'} and saved a digest.`}
                </div>
              )}
              <div className="rounded-lg overflow-hidden mt-2" style={{ background: 'var(--color-bg-secondary)', border: '1px solid var(--color-border)' }}>
                {schedules.length === 0 ? (
                  <div className="px-2.5 py-2 text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
                    Nothing scheduled.
                  </div>
                ) : (
                  schedules.map((schedule, i) => (
                    <div key={schedule.id} className="flex items-center gap-2 px-2.5 py-1.5 text-xs" style={{ borderTop: i ? '1px solid var(--color-border)' : 'none' }}>
                      <span className="font-mono text-[11px] break-all" style={{ color: 'var(--color-text)' }}>{schedule.folder}</span>
                      <span className="ml-auto whitespace-nowrap" style={{ color: 'var(--color-text-tertiary)' }}>every {schedule.every_minutes} min</span>
                      <button
                        type="button"
                        onClick={() => { void deleteSchedule(schedule.id).then(loadSchedules).catch((err: unknown) => setScheduleError(err instanceof Error ? err.message : 'Could not delete')); }}
                        className="text-[10px] underline cursor-pointer"
                        style={{ color: 'var(--color-text-tertiary)' }}
                      >
                        delete
                      </button>
                    </div>
                  ))
                )}
                <div className="flex items-center gap-1.5 px-2.5 py-1.5" style={{ borderTop: '1px solid var(--color-border)' }}>
                  <input
                    value={newScheduleFolder}
                    onChange={(e) => setNewScheduleFolder(e.target.value)}
                    placeholder="folder path"
                    className="flex-1 text-[11px] px-2 py-1 rounded outline-none font-mono"
                    style={{ background: 'var(--color-surface)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
                  />
                  <input
                    value={newScheduleMinutes}
                    onChange={(e) => setNewScheduleMinutes(Number(e.target.value) || 60)}
                    type="number"
                    min={5}
                    className="w-16 text-[11px] px-2 py-1 rounded outline-none"
                    style={{ background: 'var(--color-surface)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
                  />
                  <button
                    type="button"
                    onClick={() => {
                      setScheduleError('');
                      void addSchedule(newScheduleFolder, newScheduleMinutes)
                        .then(() => { setNewScheduleFolder(''); return loadSchedules(); })
                        .catch((err: unknown) => setScheduleError(err instanceof Error ? err.message : 'Could not add'));
                    }}
                    className="px-2 py-1 rounded text-[11px] cursor-pointer"
                    style={{ background: 'var(--color-accent)', color: 'var(--color-on-accent)' }}
                  >
                    Add
                  </button>
                </div>
              </div>
              {scheduleError && (
                <div className="mt-1 text-xs" style={{ color: 'var(--color-error)' }}>{scheduleError}</div>
              )}
            </div>
            <div className="py-3">
              <div className="text-sm" style={{ color: 'var(--color-text)' }}>What it has done on its own</div>
              <div className="text-xs mt-0.5 break-words" style={{ color: 'var(--color-text-tertiary)' }}>
                Every action lands here with the exact path, address or app. Where it can be taken back, Undo puts things as they were.
              </div>
              <div
                className="rounded-lg overflow-hidden mt-2"
                style={{ background: 'var(--color-bg-secondary)', border: '1px solid var(--color-border)' }}
              >
                {autonomyLog.state === 'error' ? (
                  <div className="px-2.5 py-2 text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
                    {autonomyLog.message}
                  </div>
                ) : autonomyLog.state !== 'ready' ? (
                  <div className="px-2.5 py-2 text-xs" style={{ color: 'var(--color-text-tertiary)' }}>Reading the log...</div>
                ) : autonomyLog.actions.length === 0 ? (
                  <div className="px-2.5 py-2 text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
                    Nothing yet. It has not done anything on its own.
                  </div>
                ) : (
                  autonomyLog.actions.map((action, i) => (
                    <div
                      key={action.id}
                      className="flex items-center gap-2 px-2.5 py-1.5 text-xs"
                      style={{ borderTop: i ? '1px solid var(--color-border)' : 'none' }}
                    >
                      <span className="text-[10px] whitespace-nowrap tabular-nums" style={{ color: 'var(--color-text-tertiary)' }}>
                        {actionWhen(action.ts)}
                      </span>
                      <span className="whitespace-nowrap" style={{ color: 'var(--color-text-secondary)' }}>{actionVerb(action.kind)}</span>
                      <span
                        className="font-mono text-[11px] break-all"
                        style={{ color: 'var(--color-text)' }}
                      >
                        {action.target}
                      </span>
                      {action.undone_at ? (
                        <span className="ml-auto whitespace-nowrap text-[10px]" style={{ color: 'var(--color-text-tertiary)' }}>undone</span>
                      ) : action.undoable ? (
                        <button
                          type="button"
                          onClick={() => onUndo(action.id)}
                          disabled={undoingId === action.id}
                          className="ml-auto whitespace-nowrap text-[10px] underline cursor-pointer disabled:opacity-50"
                          style={{ color: 'var(--color-accent)' }}
                        >
                          {undoingId === action.id ? 'Undoing...' : 'Undo'}
                        </button>
                      ) : (
                        <span className="ml-auto whitespace-nowrap text-[10px]" style={{ color: 'var(--color-text-tertiary)' }}>
                          cannot be undone
                        </span>
                      )}
                    </div>
                  ))
                )}
              </div>
            </div>
          </Section>

          {/* NOVA: one step he can watch, proving NOVA can open a window on this PC */}
          <Section title="This PC">
            <SettingRow
              label="Can NOVA open a window here?"
              description="Press it and watch. It opens one app and reports whether its window appeared. Nothing is typed, nothing is clicked, nothing on your disk changes."
            >
              <div className="flex items-center gap-2">
                {pcTest && (
                  <span className="text-xs" style={{ color: pcTest.ok ? 'var(--color-success)' : 'var(--color-text-tertiary)', maxWidth: 320 }}>
                    {pcTest.detail}
                  </span>
                )}
                <button
                  type="button"
                  onClick={() => {
                    setPcTest(null);
                    void fetch(`${getBase()}/v1/ultron/pc-control-check`, { method: 'POST', headers: authHeaders() })
                      .then((r) => (r.ok ? r.json() : null))
                      .then((d) => setPcTest(d ?? { ok: false, detail: 'The check could not run.' }))
                      .catch(() => setPcTest({ ok: false, detail: 'The check could not run.' }));
                  }}
                  className="text-sm px-3 py-1.5 rounded-lg cursor-pointer"
                  style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
                >
                  Test PC control
                </button>
              </div>
            </SettingRow>
          </Section>

          {/* Connection */}
          <Section title="Connection">
            <SettingRow
              label="Server status"
              description={
                serverInfo
                  ? [serverInfo.engine, serverInfo.model].filter(Boolean).join(' / ') || 'Connected, model not reported'
                  : 'Not connected'
              }
            >
              <div className="flex items-center gap-2">
                <span
                  className="w-2 h-2 rounded-full"
                  style={{ background: healthy === true ? 'var(--color-success)' : healthy === false ? 'var(--color-error)' : 'var(--color-text-tertiary)' }}
                />
                <span className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>
                  {healthy === true ? 'Connected' : healthy === false ? 'Disconnected' : 'Checking...'}
                </span>
              </div>
            </SettingRow>
            <SettingRow label="API URL" description="Set if backend runs on a different port or host">
              <input
                type="text"
                value={settings.apiUrl}
                onChange={(e) => { updateSettings({ apiUrl: e.target.value }); showSaved(); }}
                placeholder="http://localhost:8000"
                className="text-sm px-3 py-1.5 rounded-lg outline-none w-56"
                style={{
                  background: 'var(--color-bg-secondary)',
                  color: 'var(--color-text)',
                  border: '1px solid var(--color-border)',
                }}
              />
            </SettingRow>
            <SettingRow label="API key" description="Required only if the server was started with an API key">
              <input
                type="password"
                value={settings.apiKey}
                onChange={(e) => { updateSettings({ apiKey: e.target.value }); showSaved(); }}
                placeholder="OPENJARVIS_API_KEY"
                autoComplete="off"
                className="text-sm px-3 py-1.5 rounded-lg outline-none w-56"
                style={{
                  background: 'var(--color-bg-secondary)',
                  color: 'var(--color-text)',
                  border: '1px solid var(--color-border)',
                }}
              />
            </SettingRow>
          </Section>

          {/* NOVA: the AI provider, first, with the key box right there */}
          <Section title="AI provider">
            <SettingRow
              label="Who answers"
              description={
                aiState
                  ? aiState.has_key
                    ? `Active now: ${aiState.label ?? aiState.provider ?? 'a cloud model'}${aiState.model ? ` (${aiState.model})` : ''}.`
                    : aiState.local_available === false
                      ? 'No key set, and no local model is installed on this PC - so NOVA has nothing to think with. Add a key below.'
                      : 'No key set. NOVA is using the local model on this PC: slower and less able.'
                  : 'Checking which source is active…'
              }
            >
              <select
                value={aiProvider}
                onChange={(e) => { setAiProvider(e.target.value); setAiMsg(''); }}
                className="text-sm px-3 py-1.5 rounded-lg outline-none w-56"
                style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
              >
                <option value="nvidia">NVIDIA Nemotron (free)</option>
                <option value="openrouter">OpenRouter</option>
                <option value="gemini">Google Gemini</option>
                <option value="openai">OpenAI</option>
              </select>
            </SettingRow>
            <SettingRow
              label="Model"
              description={
                aiState?.model
                  ? `Now answering with ${aiState.model}. Only chat models are listed: the provider's own list also carries completion models, and those 404 on the chat route.`
                  : 'Which model answers. Only chat models are listed.'
              }
            >
              <div className="flex gap-2 items-center">
                <select
                  value={aiState?.model || ''}
                  onChange={async (e) => {
                    const model = e.target.value;
                    await fetch('/v1/ultron/model', {
                      method: 'POST',
                      headers: { 'Content-Type': 'application/json' },
                      body: JSON.stringify({ model }),
                    }).catch(() => {});
                    setAiMsg(`Now answering with ${model}.`);
                    loadAi();
                  }}
                  className="text-sm px-3 py-1.5 rounded-lg outline-none w-64"
                  style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
                >
                  {(aiState?.models || []).map((m) => (
                    <option key={m.id} value={m.id}>{m.label}</option>
                  ))}
                </select>
              </div>
            </SettingRow>
            <SettingRow label="Key" description="Paste the provider's key. It is kept on this PC only.">
              <div className="flex gap-2 items-center">
                <input
                  type="password"
                  value={aiKey}
                  onChange={(e) => { setAiKey(e.target.value); setAiMsg(''); }}
                  placeholder={aiState?.has_key ? 'a key is already set' : 'nvapi-…'}
                  className="text-sm px-3 py-1.5 rounded-lg outline-none w-56"
                  style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
                />
                <button
                  onClick={saveAiKey}
                  disabled={!aiKey.trim()}
                  className="text-sm px-3 py-1.5 rounded-lg"
                  style={{ background: 'var(--color-accent)', color: '#fff', opacity: aiKey.trim() ? 1 : 0.5 }}
                >
                  Save key
                </button>
              </div>
            </SettingRow>
            <SettingRow
              label="Does it answer?"
              description={
                aiTest
                  ? aiTest.ok
                    ? `It answered "${aiTest.answer}"${aiTest.model ? ` with ${aiTest.model}` : ''}.`
                    : `It did not answer: ${aiTest.error}`
                  : 'Asks the model one tiny question, so "a key is set" is not the only thing we know.'
              }
            >
              <button
                onClick={async () => {
                  setAiTest({ ok: false, answer: '', model: '', error: 'asking…' });
                  const r = await fetch('/v1/ultron/keys/test', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: '{}',
                  })
                    .then((x) => (x.ok ? x.json() : null))
                    .catch(() => null);
                  setAiTest(r || { ok: false, answer: '', model: '', error: 'NOVA did not answer' });
                }}
                className="text-sm px-3 py-1.5 rounded-lg"
                style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
              >
                Test
              </button>
            </SettingRow>
            {aiMsg && (
              <p className="text-xs px-3 pb-2" style={{ color: 'var(--color-text-secondary)' }}>{aiMsg}</p>
            )}
          </Section>

          {/* NOVA: voice learning, top level in Settings, where he looks for it */}
          <Section title="Your voice">
            <SettingRow
              label="Learn my voice"
              description={
                voice === null
                  ? 'Checking…'
                  : voice.has_print
                    ? voice.enabled
                      ? 'Learned. Only answering your voice.'
                      : 'Learned. Not switched on, so it answers anyone.'
                    : 'Not set up. NOVA reads a few lines back to you and remembers your voice, then it can ignore everyone else.'
              }
            >
              <button
                onClick={async () => {
                  await fetch('/v1/ultron/voice/learn', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).catch(() => {});
                  setVoiceMsg('The window is opening. Read the lines it shows you.');
                }}
                title="Reads three short lines and saves your voiceprint on this PC."
                className="text-sm px-3 py-1.5 rounded-lg"
                style={{ background: 'var(--color-accent)', color: '#fff' }}
              >
                {voice?.has_print ? 'Learn again' : 'Learn my voice'}
              </button>
            </SettingRow>
            <SettingRow label="Only answer my voice" description="Off means it answers anyone. Push-to-talk and the wake word work either way.">
              <div className="flex gap-2 items-center">
                <input
                  type="checkbox"
                  checked={!!voice?.enabled}
                  disabled={!voice?.has_print}
                  onChange={async (e) => {
                    const on = e.target.checked;
                    await fetch('/v1/ultron/voice/enabled', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled: on }) }).catch(() => {});
                    setVoice((v) => (v ? { ...v, enabled: on } : v));
                  }}
                />
                <button
                  onClick={async () => {
                    await fetch('/v1/ultron/voice/forget', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).catch(() => {});
                    setVoice({ has_print: false, enabled: false, active: false });
                    setVoiceMsg('Voiceprint deleted.');
                  }}
                  disabled={!voice?.has_print}
                  className="text-xs px-2 py-1 rounded-lg"
                  style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text-secondary)', border: '1px solid var(--color-border)' }}
                >
                  Forget my voice
                </button>
              </div>
            </SettingRow>
            <SettingRow
              label="Test microphone"
              description={
                mic && mic.tested
                  ? mic.heard
                    ? `Heard you: peak ${mic.peak.toFixed(2)} on ${mic.device || 'the default mic'}.`
                    : `Recorded silence (peak ${mic.peak.toFixed(2)} on ${mic.device || 'the default mic'}). Check Windows sound settings.`
                  : 'Records two seconds and says what the microphone actually heard.'
              }
            >
              <button
                onClick={async () => {
                  setMicMsg('Recording for two seconds…');
                  await fetch('/v1/ultron/voice/mic-test', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).catch(() => {});
                  setTimeout(loadMic, 3500);
                }}
                className="text-sm px-3 py-1.5 rounded-lg"
                style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
              >
                Test microphone
              </button>
            </SettingRow>
            <p className="text-xs px-3 pb-2" style={{ color: 'var(--color-text-secondary)' }}>
              {micMsg || voiceMsg || 'The voiceprint is stored on this PC only, in ~/.openjarvis/voiceid/.'}
            </p>
          </Section>

          {/* NOVA: what NOVA has been doing on its own */}
          <Section title="Jobs">
            <SettingRow
              label="Multi-step work"
              description={
                jobList.length
                  ? `${jobList.length} recent job${jobList.length === 1 ? '' : 's'}. Each one is a plan NOVA runs step by step, in the background.`
                  : 'Nothing yet. Ask for something with several steps and it runs as a job you can watch.'
              }
            >
              <div className="flex gap-2">
                {jobList.length > 5 && (
                  <button
                    onClick={() => setShowAllJobs((v) => !v)}
                    className="text-sm px-3 py-1.5 rounded-lg"
                    style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
                  >
                    {showAllJobs ? 'Show fewer' : `Show all ${jobList.length}`}
                  </button>
                )}
                <button
                  onClick={loadJobs}
                  className="text-sm px-3 py-1.5 rounded-lg"
                  style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
                >
                  Refresh
                </button>
              </div>
            </SettingRow>
            <SettingRow
              label="What has NOVA done?"
              description={
                didSay ||
                'Ask here instead of asking out loud: it lists the jobs it finished, the ones still open, the reminders it fired and the actions it took in the last day.'
              }
            >
              <button
                onClick={loadWhatIDid}
                className="text-sm px-3 py-1.5 rounded-lg"
                style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
              >
                Show
              </button>
            </SettingRow>
            {didFacts && (
              <div className="px-3 pb-2 text-xs space-y-1" style={{ color: 'var(--color-text-secondary)' }}>
                {([
                  ['Finished', didFacts.jobs_finished],
                  ['Still open', didFacts.jobs_open],
                  ['Reminders fired', didFacts.reminders_fired],
                  ['Actions taken', didFacts.actions],
                ] as [string, string[] | undefined][]).map(([label, rows]) => (
                  <div key={label}>
                    <span style={{ color: 'var(--color-text)' }}>{label}: </span>
                    {rows && rows.length ? rows.join(' · ') : 'nothing'}
                  </div>
                ))}
              </div>
            )}
            {jobList.slice(0, showAllJobs ? 20 : 5).map((j) => (
              <div key={j.id} className="px-3 pb-2 text-xs" style={{ color: 'var(--color-text-secondary)' }}>
                <span style={{ color: 'var(--color-text)' }}>{j.title}</span>
                {' · '}
                {j.status === 'running'
                  ? `step ${j.current} of ${j.total}`
                  : `${j.done_count}/${j.total} · ${j.status}${j.took ? ` · ${j.took < 60 ? `${Math.round(j.took)}s` : `${Math.round(j.took / 60)} min`}` : ''}`}
                {j.note ? ` · ${j.note}` : ''}
                {j.status === 'running' && (
                  <button
                    onClick={async () => {
                      await fetch(`/v1/ultron/jobs/${j.id}/stop`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: '{}',
                      }).catch(() => {});
                      setTimeout(loadJobs, 400);
                    }}
                    className="ml-2 px-2 py-0.5 rounded text-[11px]"
                    style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
                  >
                    Stop
                  </button>
                )}
                {(j.status === 'failed' || j.status === 'interrupted' || j.status === 'stopped') && (
                  <button
                    onClick={async () => {
                      await fetch(`/v1/ultron/jobs/${j.id}/resume`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: '{}',
                      }).catch(() => {});
                      setTimeout(loadJobs, 400);
                    }}
                    className="ml-2 px-2 py-0.5 rounded text-[11px]"
                    style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
                  >
                    Carry on
                  </button>
                )}
                {j.steps && j.steps.length > 0 && (
                  // NOVA: the plan it wrote down, so a stopped job shows which step stopped
                  // it rather than only that it stopped.
                  <div className="ml-3 mt-0.5 space-y-0.5">
                    {j.steps.slice(0, 8).map((st) => (
                      <div key={st.n} className="text-[11px]" style={{ color: 'var(--color-text-tertiary)' }}>
                        <span>{st.status === 'done' ? '✓' : st.status === 'failed' ? '✕' : st.status === 'running' ? '→' : '·'}</span>{' '}
                        {st.n}. {st.text}
                        {st.result && (
                          // NOVA: what the step actually returned, so a failed step shows the
                          // error here instead of only in the log.
                          <div className="ml-4" style={{ color: 'var(--color-text-tertiary)', opacity: 0.85 }}>
                            {st.result.length > 160 ? `${st.result.slice(0, 157)}…` : st.result}
                          </div>
                        )}
                      </div>
                    ))}
                    {j.steps.length > 8 && (
                      <div className="text-[11px]" style={{ color: 'var(--color-text-tertiary)' }}>
                        and {j.steps.length - 8} more
                      </div>
                    )}
                  </div>
                )}
              </div>
            ))}
          </Section>

          {/* NOVA: the memory, in his hands: every entry readable, correctable and
              deletable. An entry he cannot find is an entry he cannot correct. */}
          <Section title="What NOVA remembers">
            <SettingRow
              label="Things it has learned about you"
              description={
                facts.length === 0
                  ? 'Nothing yet. It only remembers what you tell it, and you can take any of it back here.'
                  : `${facts.length} ${facts.length === 1 ? 'entry' : 'entries'}. Correct one or delete it, and it is gone from what NOVA knows.`
              }
            >
              <span className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>{facts.length === 0 ? '' : 'shown newest first'}</span>
            </SettingRow>
            {factError && (
              <div className="mx-3 mb-2 text-xs" style={{ color: 'var(--color-error)' }}>{factError}</div>
            )}
            {facts.map((fact) => (
              <div key={fact.text} className="px-3 py-2" style={{ borderTop: '1px solid var(--color-border)' }}>
                {factDraft?.text === fact.text ? (
                  <div className="flex items-center gap-2">
                    <input
                      value={factDraft.draft}
                      onChange={(e) => setFactDraft({ text: fact.text, draft: e.target.value })}
                      className="flex-1 text-xs px-2 py-1 rounded-md outline-none"
                      style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
                    />
                    <button
                      type="button"
                      onClick={() => factAction('/v1/memory/facts/update', { text: fact.text, new_text: factDraft.draft })}
                      className="text-xs px-2 py-1 rounded-md cursor-pointer"
                      style={{ background: 'var(--color-accent)', color: 'var(--color-on-accent)' }}
                    >
                      Save
                    </button>
                    <button
                      type="button"
                      onClick={() => setFactDraft(null)}
                      className="text-xs px-2 py-1 rounded-md cursor-pointer"
                      style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
                    >
                      Cancel
                    </button>
                  </div>
                ) : (
                  <div className="flex items-start gap-2">
                    <span className="text-xs flex-1 break-words" style={{ color: 'var(--color-text)' }}>{fact.text}</span>
                    <button
                      type="button"
                      onClick={() => setFactDraft({ text: fact.text, draft: fact.text })}
                      className="text-[11px] px-2 py-0.5 rounded cursor-pointer"
                      style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
                    >
                      Edit
                    </button>
                    <button
                      type="button"
                      onClick={() => factAction('/v1/memory/facts/forget', { text: fact.text })}
                      className="text-[11px] px-2 py-0.5 rounded cursor-pointer"
                      style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-error)', border: '1px solid var(--color-border)' }}
                    >
                      Delete
                    </button>
                  </div>
                )}
              </div>
            ))}
          </Section>

          {/* NOVA: what works on this PC, asked and answered rather than guessed */}
          <Section title="This PC">
            {/* NOVA: one screenshot that says which NOVA answered, on which port, from
                which folder, and the last thing it wrote down when something went wrong. */}
            <SettingRow
              label="Backend"
              description={
                envDown
                  ? `Not answering on port ${env?.port || pagePort()}.${envAt ? ` It last answered at ${new Date(envAt).toLocaleTimeString()}.` : ''}`
                  : env
                    ? `Answering on port ${env.port}, up ${env.uptime_s < 120 ? `${Math.max(0, Math.round(env.uptime_s))} s` : `${Math.round(env.uptime_s / 60)} min`}.`
                    : 'Checking…'
              }
            >
              <div className="flex items-center gap-2">
                <span
                  className="w-2 h-2 rounded-full"
                  style={{ background: envDown ? 'var(--color-error)' : env ? 'var(--color-success)' : 'var(--color-text-tertiary)' }}
                />
                <span className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>
                  {envDown ? 'Not answering' : env ? 'Answering' : 'Checking…'}
                </span>
              </div>
            </SettingRow>
            <SettingRow label="Port" description="The port the backend bound. The page is served from the same one, so the two cannot disagree.">
              <span className="text-xs font-mono" style={{ color: 'var(--color-text-secondary)' }}>
                {env ? env.port : pagePort() || '—'}
              </span>
            </SettingRow>
            <SettingRow
              label="Version"
              description={
                env
                  ? (envDown ? `Last answer at ${new Date(envAt).toLocaleTimeString()}. ` : '') +
                    (env.desktop && env.desktop !== env.version
                      ? `The backend is ${env.version} but the app that started it is ${env.desktop}.`
                      : 'The backend and the app that started it agree on this build.')
                  : 'Not answered yet.'
              }
            >
              <span className="text-xs font-mono" style={{ color: 'var(--color-text-secondary)' }}>{env?.version || '—'}</span>
            </SettingRow>
            <SettingRow
              label="Log folder"
              description={env ? (envDown ? `Last answer at ${new Date(envAt).toLocaleTimeString()}. ` : '') + (env.log_files.length ? `Files here: ${env.log_files.map((f) => f.name).join(', ')}.` : 'No log files written yet.') : 'Not answered yet.'}
            >
              <span className="text-xs font-mono break-all" style={{ color: 'var(--color-text-secondary)', maxWidth: 380 }}>{env?.log_dir || '—'}</span>
            </SettingRow>
            <SettingRow
              label="Last backend error"
              description={
                env?.last_error
                  ? `${env.last_error.file}, ${new Date(env.last_error.at * 1000).toLocaleString()}.`
                  : env
                    ? 'Nothing in the last 64 KB of the logs NOVA writes.'
                    : 'Not answered yet.'
              }
            >
              {env?.last_error ? (
                <button
                  type="button"
                  onClick={() => { navigator.clipboard?.writeText(env.last_error?.line || '').catch(() => undefined); }}
                  className="text-xs px-2 py-0.5 rounded cursor-pointer"
                  style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
                >
                  Copy
                </button>
              ) : (
                <span className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>None</span>
              )}
            </SettingRow>
            {env?.last_error && (
              // NOVA: the line itself, full width. A stack line in the narrow right
              // column wraps mid-token and reads like noise.
              <div
                className="mx-3 mb-3 px-2.5 py-2 rounded-lg text-[11px] font-mono break-all"
                style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-error)' }}
              >
                {env.last_error.line}
              </div>
            )}
            <SettingRow
              label="Check this PC"
              description={
                pcReport
                  ? `The last check ran ${pcAt ? new Date(pcAt * 1000).toLocaleString() : 'recently'}. It asks the server, the AI key, the microphone, the push-to-talk hook, the window, the tray and the orb.`
                  : 'Not run yet. It checks the server, the AI key, the microphone, the push-to-talk key, the window, the tray and the orb, and writes the answers to pc-check.txt.'
              }
            >
              <div className="flex gap-2 items-center">
                <button
                  onClick={runPcCheck}
                  disabled={pcBusy}
                  className="text-sm px-3 py-1.5 rounded-lg"
                  style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
                >
                  {pcBusy ? 'Checking…' : 'Check now'}
                </button>
                {pcReport && (
                  // NOVA: the point of the report is that he can send it, so copying it
                  // is one click rather than selecting text out of a <pre>.
                  <button
                    onClick={() => {
                      navigator.clipboard?.writeText(pcReport).then(
                        () => setPcCopied(true),
                        () => setPcCopied(false),
                      );
                    }}
                    className="text-sm px-3 py-1.5 rounded-lg"
                    style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
                  >
                    {pcCopied ? 'Copied' : 'Copy'}
                  </button>
                )}
              </div>
            </SettingRow>
            {pcReport && (
              <pre
                className="text-[11px] mx-3 mb-3 p-2 rounded-lg overflow-x-auto whitespace-pre-wrap"
                style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text-tertiary)' }}
              >
                {pcReport}
              </pre>
            )}
            {pcNoAnswer && (
              // NOVA: an old report sitting there while nothing answers would read as a
              // fresh one. Say plainly that the app did not answer.
              <p className="text-xs px-3 pb-2" style={{ color: 'var(--color-text-secondary)' }}>
                NOVA's app did not answer. It has to be running for this check: open it from
                the tray and try again.
              </p>
            )}
            {pcBusy && !pcReport && (
              <p className="text-xs px-3 pb-2" style={{ color: 'var(--color-text-secondary)' }}>
                Asking the NOVA app on this PC. If nothing comes back, the app is not running:
                open NOVA and try again.
              </p>
            )}
          </Section>

          {/* NOVA: the logs are where a fault is written down; they used to need a folder */}
          <Section title="Logs">
            <SettingRow
              label="NOVA's own log"
              description={
                logPath
                  ? `The last lines of ${logPath.split(/[\\/]/).pop()}${logAt ? `, last written ${new Date(logAt * 1000).toLocaleTimeString()}` : ''}. Nothing leaves this PC.`
                  : 'The last lines of the log that says what NOVA did and what went wrong.'
              }
            >
              <div className="flex gap-2">
                {[
                  ['desktop', 'NOVA'],
                  ['services', 'Services'],
                  ['update', 'Updates'],
                  ['server', 'Crashes'],
                ].map(([key, label]) => (
                  <button
                    key={key}
                    onClick={() => loadLog(key)}
                    className="text-sm px-3 py-1.5 rounded-lg"
                    style={{
                      background: logName === key ? 'var(--color-accent)' : 'var(--color-bg-secondary)',
                      color: logName === key ? '#fff' : 'var(--color-text)',
                      border: '1px solid var(--color-border)',
                    }}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </SettingRow>
            {logLines.length > 0 && (
              <pre
                className="text-[11px] mx-3 mb-3 p-2 rounded-lg overflow-x-auto whitespace-pre-wrap"
                style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text-tertiary)' }}
              >
                {logLines.join('\n')}
              </pre>
            )}
            {logPath && logLines.length === 0 && (
              <p className="text-xs px-3 pb-2" style={{ color: 'var(--color-text-secondary)' }}>
                That log is empty, which usually means nothing has gone wrong yet.
              </p>
            )}
          </Section>

          {/* NOVA: the updater, visible and checkable from Settings */}
          <Section title="Updates">
            <SettingRow
              label="This build"
              description={
                update
                  ? update.available
                    ? `NOVA ${update.latest} is out. This is ${update.current || 'an unreported build'}.`
                    : update.latest
                      ? `NOVA ${update.current || 'this build'} is the newest.${update.desktop && update.desktop !== update.current ? ' The window is on an older build: reopen NOVA.' : ''}`
                      : `This is NOVA ${update.current || 'an unreported build'}. GitHub could not be reached just now, so this is not a "no update" answer; press Check again in a minute.`
                  : 'Checking…'
              }
            >
              <div className="flex gap-2 items-center">
                <button
                  onClick={loadUpdate}
                  className="text-sm px-3 py-1.5 rounded-lg"
                  style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
                >
                  Check
                </button>
                {update?.available && (
                  <button
                    onClick={async () => {
                      setUpdateMsg('Updating. NOVA will close, install and come back.');
                      await fetch('/v1/ultron/update', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).catch(() => {});
                    }}
                    className="text-sm px-3 py-1.5 rounded-lg"
                    style={{ background: 'var(--color-accent)', color: '#fff' }}
                  >
                    Update to {update.latest}
                  </button>
                )}
              </div>
            </SettingRow>
            <p className="text-xs px-3 pb-2" style={{ color: 'var(--color-text-secondary)' }}>
              {updateMsg || 'The installer is unsigned, so Windows asks once. Every step of an update is written to .openjarvis\\update.log.'}
            </p>
            {update?.log_tail && (
              <pre
                className="text-[11px] mx-3 mb-3 p-2 rounded-lg overflow-x-auto whitespace-pre-wrap"
                style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text-tertiary)' }}
              >
                {update.log_tail}
              </pre>
            )}
          </Section>

          {/* NOVA: this is the advanced escape hatch, not a second source of truth.
              The AI provider section above is what answers; this points NOVA at a
              model server of your own instead. */}
          <Section title="Your own model server (advanced)">
            <SettingRow
              label="Source"
              description="Only for a server you run yourself, such as LM Studio. The AI provider above is the normal choice."
            >
              <select
                value={srcKind}
                onChange={(e) => { setSrcKind(e.target.value as InferenceSource['kind']); setSrcMsg(''); }}
                className="text-sm px-3 py-1.5 rounded-lg outline-none w-56"
                style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
              >
                <option value="ollama">A model engine on this PC</option>
                <option value="custom">Custom OpenAI-compatible server</option>
              </select>
            </SettingRow>
            {srcKind === 'custom' && (
              <>
                <SettingRow label="Server URL" description="e.g. LM Studio: http://localhost:1234/v1">
                  <input type="text" value={customHost} onChange={(e) => { setCustomHost(e.target.value); setSrcMsg(''); }} placeholder="http://localhost:1234/v1"
                    className="text-sm px-3 py-1.5 rounded-lg outline-none w-56"
                    style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }} />
                </SettingRow>
                <SettingRow label="Model" description="Model id served by your endpoint">
                  <input type="text" value={customModel} onChange={(e) => { setCustomModel(e.target.value); setSrcMsg(''); }} placeholder="qwen2.5-7b-instruct"
                    className="text-sm px-3 py-1.5 rounded-lg outline-none w-56"
                    style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }} />
                </SettingRow>
                <SettingRow label="Server type" description="OpenAI-compatible engine">
                  <select value={customEngine} onChange={(e) => { setCustomEngine(e.target.value); setSrcMsg(''); }}
                    className="text-sm px-3 py-1.5 rounded-lg outline-none w-56"
                    style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}>
                    <option value="lmstudio">LM Studio</option>
                    <option value="vllm">vLLM</option>
                    <option value="sglang">SGLang</option>
                    <option value="llamacpp">llama.cpp</option>
                    <option value="mlx">MLX</option>
                  </select>
                </SettingRow>
                <SettingRow label="API key (optional)" description="Only if your server requires one">
                  <input type="password" value={customKey} onChange={(e) => { setCustomKey(e.target.value); setSrcMsg(''); }} placeholder="leave blank if none"
                    className="text-sm px-3 py-1.5 rounded-lg outline-none w-56"
                    style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }} />
                </SettingRow>
              </>
            )}
            <SettingRow label="" description={srcMsg}>
              <button onClick={saveSource}
                className="text-sm px-3 py-1.5 rounded-lg outline-none cursor-pointer"
                style={{ background: 'var(--color-accent, var(--color-bg-tertiary))', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}>
                Save inference source
              </button>
            </SettingRow>
          </Section>

          {/* Models */}
          <Section title="Models">
            <SettingRow label="Local models" description="Models on this PC, if you have a local engine set up">
              <OllamaModelList />
            </SettingRow>
            <div className="text-xs mt-2 px-1" style={{ color: 'var(--color-text-tertiary)' }}>
              NOVA does not ship a local engine. Without one, the AI provider above is what answers.
            </div>
            <SettingRow label="Cloud providers" description="Green dot means API key is configured">
              <div className="flex flex-wrap gap-3">
                <CloudProviderStatus label="OpenAI" keyName="OPENAI_API_KEY" />
                <CloudProviderStatus label="Anthropic" keyName="ANTHROPIC_API_KEY" />
                <CloudProviderStatus label="Google" keyName="GEMINI_API_KEY" />
                <CloudProviderStatus label="OpenRouter" keyName="OPENROUTER_API_KEY" />
                <CloudProviderStatus label="Atlas Cloud" keyName="ATLASCLOUD_API_KEY" />
              </div>
            </SettingRow>
          </Section>

          {/* API Keys */}
          <Section title="API Keys">
            <SettingRow label="OpenAI" description="GPT-4, GPT-3.5, etc.">
              <ApiKeyInput keyName="OPENAI_API_KEY" placeholder="sk-..." />
            </SettingRow>
            <SettingRow label="Anthropic" description="Claude models">
              <ApiKeyInput keyName="ANTHROPIC_API_KEY" placeholder="sk-ant-..." />
            </SettingRow>
            <SettingRow label="Google" description="Gemini models">
              <ApiKeyInput keyName="GEMINI_API_KEY" placeholder="AI..." />
            </SettingRow>
            <SettingRow label="OpenRouter" description="Multi-provider routing">
              <ApiKeyInput keyName="OPENROUTER_API_KEY" placeholder="sk-or-..." />
            </SettingRow>
            <SettingRow label="Atlas Cloud" description="Models routed through Atlas Cloud">
              <ApiKeyInput keyName="ATLASCLOUD_API_KEY" placeholder="Atlas Cloud API key" />
            </SettingRow>
          </Section>

          {/* Tools */}
          <Section title="Tools">
            <SettingRow label="Web Search" description="Tavily key for web search tool">
              <ApiKeyInput keyName="TAVILY_API_KEY" placeholder="tvly-..." toolName="web_search" />
            </SettingRow>
          </Section>

          {/* Memory */}
          <Section title="Memory">
            <MemoryStatusRow status={memoryStatus} onRetry={() => { void refreshMemoryStatus(); }} />
            <SettingRow label="Use memory context" description="Automatically inject relevant memories into conversations">
              <button
                onClick={() => {
                  const next = !memoryEnabled;
                  setMemoryEnabled(next);
                  try { localStorage.setItem('openjarvis-memory-enabled', String(next)); } catch {}
                  showSaved();
                }}
                className="relative w-11 h-6 rounded-full transition-colors cursor-pointer"
                style={{
                  background: memoryEnabled ? 'var(--color-accent)' : 'var(--color-bg-tertiary)',
                }}
              >
                <span
                  className="absolute top-0.5 left-0.5 w-5 h-5 rounded-full transition-transform bg-white"
                  style={{
                    transform: memoryEnabled ? 'translateX(20px)' : 'translateX(0)',
                    boxShadow: '0 1px 3px rgba(0,0,0,0.2)',
                  }}
                />
              </button>
            </SettingRow>
            <SettingRow label="Memory backend" description="Which retrieval engine to use">
              <select
                value={memoryBackend}
                onChange={(e) => {
                  setMemoryBackend(e.target.value);
                  try { localStorage.setItem('openjarvis-memory-backend', e.target.value); } catch {}
                  showSaved();
                }}
                className="text-sm px-3 py-1.5 rounded-lg outline-none cursor-pointer"
                style={{
                  background: 'var(--color-bg-secondary)',
                  color: 'var(--color-text)',
                  border: '1px solid var(--color-border)',
                }}
              >
                <option value="sqlite">sqlite</option>
                <option value="faiss">faiss</option>
                <option value="bm25">bm25</option>
                <option value="colbert">colbert</option>
                <option value="hybrid">hybrid</option>
              </select>
            </SettingRow>
            <SettingRow label="Results to inject" description={`${memoryTopK}`}>
              <input
                type="range"
                min="1"
                max="20"
                step="1"
                value={memoryTopK}
                onChange={(e) => {
                  const v = parseInt(e.target.value);
                  setMemoryTopK(v);
                  try { localStorage.setItem('openjarvis-memory-top-k', String(v)); } catch {}
                  showSaved();
                }}
                className="w-32 cursor-pointer accent-[var(--color-accent)]"
              />
            </SettingRow>
            <SettingRow label="Min relevance score" description={`${memoryMinScore}`}>
              <input
                type="range"
                min="0"
                max="1"
                step="0.05"
                value={memoryMinScore}
                onChange={(e) => {
                  const v = parseFloat(e.target.value);
                  setMemoryMinScore(v);
                  try { localStorage.setItem('openjarvis-memory-min-score', String(v)); } catch {}
                  showSaved();
                }}
                className="w-32 cursor-pointer accent-[var(--color-accent)]"
              />
            </SettingRow>
            <SettingRow label="Max context tokens" description={`${memoryMaxTokens}`}>
              <input
                type="range"
                min="256"
                max="8192"
                step="256"
                value={memoryMaxTokens}
                onChange={(e) => {
                  const v = parseInt(e.target.value);
                  setMemoryMaxTokens(v);
                  try { localStorage.setItem('openjarvis-memory-max-tokens', String(v)); } catch {}
                  showSaved();
                }}
                className="w-32 cursor-pointer accent-[var(--color-accent)]"
              />
            </SettingRow>
          </Section>

          {/* Model defaults */}
          <Section title="Model Defaults">
            <SettingRow label="Temperature" description={`${settings.temperature}`}>
              <input
                type="range"
                min="0"
                max="2"
                step="0.1"
                value={settings.temperature}
                onChange={(e) => { updateSettings({ temperature: parseFloat(e.target.value) }); showSaved(); }}
                className="w-32 cursor-pointer accent-[var(--color-accent)]"
              />
            </SettingRow>
            <SettingRow label="Max tokens" description={`${settings.maxTokens}`}>
              <input
                type="range"
                min="256"
                max="32768"
                step="256"
                value={settings.maxTokens}
                onChange={(e) => { updateSettings({ maxTokens: parseInt(e.target.value) }); showSaved(); }}
                className="w-32 cursor-pointer accent-[var(--color-accent)]"
              />
            </SettingRow>
          </Section>

          {/* Speech */}
          <Section title="Speech">
            <SettingRow label="Speech-to-Text" description="Enable microphone input for voice dictation">
              <button
                onClick={() => { updateSettings({ speechEnabled: !settings.speechEnabled }); showSaved(); }}
                className="relative w-11 h-6 rounded-full transition-colors cursor-pointer"
                style={{
                  background: settings.speechEnabled ? 'var(--color-accent)' : 'var(--color-bg-tertiary)',
                }}
              >
                <span
                  className="absolute top-0.5 left-0.5 w-5 h-5 rounded-full transition-transform bg-white"
                  style={{
                    transform: settings.speechEnabled ? 'translateX(20px)' : 'translateX(0)',
                    boxShadow: '0 1px 3px rgba(0,0,0,0.2)',
                  }}
                />
              </button>
            </SettingRow>
            <SettingRow label="Text-to-Speech" description="Show a read-aloud button on assistant replies">
              <button
                onClick={() => { updateSettings({ voiceOutputEnabled: !settings.voiceOutputEnabled }); showSaved(); }}
                className="relative w-11 h-6 rounded-full transition-colors cursor-pointer"
                style={{
                  background: settings.voiceOutputEnabled ? 'var(--color-accent)' : 'var(--color-bg-tertiary)',
                }}
              >
                <span
                  className="absolute top-0.5 left-0.5 w-5 h-5 rounded-full transition-transform bg-white"
                  style={{
                    transform: settings.voiceOutputEnabled ? 'translateX(20px)' : 'translateX(0)',
                    boxShadow: '0 1px 3px rgba(0,0,0,0.2)',
                  }}
                />
              </button>
            </SettingRow>
            <SettingRow label="Speak replies automatically" description="Read every assistant reply aloud as soon as it finishes">
              <button
                onClick={() => { updateSettings({ voiceAutoplay: !settings.voiceAutoplay }); showSaved(); }}
                disabled={!settings.voiceOutputEnabled}
                className="relative w-11 h-6 rounded-full transition-colors cursor-pointer"
                style={{
                  background: settings.voiceAutoplay && settings.voiceOutputEnabled ? 'var(--color-accent)' : 'var(--color-bg-tertiary)',
                  opacity: settings.voiceOutputEnabled ? 1 : 0.4,
                  cursor: settings.voiceOutputEnabled ? 'pointer' : 'default',
                }}
              >
                <span
                  className="absolute top-0.5 left-0.5 w-5 h-5 rounded-full transition-transform bg-white"
                  style={{
                    transform: settings.voiceAutoplay && settings.voiceOutputEnabled ? 'translateX(20px)' : 'translateX(0)',
                    boxShadow: '0 1px 3px rgba(0,0,0,0.2)',
                  }}
                />
              </button>
            </SettingRow>
            <SettingRow label="Voice" description="Backend and voice used for spoken replies">
              <div className="flex items-center gap-2">
                <span
                  className="w-2 h-2 rounded-full"
                  style={{
                    background: ttsBackend?.available ? 'var(--color-success)' : 'var(--color-text-tertiary)',
                  }}
                />
                <span className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>
                  {ttsBackend === null ? 'Checking...'
                    : ttsBackend.available ? `${ttsBackend.backend}${ttsBackend.voice_id ? ` / ${ttsBackend.voice_id}` : ''}`
                    : 'Not configured'}
                </span>
              </div>
            </SettingRow>
            <SettingRow label="Backend status" description="Requires Whisper, Deepgram, or another speech backend">
              <div className="flex items-center gap-2">
                <span
                  className="w-2 h-2 rounded-full"
                  style={{
                    background: speechBackendAvailable === true ? 'var(--color-success)'
                      : speechBackendAvailable === false ? 'var(--color-text-tertiary)'
                      : 'var(--color-text-tertiary)',
                  }}
                />
                <span className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>
                  {speechBackendAvailable === null ? 'Checking...'
                    : speechBackendAvailable ? 'Available'
                    : 'Not configured'}
                </span>
              </div>
            </SettingRow>
            {!speechBackendAvailable && speechBackendAvailable !== null && (
              <div className="text-xs mt-2 px-1" style={{ color: 'var(--color-text-tertiary)' }}>
                Set up a speech backend to use voice input.
                See the <a href="https://github.com/psgamingyt2023-boop/NOVA#readme" target="_blank" rel="noopener noreferrer" style={{ color: 'var(--color-accent)' }}>documentation</a> for details.
              </div>
            )}
          </Section>

          {/* Data */}
          <Section title="Data">
            <SettingRow label="Conversations" description={`${conversations.length} stored locally`}>
              <div className="flex gap-2">
                <button
                  onClick={handleExport}
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors cursor-pointer"
                  style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text-secondary)', border: '1px solid var(--color-border)' }}
                  onMouseEnter={(e) => (e.currentTarget.style.background = 'var(--color-bg-tertiary)')}
                  onMouseLeave={(e) => (e.currentTarget.style.background = 'var(--color-bg-secondary)')}
                >
                  <Download size={12} /> Export
                </button>
                <button
                  onClick={handleImport}
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors cursor-pointer"
                  style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text-secondary)', border: '1px solid var(--color-border)' }}
                  onMouseEnter={(e) => (e.currentTarget.style.background = 'var(--color-bg-tertiary)')}
                  onMouseLeave={(e) => (e.currentTarget.style.background = 'var(--color-bg-secondary)')}
                >
                  <Upload size={12} /> Import
                </button>
              </div>
            </SettingRow>
            <SettingRow label="Clear all data" description="Permanently delete all conversations">
              <button
                onClick={handleClear}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors cursor-pointer"
                style={{
                  color: confirmClear ? 'white' : 'var(--color-error)',
                  background: confirmClear ? 'var(--color-error)' : 'transparent',
                  border: '1px solid var(--color-error)',
                }}
                onMouseEnter={(e) => { if (!confirmClear) e.currentTarget.style.background = 'rgba(220,38,38,0.1)'; }}
                onMouseLeave={(e) => { if (!confirmClear) e.currentTarget.style.background = 'transparent'; }}
              >
                <Trash2 size={12} /> {confirmClear ? 'Click again to confirm' : 'Clear'}
              </button>
            </SettingRow>
          </Section>

          {/* Updates */}
          <Section title="Updates">
            <SettingRow label="Auto-update" description="Check for new desktop builds automatically every 30 minutes">
              <button
                onClick={() => handleAutoUpdateToggle(!autoUpdateEnabled)}
                className="relative inline-flex h-5 w-9 items-center rounded-full transition-colors"
                style={{ background: autoUpdateEnabled ? 'var(--color-accent)' : 'var(--color-bg-tertiary)', border: '1px solid var(--color-border)' }}
              >
                <span
                  className="inline-block h-3.5 w-3.5 rounded-full transition-transform"
                  style={{
                    background: 'white',
                    transform: autoUpdateEnabled ? 'translateX(18px)' : 'translateX(2px)',
                  }}
                />
              </button>
            </SettingRow>
            <SettingRow label="Check for updates" description="Manually check for a new version right now">
              <button
                onClick={handleCheckNow}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors"
                style={{ background: 'var(--color-bg-tertiary)', border: '1px solid var(--color-border)', color: 'var(--color-text)', cursor: 'pointer' }}
                disabled={updateCheckState === 'checking'}
              >
                <RefreshCw size={12} className={updateCheckState === 'checking' ? 'animate-spin' : ''} />
                {updateCheckState === 'checking' && 'Checking...'}
                {updateCheckState === 'available' && 'Update available — see banner above'}
                {updateCheckState === 'latest' && 'Already up to date'}
                {updateCheckState === 'idle' && 'Check now'}
              </button>
            </SettingRow>
          </Section>

          {/* About */}
          <Section title="About">
            <AboutSection />
          </Section>
        </div>
      </div>
    </div>
  );
}
