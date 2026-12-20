import { bodyweightSet } from './calisthenics';
import type { Workout } from './types';
import type { RoutineGroup, Routine } from '../routines/types';
import { useState, useRef, useEffect, useCallback } from 'react';
import type { Exercise, ExerciseProgress, Item } from '../exercises/types';
import { api, API } from '../../shared/api/client';
import { ACTIVE_WORKOUT_KEY, isSameExercise, lastSubstituteFor, rememberSubstituteFor, withCleanMuscleLabels, workoutSessionKey, workoutWriterId } from './session';
import { WorkoutSessionView } from './WorkoutSessionView';
import { authHeaders, accountKey, sessionGeneration, sessionIsCurrent } from '../auth/auth';
import { routineMuscles } from '../routines/routineMuscles';
import { PageHeader } from '../../shared/ui/PageHeader';
import { moveItem } from '../../shared/lib/moveItem';
import { useWorkoutPreferences } from './workoutPreferences';
import { lastSessionSets, prefillFromLastSession } from './setPrefill';
import { playRestAlert, primeRestAlert } from './restAlert';
import { historyFor } from './personalRecords';

// A rest that ended while the app was in the background is not announced late.
const LATE_REST_ALERT_MS = 5000;

// fetch rejects with a TypeError only when the request never got a response.
const isNetworkError = (error: unknown) => error instanceof TypeError;

function readRestDeadline(key: string | null) {
    try {
        const end = key ? Number(localStorage.getItem(key)) : 0;
        return end > Date.now() ? end : null;
    } catch { return null; }
}

function storeRestDeadline(key: string | null, end: number | null) {
    if (!key) return;
    try {
        if (end) localStorage.setItem(key, String(end));
        else localStorage.removeItem(key);
    } catch { /* The in-memory timer still works. */ }
}

