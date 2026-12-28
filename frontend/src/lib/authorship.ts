// NOVA: new in the fork from Open Ultron by Poorav Solanki, 26 December 2026.
/** Who made NOVA, and the work it is a fork of. One place, so every screen agrees. */
export const PRODUCT = 'NOVA';
export const AUTHOR = 'Poorav Solanki';

export const UPSTREAM = {
  product: 'Open Ultron',
  author: 'Nitish',
  base: 'OpenJarvis',
  // NOVA: these are the upstream projects, not this fork. They pointed at the fork, which
  // credited Nitish with a link to his own fork's page and told nobody where OpenJarvis is.
  repo: 'https://github.com/codeWithNitish01/OpenUltron',
  docs: 'https://github.com/codeWithNitish01/OpenUltron#readme',
  base_repo: 'https://github.com/open-jarvis/OpenJarvis',
} as const;
