import type { ExerciseProgress, Item } from '../exercises/types';
import { setTypeOf } from '../exercises/setTypes';
import { lastWeightedSession } from './setPrefill';

type PreviousSet = ExerciseProgress['sessions'][number]['sets'][number];
type WorkoutSet = NonNullable<Item['sets']>[number];

export type ProgressionSuggestion = {
    level: 'increase' | 'consider' | 'decrease';
    from: number;
    weight: number;
    /** For a planned increase, restart at the lower end of the rep range. */
    reps: number | null;
    reason: string;
};

const HARD_RPE = 9;

/** The smallest common weight step for the equipment. */
export function weightStep(equipment: string | undefined | null): number {
    if (/kettlebell/i.test(equipment ?? '')) return 4;
    if (/dumbbell/i.test(equipment ?? '')) return 2;
    return 2.5;
}

const formatKg = (value: number) => `${Number(value.toFixed(2))} kg`;
const isWorkingSet = (set: WorkoutSet) => !set.is_warmup && setTypeOf(set) !== 'drop';
const canApplySuggestion = (set: WorkoutSet, from: number) =>
    isWorkingSet(set) && !set.completed && (set.weight === from || set.weight === 0);
const isHard = (set: PreviousSet) => setTypeOf(set) === 'failure' || (set.exertion ?? 0) >= HARD_RPE;

function topWeightSets(sets: PreviousSet[]): PreviousSet[] {
    const working = sets.filter(set => set.weight > 0 && setTypeOf(set) !== 'drop');
    const topWeight = Math.max(0, ...working.map(set => set.weight));
    return working.filter(set => set.weight === topWeight);
}

function effortNote(sets: PreviousSet[]): string {
    if (sets.some(set => setTypeOf(set) === 'failure')) return ' · To failure';
    const highest = Math.max(0, ...sets.map(set => set.exertion ?? 0));
    return highest > 0 ? ` · Up to RPE ${highest}` : '';
}

export function progressionSuggestion(item: Item | undefined, previous: ExerciseProgress | null | undefined, increment?: number): ProgressionSuggestion | null {
    const sessions = previous?.sessions ?? [];
    const last = lastWeightedSession(sessions);
    if (!item || !last) return null;
    const heaviest = topWeightSets(last.sets);
    const from = heaviest[0]?.weight;
    if (!from) return null;

    const working = (item.sets ?? []).filter(isWorkingSet);
    const currentTopWeight = Math.max(0, ...working.map(set => set.weight));
    if (currentTopWeight > 0 && currentTopWeight !== from) return null;
    if (!working.some(set => canApplySuggestion(set, from))) return null;

    const plannedMin = item.target_reps_min ?? item.target_reps;
    let min = plannedMin;
    let max = item.target_reps_max ?? item.target_reps;
    // Use comparable sets and recorded effort when the exercise has no rep target.
    if (!min && !max) {
        const hasEffort = heaviest.some(set => (set.exertion ?? 0) > 0 || setTypeOf(set) === 'failure');
        if (!hasEffort) return null;
        const earlier = lastWeightedSession(sessions.slice(sessions.indexOf(last) + 1));
        const reference = topWeightSets(earlier?.sets ?? []);
        const reps = reference.map(set => set.reps).filter(reps => reps > 0);
        if (reference[0]?.weight !== from || !reps.length) return null;
        min = Math.min(...reps);
        max = Math.max(...reps);
    }

    const step = increment ?? weightStep(previous?.exercise?.equipment ?? item.exercise?.equipment);
    const hardMisses = min ? heaviest.filter(set => set.reps < min && isHard(set)) : [];
    if (hardMisses.length > heaviest.length / 2) {
        const weight = Number((from - step).toFixed(2));
        if (weight <= 0) return null;
        const reason = `Under ${min} reps on ${hardMisses.length}/${heaviest.length} sets at ${formatKg(from)}${effortNote(hardMisses)}`;
        return { level: 'decrease', from, weight, reps: null, reason };
    }

    if (!max) return null;
    const everySetReachedTop = heaviest.every(set => set.reps >= max);
    const bestAmrap = Math.max(0, ...heaviest.filter(set => setTypeOf(set) === 'amrap').map(set => set.reps));
    if (!everySetReachedTop && bestAmrap < max + 2) return null;
    const weight = Number((from + step).toFixed(2));
    const reason = everySetReachedTop
        ? `${max}+ reps on each set at ${formatKg(from)}`
        : `${bestAmrap} AMRAP reps at ${formatKg(from)} · ${bestAmrap - max} above target`;
    return { level: heaviest.some(isHard) ? 'consider' : 'increase', from, weight, reps: plannedMin ?? null, reason: reason + effortNote(heaviest) };
}

/** Moves today's unchecked working sets at last session's weight, or still empty, to the suggested weight. */
export function applySuggestion(sets: NonNullable<Item['sets']>, suggestion: ProgressionSuggestion): NonNullable<Item['sets']> {
    return sets.map(set => canApplySuggestion(set, suggestion.from)
        ? { ...set, weight: suggestion.weight, reps: suggestion.reps ?? set.reps } : set);
}
