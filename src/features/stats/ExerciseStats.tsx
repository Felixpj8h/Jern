import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { Workout } from '../workout/types';
import { exerciseHistoryKey, type LoggedExercise } from '../exercises/exerciseHistory';
import { today } from '../../shared/lib/format';
import { useBackAction } from '../../shared/lib/backNavigation';
import { useModalFocus } from '../../shared/ui/useModalFocus';
import { DashboardIcon } from '../dashboard/overview/DashboardIcon';
import { ExerciseMuscles } from './ExerciseMuscles';
import { ProgressChart } from './ProgressChart';
import { PERIOD_NAMES, STATS_PERIODS, formatDate, formatKg, formatSet, periodStats, summarizeExercises, type ExerciseSummary, type SessionStats, type StatsPeriod } from './progressStats';

type Metric = { label: string; value: (session: SessionStats) => number | null; format: (value: number) => string };
const reps = (value: number) => `${value.toLocaleString()} ${value === 1 ? 'rep' : 'reps'}`;
const repMetrics: Metric[] = [
    { label: 'Best reps', value: session => session.topSet.reps, format: reps },
    { label: 'Total reps', value: session => session.reps, format: reps },
];
const seconds = (value: number) => `${value} s`;
const METRICS: Record<ExerciseSummary['mode'], Metric[]> = {
    load: [
        { label: 'Est. 1RM', value: session => session.oneRepMax, format: value => formatKg(value) },
        { label: 'Volume', value: session => session.volume, format: value => formatKg(Math.round(value), 0) },
    ],
    reps: repMetrics,
    bodyweight: [
        ...repMetrics,
        { label: 'Added kg', value: session => session.added, format: value => formatKg(value, 2) },
        { label: 'Assistance', value: session => session.assistance, format: value => formatKg(value, 2) },
    ],
    hold: [
        { label: 'Longest hold', value: session => session.topSet.calisthenics?.seconds ?? null, format: seconds },
        { label: 'Total time', value: session => session.seconds || null, format: seconds },
    ],
};

/** Per-exercise progress from completed workouts: headline stats, a progress chart, recent sessions and the muscles worked. */
export function ExerciseStats({ history, historyLoaded, readOnly = false, initialExercise, onBackToWorkout }: {
    history: Workout[]; historyLoaded: boolean; readOnly?: boolean; initialExercise?: LoggedExercise; onBackToWorkout?: () => void;
}) {
    const exercises = useMemo(() => summarizeExercises(history), [history]);
    const initialKey = useMemo(() => initialExercise && exerciseHistoryKey(history.filter(workout => workout.completed))(initialExercise), [history, initialExercise]);
    const [period, setPeriod] = useState<StatsPeriod>('All');
    const [selectedKey, setSelectedKey] = useState<string>();
    const [metric, setMetric] = useState(0);
    const [mobileView, setMobileView] = useState<'muscles' | 'sessions'>('muscles');
    const [pickerOpen, setPickerOpen] = useState(false);
    const key = selectedKey ?? initialKey;
    const selected = key === undefined ? exercises[0] : exercises.find(exercise => exercise.key === key);
    const backButton = useRef<HTMLButtonElement>(null);
    useLayoutEffect(() => { backButton.current?.focus({ preventScroll: true }); }, []);

    return <section className="exercise-stats" data-mobile-view={mobileView}>
        {onBackToWorkout && <button ref={backButton} type="button" className="stats-back-to-workout" onClick={onBackToWorkout}>‹ Back to workout</button>}
        <header className="stats-head">
            <h1>Exercise stats</h1>
            <div className="weight-ranges" role="group" aria-label="Stats period">
                {STATS_PERIODS.map(option => <button type="button" key={option} className={period === option ? 'active' : ''} aria-pressed={period === option} onClick={() => setPeriod(option)}>{option}</button>)}
            </div>
        </header>
        {!historyLoaded ? <p className="stats-page-status" role="status">Loading your exercise history…</p>
            : !selected && initialExercise ? <div className="stats-page-empty"><h2>{initialExercise.name}</h2><p>No completed sets appear in Stats for this exercise yet.</p></div>
            : !selected ? <div className="stats-page-empty"><h2>No exercise stats yet</h2><p>Complete a workout and every exercise you log appears here.</p></div>
            : <div className="stats-layout">
                <aside className="stats-exercises" aria-label="Exercises">
                    <ExerciseList exercises={exercises} selectedKey={selected.key} onSelect={setSelectedKey} />
                </aside>
                <ExerciseDetail key={selected.key} exercise={selected} period={period} showAllTime={() => setPeriod('All')} metric={metric} setMetric={setMetric}
                    openPicker={() => setPickerOpen(true)} pickerOpen={pickerOpen} mobileView={mobileView} setMobileView={setMobileView} />
                <section className="stats-muscles" aria-labelledby="stats-muscles-title">
                    <h2 id="stats-muscles-title">Muscles worked</h2>
                    <ExerciseMuscles exercise={selected.muscles} readOnly={readOnly} />
                </section>
            </div>}
        {pickerOpen && selected && <ExercisePicker exercises={exercises} selectedKey={selected.key} onSelect={setSelectedKey} close={() => setPickerOpen(false)} />}
    </section>;
}

