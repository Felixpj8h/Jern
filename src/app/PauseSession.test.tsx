import { activateAccount, accountKey } from '../features/auth/auth';
// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { WorkoutApp } from './WorkoutApp';
import { api } from '../shared/api/client';
import { ACTIVE_WORKOUT_KEY } from '../features/workout/session';
import type { RoutineGroup, Routine } from '../features/routines/types';
import type { Workout } from '../features/workout/types';

vi.mock('../shared/api/client', () => ({ api: vi.fn(), API: '/api/v1', pendingBackendWrites: 0, backendWriteFailed: false }));
vi.mock('../features/coach/useCoachController', () => ({ useCoachController: () => ({ streaming: {} }) }));
vi.mock('../features/dashboard/Dashboard', () => ({ Dashboard: ({ log }: { log: () => void }) => <><p>Dashboard content</p><button onClick={log}>Dashboard log workout</button></> }));
vi.mock('../features/routines/Routines', () => ({ Routines: ({ folders, start }: { folders: RoutineGroup[]; start: (routine: Routine) => void }) => <>
    <p>Routines content</p>
    {folders.flatMap(folder => folder.routines).map(routine => <button key={routine.id} onClick={() => start(routine)}>Start {routine.name}</button>)}
</> }));

beforeEach(() => activateAccount('athlete@example.com'));

afterEach(() => { cleanup(); localStorage.clear(); vi.clearAllMocks(); vi.restoreAllMocks(); });

