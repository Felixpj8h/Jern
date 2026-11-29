// @vitest-environment jsdom
import { afterEach, expect, it } from 'vitest';
import { activateAccount, accountKey, invalidateAccount, sessionGeneration, sessionIsCurrent } from '../auth/auth';
import { ACTIVE_WORKOUT_KEY, lastSubstituteFor, rememberSubstituteFor, storedWorkout, workoutWriterId } from './session';

const draft = { id: 71, revision: 1, name: 'Private A workout', completed: false, exercises: [] };

afterEach(() => { localStorage.clear(); activateAccount('reset@example.test'); });

it('discards a legacy draft whose owner cannot be established', () => {
    localStorage.setItem(ACTIVE_WORKOUT_KEY, JSON.stringify(draft));
    activateAccount('a@example.test');
    expect(storedWorkout()).toBeNull();
    expect(localStorage.getItem(ACTIVE_WORKOUT_KEY)).toBeNull();
});

it('never restores another account draft and invalidates old save callbacks', () => {
    activateAccount('a@example.test');
    localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify(draft));
    localStorage.setItem(accountKey('workout-position:71'), '{"index":1}');
    expect(storedWorkout()?.name).toBe(draft.name);
    const beforeLogout = sessionGeneration();
    invalidateAccount();
    expect(sessionIsCurrent(beforeLogout)).toBe(false);
    activateAccount('b@example.test');
    expect(storedWorkout()).toBeNull();
    activateAccount('a@example.test');
    expect(storedWorkout()?.name).toBe(draft.name);
    expect(localStorage.getItem(accountKey('workout-position:71'))).toBe('{"index":1}');
});

it('a delayed logout from another tab cannot erase the new account cache', () => {
    activateAccount('b@example.test');
    const bKey = accountKey(ACTIVE_WORKOUT_KEY);
    localStorage.setItem(bKey, JSON.stringify({ ...draft, name: 'B draft' }));
    activateAccount('a@example.test');
    invalidateAccount();
    expect(localStorage.getItem(bKey)).toContain('B draft');
});

it('remembers only the latest substitute for each exercise and account', () => {
    const bench = { cached_exercise_id: 7, name: 'Bench press' };
    const row = { exercise_id: 8, name: 'Cable row' };
    const pulldown = { id: 10, name: 'Lat pulldown', equipment: 'Cable' };
    const dumbbellPress = { id: 11, name: 'Dumbbell press', equipment: 'Dumbbell' };
    activateAccount('a@example.test');
    rememberSubstituteFor(bench, { id: 9, name: 'Push-up', equipment: 'Bodyweight' });
    rememberSubstituteFor(row, pulldown);
    rememberSubstituteFor(bench, dumbbellPress);

    expect(lastSubstituteFor({ exercise_id: 7, name: 'Barbell bench press' })).toEqual(dumbbellPress);
    expect(lastSubstituteFor(row)).toEqual(pulldown);
    activateAccount('b@example.test');
    expect(lastSubstituteFor(bench)).toBeNull();
});

it('keeps one workout writer id per account on this device', () => {
    activateAccount('a@example.test');
    const writer = workoutWriterId();
    expect(writer).toMatch(/^[0-9a-f]{32}$/);
    expect(workoutWriterId()).toBe(writer);
    activateAccount('b@example.test');
    expect(workoutWriterId()).not.toBe(writer);
    activateAccount('a@example.test');
    expect(workoutWriterId()).toBe(writer);
});

it('starts routine sets with their set types and keeps the rep range for suggestions', async () => {
    const { optimisticWorkoutFromRoutine } = await import('./session');
    const workout = optimisticWorkoutFromRoutine({ id: 1, name: 'Arms', exercises: [{
        exercise_id: 4, name: 'Curl', planned_sets: 3, target_reps_min: 8, target_reps_max: 12, set_types: ['normal', 'amrap', 'drop'],
    }] });
    const [curl] = workout.exercises;
    expect(curl.sets?.map(set => set.set_type ?? 'normal')).toEqual(['normal', 'amrap', 'drop']);
    expect(curl).toMatchObject({ target_reps_min: 8, target_reps_max: 12 });
    expect(curl.set_types).toBeUndefined();
});
