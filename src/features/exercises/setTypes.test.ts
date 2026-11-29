import { expect, it } from 'vitest';
import { compactSetTypes, formatLoggedSet, lastSetType, plannedSetTypes, setTypeOf, setTypeOptions, withLastSetType } from './setTypes';

it('offers no drop set for the first working set', () => {
    expect(setTypeOptions(false).map(option => option.value)).toEqual(['normal', 'amrap', 'failure', 'drop']);
    expect(setTypeOptions(true).map(option => option.value)).toEqual(['normal', 'amrap', 'failure']);
});

it('reads and sets the last set type, and reports per-set patterns as custom', () => {
    expect(withLastSetType('amrap', 3)).toEqual(['normal', 'normal', 'amrap']);
    expect(withLastSetType('normal', 3)).toEqual([]);
    expect(lastSetType(['normal', 'normal', 'amrap'], 3)).toBe('amrap');
    expect(lastSetType([], 3)).toBe('normal');
    expect(lastSetType(['normal', 'amrap'], 3)).toBe('custom');
    expect(lastSetType(['amrap', 'normal', 'failure'], 3)).toBe('custom');
});

it('keeps one type per planned set and stores them without trailing normal sets', () => {
    expect(plannedSetTypes(['drop', 'amrap'], 3)).toEqual(['normal', 'amrap', 'normal']);
    expect(compactSetTypes(['normal', 'drop', 'normal', 'failure'], 3)).toEqual(['normal', 'drop']);
    expect(compactSetTypes(['normal'], 3)).toEqual([]);
});

it('labels typed sets and treats warm-ups as normal', () => {
    expect(formatLoggedSet({ weight: 60, reps: 8, set_type: 'amrap' })).toBe('60 kg × 8 (AMRAP)');
    expect(formatLoggedSet({ weight: 60, reps: 8 })).toBe('60 kg × 8');
    expect(setTypeOf({ is_warmup: true, set_type: 'failure' })).toBe('normal');
});