it('saves a paused session, allows navigation, and resumes the exact saved workout', async () => {
    const workout = { id: 42, name: 'Fullbody', performed_on: '2026-10-18', completed: false, exercises: [{ cached_exercise_id: 7, name: 'Bench press', sets: [{ weight: 22.5, reps: 8 }] }] };
    localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify(workout));
    vi.mocked(api).mockImplementation(async path => {
        if (path === '/workouts/active') return [workout];
        if (path.startsWith('/calendar')) return { plan: null, days: [] };
        if (path === '/dashboard') return { weight_series: [], latest_weight: null };
        if (path === '/folders?include_unfiled=true' || path === '/workouts') return [];
        return {};
    });
    render(<WorkoutApp user={{ name: 'Athlete', firstName: 'Athlete', email: 'athlete@example.com' }}/>);
    fireEvent.change(await screen.findByLabelText('Bench press set 1 weight in kg'), { target: { value: '25.5' } });
    fireEvent.click(screen.getByRole('button', { name: '◷ Rest 1:30' }));
    fireEvent.click(screen.getByRole('button', { name: 'Pause session' }));
    await screen.findByText('Dashboard content');
    const save = vi.mocked(api).mock.calls.find(([path, options]) => path === '/workouts/42' && options?.method === 'PATCH');
    expect(save).toBeTruthy();
    expect(JSON.parse(save![1]!.body as string)).toMatchObject({ id: 42, completed: false, exercises: [{ cached_exercise_id: 7, sets: [{ weight: 25.5, reps: 8 }] }] });
    expect(vi.mocked(api).mock.calls.some(([, options]) => options?.method === 'PUT')).toBe(false);
    expect(JSON.parse(localStorage.getItem(accountKey(ACTIVE_WORKOUT_KEY))!).completed).toBe(false);
    fireEvent.click(screen.getAllByRole('button', { name: 'Routines' })[0]);
    await screen.findByText('Routines content');
    expect(document.querySelector('.resume-session')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Resume' }));
    await waitFor(() => expect((screen.getByLabelText('Bench press set 1 weight in kg') as HTMLInputElement).value).toBe('25.5'));
    expect(screen.getByRole('button', { name: 'Skip' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Finish workout ✓' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Resume' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Resume session' })).toBeNull();
    expect(screen.getAllByRole('button', { name: 'Log workout' })).toHaveLength(2);
});

it.each([
    { entry: 'dashboard', standalone: false },
    { entry: 'mobile', standalone: false },
    { entry: 'desktop', standalone: false },
    { entry: 'desktop', standalone: true },
])('opens the chooser from $entry with standalone=$standalone even when today has a planned workout', async ({ entry, standalone }) => {
    const date = new Date();
    const dateKey = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
    const planned = { id: 1, name: 'Planned legs', exercises: [{ exercise_id: 1, name: 'Squat', sets: [{ weight: 60, reps: 8 }] }] };
    const wanted = { id: 2, name: 'Wanted upper', exercises: [{ exercise_id: 2, name: 'Bench', sets: [{ weight: 40, reps: 8 }] }] };
    vi.mocked(api).mockImplementation(async (path, options) => {
        if (path === '/folders?include_unfiled=true') return standalone
            ? [{ id: null, name: 'Standalone workouts', routines: [{ ...wanted, folder_id: null }] }, { id: 1, name: 'My routine', routines: [planned] }]
            : [{ id: 1, name: 'My routine', routines: [planned, wanted] }];
        if (path.startsWith('/calendar')) return { plan: null, days: [{ date: dateKey, routine_id: planned.id, status: 'planned' }] };
        if (path === '/dashboard') return { weight_series: [], latest_weight: null };
        if (path === '/workouts' || path === '/workouts/active') return [];
        if (path === '/routines/2/start' && options?.method === 'POST') return { id: 43, name: wanted.name, performed_on: dateKey, exercises: wanted.exercises };
        return {};
    });
    render(<WorkoutApp user={{name: 'Athlete', firstName: 'Athlete', email: 'athlete@example.com'}}/>);
    await waitFor(() => expect(api).toHaveBeenCalledWith(expect.stringContaining('/calendar')));
    if (entry === 'dashboard') fireEvent.click(screen.getByRole('button', {name:'Dashboard log workout'}));
    else fireEvent.click(screen.getAllByRole('button', {name:'Log workout'})[entry === 'desktop' ? 0 : 1]);
    await screen.findByRole('heading', {name:'Choose workout'});
    if (standalone) {
        expect(screen.getByRole('tab', { name: /Standalone workouts/, selected: true })).toBeTruthy();
    } else {
        expect(screen.getByRole('button', {name:/Planned legs/})).toBeTruthy();
    }
    expect(screen.getByRole('button', {name:/Wanted upper/})).toBeTruthy();
    expect(vi.mocked(api).mock.calls.some(([path]) => path.includes('/start'))).toBe(false);
    fireEvent.click(screen.getByRole('button', {name:/Wanted upper/}));
    await screen.findByLabelText('Bench set 1 weight in kg');
    expect(api).toHaveBeenCalledWith('/routines/2/start', {method:'POST'});
    expect(vi.mocked(api).mock.calls.some(([path]) => path.startsWith('/routines/1/start'))).toBe(false);
});

const cancellationWorkout = { id: 42, name: 'Fullbody', performed_on: '2026-10-20', completed: false, exercises: [{ cached_exercise_id: 7, name: 'Bench press', sets: [{ weight: 22.5, reps: 8 }] }] };
const athlete = { name: 'Athlete', firstName: 'Athlete', email: 'athlete@example.com' };

it('opens the current lift in Stats and returns to the same live workout and rest timer', async () => {
    const bench = cancellationWorkout.exercises[0];
    const squat = { cached_exercise_id: 8, name: 'Squat', sets: [{ weight: 50, reps: 6 }] };
    const draft = { ...cancellationWorkout, exercises: [squat, bench] };
    const history = [
        { ...draft, id: 2, performed_on: '2026-10-19', completed: true, exercises: [squat] },
        { ...draft, id: 1, performed_on: '2026-10-18', completed: true, exercises: [bench] },
    ];
    localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify(draft));
    vi.mocked(api).mockImplementation(async path => {
        if (path === '/workouts/active') return [draft];
        if (path === '/workouts') return history;
        if (path === '/workouts/42/exercise-progress') return {
            7: { exercise: { id: 7, name: bench.name }, sessions: [{ performed_on: '2026-10-18', sets: bench.sets }], personal_best_weight: 22.5, personal_best_1rm: 28.5 },
            8: { exercise: { id: 8, name: squat.name }, sessions: [] },
        };
        if (path.startsWith('/dashboard/exercise-body-map')) return { primary: [], secondary: [], muscles: [] };
        return baseResponse(path);
    });
    render(<WorkoutApp user={athlete}/>);
    fireEvent.click(await screen.findByRole('button', { name: /Exercise 2: Bench press/ }));
    const weight = screen.getByRole<HTMLInputElement>('textbox', { name: 'Bench press set 1 weight in kg' });
    fireEvent.change(weight, { target: { value: '25.5' } });
    const clock = vi.spyOn(Date, 'now');
    const started = Date.now();
    clock.mockReturnValue(started);
    fireEvent.click(screen.getByRole('button', { name: '◷ Rest 1:30' }));
    fireEvent.click((await screen.findByText('Last time')).closest('summary')!);
    const trigger = screen.getByRole('button', { name: 'View progress' });
    const scroller = document.scrollingElement ?? document.documentElement;
    scroller.scrollTop = 115;
    fireEvent.click(trigger);
    expect(screen.getByRole('heading', { level: 2, name: 'Bench press' })).toBeTruthy();
    expect(screen.getByRole('figure', { name: 'Est. 1RM by session, all time' })).toBeTruthy();
    expect(screen.queryByRole('textbox', { name: 'Bench press set 1 weight in kg' })).toBeNull();
    expect(scroller.scrollTop).toBe(0);
    clock.mockReturnValue(started + 20_000);
    await waitFor(() => expect(document.querySelector('.session-rest')?.textContent).toContain('1:10'));
    fireEvent.click(screen.getByRole('button', { name: /Back to workout/ }));
    expect(screen.getByRole('textbox', { name: 'Bench press set 1 weight in kg' })).toBe(weight);
    expect(weight.value).toBe('25.5');
    expect(screen.getByRole('timer').textContent).toContain('1:10');
    expect(scroller.scrollTop).toBe(115);
    expect(document.activeElement).toBe(trigger);

    fireEvent.click(trigger);
    expect(screen.getByRole('heading', { name: 'Exercise stats' })).toBeTruthy();
    window.history.back();
    expect(await screen.findByRole('textbox', { name: 'Bench press set 1 weight in kg' })).toBe(weight);
});

it('keeps a delayed workout start attached to its originating routine', async () => {
    const squat = { id: 1, name: 'Leg day', exercises: [{ exercise_id: 1, name: 'Squat' }] };
    const bench = { id: 2, name: 'Push day', exercises: [{ exercise_id: 2, name: 'Bench' }] };
    let resolveStart!: (value: unknown) => void;
    const pending = new Promise(resolve => { resolveStart = resolve; });
    vi.mocked(api).mockImplementation(async (path) => {
        if (path === '/folders?include_unfiled=true') return [{ id: 1, name: 'Templates', routines: [squat, bench] }];
        if (path === '/routines/1/start') return pending;
        return baseResponse(path);
    });
    render(<WorkoutApp user={athlete}/>);
    const routines = () => fireEvent.click(screen.getAllByRole('button', { name: 'Routines' })[0]);
    routines();
    fireEvent.click(await screen.findByRole('button', { name: 'Start Leg day' }));
    routines();
    fireEvent.click(await screen.findByRole('button', { name: 'Start Push day' }));
    expect(api).not.toHaveBeenCalledWith('/routines/2/start', expect.anything());
    await act(async () => resolveStart({ id: 11, revision: 1, name: 'Leg day', exercises: squat.exercises }));
    expect(storedDraft()).toMatchObject({ id: 11, name: 'Leg day', exercises: [{ name: 'Squat' }] });
});

it('retries draft verification in place after a launch-time network failure', async () => {
    const draft = { ...cancellationWorkout, revision: 1, name: 'Unsynced local draft' };
    localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify(draft));
    let available = false;
    vi.mocked(api).mockImplementation(async (path) => {
        if (path === '/workouts/active') {
            if (!available) throw new TypeError('Offline');
            return [{ ...draft, name: 'Saved server draft' }];
        }
        return baseResponse(path);
    });
    render(<WorkoutApp user={athlete}/>);
    const retry = await screen.findByRole('button', { name: 'Retry verification' });
    expect(storedDraft()).toMatchObject({ name: 'Unsynced local draft' });
    available = true;
    fireEvent.click(retry);
    await waitFor(() => expect((screen.getByRole('textbox', { name: 'Workout name' }) as HTMLInputElement).value).toBe(draft.name));
});

function storedDraft() {
    return JSON.parse(localStorage.getItem(accountKey(ACTIVE_WORKOUT_KEY)) ?? 'null');
}

it('retains an acknowledged revision when later edits update the cached draft', async () => {
    const draft = { ...cancellationWorkout, revision: 1 };
    localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify(draft));
    vi.mocked(api).mockImplementation(async (path, options) => {
        if (path === '/workouts/active') return [draft];
        if (path === '/workouts/42' && options?.method === 'PATCH') return { ...draft, revision: 2 };
        return baseResponse(path);
    });
    render(<WorkoutApp user={athlete}/>);
    const name = await screen.findByRole('textbox', { name: 'Workout name' });
    fireEvent.change(name, { target: { value: 'Acknowledged edit' } });
    await waitFor(() => expect(JSON.parse(localStorage.getItem(accountKey(ACTIVE_WORKOUT_KEY))!).revision).toBe(2));
    fireEvent.change(name, { target: { value: 'New unsynced edit' } });
    expect(JSON.parse(localStorage.getItem(accountKey(ACTIVE_WORKOUT_KEY))!)).toMatchObject({ name: 'New unsynced edit', revision: 2 });
});

