// NOVA: new in the fork from Open Ultron by Poorav Solanki, 26 December 2026.
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import { AboutSection } from './About';

describe('About', () => {
  it('names NOVA and the person who made it', () => {
    const html = renderToStaticMarkup(<AboutSection />);
    expect(html).toContain('NOVA');
    expect(html).toContain('Made by');
    expect(html).toContain('Poorav Solanki');
  });

  it('keeps the upstream credit, its licence and its links', () => {
    const html = renderToStaticMarkup(<AboutSection />);
    expect(html).toContain('Open Ultron');
    expect(html).toContain('Nitish');
    expect(html).toContain('Apache License 2.0');
    expect(html).toContain('NOTICE');
    expect(html).toContain('https://github.com/codeWithNitish01/OpenUltron');
  });

  it('does not claim to be the upstream project', () => {
    const html = renderToStaticMarkup(<AboutSection />);
    expect(html).not.toContain('Programming abstractions for on-device AI');
    expect(html).not.toMatch(/>Ultron</);
  });
});