export function WorkoutLogger({ workout, folders, active, start, startAdHoc, setWorkout, editing, finish, saveEdit, cancel, pause, onRevision, acknowledgedRevision, showingProgress, onViewProgress }: {
    acknowledgedRevision?: number; onRevision?: (key: string, revision: number, source?: 'reload') => void;
    workout: Workout | null; folders: RoutineGroup[]; active: Workout[]; start: (r: Routine) => void; startAdHoc: () => Promise<void>;
    setWorkout: (x: Workout) => void; editing: boolean; finish: (x: Workout) => Promise<void>; saveEdit: (x: Workout) => Promise<void>;
    cancel?: (x: Workout) => Promise<void>; pause?: (x: Workout) => Promise<void>;
    showingProgress?: boolean; onViewProgress?: (exercise: Item, trigger: HTMLButtonElement) => void;
}) {
    const generation = useRef(sessionGeneration());
    const workoutKey = workout?.id ? workoutSessionKey(workout) : undefined;
    const revision = useRef(Math.max(workout?.revision ?? 0, acknowledgedRevision ?? 0) || undefined);
    const revisionWorkoutKey = useRef(workoutKey);
    useEffect(() => {
        const known = Math.max(workout?.revision ?? 0, acknowledgedRevision ?? 0);
        // A remounted editor can receive an older workout object after our own
        // successful save. Retain only revisions acknowledged for this workout.
        revision.current = Math.max(known, revisionWorkoutKey.current === workoutKey ? revision.current ?? 0 : 0) || undefined;
        revisionWorkoutKey.current = workoutKey;
    }, [workoutKey, workout?.revision, acknowledgedRevision]);
    const restKey = !editing && workout?.id ? accountKey(`workout-rest:${workout.id}:${workout.started_at ?? workout.performed_on}`) : null;
    const previousRestKey = useRef(restKey);
    const [q, setQ] = useState(''), [results, setResults] = useState<Exercise[]>([]), [open, setOpen] = useState(0), [progressByExercise, setProgressByExercise] = useState<Record<number, ExerciseProgress>>({}), [restUntil, updateRestUntil] = useState(() => readRestDeadline(restKey)), [now, setNow] = useState(Date.now), [extraExerciseOpen, setExtraExerciseOpen] = useState(false);
    const [substituteIndex, setSubstituteIndex] = useState<number | null>(null);
    const [recentSubstitute, setRecentSubstitute] = useState<Exercise | null>(null);
    const [supersetSource, setSupersetSource] = useState<number | null>(null);
    const [pausing, setPausing] = useState(false);
    const [pauseError, setPauseError] = useState('');
    const [selectedFolderId, setSelectedFolderId] = useState<number | null>();
    const [searchLoading, setSearchLoading] = useState(false);
    const [searchError, setSearchError] = useState('');
    const closeSearch = useCallback(() => { setSubstituteIndex(null); setSupersetSource(null); setQ(''); setResults([]); setExtraExerciseOpen(false); }, []);
    const latestWorkout = useRef(workout);
    const initialEdit = useRef(editing ? workout : null);
    const editKey = useRef(workoutKey);
    const preferences = useWorkoutPreferences();
    const preferencesRef = useRef(preferences);
    const setWorkoutRef = useRef(setWorkout);
    const editingRef = useRef(editing);
    useEffect(() => { preferencesRef.current = preferences; setWorkoutRef.current = setWorkout; editingRef.current = editing; });
    // Exercises already given last session's weights, by workout and exercise ID.
    const prefilledExercises = useRef(new Set<string>());
    // The sets each prefill produced. While an exercise still has them unchanged, nothing was logged.
    const prefilledSets = useRef(new Map<string, Workout['exercises'][number]['sets']>());
    const setRestUntil = (end: number | null) => {
        // Count down from now, not from the last tick of an earlier timer.
        if (end) setNow(Date.now());
        updateRestUntil(end);
        storeRestDeadline(restKey, end);
    };
    const save = useCallback(async (entry: Workout) => {
        if (!sessionIsCurrent(generation.current)) return;
        const key = workoutSessionKey(entry);
        const result = await api<Workout>(`/workouts/${entry.id}`, { method: 'PATCH', body: JSON.stringify({ ...entry, revision: revisionWorkoutKey.current === key ? revision.current : entry.revision, writer_id: workoutWriterId(), intent: editing ? 'edit' : 'draft' }) });
        if (result?.revision && sessionIsCurrent(generation.current)) {
            if (revisionWorkoutKey.current === key) revision.current = result.revision;
            onRevision?.(key, result.revision);
            const current = latestWorkout.current;
            if (!editing && current && workoutSessionKey(current) === key) localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify({ ...current, revision: result.revision }));
        }
    }, [editing, onRevision]);
    const pendingEdit = useRef<Workout | null>(null);
    const endingSession = useRef(false);
    const pendingSave = useRef<Promise<unknown> | null>(null);
    const [saveError, setSaveError] = useState('');
    const [reloading, setReloading] = useState(false);
    // The server copy loaded by "Reload saved workout" is already saved.
    const reloadedWorkout = useRef<Workout | null>(null);
    // Android often cuts the network for a backgrounded app, so a save sent
    // while hidden can fail with "Failed to fetch". Retry it on return.
    const retryOnResume = useRef(false);
    useEffect(() => { latestWorkout.current = workout; }, [workout]);
    useEffect(() => {
        if (previousRestKey.current === restKey) return;
        const promoted = previousRestKey.current === null && restKey !== null;
        previousRestKey.current = restKey;
        const existing = readRestDeadline(restKey);
        const end = existing ?? (promoted && restUntil && restUntil > Date.now() ? restUntil : null);
        updateRestUntil(end);
        if (end && !existing) storeRestDeadline(restKey, end);
    }, [restKey, restUntil]);
    useEffect(() => {
        if (!restUntil) return;
        const timer = setInterval(() => {
            const currentTime = Date.now();
            setNow(currentTime);
            if (currentTime >= restUntil) {
                clearInterval(timer);
                updateRestUntil(null);
                storeRestDeadline(restKey, null);
                if (preferencesRef.current.restAlert && currentTime - restUntil < LATE_REST_ALERT_MS) playRestAlert();
            }
        }, 250);
        // A timer restored after a reload has no audio yet. Any tap before it ends enables the beep.
        const prime = () => { if (preferencesRef.current.restAlert) primeRestAlert(); };
        document.addEventListener('pointerup', prime, { passive: true });
        document.addEventListener('keydown', prime);
        return () => { clearInterval(timer); document.removeEventListener('pointerup', prime); document.removeEventListener('keydown', prime); };
    }, [restKey, restUntil]);
    const replaced = substituteIndex === null ? undefined : workout?.exercises[substituteIndex];
    // A substitute search ranks exercises for the replaced exercise's muscle first.
    const replacedId = replaced?.exercise_id ?? replaced?.cached_exercise_id;
    useEffect(() => {
        const controller = new AbortController();
        if (q.trim().length < 2) { setResults([]); setSearchLoading(false); return; }
        setSearchLoading(true); setSearchError('');
        const timer = setTimeout(() => {
            const related = replacedId ? `&related_to=${replacedId}` : '';
            void api<Exercise[]>(`/exercises?q=${encodeURIComponent(q.trim())}${related}`, { signal: controller.signal })
                .then(data => { if (!controller.signal.aborted) setResults(data); })
                .catch(() => { if (!controller.signal.aborted) { setResults([]); setSearchError('Could not search exercises. Please try again.'); } })
                .finally(() => { if (!controller.signal.aborted) setSearchLoading(false); });
        }, 250);
        return () => { clearTimeout(timer); controller.abort(); };
    }, [q, replacedId]);
    const positionKey = workout ? accountKey(`workout-position:${workout.id ?? workout.started_at ?? workout.performed_on + workout.name}`) : null;
    const wasProvisional = useRef(false);
    const restoringPosition = useRef(false);
    const positionRef = useRef({ index: 0, scroll: 0, identity: '' });
    const exerciseIdentity = (item: Workout['exercises'][number] | undefined) => item ? `${item.exercise_id ?? item.cached_exercise_id ?? ''}:${item.name}` : '';
    useEffect(() => {
        const confirmedStart = wasProvisional.current && Boolean(workout?.id);
        wasProvisional.current = Boolean(workout && !workout.id);
        if (!positionKey) return;
        let saved = { index: 0, scroll: 0, identity: '' };
        if (confirmedStart) {
            // The same draft now has a server ID. Carry its current position to the new storage key.
            saved = { ...positionRef.current };
        } else {
            try { const data = JSON.parse(localStorage.getItem(positionKey) ?? 'null'); if (data && Number.isFinite(data.index) && Number.isFinite(data.scroll)) saved = data; } catch { /* Storage is optional. */ }
            const matching = workout?.exercises.findIndex(item => exerciseIdentity(item) === saved.identity) ?? -1;
            saved.index = matching >= 0 ? matching : Math.max(0, Math.min(saved.index, (workout?.exercises.length ?? 1) - 1));
        }
        restoringPosition.current = true;
        positionRef.current = saved;
        setOpen(saved.index);
        const frame = confirmedStart ? null : requestAnimationFrame(() => window.scrollTo?.({ top: saved.scroll, behavior: 'instant' }));
        const persist = () => { if (!sessionIsCurrent(generation.current)) return; try { localStorage.setItem(positionKey, JSON.stringify(positionRef.current)); } catch { /* Keep logging if storage is unavailable. */ } };
        const scroll = () => { positionRef.current.scroll = window.scrollY; persist(); };
        if (confirmedStart) persist();
        window.addEventListener('scroll', scroll, { passive: true });
        window.addEventListener('pagehide', persist);
        return () => { if (frame !== null) cancelAnimationFrame(frame); persist(); window.removeEventListener('scroll', scroll); window.removeEventListener('pagehide', persist); };
    // Restore only when changing workouts; ordinary edits must retain the viewport.
    }, [positionKey]);
    const boundedIndex = workout?.exercises.length ? Math.max(0, Math.min(open, workout.exercises.length - 1)) : 0;
    const retainedIndex = workout?.exercises.findIndex(item => exerciseIdentity(item) === positionRef.current.identity) ?? -1;
    const selectedIndex = open === positionRef.current.index && retainedIndex >= 0 && exerciseIdentity(workout?.exercises[boundedIndex]) !== positionRef.current.identity ? retainedIndex : boundedIndex;
    const selectExercise = (index: number, exercises = workout?.exercises) => {
        const clamped = Math.max(0, Math.min(index, (exercises?.length ?? 1) - 1));
        setOpen(clamped);
        positionRef.current = { ...positionRef.current, index: clamped, identity: exerciseIdentity(exercises?.[clamped]) };
        if (positionKey) try { localStorage.setItem(positionKey, JSON.stringify(positionRef.current)); } catch { /* Storage is optional. */ }
    };
    useEffect(() => {
        if (!workout || !positionKey || !sessionIsCurrent(generation.current)) return;
        if (restoringPosition.current) { restoringPosition.current = false; return; }
        if (open !== selectedIndex) setOpen(selectedIndex);
        positionRef.current.index = selectedIndex;
        positionRef.current.identity = exerciseIdentity(workout.exercises[selectedIndex]);
        try { localStorage.setItem(positionKey, JSON.stringify(positionRef.current)); } catch { /* Storage is optional. */ }
    }, [workout, selectedIndex, positionKey, open]);
    const openItem = workout?.exercises[selectedIndex];
    const progressExerciseIds = workout?.exercises.map(item => item.exercise_id ?? item.cached_exercise_id).filter((id): id is number => Boolean(id)).join(',') ?? '';
    // Gives each exercise's empty sets last session's weights once, when its history first arrives.
    const fillFromLastSession = (workoutId: number, exerciseIds: number[], progress: Record<number, ExerciseProgress>) => {
        const current = latestWorkout.current;
        if (editingRef.current || preferencesRef.current.setPrefill !== 'last' || current?.id !== workoutId || current.completed) return;
        const handled: string[] = [];
        let changed = false;
        const exercises = current.exercises.map(item => {
            const id = item.exercise_id ?? item.cached_exercise_id;
            const key = `${workoutId}:${id}`;
            if (item.tracking || !id || !exerciseIds.includes(id) || prefilledExercises.current.has(key)) return item;
            handled.push(key);
            const sets = prefillFromLastSession(item.sets ?? [], lastSessionSets(progress[id]));
            if (!sets) return item;
            changed = true;
            prefilledSets.current.set(key, sets);
            return { ...item, sets };
        });
        handled.forEach(key => prefilledExercises.current.add(key));
        if (changed) setWorkoutRef.current({ ...current, exercises });
    };
    useEffect(() => {
        if (!workout?.id) { setProgressByExercise({}); return; }
        const controller = new AbortController();
        const workoutId = workout.id;
        const exerciseIds = [...new Set(progressExerciseIds.split(',').map(Number).filter(Boolean))];
        void (async () => {
            const progress = await api<Record<number, ExerciseProgress>>(`/workouts/${workoutId}/exercise-progress`, { signal: controller.signal }).catch(() => ({} as Record<number, ExerciseProgress>));
            // New and substituted exercises may not be in the saved workout yet.
            await Promise.all(exerciseIds.filter(id => !progress[id]).map(async id => {
                try {
                    const history = await api<ExerciseProgress>(`/exercises/${id}/progress?exclude_workout_id=${workoutId}`, { signal: controller.signal });
                    if (Array.isArray(history.sessions)) progress[id] = history;
                } catch { /* History is optional; keep the workout editable. */ }
            }));
            if (controller.signal.aborted) return;
            setProgressByExercise(progress);
            fillFromLastSession(workoutId, exerciseIds, progress);
        })();
        return () => controller.abort();
    }, [workout?.id, progressExerciseIds]);
    const previous = historyFor(openItem, progressByExercise);
    // The best other session of this workout day, for the review's volume record. An empty workout matches by name.
    const volumeDayName = workout?.routine_id ? '' : workout?.name.trim() ?? '';
    const workoutId = workout?.id;
    const volumeKey = workoutId && !editing ? `${workoutId}:${workout?.routine_id ?? ''}:${volumeDayName}` : '';
    const [volumeRecord, setVolumeRecord] = useState<{ key: string; best: number } | null>(null);
    const bestWorkoutVolume = volumeKey && volumeRecord?.key === volumeKey ? volumeRecord.best : null;
    useEffect(() => {
        if (!volumeKey) return;
        const controller = new AbortController();
        // Waits for the name to settle while it is being typed.
        const timer = setTimeout(() => {
            const query = volumeDayName ? `?name=${encodeURIComponent(volumeDayName)}` : '';
            api<{ best_volume?: number }>(`/workouts/${workoutId}/volume-record${query}`, { signal: controller.signal })
                .then(record => { if (!controller.signal.aborted && typeof record?.best_volume === 'number') setVolumeRecord({ key: volumeKey, best: record.best_volume }); })
                .catch(() => { /* The record is optional. */ });
        }, 400);
        return () => { clearTimeout(timer); controller.abort(); };
    }, [volumeKey, workoutId, volumeDayName]);
    useEffect(() => {
        if (!editing || editKey.current !== workoutKey) {
            editKey.current = workoutKey;
            initialEdit.current = editing ? workout : null;
        }
        if (!workout?.id || endingSession.current || workout === reloadedWorkout.current || workout === initialEdit.current) return;
        if (editing) pendingEdit.current = workout;
        const timer = setTimeout(() => {
            // A reload may have replaced this copy before the timer was cleared.
            if (endingSession.current || latestWorkout.current !== workout || !sessionIsCurrent(generation.current)) return;
            pendingEdit.current = null;
            const previousSave = pendingSave.current;
            const request = (previousSave ? previousSave.catch(() => undefined) : Promise.resolve()).then(() => {
                if (endingSession.current || !sessionIsCurrent(generation.current)) return;
                return save(workout);
            });
            pendingSave.current = request;
            void request.then(() => { retryOnResume.current = false; setSaveError(''); }).catch(error => {
                if (endingSession.current) return;
                if (isNetworkError(error)) {
                    retryOnResume.current = true;
                    if (document.visibilityState !== 'hidden') setSaveError('Auto-save could not reach the server. Your changes will retry when connected.');
                    return;
                }
                setSaveError(`Auto-save failed. ${error instanceof Error ? error.message : 'Please try again.'}`);
            }).finally(() => { if (pendingSave.current === request) pendingSave.current = null; });
        }, 400);
        return () => clearTimeout(timer);
    }, [workout, workoutKey, editing, pausing, save]);
    useEffect(() => () => {
        const pending = pendingEdit.current;
        if (pending?.id && sessionIsCurrent(generation.current)) {
            if (pendingSave.current) void pendingSave.current.catch(() => undefined).then(() => save(pending)).catch(() => undefined);
            else void save(pending).catch(() => undefined);
        }
    }, []);
    useEffect(() => {
        const saveBeforeSuspend = () => {
            const current = latestWorkout.current;
            if (!current?.id || endingSession.current || !sessionIsCurrent(generation.current) || current === initialEdit.current) return;
            const key = workoutSessionKey(current);
            if (!editing && !current.completed) localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify({ ...current, revision: revision.current }));
            if (pendingSave.current) return;
            const body = JSON.stringify({ ...current, revision: revision.current, writer_id: workoutWriterId(), intent: editing ? "edit" : "draft" });
            // Browsers reject keepalive requests with bodies over 64 KB.
            const keepalive = new TextEncoder().encode(body).length < 60_000;
            const request = fetch(`${API}/workouts/${current.id}`, { method: 'PATCH', credentials: 'include', headers: authHeaders({ 'Content-Type': 'application/json' }), body, keepalive }).then(async response => {
                if (!response.ok) throw Error(`HTTP ${response.status}. Reload before saving again.`);
                const result = await response.json() as Workout;
                if (!sessionIsCurrent(generation.current)) return;
                if (result.revision) {
                    if (revisionWorkoutKey.current === key) revision.current = Math.max(revision.current ?? 0, result.revision);
                    onRevision?.(key, result.revision);
                }
                const latest = latestWorkout.current;
                if (!editing && latest && workoutSessionKey(latest) === key) localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify({ ...latest, revision: revision.current }));
            });
            // visibilitychange and pagehide can fire together. Keepalive saves
            // share the same queue as autosave and finish/pause operations.
            pendingSave.current = request;
            void request.catch(error => {
                if (!sessionIsCurrent(generation.current)) return;
                if (isNetworkError(error)) { retryOnResume.current = true; return; }
                setSaveError(error instanceof Error ? error.message : String(error));
            }).finally(() => { if (pendingSave.current === request) pendingSave.current = null; });
        };
        const retryAfterResume = () => {
            if (!retryOnResume.current || document.visibilityState === 'hidden') return;
            retryOnResume.current = false;
            const current = latestWorkout.current;
            if (!current?.id || endingSession.current || !sessionIsCurrent(generation.current)) return;
            const previousSave = pendingSave.current;
            const request = (previousSave ? previousSave.catch(() => undefined) : Promise.resolve()).then(() => {
                const latest = latestWorkout.current;
                if (endingSession.current || !sessionIsCurrent(generation.current) || !latest || latest.id !== current.id) return;
                return save(latest);
            });
            pendingSave.current = request;
            void request.then(() => { retryOnResume.current = false; setSaveError(''); }).catch(error => {
                if (endingSession.current) return;
                if (isNetworkError(error)) { retryOnResume.current = true; return; }
                setSaveError(`Auto-save failed. ${error instanceof Error ? error.message : 'Please try again.'}`);
            }).finally(() => { if (pendingSave.current === request) pendingSave.current = null; });
        };
        const onVisibilityChange = () => { if (document.visibilityState === 'hidden') saveBeforeSuspend(); else retryAfterResume(); };
        document.addEventListener('visibilitychange', onVisibilityChange);
        window.addEventListener('pagehide', saveBeforeSuspend);
        window.addEventListener('online', retryAfterResume);
        return () => { document.removeEventListener('visibilitychange', onVisibilityChange); window.removeEventListener('pagehide', saveBeforeSuspend); window.removeEventListener('online', retryAfterResume); };
    }, [editing, onRevision, save]);
    if (!workout) {
        const selectedFolder = folders.find(folder => folder.id === selectedFolderId) ?? folders[0];
        const muscleSummary = routineMuscles;
        return <div className="workout-chooser"><PageHeader action={<button className="chooser-empty-action" onClick={() => void startAdHoc()}>Start empty <span aria-hidden="true">＋</span></button>}><h1>Choose workout</h1><p>Select a routine to begin.</p></PageHeader>{active.length > 0 && <section className="active-sessions"><p className="overline">READY TO RESUME</p>{active.map(x => <button key={x.id} onClick={() => { setWorkout(x); }}><span><b>{x.name}</b><small>Started {x.started_at ? new Date(x.started_at).toLocaleString() : 'earlier'}</small></span><strong>Resume →</strong></button>)}</section>}{folders.length > 0 && <><div className={`chooser-tabs tabs-${Math.min(folders.length, 4)}`} role="tablist" aria-label="Workout routines">{folders.map(folder => <button type="button" role="tab" aria-selected={folder.id === selectedFolder?.id} key={folder.id} className={folder.id === selectedFolder?.id ? 'selected' : ''} onClick={() => setSelectedFolderId(folder.id)}><strong>{folder.name}</strong><small>{folder.routines.length} workout {folder.routines.length === 1 ? 'day' : 'days'}</small></button>)}</div><section className="chooser-selected" aria-labelledby="selected-routine-name"><div className="chooser-selected-heading"><h2 id="selected-routine-name">{selectedFolder.name}</h2><p>{selectedFolder.routines.length} workout {selectedFolder.routines.length === 1 ? 'day' : 'days'}</p></div><div className="chooser-days">{selectedFolder.routines.map((routine, index) => <button type="button" className="chooser-day" onClick={() => start(routine)} key={routine.id}><span className="chooser-day-number">Day {index + 1}</span><span className="chooser-day-copy"><strong>{routine.name}</strong><small>{routine.exercises.length} {routine.exercises.length === 1 ? 'exercise' : 'exercises'}{muscleSummary(routine) ? ` · ${muscleSummary(routine)}` : ''}</small></span><span className="chooser-start">Start <span aria-hidden="true">→</span></span></button>)}{selectedFolder.routines.length === 0 && <p className="chooser-empty">No workout days in this routine yet.</p>}</div></section></>}{folders.length === 0 && <div className="empty">No routine required — use “Start empty” to add exercises as you go.</div>}</div>;
    }
    const addExercise = (exercise: Exercise) => {
        if (substituteIndex !== null && (!replaced || isSameExercise(replaced, exercise))) return;
        const next = { tracking: exercise.tracking, exercise_id: exercise.id, name: exercise.name, primary_muscle: exercise.primary_muscle, secondary_muscles: exercise.secondary_muscles, muscle_group: exercise.muscle_group,
            rest_seconds: replaced?.rest_seconds ?? 90, target_reps_min: replaced?.target_reps_min, target_reps_max: replaced?.target_reps_max,
            sets: replaced ? (replaced.sets?.length ? replaced.sets.map(set => ({ weight: 0, reps: set.reps, is_warmup: set.is_warmup, ...(set.set_type && set.set_type !== 'normal' ? { set_type: set.set_type } : {}) })) : [{ weight: 0, reps: 0 }]) : [{ weight: 0, reps: 0 }] };
        if (exercise.tracking) {
            const tracking = exercise.tracking;
            next.sets = next.sets.map(set => bodyweightSet(set, tracking, workout.body_weight));
        }
        const pairId = supersetSource === null ? null : crypto.randomUUID();
        const exercises = substituteIndex === null ? [...workout.exercises, { ...next, superset_id: pairId }] : workout.exercises.map((item, index) => {
            if (index !== substituteIndex) return item;
            const primaryMuscle = item.primary_muscle?.split(' · ', 1)[0].replace(/^(?:Primary:\s*)+/i, '');
            return { ...next, superset_id: item.superset_id, substituted_from: { ...item, primary_muscle: primaryMuscle ?? item.primary_muscle } };
        });
        if (pairId !== null && supersetSource !== null) exercises[supersetSource] = { ...exercises[supersetSource], superset_id: pairId };
        if (replaced) {
            rememberSubstituteFor(replaced, exercise);
            setRestUntil(null);
        }
        selectExercise(substituteIndex ?? workout.exercises.length, exercises);
        setWorkout({ ...workout, exercises });
        closeSearch();
    };
    const revertExercise = () => {
        const item = workout.exercises[selectedIndex];
        const original = item?.substituted_from;
        if (!original) return;
        const id = item.exercise_id ?? item.cached_exercise_id;
        const untouchedPrefill = Boolean(item.sets) && prefilledSets.current.get(`${workout.id}:${id}`) === item.sets;
        const hasLoggedData = item.note || !untouchedPrefill && item.sets?.some((set, index) =>
            set.completed || (item.tracking ? (set.calisthenics?.mode !== 'bodyweight' || set.calisthenics.seconds) : set.weight > 0) || (set.exertion ?? 0) > 0 || set.reps !== (original.sets?.[index]?.reps ?? 0));
        if (hasLoggedData && !window.confirm(`Revert to ${original.name} and discard the sets and notes entered for ${item.name}?`)) return;
        const exercises = workout.exercises.map((exercise, index) => index === selectedIndex ? { ...original, superset_id: item.superset_id } : exercise);
        selectExercise(selectedIndex, exercises);
        setRestUntil(null);
        setWorkout({ ...workout, exercises });
    };
    const moveExercise = (from: number, to: number) => {
        const exercises = moveItem(workout.exercises, from, to);
        if (exercises === workout.exercises || pausing) return;
        const nextIndex = selectedIndex === from ? to
            : from < selectedIndex && to >= selectedIndex ? selectedIndex - 1
            : from > selectedIndex && to <= selectedIndex ? selectedIndex + 1 : selectedIndex;
        positionRef.current = { ...positionRef.current, index: nextIndex, identity: exerciseIdentity(exercises[nextIndex]) };
        setOpen(nextIndex);
        setWorkout({ ...workout, exercises });
    };
    const removeExercise = () => {
        const removedPair = workout.exercises[selectedIndex]?.superset_id;
        const exercises = workout.exercises.filter((_, index) => index !== selectedIndex).map(item => removedPair && item.superset_id === removedPair ? { ...item, superset_id: null } : item);
        const nextIndex = Math.max(0, Math.min(selectedIndex, exercises.length - 1));
        positionRef.current = { ...positionRef.current, index: nextIndex, identity: exerciseIdentity(exercises[nextIndex]) };
        setOpen(nextIndex);
        setRestUntil(null);
        setWorkout({ ...workout, exercises });
    };
    const pauseSession = async () => {
        if (!pause || pausing) return;
        endingSession.current = true;
        setPausing(true); setPauseError('');
        try { if (pendingSave.current) await pendingSave.current.catch(() => undefined); await pause({ ...workout, revision: revision.current }); }
        catch (error) { setPauseError(`Could not save your session. Please try pausing again. ${error instanceof Error ? error.message : ''}`); }
        finally { endingSession.current = false; setPausing(false); }
    };
    const cancelSession = async () => {
        if (!cancel || pausing) return;
        endingSession.current = true;
        setPausing(true); setPauseError('');
        try { if (pendingSave.current) await pendingSave.current.catch(() => undefined); await cancel(workout); }
        catch (error) { setPauseError(`Could not cancel your workout. It is still active. Please try cancelling again. ${error instanceof Error ? error.message : ''}`); }
        finally { endingSession.current = false; setPausing(false); }
    };
    const finishSession = async () => {
        if (pausing) return;
        endingSession.current = true;
        pendingEdit.current = null;
        setPausing(true); setPauseError('');
        try {
            if (pendingSave.current) await pendingSave.current.catch(() => undefined);
            await (editing ? saveEdit({ ...workout, revision: revision.current }) : finish({ ...workout, revision: revision.current }));
            storeRestDeadline(restKey, null);
        } catch (error) {
            setPauseError(`Could not ${editing ? 'save your changes' : 'finish your workout'}. Your changes are still here. ${error instanceof Error ? error.message : 'Please try again.'}`);
        } finally { endingSession.current = false; setPausing(false); }
    };
    const reloadSavedWorkout = async () => {
        const current = latestWorkout.current;
        if (!current?.id || pausing) return;
        if (!window.confirm('Discard unsaved changes and reload the saved workout?')) return;
        endingSession.current = true;
        setPausing(true); setReloading(true); setPauseError('');
        try {
            if (pendingSave.current) await pendingSave.current.catch(() => undefined);
            let saved: Workout | null = null;
            try { saved = await api<Workout>(`/workouts/${current.id}`); }
            catch (error) { if (!(error instanceof Error && error.message.startsWith('HTTP 404'))) throw error; }
            if (!sessionIsCurrent(generation.current)) return;
            if (!editing && (!saved || saved.completed)) {
                // The session was finished or cancelled on another device.
                // Drop the local copy and reopen the app without it.
                localStorage.removeItem(accountKey(ACTIVE_WORKOUT_KEY));
                window.location.reload();
                return;
            }
            if (!saved) throw Error('This workout no longer exists.');
            const reloaded = withCleanMuscleLabels(saved);
            revision.current = reloaded.revision;
            if (reloaded.revision) onRevision?.(workoutSessionKey(reloaded), reloaded.revision, 'reload');
            reloadedWorkout.current = reloaded;
            latestWorkout.current = reloaded;
            pendingEdit.current = null;
            setSaveError('');
            if (!editing) localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify(reloaded));
            setWorkout(reloaded);
        } catch (error) {
            setPauseError(`Could not reload the saved workout. ${error instanceof Error ? error.message : 'Please try again.'}`);
        } finally { endingSession.current = false; setPausing(false); setReloading(false); }
    };
    const remaining = restUntil ? Math.max(0, Math.ceil((restUntil - now) / 1000)) : 0;
    return <WorkoutSessionView workout={workout} editing={editing} onChange={setWorkout} open={selectedIndex} onOpen={selectExercise} onMoveExercise={moveExercise} onRemoveExercise={removeExercise} previous={previous} history={progressByExercise} bestWorkoutVolume={bestWorkoutVolume}
        showingProgress={showingProgress} onViewProgress={onViewProgress}
        onPair={(index) => { const id = crypto.randomUUID(); setWorkout({...workout, exercises: workout.exercises.map((item, i) => i === selectedIndex || i === index ? {...item, superset_id:id} : item)}); }}
        onFinish={() => void finishSession()} onPause={!editing && pause ? () => void pauseSession() : undefined}
        onCancel={!editing && cancel ? () => void cancelSession() : undefined} pausing={pausing} reloading={reloading} onReloadSaved={() => void reloadSavedWorkout()} error={pauseError || saveError}
        restRemaining={remaining} onRest={seconds => { if (preferences.restAlert) primeRestAlert(); setRestUntil(Date.now() + seconds * 1000); }} onSkipRest={() => setRestUntil(null)}
        searchOpen={extraExerciseOpen} substituteIndex={substituteIndex} recentSubstitute={replaced ? recentSubstitute : null} onRevert={revertExercise} supersetSearch={supersetSource !== null} onOpenSearch={(index, forSuperset = false) => {
            setSubstituteIndex(index);
            setRecentSubstitute(index === null ? null : lastSubstituteFor(workout.exercises[index]));
            setSupersetSource(forSuperset ? selectedIndex : null);
            setQ(''); setResults([]); setSearchError(''); setExtraExerciseOpen(true);
        }}
        onCloseSearch={closeSearch} query={q} onQuery={setQ} results={replaced ? results.filter(exercise => !isSameExercise(replaced, exercise)) : results} onChoose={addExercise} searchLoading={searchLoading} searchError={searchError}/>;
}