it('keeps acknowledged revisions when navigating away and reopening the logger', async () => {
    const draft = { ...cancellationWorkout, revision: 1 };
    let serverRevision = 1;
    localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify(draft));
    vi.mocked(api).mockImplementation(async (path, options) => {
        if (path === '/workouts/active') return [draft];
        if (path === '/workouts/42' && options?.method === 'PATCH') {
            const payload = JSON.parse(options.body as string);
            if (payload.revision !== serverRevision) throw Error('HTTP 409: This workout changed.');
            return { ...payload, revision: ++serverRevision };
        }
        return baseResponse(path);
    });
    render(<WorkoutApp user={athlete}/>);
    fireEvent.change(await screen.findByRole('textbox', { name: 'Workout name' }), { target: { value: 'First save' } });
    await waitFor(() => expect(serverRevision).toBe(2));
    fireEvent.click(screen.getAllByRole('button', { name: 'Dashboard' })[0]);
    await screen.findByText('Dashboard content');
    fireEvent.click(screen.getByRole('button', { name: 'Resume' }));
    fireEvent.change(await screen.findByRole('textbox', { name: 'Workout name' }), { target: { value: 'After returning' } });
    await waitFor(() => expect(serverRevision).toBe(3));
    expect(screen.queryByRole('alert')).toBeNull();
});

