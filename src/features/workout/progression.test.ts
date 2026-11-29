import { expect, it } from 'vitest';
import { applySuggestion, progressionSuggestion, weightStep } from './progression';
import type { ExerciseProgress, Item } from '../exercises/types';

type LastSet = ExerciseProgress['sessions'][number]['sets'][number];
const history = (sets: LastSet[], equipment = 'Barbell') => ({
    exercise: { id: 1, name: 'Bench press', equipment },
    sessions: [{ workout_id: 1, performed_on: '2026-11-20', workout_name: 'Push', sets, volume: 0, best_weight: 0, estimated_1rm: 0 }],
    personal_best_weight: 0, personal_best_1rm: 0,
}) as ExerciseProgress;
const today: Item = { name: 'Bench press', target_reps_min: 8, target_reps_max: 12, sets: [{ weight: 60, reps: 8 }, { weight: 60, reps: 8 }, { weight: 0, reps: 8 }] };

it('suggests the next step when every set reached the top of the range', () => {
    const suggestion = progressionSuggestion(today, history([{ weight: 60, reps: 12, exertion: 8 }, { weight: 60, reps: 12 }]));
    expect(suggestion).toMatchObject({ level: 'increase', from: 60, weight: 62.5, reps: 8 });
    expect(suggestion?.reason).toBe('Last time you got 12+ reps on every set at 60 kg with reps to spare.');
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
    const suggestion = progressionSuggestion(today, history([{ weight: 60, reps: 10 }, { weight: 60, reps: 14, set_type: 'amrap' }]));
    expect(suggestion).toMatchObject({ level: 'increase', weight: 62.5 });
    expect(suggestion?.reason).toBe('Last time your AMRAP set at 60 kg went 2 reps past 12.');
});

it('hides once today already uses a heavier weight', () => {
    expect(progressionSuggestion({ ...today, sets: [{ weight: 62.5, reps: 8 }] }, history([{ weight: 60, reps: 12 }]))).toBeNull();
});

it('uses smaller steps for dumbbells and applies only to sets still at the old weight', () => {
    expect(weightStep('Dumbbell')).toBe(2);
    expect(weightStep('Kettlebell')).toBe(4);
    const suggestion = progressionSuggestion(today, history([{ weight: 60, reps: 12 }], 'Dumbbell'))!;
    expect(suggestion.weight).toBe(62);
    const sets = [{ weight: 20, reps: 10, is_warmup: true }, { weight: 60, reps: 10, completed: true }, { weight: 60, reps: 10 }, { weight: 0, reps: 0 }, { weight: 45, reps: 8, set_type: 'drop' as const }, { weight: 55, reps: 10 }];
    expect(applySuggestion(sets, suggestion)).toEqual([sets[0], sets[1], { weight: 62, reps: 8 }, { weight: 62, reps: 8 }, sets[4], sets[5]]);
});
