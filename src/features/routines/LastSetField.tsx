import { lastSetType, SET_TYPES, withLastSetType, type SetType } from '../exercises/setTypes';

/**
 * Picks how the last planned set is done: normal, AMRAP, to failure, or as a
 * drop set after the set before it. Earlier sets stay normal. Routines whose
 * set types the coach set per set show Custom until another option is picked.
 */
export function LastSetField({ name, count, types, readOnly, onChange }: { name: string; count: number; types?: SetType[]; readOnly: boolean; onChange: (types: SetType[]) => void }) {
    const sets = Math.min(Math.max(count || 0, 0), 20);
    if (!sets) return null;
    const value = lastSetType(types, sets);
    // A drop set needs a set before it to drop from.
    const options = SET_TYPES.filter(option => option.value !== 'drop' || sets > 1);
    return <label className={`last-set-field${value === 'normal' ? '' : ' active'}`}>
        <span aria-hidden="true">Last set</span>
        <select disabled={readOnly} aria-label={`${name} last set`} value={value} onChange={event => onChange(withLastSetType(event.target.value as SetType, sets))}>
            {options.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
            {value === 'custom' && <option value="custom" disabled>Custom</option>}
        </select>
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
    </label>;
}