it('saves and finishes a new draft when its cancelled predecessor used the same ID', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    const first = { ...cancellationWorkout, started_at: '2026-10-20T10:00:00Z', revision: 1 };
    const next = { ...first, name: 'Workout', exercises: [], started_at: '2026-10-20T11:00:00Z' };
    let server: Workout | null = first;
    localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify(first));
    vi.mocked(api).mockImplementation(async (path, options) => {
        if (path === '/workouts/active') return server && !server.completed ? [server] : [];
        if (path === '/workouts/draft') return (server = next);
        if (path === '/workouts/42' && options?.method === 'DELETE') { server = null; return { deleted: true }; }
        if (path === '/workouts/42' && (options?.method === 'PATCH' || options?.method === 'PUT')) {
            const draft: Workout = JSON.parse(options.body as string);
            const revision = server?.revision;
            if (revision === undefined || draft.revision !== revision) throw Error('HTTP 409: This workout changed.');
            return (server = { ...draft, revision: revision + 1, completed: options.method === 'PUT' });
        }
        return baseResponse(path);
    });
    render(<WorkoutApp user={athlete}/>);
    fireEvent.change(await screen.findByRole('textbox', { name: 'Workout name' }), { target: { value: 'First draft' } });
    await waitFor(() => expect(storedDraft()).toMatchObject({ name: 'First draft', revision: 2 }));
    clickCancelWorkout();
    fireEvent.click(await screen.findByRole('button', { name: 'Dashboard log workout' }));
    fireEvent.click(await screen.findByRole('button', { name: /Start empty/ }));
    await waitFor(() => expect(storedDraft()).toMatchObject({ started_at: next.started_at, revision: 1 }));

    fireEvent.change(screen.getByRole('textbox', { name: 'Workout name' }), { target: { value: 'Replacement draft' } });
    await waitFor(() => expect(server).toMatchObject({ name: 'Replacement draft', revision: 2 }));
    fireEvent.click(screen.getByRole('button', { name: 'Finish workout ✓' }));
    await screen.findByText('Dashboard content');
    expect(server).toMatchObject({ name: 'Replacement draft', revision: 3, completed: true });
    expect(storedDraft()).toBeNull();
});