function ExerciseDetail({ exercise, period, showAllTime, metric, setMetric, openPicker, pickerOpen, mobileView, setMobileView }: {
    exercise: ExerciseSummary; period: StatsPeriod; showAllTime: () => void; metric: number; setMetric: (metric: number) => void;
    openPicker: () => void; pickerOpen: boolean; mobileView: 'muscles' | 'sessions'; setMobileView: (view: 'muscles' | 'sessions') => void;
}) {
    const end = today();
    const stats = periodStats(exercise, period, end);
    const load = exercise.mode === 'load';
    const timed = exercise.mode === 'hold';
    const metrics = METRICS[exercise.mode].filter((option, index) => index < 2 || exercise.sessions.some(session => option.value(session) != null));
    const chart = metrics[metric] ?? metrics[0];
    const points = stats.sessions.flatMap(session => { const value = chart.value(session); return value === null ? [] : [{ id: session.id, date: session.date, value }]; });
    const change = stats.oneRepMaxChange;
    const chartEnd = stats.sessions.at(-1)?.date ?? end;

    return <div className="stats-detail">
        <h2 className="stats-exercise-name">{exercise.name}</h2>
        <button type="button" className="stats-picker-trigger" aria-haspopup="dialog" aria-expanded={pickerOpen} onClick={openPicker}>
            <span><small>Exercise</small>{exercise.name}</span><DashboardIcon name="chevron" />
        </button>

        <dl className="stats-tiles">
            {timed || exercise.mode === 'bodyweight' ? <div>
                <dt>{timed ? 'Total time' : 'Total reps'}</dt>
                <dd><strong>{metrics[1].format(stats.sessions.reduce((sum, session) => sum + (metrics[1].value(session) ?? 0), 0))}</strong></dd>
            </div> : <div>
                <dt>Est. 1RM</dt>
                {load && stats.bestOneRepMax !== null
                    ? <dd><strong>{formatKg(stats.bestOneRepMax)}</strong>{change !== null && <span className={`stats-change ${change > .05 ? 'up' : ''}`} title="Change from the first to the latest session in this period">{change > .05 ? '+' : change < -.05 ? '−' : '±'}{formatKg(Math.abs(change))}</span>}</dd>
                    : <dd><strong className="stats-unavailable">—</strong><span className="stats-note">{!load ? 'No load logged' : stats.sessions.length ? 'No loaded sets' : 'No sessions'}</span></dd>}
            </div>}
            <div><dt>Best set</dt><dd><strong className={exercise.mode === 'bodyweight' ? 'stats-bodyweight-set' : undefined}>{stats.bestSet ? formatSet(stats.bestSet) : '—'}</strong></dd></div>
            <div><dt>Sessions</dt><dd><strong>{stats.sessions.length}</strong></dd></div>
        </dl>

        <section className="stats-progress" aria-labelledby="stats-progress-title">
            <div className="stats-section-head">
                <h3 id="stats-progress-title">Progress</h3>
                <div className="metric-toggle" role="group" aria-label="Progress metric">
                    {metrics.map((option, index) => <button type="button" key={option.label} className={chart === option ? 'active' : ''} aria-pressed={chart === option} onClick={() => setMetric(index)}>{option.label}</button>)}
                </div>
            </div>
            {stats.sessions.length === 0
                ? <div className="stats-chart-empty"><p>No sessions in the {PERIOD_NAMES[period]}.</p><span>Last logged {formatDate(exercise.lastDate)}.</span>{period !== 'All' && <button type="button" onClick={showAllTime}>Show all time</button>}</div>
                : points.length === 0
                    ? <div className="stats-chart-empty"><p>No sets for this metric in this period.</p></div>
                    : <ProgressChart points={points} start={stats.start} end={chartEnd > end ? chartEnd : end} format={chart.format} label={`${chart.label} by session, ${PERIOD_NAMES[period]}`} />}
        </section>

        <div className="metric-toggle stats-view-switch" role="group" aria-label="Show">
            <button type="button" className={mobileView === 'muscles' ? 'active' : ''} aria-pressed={mobileView === 'muscles'} onClick={() => setMobileView('muscles')}>Muscles</button>
            <button type="button" className={mobileView === 'sessions' ? 'active' : ''} aria-pressed={mobileView === 'sessions'} onClick={() => setMobileView('sessions')}>Recent sessions</button>
        </div>

        <section className="stats-sessions" aria-labelledby="stats-sessions-title">
            <h3 id="stats-sessions-title">Recent sessions</h3>
            {stats.sessions.length === 0 ? <p className="stats-sessions-empty">No sessions in this period.</p> : <div className="stats-table-scroll">
                <table>
                    <thead><tr><th scope="col">Date</th><th scope="col">Top set</th><th scope="col">Sets</th><th scope="col">{load ? 'Volume' : timed ? 'Time' : 'Reps'}</th></tr></thead>
                    <tbody>{[...stats.sessions].reverse().map(session => <tr key={session.id}>
                        <td>{formatDate(session.date)}</td>
                        <td>{formatSet(session.topSet)}</td>
                        <td>{session.sets}</td>
                        <td>{load ? session.volume === null ? '—' : formatKg(Math.round(session.volume), 0) : timed && session.seconds ? seconds(session.seconds) : reps(session.reps)}</td>
                    </tr>)}</tbody>
                </table>
            </div>}
        </section>
    </div>;
}

