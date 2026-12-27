// NOVA: new in the fork from Open Ultron by Poorav Solanki, 26 December 2026.
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

import { NVIDIA_NEMOTRON, NvidiaNemotronSetup } from './InferenceSourceSetup';

describe('NVIDIA Nemotron setup', () => {
  const props = { busy: false, error: '', onCancel: vi.fn(), onConfirm: vi.fn() };

  it('names the provider and where to get a key', () => {
    const html = renderToStaticMarkup(<NvidiaNemotronSetup {...props} />);
    expect(html).toContain('NVIDIA Nemotron');
    expect(html).toContain('build.nvidia.com');
    expect(html).toContain('nvapi-');
  });

  it('uses the engine and model the backend already knows', () => {
    expect(NVIDIA_NEMOTRON.engine).toBe('nim');
    expect(NVIDIA_NEMOTRON.host).toBe('https://integrate.api.nvidia.com/v1');
    expect(NVIDIA_NEMOTRON.model.startsWith('nvidia/')).toBe(true);
  });

  it('does not call itself Ultron', () => {
    const html = renderToStaticMarkup(<NvidiaNemotronSetup {...props} />);
    expect(html).not.toMatch(/Ultron/);
  });
});