it('recovers logged sets from a draft cached with the wrong revision before its first save', async () => {
    const server = { ...cancellationWorkout, started_at: '2026-10-20T10:00:00Z', revision: 1 };
    const local = { ...server, revision: 7, exercises: [{ ...server.exercises[0], sets: [{ weight: 30, reps: 9, completed: true }] }] };
    localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify(local));
    vi.mocked(api).mockImplementation(async (path, options) => {
        if (path === '/workouts/active') return [server];
        if (path === '/workouts/42' && options?.method === 'PATCH') {
            const draft: Workout = JSON.parse(options.body as string);
            if (draft.revision !== server.revision) throw Error('HTTP 409: This workout changed.');
            return { ...draft, revision: 2 };
        }
        return baseResponse(path);
    });
    render(<WorkoutApp user={athlete}/>);
    await waitFor(() => expect(storedDraft()).toMatchObject({ revision: 2, exercises: local.exercises }));
    expect(screen.queryByRole('alert')).toBeNull();
});

it('loads the server draft if a cached draft belongs to a different workout with the same ID', async () => {
    const server = { ...cancellationWorkout, started_at: '2026-10-20T11:00:00Z', revision: 1 };
    const cached = { ...server, started_at: '2026-10-20T10:00:00Z', name: 'Cancelled draft' };
    localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify(cached));
    vi.mocked(api).mockImplementation(async path => path === '/workouts/active' ? [server] : baseResponse(path));
    render(<WorkoutApp user={athlete}/>);
    const name = await screen.findByRole<HTMLInputElement>('textbox', { name: 'Workout name' });
    expect(name.value).toBe(server.name);
    expect(storedDraft()).toMatchObject({ started_at: server.started_at, name: server.name });
});

it('preserves local input at its original revision when the owned server draft changed', async () => {
    const draft = { ...cancellationWorkout, revision: 1, name: 'Unsynced local input' };
    localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify(draft));
    vi.mocked(api).mockImplementation(async (path, options) => {
        if (path === '/workouts/active') return [{ ...draft, name: 'New server version', revision: 2 }];
        if (path === '/workouts/42' && options?.method === 'PATCH') throw Error('HTTP 409: This workout changed.');
        return baseResponse(path);
    });
    render(<WorkoutApp user={athlete}/>);
    const name = await screen.findByRole('textbox', { name: 'Workout name' });
    expect((name as HTMLInputElement).value).toBe('Unsynced local input');
    expect((await screen.findByRole('alert')).textContent).toContain('409');
    expect(screen.getByRole('button', { name: 'Reload saved workout' })).toBeTruthy();
    expect(JSON.parse(localStorage.getItem(accountKey(ACTIVE_WORKOUT_KEY))!).revision).toBe(1);
});

