// NOVA: new in the fork from Open Ultron by Poorav Solanki, 26 December 2026
// (says who made NOVA, and credits the work it is built on).
import { useEffect, useState } from 'react';
import { AUTHOR, PRODUCT, UPSTREAM } from '../lib/authorship';

/** NOVA: which build this page is describing, asked of the server it is talking to. */
function useVersion(): string {
  const [version, setVersion] = useState('');
  useEffect(() => {
    let alive = true;
    fetch('/v1/version')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (alive && d && d.version) setVersion(String(d.version));
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);
  return version;
}

/** What the About section says: NOVA, who made it, and the work it stands on. */
export function AboutSection() {
  const version = useVersion();
  return (
    <div className="text-sm" style={{ color: 'var(--color-text-secondary)' }}>
      <p className="mb-2">
        <span className="font-semibold" style={{ color: 'var(--color-text)' }}>{PRODUCT}</span>
        {' — your own assistant, running on your own machine.'}
      </p>
      <p className="mb-2">
        Made by <span className="font-semibold" style={{ color: 'var(--color-text)' }}>{AUTHOR}</span>
        {version ? ` · version ${version}` : ''}.
      </p>
      <p className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
        {PRODUCT} is a fork of{' '}
        <a
          href={UPSTREAM.repo}
          target="_blank"
          rel="noopener noreferrer"
          style={{ color: 'var(--color-accent)' }}
        >
          {UPSTREAM.product}
        </a>{' '}
        by {UPSTREAM.author}, which builds on {UPSTREAM.base} from Intelligence Per Watt, a research
        initiative at Stanford SAIL. Their work is used under the Apache License 2.0, and their
        copyright notices stay in place in the LICENSE and NOTICE files that ship with this app.
      </p>
      <div className="flex gap-3 mt-3 text-xs">
        <a
          href="https://github.com/psgamingyt2023-boop/NOVA"
          target="_blank"
          rel="noopener noreferrer"
          style={{ color: 'var(--color-accent)' }}
        >
          {PRODUCT} source
        </a>
        <a
          href="https://github.com/psgamingyt2023-boop/NOVA"
          target="_blank"
          rel="noopener noreferrer"
          style={{ color: 'var(--color-accent)' }}
        >
          {UPSTREAM.base}
        </a>
        <a
          href={UPSTREAM.docs}
          target="_blank"
          rel="noopener noreferrer"
          style={{ color: 'var(--color-accent)' }}
        >
          {UPSTREAM.product} docs
        </a>
      </div>
    </div>
  );
}
