import { expect, it } from 'vitest';
import { applySuggestion, progressionSuggestion, weightStep } from './progression';
import type { ExerciseProgress, Item } from '../exercises/types';

type LastSet = ExerciseProgress['sessions'][number]['sets'][number];
const session = (sets: LastSet[], workout_id = 1) => ({
    workout_id, performed_on: '2026-11-20', workout_name: 'Push', sets, volume: 0, best_weight: 0, estimated_1rm: 0,
});
const history = (sets: LastSet[], equipment = 'Barbell'): ExerciseProgress => ({
    exercise: { id: 1, name: 'Bench press', equipment },
    sessions: [session(sets)],
    personal_best_weight: 0, personal_best_1rm: 0,
});
const today: Item = { name: 'Bench press', target_reps_min: 8, target_reps_max: 12, sets: [{ weight: 60, reps: 8 }, { weight: 60, reps: 8 }, { weight: 0, reps: 8 }] };

it('suggests the next step when every set reached the top of the range', () => {
    const suggestion = progressionSuggestion(today, history([{ weight: 60, reps: 12, exertion: 8 }, { weight: 60, reps: 12 }]));
    expect(suggestion).toMatchObject({ level: 'increase', from: 60, weight: 62.5, reps: 8 });
    expect(suggestion?.reason).toBe('12+ reps on each set at 60 kg · Up to RPE 8');
});

it('makes the increase optional after RPE 9 or a set to failure', () => {
    expect(progressionSuggestion(today, history([{ weight: 60, reps: 12, exertion: 9 }, { weight: 60, reps: 12 }]))?.level).toBe('consider');
    expect(progressionSuggestion(today, history([{ weight: 60, reps: 12 }, { weight: 60, reps: 12, set_type: 'failure' }]))?.level).toBe('consider');
});

it('stays quiet until every top set reaches the range, ignoring drop sets', () => {
    expect(progressionSuggestion(today, history([{ weight: 60, reps: 12 }, { weight: 60, reps: 10 }]))).toBeNull();
    expect(progressionSuggestion(today, history([{ weight: 60, reps: 12 }, { weight: 40, reps: 9, set_type: 'drop' }]))?.weight).toBe(62.5);
    expect(progressionSuggestion({ ...today, target_reps_max: undefined }, history([{ weight: 60, reps: 12 }]))).toBeNull();
});

it('counts an AMRAP set two or more reps past the range', () => {
    const suggestion = progressionSuggestion(today, history([{ weight: 60, reps: 15 }, { weight: 60, reps: 10 }, { weight: 60, reps: 14, set_type: 'amrap' }]));
    expect(suggestion).toMatchObject({ level: 'increase', weight: 62.5 });
    expect(suggestion?.reason).toBe('14 AMRAP reps at 60 kg · 2 above target');
    expect(progressionSuggestion(today, history([{ weight: 60, reps: 10 }, { weight: 60, reps: 14, exertion: 9.5, set_type: 'amrap' }]))?.level).toBe('consider');
});

it('suggests a smaller load when most sets at the top weight miss the minimum at high effort', () => {
    const previous = history([
        { weight: 60, reps: 6, exertion: 9.5 }, { weight: 60, reps: 5, exertion: 10 }, { weight: 60, reps: 8, exertion: 9 },
        { weight: 55, reps: 10, exertion: 8 }, { weight: 40, reps: 3, exertion: 10, set_type: 'drop' },
    ]);
    expect(progressionSuggestion(today, previous)).toEqual({
        level: 'decrease', from: 60, weight: 57.5, reps: null, reason: 'Under 8 reps on 2/3 sets at 60 kg · Up to RPE 10',
    });
});

it('holds steady for isolated misses, easy misses, or hard sets inside the rep range', () => {
    expect(progressionSuggestion(today, history([{ weight: 60, reps: 7, exertion: 9 }, { weight: 60, reps: 8, exertion: 9 }]))).toBeNull();
    expect(progressionSuggestion(today, history([{ weight: 60, reps: 7, exertion: 8 }, { weight: 60, reps: 7 }]))).toBeNull();
    expect(progressionSuggestion(today, history([{ weight: 60, reps: 8, exertion: 10 }]))).toBeNull();
    expect(progressionSuggestion(today, history([{ weight: 60, reps: 7, set_type: 'failure' }]))?.level).toBe('decrease');
});

it('uses comparable same-weight reps and recent effort for exercises without a target', () => {
    const unplanned = { name: today.name, sets: today.sets };
    const earlier = session([{ weight: 60, reps: 9 }, { weight: 60, reps: 8 }], 2);
    const strong = history([{ weight: 60, reps: 10, exertion: 8 }]);
    const hard = history([{ weight: 60, reps: 6, exertion: 9 }]);
    expect(progressionSuggestion(unplanned, strong)).toBeNull();
    expect(progressionSuggestion(unplanned, { ...strong, sessions: [...strong.sessions, earlier] })).toMatchObject({ level: 'increase', weight: 62.5, reps: null });
    expect(progressionSuggestion(unplanned, { ...hard, sessions: [...hard.sessions, earlier] })).toMatchObject({ level: 'decrease', weight: 57.5 });
    expect(progressionSuggestion(unplanned, { ...hard, sessions: [...hard.sessions, session([{ weight: 55, reps: 10 }], 2)] })).toBeNull();
});

it('hides suggestions after the current load changes or when there is nothing to update', () => {
    const strong = history([{ weight: 60, reps: 12 }]);
    const hard = history([{ weight: 60, reps: 6, exertion: 9 }]);
    expect(progressionSuggestion({ ...today, sets: [{ weight: 62.5, reps: 8 }] }, strong)).toBeNull();
    expect(progressionSuggestion({ ...today, sets: [{ weight: 57.5, reps: 8 }, { weight: 0, reps: 8 }] }, hard)).toBeNull();
    expect(progressionSuggestion({ ...today, sets: [{ weight: 60, reps: 8, completed: true }] }, hard)).toBeNull();
    expect(progressionSuggestion({ ...today, sets: [{ weight: 2, reps: 8 }] }, history([{ weight: 2, reps: 6, exertion: 10 }], 'Dumbbell'))).toBeNull();
});

it('uses smaller steps for dumbbells and applies only to sets still at the old weight', () => {
    expect(weightStep('Dumbbell')).toBe(2);
    expect(weightStep('Kettlebell')).toBe(4);
    const suggestion = progressionSuggestion(today, history([{ weight: 60, reps: 12 }], 'Dumbbell'))!;
    expect(suggestion.weight).toBe(62);
    const sets = [{ weight: 20, reps: 10, is_warmup: true }, { weight: 60, reps: 10, completed: true }, { weight: 60, reps: 10 }, { weight: 0, reps: 0 }, { weight: 45, reps: 8, set_type: 'drop' as const }, { weight: 55, reps: 10 }];
    expect(applySuggestion(sets, suggestion)).toEqual([sets[0], sets[1], { weight: 62, reps: 8 }, { weight: 62, reps: 8 }, sets[4], sets[5]]);
});
