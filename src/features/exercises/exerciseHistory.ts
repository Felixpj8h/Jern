import type { Adjustment } from '../workout/calisthenics';
import { tracksCompletion, workingSets } from '../workout/loggedSets';

export type LoggedSet = { calisthenics?: Adjustment; weight: number; reps: number; completed?: boolean; is_warmup?: boolean };
export type LoggedExercise = { exercise_id?: number | null; cached_exercise_id?: number | null; name: string; sets?: LoggedSet[] };
export type LoggedWorkout = { id?: number; performed_on: string; tracks_set_completion?: boolean; exercises: LoggedExercise[] };

type ExerciseOf<W extends LoggedWorkout> = W['exercises'][number];
type SetOf<W extends LoggedWorkout> = NonNullable<ExerciseOf<W>['sets']>[number];

/** One workout's sets of one exercise. An exercise logged twice in a workout is one session. */
export type ExerciseSession<W extends LoggedWorkout> = { id: string; date: string; workout: W; exercises: ExerciseOf<W>[]; sets: SetOf<W>[] };
/** Every session of one exercise, oldest first. */
export type ExerciseRecord<W extends LoggedWorkout> = { key: string; name: string; sessions: ExerciseSession<W>[] };

const PUSHDOWN_NAME = 'Tricep pushdown';
const PUSHDOWN_KEY = 'alias:tricep pushdown';
const normalizedName = (name: string) => name.trim().replace(/\s+/g, ' ').toLowerCase();
const isPushdown = (name: string) => /^triceps? pushdowns?(?: on cable)?$/.test(normalizedName(name));
const linkedId = (exercise: LoggedExercise) => exercise.exercise_id ?? exercise.cached_exercise_id;

/**
 * Working sets that count toward progress: no warm-ups, no empty rows, and only checked sets
 * when the workout tracks completion. Older sessions can have logged weights but no checked
 * sets because the completion flag defaulted to false, so those weighted sets are kept.
 */
export function progressSets<S extends LoggedSet>(sets: S[] | undefined, checkedOnly: boolean): S[] {
    return workingSets(sets, checkedOnly).filter(set => (set.reps > 0 || (set.calisthenics?.seconds ?? 0) > 0) && (set.completed !== false || set.weight > 0));
}

/** Resolve a lift using the same ID, legacy-name and alias rules as its history. */
export function exerciseHistoryKey(workouts: LoggedWorkout[]) {
    const idsByName = new Map<string, Set<number>>();
    const pushdownIds = new Set<number>();
    for (const workout of workouts) for (const exercise of workout.exercises) {
        const id = linkedId(exercise);
        if (id == null) continue;
        if (isPushdown(exercise.name)) pushdownIds.add(id);
        const name = normalizedName(exercise.name);
        idsByName.set(name, (idsByName.get(name) ?? new Set<number>()).add(id));
    }
    return (exercise: LoggedExercise) => {
        const name = normalizedName(exercise.name);
        const candidates = idsByName.get(name);
        const id = linkedId(exercise) ?? (candidates?.size === 1 ? [...candidates][0] : undefined);
        if (isPushdown(name) || (id != null && pushdownIds.has(id))) return PUSHDOWN_KEY;
        return id == null ? 'legacy:' + name : 'id:' + id;
    };
}

/** Groups logged sets into sessions and distinguishes separate exercises with the same name. */
export function exerciseRecords<W extends LoggedWorkout>(workouts: W[]): ExerciseRecord<W>[] {
    const ordered = [...workouts].sort((a, b) => a.performed_on.localeCompare(b.performed_on) || (a.id ?? 0) - (b.id ?? 0));
    const keyOf = exerciseHistoryKey(ordered);
    const records = new Map<string, ExerciseRecord<W>>();
    ordered.forEach((workout, index) => {
        const checkedOnly = tracksCompletion(workout);
        const sessions = new Map<string, ExerciseSession<W>>();
        for (const exercise of workout.exercises as ExerciseOf<W>[]) {
            const sets = progressSets(exercise.sets as SetOf<W>[] | undefined, checkedOnly);
            if (sets.length === 0) continue;
            const key = keyOf(exercise);
            const session = sessions.get(key) ?? { id: workout.id == null ? `index:${index}` : String(workout.id), date: workout.performed_on, workout, exercises: [], sets: [] };
            session.exercises.push(exercise);
            session.sets.push(...sets);
            sessions.set(key, session);
            const record = records.get(key) ?? { key, name: '', sessions: [] };
            record.name = key === PUSHDOWN_KEY ? PUSHDOWN_NAME : exercise.name;
            records.set(key, record);
        }
        for (const [key, session] of sessions) records.get(key)?.sessions.push(session);
    });

    const keysByName = new Map<string, number>();
    for (const record of records.values()) keysByName.set(normalizedName(record.name), (keysByName.get(normalizedName(record.name)) ?? 0) + 1);
    for (const record of records.values()) {
        if ((keysByName.get(normalizedName(record.name)) ?? 0) > 1) {
            record.name = record.name.trim() + (record.key.startsWith('legacy:') ? ' (Unlinked history)' : ' (Record ' + record.key.slice(3) + ')');
        }
    }
    return [...records.values()];
}

export const setVolume = (sets: { weight: number; reps: number }[]) => sets.reduce((total, set) => total + set.weight * set.reps, 0);
