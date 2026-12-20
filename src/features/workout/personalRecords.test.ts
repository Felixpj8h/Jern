import { expect, it } from 'vitest';
import type { ExerciseProgress } from '../exercises/types';
import type { Workout } from './types';
import { historyFor, personalRecords } from './personalRecords';

const session = (workout_id: number, sets: { weight: number; reps: number }[]) => ({
    workout_id, performed_on: '2026-11-20', workout_name: 'Push', sets,
    volume: sets.reduce((sum, set) => sum + set.weight * set.reps, 0), best_weight: Math.max(...sets.map(set => set.weight)), estimated_1rm: 0,
});
const bench: ExerciseProgress = {
    exercise: { id: 7, name: 'Bench press', equipment: 'Barbell' },
    sessions: [session(1, [{ weight: 80, reps: 5 }, { weight: 80, reps: 5 }]), session(2, [{ weight: 70, reps: 8 }, { weight: 70, reps: 8 }])],
    personal_best_weight: 80, personal_best_1rm: 0,
};
const workout = (sets: NonNullable<Workout['exercises'][number]['sets']>): Workout => ({ name: 'Push A', performed_on: '2026-11-29', exercises: [{ cached_exercise_id: 7, name: 'Bench press', sets }] });

it('compares unassisted reps independently of body weight and assisted sets', () => {
    const previous: ExerciseProgress = { ...bench, exercise: { id: 7, name: 'Pull-up', equipment: 'Bar' },
        sessions: [{ ...bench.sessions[0], sets: [{ weight: 78, reps: 8, calisthenics: { mode: 'bodyweight' } }] }] };
    const today = workout([
        { weight: 80, reps: 8, completed: true, calisthenics: { mode: 'bodyweight' } },
        { weight: 60, reps: 12, completed: true, calisthenics: { mode: 'assisted', kg: 20 } },
    ]);
    today.exercises[0].tracking = 'full';
    expect(personalRecords(today, { 7: previous }, null)).toEqual([]);
    today.exercises[0].sets![0].reps = 9;
    expect(personalRecords(today, { 7: previous }, null)).toEqual([{ kind: 'reps', name: 'Pull-up', value: 9, previous: 8 }]);
});

it('finds heaviest weight, exercise volume and workout volume records from checked working sets', () => {
    const today = workout([
        { weight: 100, reps: 5, completed: false, is_warmup: true },
        { weight: 82.5, reps: 5, completed: true },
        { weight: 75, reps: 10, completed: true },
        { weight: 120, reps: 5, completed: false },
    ]);
    expect(personalRecords(today, { 7: bench }, 1000)).toEqual([
        { kind: 'workout-volume', name: 'Push A', value: 1162.5, previous: 1000 },
        { kind: 'weight', name: 'Bench press', value: 82.5, previous: 80 },
        { kind: 'volume', name: 'Bench press', value: 1162.5, previous: 1120 },
    ]);
});

it('needs a strictly better result and earlier history', () => {
    const tie = workout([{ weight: 80, reps: 5, completed: true }, { weight: 72, reps: 10, completed: true }]);
    expect(personalRecords(tie, { 7: bench }, 1120)).toEqual([]);
    expect(personalRecords(workout([{ weight: 200, reps: 5, completed: true }]), {}, 0)).toEqual([]);
    expect(personalRecords(workout([{ weight: 200, reps: 5, completed: true }]), {}, null)).toEqual([]);
});

it('counts an exercise done twice as one session, today and in history', () => {
    const repeated: ExerciseProgress = { ...bench, sessions: [session(3, [{ weight: 50, reps: 10 }]), session(3, [{ weight: 50, reps: 10 }])] };
    const today: Workout = { name: 'Push A', performed_on: '2026-11-29', exercises: [
        { cached_exercise_id: 7, name: 'Bench press', sets: [{ weight: 50, reps: 10, completed: true }] },
        { exercise_id: 7, name: 'Bench press', sets: [{ weight: 50, reps: 11, completed: true }] },
    ] };
    expect(personalRecords(today, { 7: repeated }, null)).toEqual([{ kind: 'volume', name: 'Bench press', value: 1050, previous: 1000 }]);
});

it('matches history by name only when the name is unambiguous', () => {
    const other: ExerciseProgress = { ...bench, exercise: { id: 8, name: 'Bench press', equipment: 'Dumbbell' } };
    expect(historyFor({ name: ' bench PRESS ' }, { 7: bench })).toBe(bench);
    expect(historyFor({ name: 'Bench press' }, { 7: bench, 8: other })).toBeNull();
    expect(historyFor({ exercise_id: 9, name: 'Bench press' }, { 7: bench })).toBeNull();
    expect(historyFor(undefined, { 7: bench })).toBeNull();
});
