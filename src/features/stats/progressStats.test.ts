import { describe, expect, it } from 'vitest';
import type { Workout } from '../workout/types';
import { compareSets, estimatedOneRepMax, formatSet, periodStats, summarizeExercises } from './progressStats';

type LoggedSet = { weight: number; reps: number; completed?: boolean; is_warmup?: boolean };
const set = (weight: number, reps: number, extra: Partial<LoggedSet> = {}): LoggedSet => ({ weight, reps, completed: true, ...extra });
const bench = (...sets: LoggedSet[]) => ({ exercise_id: 14, name: 'Bench Press', primary_muscle: 'Primary: Chest · Secondary: Shoulders, Triceps', secondary_muscles: ['Shoulders', 'Triceps'], muscle_group: 'Chest', sets });
const squat = (...sets: LoggedSet[]) => ({ exercise_id: 20, name: 'Back squat', primary_muscle: 'Primary: Legs', secondary_muscles: [], muscle_group: 'Legs', sets });
const plank = (...sets: LoggedSet[]) => ({ name: 'Plank', primary_muscle: 'Primary: Unmapped', secondary_muscles: [], muscle_group: 'Core', sets });
const workout = (id: number, date: string, exercises: Workout['exercises']): Workout => ({ id, name: 'Training', performed_on: date, completed: true, tracks_set_completion: true, exercises });

describe('exercise stats', () => {
    it('tracks holds in seconds and keeps bodyweight adjustments out of estimated 1RM', () => {
        const [pulls, holds] = summarizeExercises([workout(1, '2026-12-10', [
            { name: 'Pull-up', tracking: 'full', sets: [
                { ...set(88, 4), calisthenics: { mode: 'added', body_kg: 78, kg: 10 } },
                { ...set(63, 8), calisthenics: { mode: 'assisted', body_kg: 78, kg: 15 } },
            ] },
            { name: 'Plank', tracking: 'hold', sets: [30, 45].map(seconds => ({
                ...set(0, 0), calisthenics: { mode: 'bodyweight', seconds },
            })) },
        ])]);
        expect(pulls.mode).toBe('bodyweight');
        expect(pulls.sessions[0]).toMatchObject({ added: 10, assistance: 15, reps: 12, oneRepMax: null });
        expect(holds.mode).toBe('hold');
        expect(holds.sessions[0]).toMatchObject({ seconds: 75, reps: 0 });
        expect(formatSet(holds.sessions[0].topSet)).toBe('45 s');
    });

    it('uses Epley on working sets and ranks sets by estimated 1RM, then weight', () => {
        expect(estimatedOneRepMax(set(80, 6))).toBe(96);
        expect(estimatedOneRepMax(set(0, 12))).toBe(0);
        expect([set(85, 2), set(80, 6)].sort(compareSets)[0]).toMatchObject({ weight: 80, reps: 6 });
        // 75 × 2 and 60 × 10 both estimate 80 kg; the heavier set wins the tie.
        expect([set(60, 10), set(75, 2)].sort(compareSets)[0]).toMatchObject({ weight: 75, reps: 2 });
        expect([set(0, 10), set(0, 15)].sort(compareSets)[0]).toMatchObject({ reps: 15 });
        expect(formatSet(set(77.5, 6))).toBe('77.5 kg × 6');
        expect(formatSet(set(0, 1))).toBe('1 rep');
    });

    it('lists exercises most recent first and leaves out warm-ups and unchecked sets', () => {
        const [first, second] = summarizeExercises([
            workout(1, '2026-11-25', [bench(set(100, 5, { is_warmup: true }), set(75, 6), set(70, 8, { completed: false }))]),
            workout(2, '2026-12-02', [squat(set(100, 5)), bench(set(77.5, 6))]),
            { ...workout(3, '2026-12-08', [bench(set(200, 1))]), completed: false },
        ]);
        expect(first.name).toBe('Back squat');
        expect(second.name).toBe('Bench Press');
        expect(second.sessions.map(session => [session.date, session.sets, session.volume, session.oneRepMax])).toEqual([
            ['2026-11-25', 1, 450, 90],
            ['2026-12-02', 1, 465, 93],
        ]);
        expect(second.muscles.secondary_muscles).toEqual(['Shoulders', 'Triceps']);
    });

    it('summarizes the selected period with the best set, 1RM and its change', () => {
        const [summary] = summarizeExercises([
            workout(1, '2026-08-01', [bench(set(100, 3))]),
            workout(2, '2026-09-12', [bench(set(70, 6))]),
            workout(3, '2026-11-25', [bench(set(85, 2), set(75, 6))]),
            workout(4, '2026-12-09', [bench(set(80, 6), set(80, 5))]),
        ]);
        const threeMonths = periodStats(summary, '3M', '2026-12-09');
        expect(threeMonths.start).toBe('2026-09-09');
        expect(threeMonths.sessions).toHaveLength(3);
        expect(threeMonths.bestSet).toMatchObject({ weight: 80, reps: 6 });
        expect(threeMonths.bestOneRepMax).toBe(96);
        expect(threeMonths.oneRepMaxChange).toBeCloseTo(96 - 84);
        const month = periodStats(summary, '1M', '2026-12-09');
        expect(month.sessions.map(session => session.date)).toEqual(['2026-11-25', '2026-12-09']);
        const all = periodStats(summary, 'All', '2026-12-09');
        expect(all.start).toBe('2026-08-01');
        expect(all.bestOneRepMax).toBeCloseTo(110);
        const one = periodStats({ ...summary, sessions: summary.sessions.slice(-1) }, '1M', '2026-12-09');
        expect(one.oneRepMaxChange).toBeNull();
    });

    it('treats an exercise only logged without load as reps-based', () => {
        const [summary] = summarizeExercises([workout(1, '2026-12-01', [plank(set(0, 30), set(0, 45))]), workout(2, '2026-12-05', [plank(set(0, 50))])]);
        expect(summary.mode).toBe('reps');
        const stats = periodStats(summary, '1M', '2026-12-09');
        expect(stats.bestSet).toMatchObject({ weight: 0, reps: 50 });
        expect(stats.bestOneRepMax).toBeNull();
        expect(stats.sessions.map(session => [session.reps, session.oneRepMax, session.volume])).toEqual([[75, null, null], [50, null, null]]);
    });

    it('leaves 1RM and volume unavailable for a bodyweight session of a loaded exercise', () => {
        const [summary] = summarizeExercises([workout(1, '2026-12-01', [bench(set(60, 10))]), workout(2, '2026-12-05', [bench(set(0, 20))])]);
        expect(summary.mode).toBe('load');
        expect(summary.sessions.at(-1)).toMatchObject({ oneRepMax: null, volume: null, topSet: { reps: 20 } });
    });
});
