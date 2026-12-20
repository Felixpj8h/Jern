import { formatBodyweightSet, type Adjustment } from '../workout/calisthenics';
import type { Workout } from '../workout/types';
import { exerciseRecords, setVolume } from '../exercises/exerciseHistory';

export type StatsPeriod = '1M' | '3M' | '6M' | '1Y' | 'All';
export const STATS_PERIODS: StatsPeriod[] = ['1M', '3M', '6M', '1Y', 'All'];
const PERIOD_DAYS: Record<Exclude<StatsPeriod, 'All'>, number> = { '1M': 31, '3M': 92, '6M': 183, '1Y': 366 };
export const PERIOD_NAMES: Record<StatsPeriod, string> = { '1M': 'last month', '3M': 'last 3 months', '6M': 'last 6 months', '1Y': 'last year', All: 'all time' };

type StatsSet = { calisthenics?: Adjustment; weight: number; reps: number };
export type StatsMode = 'load' | 'reps' | 'bodyweight' | 'hold';
export type MuscleSource = { name: string; primary_muscle?: string | null; secondary_muscles?: string[]; muscle_group?: string | null };

export type SessionStats = {
    id: string;
    date: string;
    /** The best set by the ranking in `compareSets`. */
    topSet: StatsSet;
    sets: number;
    reps: number;
    seconds: number;
    added: number | null;
    assistance: number | null;
    /** Null when the session has no loaded set. */
    oneRepMax: number | null;
    volume: number | null;
};

export type ExerciseSummary = { key: string; name: string; mode: StatsMode; lastDate: string; muscles: MuscleSource; sessions: SessionStats[] };

export type PeriodStats = {
    start: string;
    sessions: SessionStats[];
    bestSet: StatsSet | null;
    bestOneRepMax: number | null;
    /** Est. 1RM of the last session in the period minus the first; null with fewer than two. */
    oneRepMaxChange: number | null;
};

/** Epley, as the backend's exercise progress uses. Warm-ups never reach it. */
export const estimatedOneRepMax = (set: StatsSet) => !set.calisthenics && set.weight > 0 && set.reps > 0 ? set.weight * (1 + set.reps / 30) : 0;

/** Best set first: highest estimated 1RM, then heavier weight, then more reps. Sets without load rank by reps. */
export const compareSets = (a: StatsSet, b: StatsSet) =>
    a.calisthenics || b.calisthenics
        ? (b.calisthenics?.seconds ?? 0) - (a.calisthenics?.seconds ?? 0) || b.reps - a.reps
        : estimatedOneRepMax(b) - estimatedOneRepMax(a) || b.weight - a.weight || b.reps - a.reps;
const bestOf = (sets: StatsSet[]) => [...sets].sort(compareSets)[0] ?? null;

const primaryName = (label?: string | null) => (label ?? '').replace(/^(?:Primary:\s*)+/i, '').split(' · ')[0].trim();
const hasMuscles = (exercise: MuscleSource) =>
    Boolean(exercise.secondary_muscles?.length || exercise.muscle_group || !/^(?:unmapped)?$/i.test(primaryName(exercise.primary_muscle)));

/** Every logged exercise with per-session stats, most recently performed first (in workout order within a day). */
export function summarizeExercises(workouts: Workout[]): ExerciseSummary[] {
    const records = exerciseRecords(workouts.filter(workout => workout.completed));
    const recency = (record: (typeof records)[number]) => {
        const last = record.sessions.at(-1)!;
        return { date: last.date, workout: last.workout.id ?? 0, position: last.workout.exercises.indexOf(last.exercises[0]) };
    };
    return records
        .map(record => ({ record, recent: recency(record) }))
        .sort((a, b) => b.recent.date.localeCompare(a.recent.date) || b.recent.workout - a.recent.workout || a.recent.position - b.recent.position)
        .map(({ record, recent }): ExerciseSummary => {
            const entries = record.sessions.flatMap(session => session.exercises);
            const sessions = record.sessions.map(session => {
                const loaded = session.sets.filter(set => set.weight > 0 && !set.calisthenics);
                const added = session.sets.filter(set => set.calisthenics?.mode === 'added');
                const assisted = session.sets.filter(set => set.calisthenics?.mode === 'assisted');
                return {
                    id: session.id, date: session.date, topSet: bestOf(session.sets)!, sets: session.sets.length,
                    reps: session.sets.reduce((total, set) => total + set.reps, 0),
                    seconds: session.sets.reduce((total, set) => total + (set.calisthenics?.seconds ?? 0), 0),
                    added: added.length ? Math.max(...added.map(set => set.calisthenics?.kg ?? 0)) : null,
                    assistance: assisted.length ? Math.min(...assisted.map(set => set.calisthenics?.kg ?? 0)) : null,
                    oneRepMax: loaded.length ? Math.max(...loaded.map(estimatedOneRepMax)) : null,
                    volume: loaded.length ? setVolume(loaded) : null,
                };
            });
            return {
                key: record.key, name: record.name, lastDate: recent.date, sessions,
                mode: sessions.some(session => session.seconds > 0) ? 'hold'
                    : entries.some(item => item.tracking) ? 'bodyweight'
                    : sessions.some(session => session.oneRepMax !== null) ? 'load' : 'reps',
                // The most recent muscle labels, skipping sessions logged before the exercise had any.
                muscles: [...entries].reverse().find(hasMuscles) ?? entries.at(-1)!,
            };
        });
}

const shiftDays = (date: string, days: number) => {
    const day = new Date(`${date}T12:00:00`);
    day.setDate(day.getDate() + days);
    return `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, '0')}-${String(day.getDate()).padStart(2, '0')}`;
};

/** The first day of the period ending today. All time starts at the exercise's first session. */
export const periodStart = (period: StatsPeriod, today: string, firstDate: string) =>
    period === 'All' ? (firstDate < today ? firstDate : today) : shiftDays(today, -(PERIOD_DAYS[period] - 1));

export function periodStats(exercise: ExerciseSummary, period: StatsPeriod, today: string): PeriodStats {
    const start = periodStart(period, today, exercise.sessions[0]?.date ?? today);
    const sessions = exercise.sessions.filter(session => session.date >= start);
    const bestSet = bestOf(sessions.map(session => session.topSet));
    const rated = sessions.filter(session => session.oneRepMax !== null);
    return {
        start, sessions, bestSet,
        bestOneRepMax: bestSet && !bestSet.calisthenics && bestSet.weight > 0 ? estimatedOneRepMax(bestSet) : null,
        oneRepMaxChange: rated.length > 1 ? rated.at(-1)!.oneRepMax! - rated[0].oneRepMax! : null,
    };
}

/** Jern logs every load in kilograms. */
export const formatKg = (value: number, digits = 1) => `${value.toLocaleString(undefined, { maximumFractionDigits: digits })} kg`;
export const formatSet = (set: StatsSet) => set.calisthenics ? formatBodyweightSet(set.calisthenics, set.reps) : set.weight > 0 ? `${formatKg(set.weight, 2)} × ${set.reps}` : `${set.reps} ${set.reps === 1 ? 'rep' : 'reps'}`;
export const formatDate = (date: string, year = true) => new Date(`${date}T12:00:00`).toLocaleDateString(undefined, { month: 'short', day: 'numeric', ...(year ? { year: 'numeric' } : {}) });