it('keeps saving after Android closes the app before a save response is read', async () => {
    const draft = { ...cancellationWorkout, revision: 1 };
    const server = { revision: 1, writer: '' as string | undefined, name: draft.name };
    let loseResponses = true;
    localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify(draft));
    vi.mocked(api).mockImplementation(async (path, options) => {
        if (path === '/workouts/active') return [{ ...draft, name: server.name, revision: server.revision }];
        if (path === '/workouts/42' && options?.method === 'PATCH') {
            // Mirrors the server: the latest revision, or the device that wrote it.
            const payload = JSON.parse(options.body as string);
            if (payload.revision !== server.revision && !(payload.writer_id && payload.writer_id === server.writer)) throw Error('HTTP 409: This workout changed. Reload it before saving again.');
            Object.assign(server, { revision: server.revision + 1, writer: payload.writer_id, name: payload.name });
            if (loseResponses) throw TypeError('Failed to fetch');
            return { ...payload, revision: server.revision };
        }
        return baseResponse(path);
    });
    const first = render(<WorkoutApp user={athlete}/>);
    fireEvent.change(await screen.findByRole('textbox', { name: 'Workout name' }), { target: { value: 'Saved before closing' } });
    await waitFor(() => expect(server.name).toBe('Saved before closing'));
    first.unmount();
    expect(JSON.parse(localStorage.getItem(accountKey(ACTIVE_WORKOUT_KEY))!).revision).toBe(1);
    loseResponses = false;
    render(<WorkoutApp user={athlete}/>);
    fireEvent.change(await screen.findByRole('textbox', { name: 'Workout name' }), { target: { value: 'After reopening' } });
    await waitFor(() => expect(server.name).toBe('After reopening'));
    await waitFor(() => expect(JSON.parse(localStorage.getItem(accountKey(ACTIVE_WORKOUT_KEY))!).revision).toBe(server.revision));
    expect(screen.queryByRole('alert')).toBeNull();
});

it('reloads the saved workout from the server after a conflict', async () => {
    const draft = { ...cancellationWorkout, revision: 1, name: 'Unsynced local input' };
    const saved = { ...draft, name: 'Saved on another device', revision: 5 };
    let serverRevision = 5;
    localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify(draft));
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    const reload = vi.fn();
    vi.spyOn(window, 'location', 'get').mockReturnValue({ ...window.location, reload });
    vi.mocked(api).mockImplementation(async (path, options) => {
        if (path === '/workouts/active') return [saved];
        if (path === '/workouts/42' && !options?.method) return saved;
        if (path === '/workouts/42' && options?.method === 'PATCH') {
            const payload = JSON.parse(options.body as string);
            if (payload.revision !== serverRevision) throw Error('HTTP 409: This workout changed. Reload it before saving again.');
            return { ...payload, revision: ++serverRevision };
        }
        return baseResponse(path);
    });
    render(<WorkoutApp user={athlete}/>);
    fireEvent.click(await screen.findByRole('button', { name: 'Reload saved workout' }));
    await waitFor(() => expect((screen.getByRole('textbox', { name: 'Workout name' }) as HTMLInputElement).value).toBe('Saved on another device'));
    expect(screen.queryByRole('alert')).toBeNull();
    expect(reload).not.toHaveBeenCalled();
    expect(JSON.parse(localStorage.getItem(accountKey(ACTIVE_WORKOUT_KEY))!)).toMatchObject({ name: 'Saved on another device', revision: 5 });
    fireEvent.change(screen.getByRole('textbox', { name: 'Workout name' }), { target: { value: 'Edited after reload' } });
    await waitFor(() => expect(serverRevision).toBe(6));
    expect(screen.queryByRole('alert')).toBeNull();
});

