import { describe, expect, it } from 'vitest';
import { actionVerb, actionWhen, describeAction, type AutonomyAction } from './autonomy';

const row = (over: Partial<AutonomyAction> = {}): AutonomyAction => ({
  id: 'act-1',
  ts: '2026-12-30T07:36:00+0530',
  kind: 'write',
  target: '/Users/Poorav/Documents/notes.txt',
  summary: 'created the file',
  undoable: true,
  undone_at: null,
  undo_note: '',
  ...over,
});

describe('the action log rows', () => {
  it('names the action in words', () => {
    expect(actionVerb('read')).toBe('Read');
    expect(actionVerb('write')).toBe('Wrote');
    expect(actionVerb('delete')).toBe('Deleted');
    expect(actionVerb('something-new')).toBe('something-new');
  });

  it('reads the log stamp with a bare +0530 offset', () => {
    const when = actionWhen('2026-12-30T07:36:00+0530', new Date('2026-12-30T09:00:00+05:30'));
    expect(when).toBe('07:36');
  });

  it('shows the date for anything that is not today', () => {
    const when = actionWhen('2026-12-29T18:05:00+0530', new Date('2026-12-30T09:00:00+05:30'));
    expect(when).toContain('29');
    expect(when).toContain('18:05');
  });

  it('says plainly when an action cannot be taken back', () => {
    const read = row({ kind: 'read', undoable: false, undo_note: 'a read cannot be undone' });
    expect(describeAction(read)).toContain('a read cannot be undone');
    expect(describeAction(row())).toContain('can be undone');
    expect(describeAction(row({ undone_at: '2026-12-30T07:40:00+0530' }))).toContain('undone');
  });

  it('keeps the exact path, not a paraphrase', () => {
    expect(describeAction(row())).toContain('/Users/Poorav/Documents/notes.txt');
  });
});
