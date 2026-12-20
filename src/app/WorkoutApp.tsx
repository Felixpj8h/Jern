import { activateAccount, accountKey, sessionGeneration, sessionIsCurrent } from '../features/auth/auth';
import { useApplicationTheme } from '../shared/lib/theme';
import { useBackAction } from '../shared/lib/backNavigation';
import type { UserProfile } from '../features/auth/profile';
import { useState, useRef, useCallback, useEffect, useLayoutEffect } from 'react';
import type { Item } from '../features/exercises/types';
import type { Workout } from '../features/workout/types';
import { withBodyWeight } from '../features/workout/calisthenics';
import { storedWorkout, ACTIVE_WORKOUT_KEY, optimisticWorkoutFromRoutine, workoutSessionKey, workoutWriterId } from '../features/workout/session';
import type { Page } from './types';
import type { Dash, SavedWeight } from '../features/dashboard/types';
import type { RoutineGroup, Routine } from '../features/routines/types';
import type { CalendarMonth } from '../features/calendar/types';
import { withOptimisticWeights, withSavedWeight } from '../features/dashboard/bodyweight/weights';
import { api } from '../shared/api/client';
import { useCoachController } from '../features/coach/useCoachController';
import { today } from '../shared/lib/format';
import { SavingIndicator } from '../shared/ui/SavingIndicator';
import { Sidebar } from './Sidebar';
import { MobileNavigation } from './MobileNavigation';
import { Dashboard } from '../features/dashboard/Dashboard';
import { Coach } from '../features/coach/Coach';
import { Routines } from '../features/routines/Routines';
import { hasWorkoutLink } from '../features/routines/sharing';
import { Calendar } from '../features/calendar/Calendar';
import { WorkoutLogger } from '../features/workout/WorkoutLogger';
import { Health } from '../features/health/Health';
import { History } from '../features/history/History';
import { ExerciseStats } from '../features/stats/ExerciseStats';
import { Settings } from '../features/settings/Settings';
import { useAccountSettings } from '../features/settings/useAccountSettings';

const RESUME_REFRESH_AFTER_MS = 5 * 60 * 1000;

