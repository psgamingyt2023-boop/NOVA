// Must stay the first import: fills in crypto.randomUUID before any module uses it.
import './lib/polyfills';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router';
import { ErrorBoundary } from './components/ErrorBoundary';
import App from './App';
import { UltronPage } from './pages/UltronPage';
import { initApiBase } from './lib/api';
import { onPhone } from './lib/phone';
import { initAnalytics } from './lib/analytics';
import { installConsoleCapture } from './lib/errorReport';
import './index.css';

installConsoleCapture();

function applyTheme() {
  try {
    const raw = localStorage.getItem('openjarvis-settings');
    const settings = raw ? JSON.parse(raw) : {};
    const theme = settings.theme || 'system';
    if (theme === 'dark') {
      document.documentElement.classList.add('dark');
      document.documentElement.classList.remove('light');
    } else if (theme === 'light') {
      document.documentElement.classList.add('light');
      document.documentElement.classList.remove('dark');
    }
  } catch { /* use system default */ }
}

applyTheme();

// Fetch the API base URL from the Tauri backend before rendering.
// This ensures ULTRON_PORT is defined in one place (the Rust backend).
// In non-Tauri environments this is a no-op.
initApiBase().finally(() => {
  // Kick off analytics init in the background — it's never awaited so
  // a slow/failed identity fetch never delays UI render.
  void initAnalytics();

  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <ErrorBoundary>
        <BrowserRouter>
          {/* The Android app is the NOVA HUD only: no desktop setup, dashboard or updater. */}
          {onPhone() ? <UltronPage /> : <App />}
        </BrowserRouter>
      </ErrorBoundary>
    </StrictMode>,
  );
});

// NOVA: if the page fails to render, say so on the page. A windowed app that dies in
// JavaScript shows a blank white window and nothing else, which is indistinguishable
// from "NOVA stops while starting".
function showFatal(message: string) {
  const root = document.getElementById('root');
  if (!root) return;
  root.innerHTML = `
    <div style="font:14px/1.5 system-ui,Segoe UI,sans-serif;color:#e8e8ea;background:#161618;
                min-height:100vh;padding:32px;box-sizing:border-box">
      <h1 style="font-size:18px;margin:0 0 8px">NOVA could not draw its window</h1>
      <p style="color:#a1a1aa;margin:0 0 16px">
        The app is running, but this page failed. Closing and reopening NOVA usually
        clears it. The detail below is what failed.
      </p>
      <pre style="white-space:pre-wrap;background:#1f1f23;padding:12px;border-radius:8px;
                  color:#d4d4d8;font-size:12px">${message.replace(/</g, '&lt;')}</pre>
    </div>`;
}

window.addEventListener('error', (e) => showFatal(String(e.error?.stack || e.message)));
window.addEventListener('unhandledrejection', (e) =>
  showFatal(String((e.reason && (e.reason.stack || e.reason.message)) || e.reason)),
);

// NOVA: a new build on disk must not be served from the old bundle in the webview.
fetch('/v1/version')
  .then((r) => (r.ok ? r.json() : null))
  .then(async (d) => {
    const version = d?.version;
    if (!version) return;
    const seen = localStorage.getItem('nova.build');
    localStorage.setItem('nova.build', version);
    if (seen && seen !== version) {
      try {
        const keys = await caches.keys();
        await Promise.all(keys.map((k) => caches.delete(k)));
      } catch {
        /* no cache API */
      }
      location.reload();
    }
  })
  .catch(() => {});