function baseResponse(path: string) {
    if (path.startsWith('/calendar')) return { plan: null, days: [] };
    if (path === '/dashboard') return { weight_series: [], latest_weight: null };
    if (path === '/workouts/active') return [cancellationWorkout];
    if (path === '/folders?include_unfiled=true' || path === '/workouts') return [];
    return {};
}
function clickCancelWorkout() {
    fireEvent.click(screen.getByLabelText('Workout actions'));
    fireEvent.click(screen.getByRole('button', { name: 'Cancel workout' }));
}
it('deletes a cancelled workout and does not restore it after reopening the app', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify(cancellationWorkout));
    let deleted = false;
    vi.mocked(api).mockImplementation(async (path, options) => {
        if (options?.method === 'DELETE') { deleted = true; return { deleted: true }; }
        if (path === '/workouts/active') return deleted ? [] : [cancellationWorkout];
        return baseResponse(path);
    });
    const view = render(<WorkoutApp user={athlete}/>);
    await screen.findByLabelText('Workout actions');
    clickCancelWorkout();
    await screen.findByText('Dashboard content');
    expect(api).toHaveBeenCalledWith('/workouts/42', { method: 'DELETE' });
    expect(localStorage.getItem(accountKey(ACTIVE_WORKOUT_KEY))).toBeNull();
    expect(screen.queryByRole('button', { name: 'Resume' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Dashboard log workout' }));
    await screen.findByRole('heading', { name: 'Choose workout' });
    expect(screen.queryByText('READY TO RESUME')).toBeNull();
    view.unmount();
    render(<WorkoutApp user={athlete}/>);
    expect(screen.getByText('Dashboard content')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Resume' })).toBeNull();
});
it('waits for a new workout ID before cancelling it', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    let resolveStart!: (value: typeof cancellationWorkout) => void;
    const started = new Promise<typeof cancellationWorkout>(resolve => { resolveStart = resolve; });
    vi.mocked(api).mockImplementation(async (path, options) => {
        if (path === '/folders?include_unfiled=true') return [{ id: 1, name: 'Training', routines: [{ id: 2, name: 'Fullbody', exercises: [{ exercise_id: 7, name: 'Bench press', planned_sets: 1 }] }] }];
        if (path === '/routines/2/start') return started;
        if (path === '/workouts/active') return [];
        if (options?.method === 'DELETE') return { deleted: true };
        return baseResponse(path);
    });
    render(<WorkoutApp user={athlete}/>);
    fireEvent.click(screen.getByRole('button', { name: 'Dashboard log workout' }));
    fireEvent.click(await screen.findByRole('button', { name: /Fullbody/ }));
    await screen.findByLabelText('Workout actions');
    clickCancelWorkout();
    expect(screen.getByRole('button', { name: 'Cancel workout' }).hasAttribute('disabled')).toBe(true);
    expect(vi.mocked(api).mock.calls.some(([,options]) => options?.method === 'DELETE')).toBe(false);
    await act(async () => resolveStart(cancellationWorkout));
    await screen.findByText('Dashboard content');
    expect(api).toHaveBeenCalledWith('/workouts/42', { method: 'DELETE' });
    expect(localStorage.getItem(accountKey(ACTIVE_WORKOUT_KEY))).toBeNull();
    expect(screen.queryByRole('button', { name: 'Resume' })).toBeNull();
});
it('keeps a failed cancellation open with retry instead of silently pausing', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify(cancellationWorkout));
    let fail = true;
    vi.mocked(api).mockImplementation(async (path, options) => {
        if (options?.method === 'DELETE' && fail) throw new Error('Offline');
        return baseResponse(path);
    });
    render(<WorkoutApp user={athlete}/>);
    await screen.findByLabelText('Workout actions');
    clickCancelWorkout();
    expect((await screen.findByRole('alert')).textContent).toContain('Please try cancelling again');
    expect(screen.queryByText('Dashboard content')).toBeNull();
    expect(screen.getByRole('button', { name: 'Pause session' }).hasAttribute('disabled')).toBe(false);
    expect(JSON.parse(localStorage.getItem(accountKey(ACTIVE_WORKOUT_KEY))!).id).toBe(42);
    fail = false;
    fireEvent.click(screen.getByRole('button', { name: 'Cancel workout' }));
    await screen.findByText('Dashboard content');
    expect(localStorage.getItem(accountKey(ACTIVE_WORKOUT_KEY))).toBeNull();
});
it('ignores an active-session response that arrives after cancellation', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify(cancellationWorkout));
    let resolveActive!: (value: typeof cancellationWorkout[]) => void;
    const staleActive = new Promise<typeof cancellationWorkout[]>(resolve => { resolveActive = resolve; });
    let requests = 0;
    vi.mocked(api).mockImplementation(async path => {
        if (path === '/workouts/active' && requests++ === 1) return staleActive;
        return baseResponse(path);
    });
    render(<WorkoutApp user={athlete}/>);
    await screen.findByLabelText('Workout actions');
    clickCancelWorkout();
    await screen.findByText('Dashboard content');
    await act(async () => resolveActive([cancellationWorkout]));
    expect(screen.queryByRole('button', { name: 'Resume' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Resume session' })).toBeNull();
});
it('leaves the workout active when cancellation confirmation is declined', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(false);
    localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify(cancellationWorkout));
    vi.mocked(api).mockImplementation(async path => baseResponse(path));
    render(<WorkoutApp user={athlete}/>);
    await screen.findByLabelText('Workout actions');
    await act(async () => clickCancelWorkout());
    expect(screen.getByRole('button', { name: 'Pause session' }).hasAttribute('disabled')).toBe(false);
    expect(vi.mocked(api).mock.calls.some(([, options]) => options?.method === 'DELETE')).toBe(false);
    expect(localStorage.getItem(accountKey(ACTIVE_WORKOUT_KEY))).not.toBeNull();
});

