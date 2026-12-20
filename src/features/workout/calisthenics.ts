import type { Item } from '../exercises/types';
import type { Workout } from './types';

export type Tracking = 'full' | 'partial' | 'hold';
export type Adjustment = {
    mode: 'bodyweight' | 'added' | 'assisted' | 'band';
    body_kg?: number | null;
    kg?: number;
    band?: string;
    seconds?: number;
};

type SetEntry = NonNullable<Item['sets']>[number];

export function bodyweightSet(set: SetEntry, tracking: Tracking, bodyWeight?: number | null): SetEntry {
    const details = set.calisthenics ?? { mode: 'bodyweight' };
    if (tracking === 'hold') {
        return { ...set, weight: 0, reps: 0, calisthenics: { mode: 'bodyweight', body_kg: bodyWeight, seconds: details.seconds ?? 0 } };
    }
    const base = tracking === 'full' && details.mode !== 'band' ? bodyWeight ?? 0 : 0;
    let load = base;
    if (details.mode === 'added') load += details.kg ?? 0;
    if (details.mode === 'assisted') load -= details.kg ?? 0;
    return { ...set, weight: Math.max(0, Number(load.toFixed(4))), calisthenics: { ...details, body_kg: bodyWeight } };
}

// Starting or repeating a workout keeps any adjustments, but uses this workout's weigh-in.
export function withBodyWeight(workout: Workout, bodyWeight?: number | null): Workout {
    return {
        ...workout, body_weight: bodyWeight,
        exercises: workout.exercises.map(item => {
            const tracking = item.tracking;
            if (!tracking) return item;
            return { ...item, sets: item.sets?.map(set => bodyweightSet(set, tracking, bodyWeight)) };
        }),
    };
}

export function formatBodyweightSet(details: Adjustment, reps: number) {
    if (details.seconds != null) return `${details.seconds} s`;
    const base = details.body_kg == null ? 'BW' : `${details.body_kg} kg BW`;
    let load = base;
    if (details.mode === 'added') load += ` + ${details.kg ?? 0} kg`;
    if (details.mode === 'assisted') load += ` − ${details.kg ?? 0} kg`;
    if (details.mode === 'band') load += ` · ${details.band || 'Band'}`;
    return `${load} × ${reps}`;
}
