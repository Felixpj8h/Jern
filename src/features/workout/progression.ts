import type { ExerciseProgress, Item } from '../exercises/types';
import { setTypeOf } from '../exercises/setTypes';
import { lastSessionSets } from './setPrefill';

export type ProgressionSuggestion = {
    /** increase: every set reached the top of the range with reps to spare. consider: it did, but it was hard. */
    level: 'increase' | 'consider';
    /** The weight used last time and the suggested next weight, in kg. */
    from: number;
    weight: number;
    /** Reps to aim for at the new weight: the bottom of the range. */
    reps: number | null;
    reason: string;
};

// Above this logged RPE (fewer than about 2 reps in reserve), an increase is optional.
const HARD_RPE = 9;

/** The smallest common weight step for the equipment. */
export function weightStep(equipment: string | undefined | null): number {
    if (/kettlebell/i.test(equipment ?? '')) return 4;
    if (/dumbbell/i.test(equipment ?? '')) return 2;
    return 2.5;
}

const formatKg = (value: number) => `${Number(value.toFixed(2))} kg`;

/**
 * Double progression: when every working set at last session's top weight
 * reached the top of the rep range, add the smallest step. Drop sets are
 * ignored, since they use a lighter weight by design. An AMRAP set 2 or more
 * reps past the top of the range also counts. Logged RPE 9 or more, or a set
 * to failure, turns the suggestion into an optional one.
 */
export function progressionSuggestion(item: Item | undefined, previous: ExerciseProgress | null | undefined): ProgressionSuggestion | null {
    const top = item?.target_reps_max ?? item?.target_reps;
    if (!item || !top) return null;
    const bottom = item.target_reps_min ?? item.target_reps ?? null;
    const main = lastSessionSets(previous).filter(set => setTypeOf(set) !== 'drop' && set.weight > 0);
    if (!main.length) return null;
    const from = Math.max(...main.map(set => set.weight));
    const heaviest = main.filter(set => set.weight === from);
    const everySetReachedTop = heaviest.every(set => set.reps >= top);
    const amrapBeatTop = heaviest.some(set => setTypeOf(set) === 'amrap' && set.reps >= top + 2);
    if (!everySetReachedTop && !amrapBeatTop) return null;
    // Today's sets already use a heavier weight.
    if ((item.sets ?? []).some(set => !set.is_warmup && setTypeOf(set) !== 'drop' && set.weight > from)) return null;
    const hard = heaviest.some(set => setTypeOf(set) === 'failure' || (set.exertion ?? 0) >= HARD_RPE);
    const weight = from + weightStep(previous?.exercise?.equipment);
    const effort = hard ? ', but it was hard' : heaviest.some(set => (set.exertion ?? 0) > 0) ? ' with reps to spare' : '';
    const reason = everySetReachedTop
        ? `Last time you got ${top}+ reps on every set at ${formatKg(from)}${effort}.`
        : `Last time your AMRAP set at ${formatKg(from)} went ${Math.max(...heaviest.map(set => set.reps)) - top} reps past ${top}.`;
    return { level: hard && !amrapBeatTop ? 'consider' : 'increase', from, weight, reps: bottom, reason };
}

/** Moves today's unchecked working sets at last session's weight, or still empty, to the suggested weight. */
export function applySuggestion(sets: NonNullable<Item['sets']>, suggestion: ProgressionSuggestion): NonNullable<Item['sets']> {
    return sets.map(set => set.is_warmup || set.completed || setTypeOf(set) === 'drop' || (set.weight !== suggestion.from && set.weight !== 0) ? set
        : { ...set, weight: suggestion.weight, reps: suggestion.reps ?? set.reps });
}