it('retains the active editor and explains a rejected finish instead of silently restoring it later', async () => {
    localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify(cancellationWorkout));
    let reject = true;
    vi.mocked(api).mockImplementation(async (path, options) => {
        if (options?.method === 'PUT' && reject) throw new Error('HTTP 403: Invalid request origin.');
        if (path === '/workouts/active') return reject ? [cancellationWorkout] : [];
        return baseResponse(path);
    });
    render(<WorkoutApp user={athlete}/>);
    fireEvent.click(await screen.findByRole('button', {name:'Finish workout ✓'}));
    expect((await screen.findByRole('alert')).textContent).toContain('HTTP 403: Invalid request origin.');
    expect(screen.queryByText('Dashboard content')).toBeNull();
    expect(localStorage.getItem(accountKey(ACTIVE_WORKOUT_KEY))).not.toBeNull();
    reject = false;
    fireEvent.click(await screen.findByRole('button', {name:'Finish workout ✓'}));
    await screen.findByText('Dashboard content');
    expect(localStorage.getItem(accountKey(ACTIVE_WORKOUT_KEY))).toBeNull();
    expect(screen.queryByRole('button', {name:'Resume'})).toBeNull();
});
it('does not restore a cached active workout that is already completed on the server', async () => {
    localStorage.setItem(accountKey(ACTIVE_WORKOUT_KEY), JSON.stringify(cancellationWorkout));
    vi.mocked(api).mockImplementation(async path => path === '/workouts' ? [{...cancellationWorkout,completed:true}] : path === '/workouts/active' ? [] : baseResponse(path));
    render(<WorkoutApp user={athlete}/>);
    await screen.findByRole('heading', {name:'Choose workout'});
    expect(localStorage.getItem(accountKey(ACTIVE_WORKOUT_KEY))).toBeNull();
    expect(screen.queryByRole('button', {name:'Pause session'})).toBeNull();
});
