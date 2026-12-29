import type { ResearchEvent, SSEEvent } from '../types';
import { getBase, authHeaders } from './api';
import { timeZoneHeaders } from './timezone';

export interface ChatRequest {
  model: string;
  messages: Array<{ role: string; content: string }>;
  stream: true;
  temperature?: number;
  max_tokens?: number;
}

/** Why an answer did not arrive, in words he can act on.
 *
 * Every one of these used to be "Chat request failed: 500", which tells nobody
 * anything. The sentence names what broke and where to fix it. */
function explainStatus(status: number, detail: string): string {
  if (status === 401 || status === 403) {
    return `NOVA's key was refused (${status}). Open Settings > AI provider and check the key for this model.`;
  }
  if (status === 404) {
    return `That model is not on this server (404). Pick a different one with Ctrl+K, or pull it in Settings > Models.`;
  }
  if (status === 429) {
    return 'The provider is rate limiting NOVA (429). Wait a few seconds and send again, or switch to a local model.';
  }
  if (status >= 500) {
    return `The model server failed (${status}).${detail ? ` It said: ${detail.slice(0, 160)}` : ''} Send again, or restart NOVA if it keeps happening.`;
  }
  if (status === 413) {
    return 'This conversation is too long for the model (413). Start a new chat, or shorten the last message.';
  }
  return `The model request was rejected (${status}).${detail ? ` The server said: ${detail.slice(0, 160)}` : ''}`;
}

const RETRYABLE = new Set([429, 500, 502, 503, 504]);
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export async function* streamChat(
  request: ChatRequest,
  signal?: AbortSignal,
): AsyncGenerator<SSEEvent> {
  const base = getBase();
  const attempts = 3;
  let response: Response | null = null;

  for (let attempt = 1; attempt <= attempts; attempt++) {
    try {
      response = await fetch(`${base}/v1/chat/completions`, {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json', ...timeZoneHeaders() }),
        body: JSON.stringify(request),
        signal,
      });
    } catch (err: any) {
      if (signal?.aborted) throw err;
      if (attempt < attempts) {
        await sleep(600 * attempt);
        continue;
      }
      throw new Error(
        `NOVA could not reach the backend at ${base || 'this window'}. ` +
          'Check that it is running (the pill at the top says so), then send again.',
      );
    }
    if (!response.ok) {
      const detail = await response.text().catch(() => '');
      if (RETRYABLE.has(response.status) && attempt < attempts) {
        await sleep(700 * attempt);
        continue;
      }
      throw new Error(explainStatus(response.status, detail));
    }
    if (!response.body) {
      throw new Error('The server accepted the request but sent no answer stream. Restart NOVA and try again.');
    }
    break;
  }
  if (!response || !response.body) {
    throw new Error('NOVA could not start the answer. Send again.');
  }

  const reader = response.body!.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let sawAnyData = false;

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() || '';

      let currentEvent: string | undefined;

      for (const line of lines) {
        if (line.startsWith('event: ')) {
          currentEvent = line.slice(7).trim();
        } else if (line.startsWith('data: ')) {
          const data = line.slice(6);
          sawAnyData = true;
          if (data === '[DONE]') return;
          yield { event: currentEvent, data };
          currentEvent = undefined;
        } else if (line.trim() === '') {
          currentEvent = undefined;
        }
      }
    }
  } finally {
    reader.releaseLock();
  }
  if (!sawAnyData) {
    throw new Error(
      'The model finished without saying anything. Send again, or pick another model with Ctrl+K.',
    );
  }
}

export async function* streamResearch(
  query: string,
  model?: string,
  signal?: AbortSignal,
): AsyncGenerator<ResearchEvent> {
  // /api/research is mounted at the server root — strip any trailing /v1
  // from the base so configurations like "http://host:8000/v1" still resolve.
  const base = getBase().replace(/\/v1\/?$/, '');
  const response = await fetch(`${base}/api/research`, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ query, ...(model ? { model } : {}) }),
    signal,
  });

  if (!response.ok) {
    throw new Error(`Research request failed: ${response.status}`);
  }

  const reader = response.body!.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let sawAnyData = false;

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() || '';

      for (const line of lines) {
        if (!line.startsWith('data: ')) continue;
        const data = line.slice(6);
        if (data === '[DONE]') return;
        try {
          const parsed = JSON.parse(data) as ResearchEvent;
          yield parsed;
          if (parsed.type === 'done') return;
        } catch {
          // skip malformed chunks
        }
      }
    }
  } finally {
    reader.releaseLock();
  }
  if (!sawAnyData) {
    throw new Error(
      'The model finished without saying anything. Send again, or pick another model with Ctrl+K.',
    );
  }
}
