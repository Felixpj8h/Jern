import type { ExerciseProgress, Item } from '../exercises/types';
import type { Workout } from './types';

export type PersonalRecord = {
    /** weight: heaviest set. volume: an exercise's total volume. workout-volume: the whole workout's volume. */
    kind: 'weight' | 'volume' | 'workout-volume';
    name: string;
    value: number;
    previous: number;
};

// Ignores floating-point noise, so a tie never counts as a record.
const EPSILON = 1e-6;

/** An exercise's history, by its ID, or by its name when only one exercise in the history has that name. */
export function historyFor(item: Item | undefined, history: Record<number, ExerciseProgress>): ExerciseProgress | null {
    if (!item) return null;
    const id = item.exercise_id ?? item.cached_exercise_id;
    if (id) return history[id] ?? null;
    const name = item.name.trim().toLowerCase();
    const named = Object.values(history).filter(progress => progress.exercise?.name.trim().toLowerCase() === name);
    return named.length === 1 ? named[0] : null;
}

const checkedWorkingSets = (item: Item) => (item.sets ?? []).filter(set => set.completed && !set.is_warmup && set.reps > 0);
const volumeOf = (sets: { weight: number; reps: number }[]) => sets.reduce((sum, set) => sum + set.weight * set.reps, 0);

/** The best weight and the best total volume of earlier sessions. An exercise done twice in one workout counts as one session. */
function previousBests(progress: ExerciseProgress) {
    const volumeByWorkout = new Map<number, number>();
    for (const session of progress.sessions) volumeByWorkout.set(session.workout_id, (volumeByWorkout.get(session.workout_id) ?? 0) + (session.volume ?? 0));
    return {
        weight: Math.max(0, ...progress.sessions.map(session => session.best_weight ?? 0)),
        volume: Math.max(0, ...volumeByWorkout.values()),
    };
}

/**
 * Records set by checked working sets: the workout's total volume against the
 * best earlier session of the same workout day, then each exercise's heaviest
 * weight and total volume against its history. A first session sets no record.
 */
export function personalRecords(workout: Workout, history: Record<number, ExerciseProgress>, bestWorkoutVolume: number | null): PersonalRecord[] {
    const records: PersonalRecord[] = [];
    const total = volumeOf(workout.exercises.flatMap(checkedWorkingSets));
    if (bestWorkoutVolume && total > bestWorkoutVolume + EPSILON) records.push({ kind: 'workout-volume', name: workout.name, value: total, previous: bestWorkoutVolume });
    const today = new Map<ExerciseProgress, { name: string; weight: number; volume: number }>();
    for (const item of workout.exercises) {
        const progress = historyFor(item, history);
        const sets = checkedWorkingSets(item);
        if (!progress || !sets.length) continue;
        const entry = today.get(progress) ?? { name: item.name, weight: 0, volume: 0 };
        today.set(progress, { ...entry, weight: Math.max(entry.weight, ...sets.map(set => set.weight)), volume: entry.volume + volumeOf(sets) });
    }
    for (const [progress, entry] of today) {
        const best = previousBests(progress);
        if (best.weight > 0 && entry.weight > best.weight + EPSILON) records.push({ kind: 'weight', name: entry.name, value: entry.weight, previous: best.weight });
        if (best.volume > 0 && entry.volume > best.volume + EPSILON) records.push({ kind: 'volume', name: entry.name, value: entry.volume, previous: best.volume });
    }
    return records;
}