function ExerciseList({ exercises, selectedKey, onSelect }: { exercises: ExerciseSummary[]; selectedKey: string; onSelect: (key: string) => void }) {
    const [query, setQuery] = useState('');
    const search = query.trim().toLowerCase();
    const matches = exercises.filter(exercise => exercise.name.toLowerCase().includes(search));
    return <div className="stats-exercise-list">
        <label className="stats-search">
            <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"><circle cx="11" cy="11" r="6.5" /><path d="m20 20-4.4-4.4" /></svg>
            <input type="search" placeholder="Find an exercise" aria-label="Find an exercise" value={query} onChange={event => setQuery(event.target.value)} />
        </label>
        {matches.length ? <ul>{matches.map(exercise => <li key={exercise.key}>
            <button type="button" className={exercise.key === selectedKey ? 'active' : ''} aria-current={exercise.key === selectedKey ? 'true' : undefined} onClick={() => onSelect(exercise.key)}>{exercise.name}</button>
        </li>)}</ul> : <p className="stats-list-empty">No exercises match “{query.trim()}”.</p>}
    </div>;
}

/** Phones choose the exercise in a bottom sheet instead of the desktop column. */
function ExercisePicker({ exercises, selectedKey, onSelect, close }: { exercises: ExerciseSummary[]; selectedKey: string; onSelect: (key: string) => void; close: () => void }) {
    const sheet = useRef<HTMLDivElement>(null);
    const [closing, setClosing] = useState(false);
    const timer = useRef<number | undefined>(undefined);
    useEffect(() => () => window.clearTimeout(timer.current), []);
    // Slide the sheet down before it unmounts, unless reduced motion is requested.
    const dismiss = () => {
        if (closing) return;
        if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) { close(); return; }
        setClosing(true);
        timer.current = window.setTimeout(close, 150);
    };
    useBackAction(!closing, dismiss);
    useModalFocus(sheet, true, dismiss);
    return <div className={`stats-sheet-wrap ${closing ? 'closing' : ''}`}>
        <button type="button" className="stats-sheet-backdrop" aria-label="Close exercise picker" tabIndex={-1} onClick={dismiss} />
        <div ref={sheet} tabIndex={-1} className="stats-sheet" role="dialog" aria-modal="true" aria-labelledby="stats-sheet-title">
            <div className="stats-sheet-head"><h2 id="stats-sheet-title">Choose exercise</h2><button type="button" aria-label="Close" onClick={dismiss}>×</button></div>
            <ExerciseList exercises={exercises} selectedKey={selectedKey} onSelect={key => { onSelect(key); dismiss(); }} />
        </div>
    </div>;
}