export function WorkoutApp({ user }: { user: UserProfile }) {
    const [initialWorkout] = useState<Workout | null>(() => { activateAccount(user.email); return storedWorkout(); });
    const [draftCheck, setDraftCheck] = useState<'checking' | 'failed' | 'ready'>(initialWorkout ? 'checking' : 'ready');
    const draftToVerify = useRef(initialWorkout);
    const generation = useRef(sessionGeneration());
    const acknowledgedRevisions = useRef(new Map<string, number>());
    const recordWorkoutRevision = useCallback((key: string, revision: number, source?: 'reload') => {
        if (!sessionIsCurrent(generation.current)) return;
        const previous = acknowledgedRevisions.current.get(key) ?? 0;
        acknowledgedRevisions.current.set(key, source === 'reload' ? revision : Math.max(revision, previous));
    }, []);
    const [page, setPage] = useState<Page>(() => window.location.hash === '#health' ? 'health' : hasWorkoutLink() ? 'routines' : initialWorkout ? 'workout' : 'dashboard'), [dash, setDash] = useState<Dash | null>(null), [folders, setFolders] = useState<RoutineGroup[]>([]), [history, setHistory] = useState<Workout[]>([]), [historyLoaded, setHistoryLoaded] = useState(false), [active, setActive] = useState<Workout[]>([]), [calendarMonths, setCalendarMonths] = useState<Record<string, CalendarMonth>>({}), [loadErrors, setLoadErrors] = useState<Partial<Record<'dashboard' | 'folders' | 'history' | 'active' | 'calendar', string>>>({}), [workout, setWorkout] = useState<Workout | null>(null), [editing, setEditing] = useState(false);
    const [workoutStats, setWorkoutStats] = useState<Item | null>(null);
    const statsReturnPosition = useRef<{ trigger: HTMLButtonElement; scrollTop: number } | null>(null);
    const navigateTo = useCallback((next: Page) => {
        statsReturnPosition.current = null;
        setWorkoutStats(null);
        setPage(next);
    }, []);
    const returnToWorkout = () => { setWorkoutStats(null); setPage('workout'); };
    useLayoutEffect(() => {
        const position = statsReturnPosition.current;
        if (!position) return;
        const scroller = document.scrollingElement ?? document.documentElement;
        if (page === 'stats' && workoutStats) scroller.scrollTop = 0;
        else if (page === 'workout') {
            statsReturnPosition.current = null;
            scroller.scrollTop = position.scrollTop;
            position.trigger.focus({ preventScroll: true });
        }
    }, [page, workoutStats]);
    const theme = useApplicationTheme();
    useEffect(() => {
        const openLink = () => { if (window.location.hash === '#health') navigateTo('health'); else if (hasWorkoutLink()) navigateTo('routines'); };
        window.addEventListener('hashchange', openLink);
        return () => window.removeEventListener('hashchange', openLink);
    }, [navigateTo]);
    const optimisticWeights = useRef(new Map<string, number>());
    const pendingWorkoutStart = useRef<Promise<Workout> | null>(null);
    const [startError, setStartError] = useState('');
    const dashboardRequest = useRef(0);
    const closedWorkouts = useRef(new Set<string>());
    const calendarMonthsRef = useRef<Record<string, CalendarMonth>>({});
    const setLoadError = (key: keyof typeof loadErrors, failed: boolean) => setLoadErrors(current => {
        const next = { ...current };
        const labels = { dashboard: 'your dashboard', folders: 'your routines', history: 'your workout history', active: 'your active workouts', calendar: 'your calendar' };
        if (failed) next[key] = `Could not load ${labels[key]}.`;
        else delete next[key];
        return next;
    });
    const loadDashboard = async () => {
        const request = ++dashboardRequest.current;
        try {
            const result = await api<Dash>('/dashboard');
            if (request !== dashboardRequest.current) return;
            setDash(withOptimisticWeights(result, optimisticWeights.current));
            setLoadError('dashboard', false);
        } catch { if (request === dashboardRequest.current) setLoadError('dashboard', true); }
    };
    const loadFolders = async () => { try { setFolders(await api<RoutineGroup[]>('/folders?include_unfiled=true')); setLoadError('folders', false); } catch { setLoadError('folders', true); } };
    const loadHistory = async () => { try { setHistory(await api<Workout[]>('/workouts')); setHistoryLoaded(true); setLoadError('history', false); } catch { setHistoryLoaded(true); setLoadError('history', true); } };
    const openWorkoutStats = (exercise: Item, trigger: HTMLButtonElement) => {
        statsReturnPosition.current = { trigger, scrollTop: (document.scrollingElement ?? document.documentElement).scrollTop };
        setWorkoutStats(exercise);
        setPage('stats');
        if (loadErrors.history) void loadHistory();
    };
    const loadActive = async () => {
        try {
            const items = (await api<Workout[]>('/workouts/active')).filter(item => !closedWorkouts.current.has(workoutSessionKey(item)));
            if (!sessionIsCurrent(generation.current)) return;
            setActive(items);
            setLoadError('active', false);
            const cached = draftToVerify.current;
            if (!cached) return;
            draftToVerify.current = null;
            const verified = items.find(item => item.id === cached.id);
            const cachedKey = workoutSessionKey(cached);
            if (verified) {
                let restored = verified;
                if (workoutSessionKey(verified) === cachedKey) {
                    // Before the first save, repair a revision inherited from a cancelled workout.
                    // Keep the cached edits when the start times identify the same draft.
                    if (cached.started_at && verified.revision === 1 && cached.revision !== 1) restored = { ...cached, revision: verified.revision };
                    else if (cached.revision) restored = cached;
                }
                setWorkout(current => current ?? restored);
            } else {
                const stored = storedWorkout();
                if (stored && workoutSessionKey(stored) === cachedKey) localStorage.removeItem(accountKey(ACTIVE_WORKOUT_KEY));
            }
            setDraftCheck('ready');
        } catch {
            setLoadError('active', true);
            if (draftToVerify.current) setDraftCheck('failed');
        }
    };
    const loadCalendar = useCallback(async (year: number, month: number, force = false) => { const key = `${year}-${String(month).padStart(2, '0')}`; if (!force && calendarMonthsRef.current[key]) return calendarMonthsRef.current[key]; try { const result = await api<CalendarMonth>(`/calendar?year=${year}&month=${month}`); calendarMonthsRef.current = { ...calendarMonthsRef.current, [key]: result }; setCalendarMonths(calendarMonthsRef.current); setLoadErrors(current => { const next = { ...current }; delete next.calendar; return next; }); return result; } catch { setLoadErrors(current => ({ ...current, calendar: 'Could not load calendar' })); return undefined; } }, []);

    const [dashboardPage, setDashboardPage] = useState(0);
    const retryOfflineLoads = () => {
        if (loadErrors.dashboard) void loadDashboard();
        if (draftCheck === 'failed' || loadErrors.active) void loadActive();
    };
    useEffect(() => {
        window.addEventListener('online', retryOfflineLoads);
        return () => window.removeEventListener('online', retryOfflineLoads);
    });
    useEffect(() => {
        if (page === 'dashboard' && loadErrors.dashboard) void loadDashboard();
    }, [page]);
    useBackAction(page !== 'dashboard' || dashboardPage !== 0, () => {
        if (workoutStats) { returnToWorkout(); return; }
        setDashboardPage(0);
        navigateTo('dashboard');
    }, 'page');
    const accountSettings = useAccountSettings(page === 'settings' || page === 'dashboard');
    const coach = useCoachController(async operation => {
        if (operation === 'update_weekly_plan' || operation === 'create_training_program') {
            calendarMonthsRef.current = {};
            setCalendarMonths({});
            const date = new Date(); await loadCalendar(date.getFullYear(), date.getMonth() + 1, true);
            if (operation === 'create_training_program') await loadFolders();
        } else await loadFolders();
    });
    const now = new Date(), currentCalendarKey = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
    const refreshRoutines = async () => {
        calendarMonthsRef.current = {};
        setCalendarMonths({});
        await Promise.all([loadFolders(), loadCalendar(now.getFullYear(), now.getMonth() + 1)]);
    };
    const refreshWorkoutData = async (date: string, previousDate = date) => {
        const months = new Set([date.slice(0, 7), previousDate.slice(0, 7)]);
        await Promise.allSettled([
            loadDashboard(), loadHistory(), loadActive(),
            ...Array.from(months, key => loadCalendar(Number(key.slice(0, 4)), Number(key.slice(5)), true)),
        ]);
    };
    useEffect(() => { const initialDate = new Date(); void loadDashboard(); void loadFolders(); void loadHistory(); void loadActive(); void loadCalendar(initialDate.getFullYear(), initialDate.getMonth() + 1); }, [loadCalendar]);
    // A Home Screen app resumes where it left off instead of reloading. After a
    // longer break, fetch the overview data again so today's week and stats are current.
    useEffect(() => {
        let hiddenAt = 0;
        const refreshAfterBreak = () => {
            if (document.visibilityState === 'hidden') { hiddenAt = Date.now(); return; }
            if (!hiddenAt || Date.now() - hiddenAt < RESUME_REFRESH_AFTER_MS) return;
            hiddenAt = 0;
            const date = new Date();
            void loadDashboard(); void loadFolders(); void loadHistory(); void loadActive(); void loadCalendar(date.getFullYear(), date.getMonth() + 1, true);
        };
        document.addEventListener('visibilitychange', refreshAfterBreak);
        return () => document.removeEventListener('visibilitychange', refreshAfterBreak);
    }, [loadCalendar]);
    useEffect(() => {
        if (!sessionIsCurrent(generation.current) || !workout?.id || workout.completed || editing) return;
        const revision = Math.max(workout.revision ?? 0, acknowledgedRevisions.current.get(workoutSessionKey(workout)) ?? 0) || undefined;
        localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify({ ...workout, revision }));
    }, [workout, editing]);
    const checkedInitialWorkout = useRef(false);
    useEffect(() => {
        if (!historyLoaded || checkedInitialWorkout.current) return;
        checkedInitialWorkout.current = true;
        if (!initialWorkout?.id) return;
        const key = workoutSessionKey(initialWorkout);
        if (!history.some(item => item.completed && workoutSessionKey(item) === key)) return;
        closedWorkouts.current.add(key);
        const cached = storedWorkout();
        if (cached && workoutSessionKey(cached) === key) localStorage.removeItem(accountKey(ACTIVE_WORKOUT_KEY));
        setWorkout(current => current && workoutSessionKey(current) === key && !current.completed ? null : current);
    }, [historyLoaded, history, initialWorkout]);
    const startDraft = async (create: () => Promise<Workout>, provisional: Workout) => {
        if (pendingWorkoutStart.current || draftToVerify.current) {
            setStartError(draftToVerify.current ? 'Verify your saved workout before starting another.' : 'A workout is already starting.');
            return;
        }
        setStartError('');
        const startedAt = provisional.started_at;
        const isProvisional = (entry: Workout | null) => Boolean(entry && !entry.id && entry.started_at === startedAt);
        const reading = dash?.weight_series.findLast(entry => entry.recorded_on <= provisional.performed_on);
        setWorkout(withBodyWeight(provisional, reading?.weight));
        setEditing(false);
        setPage('workout');
        const request = create();
        pendingWorkoutStart.current = request;
        try {
            const draft = await request;
            if (!sessionIsCurrent(generation.current)) return;
            if (!draft.id) throw Error('The server did not confirm the workout start.');
            const key = workoutSessionKey(draft);
            acknowledgedRevisions.current.delete(key);
            closedWorkouts.current.delete(key);
            setStartError('');
            setActive(current => [draft, ...current.filter(entry => entry.id !== draft.id)]);
            setWorkout(current => isProvisional(current) && current ? withBodyWeight({
                ...current, id: draft.id, routine_id: draft.routine_id, revision: draft.revision, started_at: draft.started_at,
            }, draft.body_weight) : current);
        } catch (error) {
            if (!sessionIsCurrent(generation.current)) return;
            setWorkout(current => isProvisional(current) ? null : current);
            setStartError(error instanceof TypeError ? 'Could not start the workout. Check your connection and try again.' : `Could not start the workout. ${(error as Error).message}`);
        } finally {
            if (pendingWorkoutStart.current === request) pendingWorkoutStart.current = null;
        }
    };
    const start = (routine: Routine) => startDraft(
        () => api<Workout>(`/routines/${routine.id}/start${routine.scheduled_on ? `?day=${routine.scheduled_on}` : ''}`, { method: 'POST' }),
        optimisticWorkoutFromRoutine(routine),
    );
    const startEmpty = () => {
        const entry: Workout = { name: 'Workout', performed_on: today(), started_at: new Date().toISOString(), exercises: [] };
        return startDraft(() => api<Workout>('/workouts/draft', { method: 'POST', body: JSON.stringify(entry) }), entry);
    };
    const resumableWorkout = workout && !workout.completed && !editing ? workout : active.find(entry => !entry.completed);
    const resumeWorkout = (entry: Workout) => {
        const cached = storedWorkout();
        setWorkout(cached && workoutSessionKey(cached) === workoutSessionKey(entry) ? cached : entry);
        setEditing(false);
        setPage('workout');
    };
    const logFromDashboard = () => {
        setStartError('');
        if (workoutStats) { returnToWorkout(); return; }
        if (resumableWorkout) { resumeWorkout(resumableWorkout); return; }
        setWorkout(null);
        setEditing(false);
        setPage('workout');
    };
    const pauseWorkout = async (entry: Workout) => {
        const started = entry.id ? null : await pendingWorkoutStart.current;
        const persisted = started ? withBodyWeight({ ...entry, id: started.id, revision: started.revision, started_at: started.started_at }, started.body_weight) : entry;
        if (!persisted.id) throw new Error('The session has not started yet');
        localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify(persisted));
        const saved = await api<Workout>(`/workouts/${persisted.id}`, { method: 'PATCH', body: JSON.stringify({ ...persisted, writer_id: workoutWriterId() }) });
        persisted.revision = saved?.revision ?? persisted.revision;
        localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify(persisted));
        setActive(current => [persisted, ...current.filter(item => item.id !== persisted.id)]);
        setWorkout(persisted);
        setEditing(false);
        setPage('dashboard');
    };
    const finish = async (entry: Workout) => {
        const wasEditing = editing;
        const started = entry.id ? null : await pendingWorkoutStart.current;
        const persistedEntry = started ? withBodyWeight({ ...entry, id: started.id, revision: started.revision, started_at: started.started_at }, started.body_weight) : entry;
        if (!persistedEntry.id) throw new Error('The session has not started yet');
        await api(`/workouts/${persistedEntry.id}`, { method: wasEditing ? 'PATCH' : 'PUT', body: JSON.stringify({ ...persistedEntry, tracks_set_completion: !wasEditing || persistedEntry.tracks_set_completion, writer_id: workoutWriterId(), intent: wasEditing ? "edit" : "draft" }) });
        closedWorkouts.current.add(workoutSessionKey(persistedEntry));
        setActive(current => current.filter(item => item.id !== persistedEntry.id));
        if (!wasEditing) localStorage.removeItem(accountKey(ACTIVE_WORKOUT_KEY));
        setWorkout(null);
        setEditing(false);
        setPage(wasEditing ? 'history' : 'dashboard');
        await refreshWorkoutData(persistedEntry.performed_on);
    };
    const cancelWorkout = async (entry: Workout) => {
        if (!window.confirm(`Cancel “${entry.name}”? All progress in this workout will be permanently deleted.`)) return;
        const started = entry.id ? null : await pendingWorkoutStart.current;
        const persisted = started ? { ...entry, id: started.id, started_at: started.started_at } : entry;
        if (!persisted.id) throw new Error('The session has not started yet');
        await api(`/workouts/${persisted.id}`, { method: 'DELETE' });
        closedWorkouts.current.add(workoutSessionKey(persisted));
        localStorage.removeItem(accountKey(ACTIVE_WORKOUT_KEY));
        localStorage.removeItem(accountKey(`workout-position:${persisted.id}`));
        setActive(current => current.filter(item => item.id !== persisted.id));
        setWorkout(null);
        setEditing(false);
        setPage('dashboard');
        await refreshWorkoutData(persisted.performed_on);
    };
    const repeatWorkout = async (previous: Workout) => {
        const matchingRoutine = folders.flatMap(folder => folder.routines).find(item => item.id === previous.routine_id);
        if (matchingRoutine) { await start(matchingRoutine); return; }
        const copy: Workout = {
            name: previous.name, performed_on: today(), started_at: new Date().toISOString(),
            exercises: previous.exercises.map(exercise => ({ ...exercise, tracking: exercise.tracking ?? exercise.repeat_tracking, sets: (exercise.sets ?? []).map(set => ({ ...set, completed: false })) })),
        };
        await startDraft(() => api<Workout>('/workouts/draft', { method: 'POST', body: JSON.stringify(copy) }), copy);
    };
    const pageError = page === 'coach' || page === 'health' || page === 'settings' ? undefined : page === 'dashboard' ? loadErrors.dashboard : page === 'routines' ? loadErrors.folders : page === 'history' || page === 'stats' ? loadErrors.history : page === 'calendar' ? loadErrors.calendar : loadErrors.active || loadErrors.folders;
    return <div className={`app ${theme.dark ? 'dark' : ''}`}><SavingIndicator/>
        <Sidebar page={page} setPage={navigateTo} dark={theme.dark} setDark={theme.selectDefaultMode} coachActive={Object.values(coach.streaming).some(Boolean)} user={user} hasActiveSession={page !== 'workout' && Boolean(resumableWorkout)} logWorkout={logFromDashboard}/>
        <main className="workspace">{(startError || pageError) && <div className="error" role="alert">{startError || pageError} {page === 'dashboard' && loadErrors.dashboard && <button onClick={() => void loadDashboard()}>Retry dashboard</button>}{page === 'stats' && loadErrors.history && <button onClick={() => void loadHistory()}>Retry history</button>}</div>}
        {page === 'dashboard' && <Dashboard dash={dash} history={history} historyLoaded={historyLoaded} calendar={calendarMonths[currentCalendarKey]} firstName={user.firstName} profilePicture={user.picture} log={() => void logFromDashboard()} openCalendar={() => setPage('calendar')} openHealth={() => setPage('health')} targetPage={dashboardPage} onPageChange={setDashboardPage} weightGoal={accountSettings.weightGoal} targetWeight={accountSettings.targetWeight} saveWeight={async (weight, recordedOn) => {
        const date = recordedOn ?? today();
        if (optimisticWeights.current.has(date)) throw Error('This weigh-in is already saving.');
        const previousWeight = dash?.weight_series.find(entry => entry.recorded_on === date)?.weight;
        optimisticWeights.current.set(date, weight);
        setDash(current => withSavedWeight(current, { recorded_on: date, weight }));
        try {
            const saved = await api<SavedWeight>('/bodyweight', { method: 'POST', body: JSON.stringify({ recorded_on: date, weight }) });
            optimisticWeights.current.delete(date);
            setDash(current => withSavedWeight(current, saved));
            void loadDashboard();
        } catch (error) {
            if (optimisticWeights.current.get(date) === weight) {
                optimisticWeights.current.delete(date);
                setDash(current => previousWeight === undefined
                    ? current && { ...current, weight_series: current.weight_series.filter(entry => entry.recorded_on !== date), latest_weight: current.weight_series.filter(entry => entry.recorded_on !== date).at(-1) ?? null }
                    : withSavedWeight(current, { recorded_on: date, weight: previousWeight }));
            }
            throw error;
        }
    }}/>}
        {page === 'health' && <Health askCoach={async prompt => { const id = await coach.create(); setPage('coach'); await coach.send(prompt, id); }}/>}
        {page === 'coach' && <Coach coach={coach} folders={folders} plan={calendarMonths[currentCalendarKey]?.plan ?? null}/>}
        {page === 'routines' && <Routines folders={folders} refresh={refreshRoutines} start={start} note={() => undefined}/>}
        {page === 'calendar' && <Calendar folders={folders} history={history} months={calendarMonths} loadMonth={loadCalendar} onWorkoutSaved={refreshWorkoutData} start={start} repeatWorkout={repeatWorkout}/>}
        {page === 'workout' && draftCheck !== 'ready' && <p role="status">{draftCheck === 'checking' ? 'Verifying your saved workout…' : 'Could not verify your saved workout. Your local changes are still here.'} {draftCheck === 'failed' && <button onClick={() => { setDraftCheck('checking'); void loadActive(); }}>Retry verification</button>}</p>}
        {(page === 'workout' || (workoutStats && workout)) && draftCheck === 'ready' && <WorkoutLogger acknowledgedRevision={workout?.id ? acknowledgedRevisions.current.get(workoutSessionKey(workout)) : undefined} onRevision={recordWorkoutRevision} workout={workout} folders={folders} active={active} start={start} startAdHoc={startEmpty} setWorkout={setWorkout} editing={editing} finish={finish} saveEdit={finish} cancel={cancelWorkout} pause={pauseWorkout} showingProgress={page === 'stats'} onViewProgress={openWorkoutStats}/>}
        {page === 'settings' && <Settings settings={accountSettings} theme={theme}/>}
        {page === 'stats' && <ExerciseStats key={workoutStats ? 'workout' : 'stats'} history={history} historyLoaded={historyLoaded} initialExercise={workoutStats ?? undefined} onBackToWorkout={workoutStats ? returnToWorkout : undefined}/>}
        {page === 'history' && <History data={history} edit={entry => { setEditing(Boolean(entry.completed)); setWorkout(entry); setPage('workout'); }} refresh={loadHistory} note={() => undefined} repeat={repeatWorkout}/>}
        </main>
        <MobileNavigation page={page} setPage={navigateTo} dashboardPage={dashboardPage} setDashboardPage={setDashboardPage} dark={theme.dark} setDark={theme.selectDefaultMode} logWorkout={() => void logFromDashboard()} hasActiveSession={page !== 'workout' && Boolean(resumableWorkout)}/>
    </div>;
}
