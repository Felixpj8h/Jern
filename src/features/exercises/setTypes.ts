/**
 * How a working set is performed. Warm-ups are marked separately with is_warmup.
 * - amrap: as many reps as possible.
 * - failure: taken to muscular failure.
 * - drop: done right after the set above it with less weight, without resting.
 */
export type SetType = 'normal' | 'amrap' | 'failure' | 'drop';

export const SET_TYPES: { value: SetType; label: string; tag: string }[] = [
    { value: 'normal', label: 'Normal', tag: '' },
    { value: 'amrap', label: 'AMRAP', tag: 'AMRAP' },
    { value: 'failure', label: 'To failure', tag: 'Failure' },
    { value: 'drop', label: 'Drop set', tag: 'Drop' },
];

export const setTypeOf = (set: { set_type?: SetType | null; is_warmup?: boolean } | undefined): SetType =>
    set && !set.is_warmup && set.set_type ? set.set_type : 'normal';

export const setTypeLabel = (type: SetType) => SET_TYPES.find(option => option.value === type)?.label ?? 'Normal';
export const setTypeTag = (type: SetType) => SET_TYPES.find(option => option.value === type)?.tag ?? '';

/** The set types a working set can take. The first working set has no set to drop from. */
export const setTypeOptions = (firstWorkingSet: boolean) => SET_TYPES.filter(option => !firstWorkingSet || option.value !== 'drop');

/** One type per planned set, as a routine stores them. */
export const plannedSetTypes = (types: SetType[] | undefined, count: number): SetType[] =>
    Array.from({ length: Math.max(0, count) }, (_, index) => index === 0 && types?.[0] === 'drop' ? 'normal' : types?.[index] ?? 'normal');

/** The last set's type, or custom when an earlier set has its own type. */
export function lastSetType(types: SetType[] | undefined, count: number): SetType | 'custom' {
    const planned = plannedSetTypes(types, count);
    const last = planned.at(-1) ?? 'normal';
    return planned.slice(0, -1).some(type => type !== 'normal') ? 'custom' : last;
}

/** Normal sets, with the given type for the last one. */
export const withLastSetType = (type: SetType, count: number): SetType[] =>
    compactSetTypes(Array.from({ length: count }, (_, index) => index === count - 1 ? type : 'normal'), count);

/** The stored form: without trailing normal sets, so an all-normal exercise has none. */
export function compactSetTypes(types: SetType[] | undefined, count: number): SetType[] {
    const compact = plannedSetTypes(types, count);
    while (compact.length && compact[compact.length - 1] === 'normal') compact.pop();
    return compact;
}

/** A short text for a logged set, such as "60 kg × 8 (AMRAP)". */
export const formatLoggedSet = (set: { weight: number; reps: number; set_type?: SetType | null; is_warmup?: boolean }) => {
    const tag = setTypeTag(setTypeOf(set));
    return `${set.weight} kg × ${set.reps}${tag ? ` (${tag})` : ''}`;
};
