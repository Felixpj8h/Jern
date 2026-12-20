// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { WorkoutLogger } from './WorkoutLogger';
import { api } from '../../shared/api/client';
import type { Workout } from './types';
import { workoutWriterId } from './session';
import { useState } from 'react';
import { setWorkoutPreferences } from './workoutPreferences';

vi.mock('../../shared/api/client', () => ({ api: vi.fn().mockResolvedValue({}), API: '/api/v1' }));
afterEach(() => { cleanup(); localStorage.clear(); vi.useRealTimers(); vi.clearAllMocks(); vi.unstubAllGlobals(); });

const original: Workout = { id: 42, name: 'Upper', completed: true, performed_on: '2026-10-18', exercises: [] };
const props = { folders: [], active: [], start: vi.fn(), startAdHoc: vi.fn(), setWorkout: vi.fn(), editing: true, finish: vi.fn(), saveEdit: vi.fn() };

it('logs adjustments against the workout weigh-in and accepts seconds for holds', () => {
    function Harness() {
        const [workout, update] = useState<Workout>({ ...original, body_weight: 78, exercises: [
            { name: 'Pull-up', tracking: 'full', sets: [{ weight: 78, reps: 8, calisthenics: { mode: 'bodyweight' } }] },
            { name: 'Plank', tracking: 'hold', sets: [{ weight: 0, reps: 0, calisthenics: { mode: 'bodyweight', seconds: 30 } }] },
        ] });
        return <WorkoutLogger {...props} workout={workout} setWorkout={update}/>;
    }
    render(<Harness/>);
    expect(screen.getByText('Bodyweight · 78 kg')).toBeTruthy();
    const mode = screen.getByLabelText('Pull-up set 1 load');
    fireEvent.change(mode, { target: { value: 'added' } });
    fireEvent.change(screen.getByLabelText('Pull-up set 1 added kg'), { target: { value: '10' } });
    expect(screen.getByText('88 kg total')).toBeTruthy();
    fireEvent.change(mode, { target: { value: 'assisted' } });
    fireEvent.change(screen.getByLabelText('Pull-up set 1 assisted kg'), { target: { value: '15' } });
    expect(screen.getByText('63 kg total')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /Next exercise/ }));
    const seconds = screen.getByLabelText('Plank set 1 seconds');
    fireEvent.change(seconds, { target: { value: '65' } });
    expect(seconds).toHaveValue('65');
    expect(screen.queryByLabelText('Plank set 1 reps')).toBeNull();
});

it('uses the acknowledged background-save revision after resuming', async () => {
    vi.useFakeTimers();
    const active = { ...original, completed: false, revision: 1 };
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ ...active, revision: 2 }) }));
    const view = render(<WorkoutLogger {...props} editing={false} workout={active}/>);
    await act(async () => window.dispatchEvent(new Event('pagehide')));
    view.rerender(<WorkoutLogger {...props} editing={false} workout={{ ...active, name: 'Resumed' }}/>);
    await act(() => vi.advanceTimersByTimeAsync(400));
    const save = vi.mocked(api).mock.calls.find(([path, options]) => path === '/workouts/42' && options?.method === 'PATCH');
    expect(JSON.parse(save![1]!.body as string)).toMatchObject({ revision: 2, name: 'Resumed', intent: 'draft' });
});

it('shares an in-flight background save with autosave and finish', async () => {
    vi.useFakeTimers();
    const active = { ...original, completed: false, revision: 1 };
    let resolveBackground!: (value: Response) => void;
    const background = new Promise<Response>(resolve => { resolveBackground = resolve; });
    const fetch = vi.fn().mockReturnValue(background);
    vi.stubGlobal('fetch', fetch);
    const finish = vi.fn().mockResolvedValue(undefined);
    render(<WorkoutLogger {...props} editing={false} workout={active} finish={finish}/>);
    fireEvent(window, new Event('pagehide'));
    fireEvent(window, new Event('pagehide'));
    expect(fetch).toHaveBeenCalledTimes(1);
    await act(() => vi.advanceTimersByTimeAsync(400));
    expect(vi.mocked(api).mock.calls.filter(([, options]) => options?.method === 'PATCH')).toHaveLength(0);
    fireEvent.click(screen.getByRole('button', { name: /Finish workout/ }));
    expect(finish).not.toHaveBeenCalled();
    await act(async () => resolveBackground({ ok: true, json: async () => ({ ...active, revision: 2 }) } as Response));
    expect(finish).toHaveBeenCalledWith(expect.objectContaining({ revision: 2 }));
    expect(vi.mocked(api).mock.calls.filter(([, options]) => options?.method === 'PATCH')).toHaveLength(0);
});

it('retries a background save quietly when Android cut the network', async () => {
    vi.useFakeTimers();
    let visibility: DocumentVisibilityState = 'visible';
    vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => visibility);
    const active = { ...original, completed: false, revision: 3 };
    const fetch = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));
    vi.stubGlobal('fetch', fetch);
    vi.mocked(api).mockResolvedValue({ ...active, revision: 4 });
    render(<WorkoutLogger {...props} editing={false} workout={active}/>);
    visibility = 'hidden';
    await act(async () => document.dispatchEvent(new Event('visibilitychange')));
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('alert')).toBeNull();
    expect(vi.mocked(api).mock.calls.filter(([, options]) => options?.method === 'PATCH')).toHaveLength(0);
    visibility = 'visible';
    await act(async () => document.dispatchEvent(new Event('visibilitychange')));
    const retries = vi.mocked(api).mock.calls.filter(([path, options]) => path === '/workouts/42' && options?.method === 'PATCH');
    expect(retries).toHaveLength(1);
    expect(JSON.parse(retries[0][1]!.body as string)).toMatchObject({ revision: 3, intent: 'draft' });
    expect(screen.queryByRole('alert')).toBeNull();
    // Nothing is retried again once the save went through.
    await act(async () => document.dispatchEvent(new Event('visibilitychange')));
    expect(vi.mocked(api).mock.calls.filter(([, options]) => options?.method === 'PATCH')).toHaveLength(1);
});

it('still reports a background save the server rejected', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 409 }));
    render(<WorkoutLogger {...props} editing={false} workout={{ ...original, completed: false, revision: 1 }}/>);
    await act(async () => window.dispatchEvent(new Event('pagehide')));
    expect((await screen.findByRole('alert')).textContent).toContain('HTTP 409');
});

it('does not reuse another workout\'s acknowledged revision', async () => {
    vi.useFakeTimers();
    const view = render(<WorkoutLogger {...props} workout={{ ...original, revision: 1 }} acknowledgedRevision={9}/>);
    const nextWorkout = { ...original, id: 43, revision: 2 };
    view.rerender(<WorkoutLogger {...props} workout={nextWorkout}/>);
    view.rerender(<WorkoutLogger {...props} workout={{ ...nextWorkout, name: 'Edited name' }}/>);
    await act(() => vi.advanceTimersByTimeAsync(400));
    const save = vi.mocked(api).mock.calls.find(([path, options]) => path === '/workouts/43' && options?.method === 'PATCH');
    expect(JSON.parse(save![1]!.body as string).revision).toBe(2);
});

it('retries a visible autosave failure on reconnect without further edits', async () => {
    vi.useFakeTimers();
    const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible');
    let saves = 0;
    vi.mocked(api).mockImplementation(async (path, options) => {
        if (path === '/workouts/42' && options?.method === 'PATCH' && ++saves === 1) throw new TypeError('Failed to fetch');
        return {};
    });
    const current = { ...original, completed: false, revision: 1 };
    render(<WorkoutLogger {...props} workout={current} editing={false}/>);
    await act(() => vi.advanceTimersByTimeAsync(400));
    expect(screen.getByRole('alert')).toHaveTextContent('retry when connected');
    await act(async () => window.dispatchEvent(new Event('online')));
    expect(vi.mocked(api).mock.calls.filter(([path, options]) => path === '/workouts/42' && options?.method === 'PATCH')).toHaveLength(2);
    expect(screen.queryByRole('alert')).toBeNull();
    visibility.mockRestore();
});

it('adds a warm-up before working sets and preserves it on remount', () => {
    let saved: Workout = { ...original, exercises: [{ name: 'Squat', sets: [{ weight: 60, reps: 8, completed: true }] }] };
    function Harness({ initial }: { initial: Workout }) {
        const [workout, update] = useState(initial);
        return <WorkoutLogger {...props} workout={workout} setWorkout={next => { saved = next; update(next); }}/>;
    }
    const view = render(<Harness initial={saved}/>);
    fireEvent.click(screen.getByRole('button', { name: /Add warm-up set/ }));
    expect(saved.exercises[0].sets?.map(set => Boolean(set.is_warmup))).toEqual([true, false]);
    expect(screen.getByText('Warm-up')).toBeTruthy();
    expect(screen.getByRole('progressbar').getAttribute('aria-valuetext')).toBe('1 of 1 sets completed');
    view.unmount();
    render(<Harness initial={saved}/>);
    expect(screen.getByText('Warm-up')).toBeTruthy();
});

it('pairs an existing exercise, switches to it, and unlinks both', () => {
    let saved: Workout = { ...original, exercises: [{ name: 'Squat', sets: [] }, { name: 'Lunge', sets: [] }] };
    function Harness() {
        const [workout, update] = useState(saved);
        return <WorkoutLogger {...props} workout={workout} setWorkout={next => { saved = next; update(next); }}/>;
    }
    render(<Harness/>);
    fireEvent.click(screen.getByRole('button', { name: /Add superset/ }));
    expect(screen.queryByRole('button', { name: 'Lunge' })).toBeNull();
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search exercises' }), { target: { value: 'Lunge' } });
    fireEvent.click(screen.getByRole('button', { name: 'Pair with Lunge in this workout' }));
    expect(saved.exercises[0].superset_id).toBe(saved.exercises[1].superset_id);
    fireEvent.click(screen.getByRole('button', { name: 'Switch exercise' }));
    expect(screen.getByRole('button', { name: 'Switch exercise' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Unlink superset' }));
    expect(saved.exercises.every(item => item.superset_id === null)).toBe(true);
});

it('pauses an active session with the latest workout without finishing it', async () => {
    const pause = vi.fn().mockResolvedValue(undefined);
    const activeWorkout = { ...original, completed: false, note: 'Latest changes' };
    render(<WorkoutLogger {...props} workout={activeWorkout} editing={false} pause={pause}/>);
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Pause session' })));
    expect(pause).toHaveBeenCalledExactlyOnceWith(activeWorkout);
    expect(props.finish).not.toHaveBeenCalled();
});

it('keeps the editor open and offers retry if pausing fails', async () => {
    const pause = vi.fn().mockRejectedValue(new Error('Offline'));
    render(<WorkoutLogger {...props} workout={{ ...original, completed: false }} editing={false} pause={pause}/>);
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Pause session' })));
    expect(screen.getByRole('alert').textContent).toContain('Please try pausing again');
    expect((screen.getByRole('button', { name: 'Pause session' }) as HTMLButtonElement).disabled).toBe(false);
});

it('does not offer pause when editing a completed session', () => {
    render(<WorkoutLogger {...props} workout={original} pause={vi.fn()}/>);
    expect(screen.queryByRole('button', { name: 'Pause session' })).toBeNull();
});

it('tracks set completion, saves it, and restores progress on remount', async () => {
    const changed = vi.fn();
    const initial: Workout = { ...original, completed: false, exercises: [{ name: 'Squat', sets: [{ weight: 60, reps: 8 }, { weight: 60, reps: 8 }] }] };
    function Harness({ initialWorkout }: { initialWorkout: Workout }) {
        const [workout, update] = useState(initialWorkout);
        return <WorkoutLogger {...props} editing={false} workout={workout} setWorkout={next => { changed(next); update(next); }}/>;
    }
    const view = render(<Harness initialWorkout={initial}/>);
    fireEvent.click(screen.getByRole('checkbox', { name: 'Complete Squat set 1' }));
    expect(screen.getByRole('progressbar').getAttribute('aria-valuenow')).toBe('0.5');
    fireEvent.click(screen.getByRole('checkbox', { name: 'Complete Squat set 2' }));
    expect(screen.getByText('1 of 1 exercises')).toBeTruthy();
    const saved = changed.mock.lastCall![0] as Workout;
    view.unmount();
    render(<Harness initialWorkout={saved}/>);
    expect((screen.getByRole('checkbox', { name: 'Complete Squat set 1' }) as HTMLInputElement).checked).toBe(true);
    expect(screen.getByRole('progressbar').getAttribute('aria-valuenow')).toBe('1');
    fireEvent.click(screen.getByRole('checkbox', { name: 'Complete Squat set 1' }));
    expect(screen.getByText('0 of 1 exercises')).toBeTruthy();
});

it('shows removal controls in edit mode for warm-up and working sets and restores logging when done', () => {
    function Harness() {
        const [workout, update] = useState<Workout>({ ...original, completed: false, exercises: [{ name: 'Squat', sets: [
            { weight: 40, reps: 8, is_warmup: true }, { weight: 60, reps: 8, completed: true }, { weight: 65, reps: 8, is_warmup: false },
        ] }] });
        return <WorkoutLogger {...props} workout={workout} setWorkout={update} editing={false}/>;
    }
    render(<Harness/>);
    const menu = screen.getByLabelText('Squat actions');
    fireEvent.click(menu);
    expect(screen.queryByRole('button', { name: /^Remove Squat/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Edit exercise' }));
    expect(screen.getByRole('button', { name: 'Done' })).toHaveFocus();
    expect(screen.getAllByRole('button', { name: /^Remove Squat/ })).toHaveLength(3);
    fireEvent.click(screen.getByRole('button', { name: 'Remove Squat warm-up 1' }));
    fireEvent.click(screen.getByRole('button', { name: 'Remove Squat set 2' }));
    expect(screen.queryByRole('checkbox')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(menu).toHaveFocus();
    expect(screen.queryByRole('button', { name: /^Remove Squat/ })).toBeNull();
    expect(screen.getAllByRole('checkbox')).toHaveLength(1);
    expect(screen.getByRole('checkbox', { name: 'Complete Squat set 1' })).toBeChecked();
    expect(screen.getByRole('textbox', { name: 'Squat set 1 weight in kg' })).toHaveValue('60');
    expect(screen.getByText('1 of 1 exercises')).toBeTruthy();
});

it('opens exercise search from the full-width Add exercise button', () => {
    render(<WorkoutLogger {...props} workout={{ ...original, completed: false }} editing={false}/>);
    fireEvent.click(screen.getByRole('button', { name: '＋ Add exercise' }));
    expect(screen.getByRole('dialog', { name: 'Add exercise' })).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByRole('searchbox', { name: 'Search exercises' }));
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();
});

it('replaces an exercise, restores its original data, and offers the last substitute without searching', async () => {
    const changed = vi.fn();
    const replacement = { id: 8, name: 'Cable row', primary_muscle: 'Lats', equipment: 'Cable' };
    const bench = { cached_exercise_id: 7, name: 'Bench press', note: 'Use a narrow grip', rest_seconds: 120,
        primary_muscle: 'Primary: Pectoralis major · Secondary: Anterior deltoid, Triceps brachii, Pectoralis minor',
        sets: [{ weight: 65, reps: 8, exertion: 9, completed: true }, { weight: 60, reps: 10 }] };
    vi.mocked(api).mockImplementation(async path => {
        if (path.startsWith('/exercises?q=')) return [replacement];
        if (path.startsWith('/exercises/8/progress')) return { sessions: [{ performed_on: '2026-10-12', sets: [{ weight: 35, reps: 8 }] }], personal_best_weight: 35, personal_best_1rm: 44 };
        return {};
    });
    function Harness() {
        const [workout, update] = useState<Workout>({ ...original, completed: false, exercises: [bench] });
        return <WorkoutLogger {...props} editing={false} workout={workout} setWorkout={next => { changed(next); update(next); }}/>;
    }
    render(<Harness/>);
    fireEvent.click(screen.getByRole('button', { name: /Substitute/ }));
    fireEvent.change(screen.getByLabelText('Search replacement exercise'), { target: { value: 'row' } });
    fireEvent.click(await screen.findByRole('button', { name: /Cable row.*Replace/ }));
    // The search ranks exercises related to Bench press first.
    expect(vi.mocked(api)).toHaveBeenCalledWith('/exercises?q=row&related_to=7', expect.anything());
    const saved = changed.mock.lastCall![0] as Workout;
    expect(saved.exercises).toHaveLength(1);
    expect(saved.exercises[0]).toMatchObject({ exercise_id: 8, name: 'Cable row', rest_seconds: 120, sets: [{ weight: 0, reps: 8 }, { weight: 0, reps: 10 }] });
    expect(saved.exercises[0].cached_exercise_id).toBeUndefined();
    expect(saved.exercises[0].sets?.[0].exertion).toBeUndefined();
    expect(await screen.findByText('35 kg × 8')).toBeTruthy();
    // The substitute's empty sets take its last weights, and reverting needs no confirmation.
    await waitFor(() => expect(changed.mock.lastCall![0].exercises[0].sets).toEqual([{ weight: 35, reps: 8 }, { weight: 35, reps: 10 }]));
    expect(screen.queryByRole('button', { name: 'Substitute' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Revert to Bench press' }));
    expect(changed.mock.lastCall![0].exercises).toEqual([{ ...bench, primary_muscle: 'Pectoralis major', superset_id: undefined }]);
    expect(screen.getByRole('checkbox', { name: 'Complete Bench press set 1' })).toBeChecked();

    vi.mocked(api).mockClear();
    fireEvent.click(screen.getByRole('button', { name: 'Substitute' }));
    const shortcut = screen.getByRole('button', { name: /Cable row.*Last substitute.*Replace/ });
    expect(shortcut).toHaveFocus();
    fireEvent.click(shortcut);
    expect(screen.getByRole('button', { name: 'Revert to Bench press' })).toBeTruthy();
    expect(vi.mocked(api).mock.calls.some(([path]) => path.startsWith('/exercises?q='))).toBe(false);
});

it('can revert a saved substitution without restoring an old superset link or discarding logged data without confirmation', () => {
    const bench = { exercise_id: 7, name: 'Bench press', superset_id: 'old-pair', sets: [{ weight: 40, reps: 8 }] };
    const substitute = { exercise_id: 8, name: 'Cable row', superset_id: null, sets: [{ weight: 30, reps: 10, completed: true }], substituted_from: bench };
    const confirmed = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true);
    vi.stubGlobal('confirm', confirmed);
    render(<WorkoutLogger {...props} editing={false} workout={{ ...original, completed: false, exercises: [substitute] }}/>);
    const revert = screen.getByRole('button', { name: 'Revert to Bench press' });
    fireEvent.click(revert);
    expect(props.setWorkout).not.toHaveBeenCalled();
    fireEvent.click(revert);
    expect(props.setWorkout).toHaveBeenCalledWith(expect.objectContaining({ exercises: [{ ...bench, superset_id: null }] }));
});

it('cancels substitution without changing the exercise', () => {
    render(<WorkoutLogger {...props} editing={false} workout={{ ...original, completed: false, exercises: [{ exercise_id: 7, name: 'Bench press', sets: [] }] }}/>);
    fireEvent.click(screen.getByRole('button', { name: /Substitute/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Cancel substitution' }));
    expect(props.setWorkout).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: /Exercise 1 of 1.*Bench press/ })).toBeTruthy();
});

it('debounces edits to completed workouts and preserves completion', async () => {
    vi.useFakeTimers();
    const view = render(<WorkoutLogger {...props} workout={original}/>);
    view.rerender(<WorkoutLogger {...props} workout={{ ...original, name: 'Upper updated' }}/>);
    await act(() => vi.advanceTimersByTimeAsync(200));
    const latest = { ...original, name: 'Upper final' };
    view.rerender(<WorkoutLogger {...props} workout={latest}/>);
    await act(() => vi.advanceTimersByTimeAsync(399));
    expect(vi.mocked(api).mock.calls.filter(([, options]) => options?.method === 'PATCH')).toHaveLength(0);
    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(api).toHaveBeenCalledWith('/workouts/42', { method: 'PATCH', body: JSON.stringify({ ...latest, writer_id: workoutWriterId(), intent: "edit" }) });
    expect(props.saveEdit).not.toHaveBeenCalled();
});

it('saves a pending completed-workout edit when leaving before the delay', () => {
    vi.useFakeTimers();
    const view = render(<WorkoutLogger {...props} workout={original}/>);
    const latest = { ...original, note: 'Updated note' };
    view.rerender(<WorkoutLogger {...props} workout={latest}/>);
    view.unmount();
    expect(api).toHaveBeenCalledWith('/workouts/42', { method: 'PATCH', body: JSON.stringify({ ...latest, writer_id: workoutWriterId(), intent: "edit" }) });
});

it('looks past zero-weight and empty sessions for the latest recorded weight', async () => {
    const session = (performed_on: string, weight: number) => ({ workout_id: 1, performed_on, workout_name: 'Other routine', sets: [{ weight, reps: 8 }], volume: weight * 8, best_weight: weight, estimated_1rm: weight });
    vi.mocked(api).mockResolvedValueOnce({ 7: {
        sessions: [session('2026-10-17', 0), { ...session('2026-10-16', 0), sets: [] }, session('2026-10-15', 65), session('2026-10-12', 60)],
        personal_best_weight: 65, personal_best_1rm: 82,
    } });
    render(<WorkoutLogger {...props} workout={{ ...original, exercises: [{ cached_exercise_id: 7, name: 'Bench press', sets: [] }] }}/>);
    expect(await screen.findByText('65 kg × 8')).toBeTruthy();
    fireEvent.click(screen.getByText('Last time'));
    expect(screen.getByText('2026-10-15')).toBeTruthy();
    expect(screen.queryByText('2026-10-17')).toBeNull();
});

it('hides Last time when no session has a recorded weight', async () => {
    vi.mocked(api).mockResolvedValueOnce({ 7: {
        sessions: [{ performed_on: '2026-10-17', sets: [{ weight: 0, reps: 8 }] }],
        personal_best_weight: 0, personal_best_1rm: 0,
    } });
    await act(async () => {
        render(<WorkoutLogger {...props} workout={{ ...original, exercises: [{ cached_exercise_id: 7, name: 'Bench press', sets: [] }] }}/>);
    });
    expect(screen.queryByText('Last time')).toBeNull();
});

const navigationWorkout: Workout = { ...original, completed: false, exercises: [
    { name: 'Squat', sets: [{ weight: 60, reps: 8 }, { weight: 60, reps: 8 }] },
    { name: 'Bench', sets: [{ weight: 40, reps: 8 }] },
    { name: 'Row', sets: [] },
] };
function NavigationHarness() {
    const [workout, update] = useState(navigationWorkout);
    return <WorkoutLogger {...props} workout={workout} setWorkout={update} editing={false}/>;
}
it('navigates boundaries without completing or automatically advancing and reviews explicitly', () => {
    render(<NavigationHarness/>);
    expect(screen.getByRole('button', { name: /Previous/ })).toBeDisabled();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Complete Squat set 1' }));
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '0.5');
    fireEvent.click(screen.getByRole('checkbox', { name: 'Complete Squat set 2' }));
    expect(screen.getByText('Exercise 1 of 3')).toBeTruthy();
    expect(screen.getByRole('button', {name: /Next exercise/})).toHaveClass('ready');
    fireEvent.click(screen.getByRole('button', {name: /Next exercise/}));
    expect(screen.queryByLabelText('Complete Squat set 1')).toBeNull();
    expect(screen.getByText('Exercise 2 of 3')).toBeTruthy();
    expect(screen.getByRole('button', {name: /Next exercise/})).not.toHaveClass('ready');
    fireEvent.click(screen.getByRole('button', {name: /Next exercise/}));
    fireEvent.click(screen.getByRole('button', {name: 'Review workout'}));
    expect(screen.getByRole('dialog', {name: 'Workout review'})).toBeTruthy();
    expect(props.finish).not.toHaveBeenCalled();
});
it('jumps by segments and overview while keeping selection distinct from completion', () => {
    render(<NavigationHarness/>);
    fireEvent.click(screen.getByRole('button', {name: /Exercise 3: Row/}));
    fireEvent.click(screen.getByRole('button', {name: /Exercise 3 of 3/}));
    expect(screen.getByRole('button', {name: /03\s*Row.*Not started.*Selected/})).toHaveAttribute('aria-current','step');
    fireEvent.click(screen.getByRole('button', {name: /02\s*Bench.*Not started/}));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(screen.getByText('Exercise 2 of 3')).toBeTruthy();
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow','0');
});
it('traps overview focus, dismisses with Escape and restores the selector', () => {
    render(<NavigationHarness/>);
    const selector = screen.getByRole('button', {name: /Exercise 1 of 3/});
    selector.focus(); fireEvent.click(selector);
    const close = screen.getByRole('button', {name:'Close exercise overview'});
    expect(document.activeElement).toBe(close);
    fireEvent.keyDown(close,{key:'Tab',shiftKey:true});
    expect(document.activeElement).toBe(screen.getByRole('button', {name: /03\s*Row/}));
    fireEvent.keyDown(document,{key:'Escape'});
    expect(document.activeElement).toBe(selector);
});
it('restores selected exercise and saved scroll after remount and isolates workouts', async () => {
    const scrollTo = vi.spyOn(window,'scrollTo').mockImplementation(() => {});
    const first = render(<NavigationHarness/>);
    fireEvent.click(screen.getByRole('button', {name:/Exercise 2: Bench/}));
    Object.defineProperty(window,'scrollY',{value:320,configurable:true});
    fireEvent.scroll(window);
    first.unmount();
    const second = render(<NavigationHarness/>);
    expect(screen.getByText('Exercise 2 of 3')).toBeTruthy();
    await act(async () => { await new Promise(resolve => requestAnimationFrame(resolve)); });
    expect(scrollTo).toHaveBeenCalledWith({top:320,behavior:'instant'});
    second.unmount();
    render(<WorkoutLogger {...props} workout={{...navigationWorkout,id:99}} editing={false}/>);
    expect(screen.getByText('Exercise 1 of 3')).toBeTruthy();
    scrollTo.mockRestore();
    Object.defineProperty(window,'scrollY',{value:0,configurable:true});
});


it('retains the selected exercise when earlier exercises are removed and clamps after its removal', () => {
    const view = render(<WorkoutLogger {...props} workout={navigationWorkout} editing={false}/>);
    fireEvent.click(screen.getByRole('button', {name:/Exercise 2: Bench/}));
    view.rerender(<WorkoutLogger {...props} workout={{...navigationWorkout, exercises:navigationWorkout.exercises.slice(1)}} editing={false}/>);
    expect(screen.getByText('Exercise 1 of 2')).toBeTruthy();
    expect(screen.getByLabelText('Complete Bench set 1')).toBeTruthy();
    view.rerender(<WorkoutLogger {...props} workout={{...navigationWorkout,exercises:[]}} editing={false}/>);
    expect(screen.queryByRole('button',{name:/Next exercise/})).toBeNull();
    expect(screen.getByText(/No exercises yet/)).toBeTruthy();
});
it('keeps a setless exercise incomplete, including after adding and removing its only set', () => {
    render(<NavigationHarness/>);
    fireEvent.click(screen.getByRole('button',{name:/Exercise 3: Row/}));
    expect(screen.getByRole('button',{name:'Review workout'})).not.toHaveClass('ready');
    fireEvent.click(screen.getByRole('button',{name:/Add set/}));
    fireEvent.click(screen.getByLabelText('Complete Row set 1'));
    expect(screen.getByRole('button',{name:'Review workout'})).toHaveClass('ready');
    fireEvent.click(screen.getByLabelText('Row actions'));
    fireEvent.click(screen.getByRole('button',{name:'Edit exercise'}));
    fireEvent.click(screen.getByRole('button',{name:'Remove Row set 1'}));
    expect(screen.getByRole('button',{name:'Done'})).toHaveFocus();
    expect(screen.getByRole('button',{name:'Review workout'})).not.toHaveClass('ready');
    expect(screen.getByRole('button',{name:/Exercise 3: Row, Not started, 0 of 0/})).toBeTruthy();
    fireEvent.click(screen.getByRole('button',{name:/Exercise 2: Bench/}));
    expect(screen.queryByRole('button',{name:/Remove Bench set/})).toBeNull();
    expect(screen.getByRole('checkbox',{name:'Complete Bench set 1'})).toBeTruthy();
});

it('reviews workout stats from checked sets only and finishes explicitly', () => {
    const finish = vi.fn();
    const workout: Workout = { ...navigationWorkout, exercises: [
        { name: 'Squat', sets: [{ weight: 42.5, reps: 8, completed: true }, { weight: 100, reps: 20, completed: false }] },
        { name: 'Bench', sets: [{ weight: 20.25, reps: 5, completed: true }] },
        { name: 'Row', sets: [] },
    ] };
    render(<WorkoutLogger {...props} workout={workout} editing={false} finish={finish}/>);
    fireEvent.click(screen.getByRole('button', {name:/Exercise 3: Row/}));
    const trigger = screen.getByRole('button', {name:'Review workout'});
    trigger.focus(); fireEvent.click(trigger);
    expect(screen.getByRole('dialog', {name:'Workout review'})).toBeTruthy();
    const stat = (label: string) => screen.getByText(label).parentElement!.querySelector('dd')!;
    expect(stat('Exercises completed')).toHaveTextContent('1 / 3');
    expect(stat('Sets completed')).toHaveTextContent('2 / 3');
    expect(stat('Total reps')).toHaveTextContent('13');
    expect(stat('Volume lifted')).toHaveTextContent('441.25 kg');
    expect(finish).not.toHaveBeenCalled();
    fireEvent.keyDown(document, {key:'Escape'});
    expect(document.activeElement).toBe(trigger);
    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole('button', {name:'Finish workout'}));
    expect(finish).toHaveBeenCalledExactlyOnceWith(workout);
});
it('lists exercises with unchecked sets in the review and jumps to the first unchecked set', async () => {
    const workout: Workout = { ...navigationWorkout, exercises: [
        { name: 'Squat', sets: [{ weight: 40, reps: 8, completed: false, is_warmup: true }, { weight: 60, reps: 8, completed: true }, { weight: 60, reps: 8, completed: false }] },
        { name: 'Bench', sets: [{ weight: 20, reps: 5, completed: true }] },
        { name: 'Row', sets: [] },
    ] };
    render(<WorkoutLogger {...props} workout={workout} editing={false}/>);
    fireEvent.click(screen.getByRole('button', {name:/Exercise 3: Row/}));
    fireEvent.click(screen.getByRole('button', {name:'Review workout'}));
    const missing = screen.getByRole('region', {name:'Unchecked exercises'});
    expect(missing).toHaveTextContent('1 exercise has unchecked sets');
    expect(within(missing).queryByRole('button', {name:/Bench/})).toBeNull();
    expect(within(missing).queryByRole('button', {name:/Row/})).toBeNull();
    fireEvent.click(within(missing).getByRole('button', {name:'Go to Squat, 1 of 2 sets unchecked'}));
    expect(screen.queryByRole('dialog', {name:'Workout review'})).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('checkbox', {name:'Complete Squat set 2'})));
});
it('hides the unchecked list when every set is checked', () => {
    const workout: Workout = { ...navigationWorkout, exercises: [{ name: 'Squat', sets: [{ weight: 60, reps: 8, completed: true }] }] };
    render(<WorkoutLogger {...props} workout={workout} editing={false}/>);
    fireEvent.click(screen.getByRole('button', {name:'Review workout'}));
    expect(screen.queryByRole('region', {name:'Unchecked exercises'})).toBeNull();
});
it('shows personal records in the review of a live workout only', async () => {
    vi.mocked(api).mockImplementation(async path => {
        if (path.endsWith('/exercise-progress')) return { 7: {
            exercise: { id: 7, name: 'Squat', equipment: 'Barbell' }, personal_best_weight: 60, personal_best_1rm: 76,
            sessions: [{ workout_id: 1, performed_on: '2026-10-10', workout_name: 'Legs', sets: [{ weight: 60, reps: 8 }], volume: 480, best_weight: 60, estimated_1rm: 76 }],
        } };
        if (path.startsWith('/workouts/42/volume-record')) return { best_volume: 400, performed_on: '2026-10-10', sessions: 1 };
        return {};
    });
    const workout: Workout = { ...navigationWorkout, name: 'Legs', exercises: [{ cached_exercise_id: 7, name: 'Squat', sets: [
        { weight: 62.5, reps: 8, completed: true }, { weight: 100, reps: 8, completed: false },
    ] }] };
    render(<WorkoutLogger {...props} workout={workout} editing={false}/>);
    await waitFor(() => expect(vi.mocked(api).mock.calls.some(([path]) => path === '/workouts/42/volume-record?name=Legs')).toBe(true));
    fireEvent.click(screen.getByRole('button', {name:'Review workout'}));
    const records = await screen.findByRole('region', {name:'New personal records'});
    expect(records).toHaveTextContent('3 new personal records');
    expect(within(records).getAllByRole('listitem').map(item => item.textContent)).toEqual([
        'LegsWorkout volume500 kgwas 400 kg', 'SquatHeaviest weight62.5 kgwas 60 kg', 'SquatExercise volume500 kgwas 480 kg',
    ]);
    const volume = screen.getByText('Volume lifted');
    expect(volume.parentElement).toHaveClass('record');
    expect(volume).toHaveTextContent('Volume liftedPR');

    cleanup(); vi.mocked(api).mockClear();
    render(<WorkoutLogger {...props} workout={{ ...workout, completed: true }} editing/>);
    await waitFor(() => expect(vi.mocked(api).mock.calls.some(([path]) => path.endsWith('/exercise-progress'))).toBe(true));
    fireEvent.click(screen.getByRole('button', {name:'Review workout'}));
    expect(screen.queryByRole('region', {name:'New personal records'})).toBeNull();
    expect(screen.getByText('Volume lifted').parentElement).not.toHaveClass('record');
    expect(vi.mocked(api).mock.calls.some(([path]) => path.includes('/volume-record'))).toBe(false);
});
it('keeps statistics out of the exercise selector overview', () => {
    render(<NavigationHarness/>);
    fireEvent.click(screen.getByRole('button', {name:/Exercise 1 of 3/}));
    expect(screen.getByRole('dialog',{name:'Exercise overview'})).toBeTruthy();
    expect(screen.queryByRole('region',{name:'Workout statistics'})).toBeNull();
});


it.each([
    { index: 0, removed: 'Squat', next: 'Bench', position: 'Exercise 1 of 2' },
    { index: 1, removed: 'Bench', next: 'Row', position: 'Exercise 2 of 2' },
    { index: 2, removed: 'Row', next: 'Bench', position: 'Exercise 2 of 2' },
])('removes $removed from the active workout and selects $next', async ({index, removed, next, position}) => {
    render(<NavigationHarness/>);
    fireEvent.click(screen.getByRole('button', {name:new RegExp(`Exercise ${index + 1}: ${removed}`)}));
    fireEvent.click(screen.getByLabelText(`${removed} actions`));
    fireEvent.click(screen.getByRole('button', {name:'Remove exercise'}));
    expect(screen.getByText(position)).toBeTruthy();
    expect(screen.queryByRole('button', {name:new RegExp(`Exercise [0-9]+: ${removed}`)})).toBeNull();
    expect(screen.getByRole('button', {name:new RegExp(`Exercise [0-9]+: ${next}`)})).toHaveAttribute('aria-current','step');
    expect(navigationWorkout.exercises).toHaveLength(3);
    await act(async () => { await new Promise(resolve => requestAnimationFrame(resolve)); });
    expect(document.activeElement).toHaveClass('session-exercise-toggle');
});
it('removes the only exercise, stops its timer and autosaves an empty workout', async () => {
    vi.useFakeTimers();
    function Harness() {
        const [workout, update] = useState<Workout>({...navigationWorkout, exercises:[navigationWorkout.exercises[0]]});
        return <WorkoutLogger {...props} workout={workout} editing={false} setWorkout={update}/>;
    }
    render(<Harness/>);
    fireEvent.click(screen.getByRole('button', {name:/Rest 1:30/}));
    expect(screen.getByRole('timer')).toBeTruthy();
    fireEvent.click(screen.getByLabelText('Squat actions'));
    fireEvent.click(screen.getByRole('button', {name:'Remove exercise'}));
    expect(screen.getByText(/No exercises yet/)).toBeTruthy();
    expect(screen.queryByRole('timer')).toBeNull();
    expect(screen.queryByRole('progressbar')).toBeNull();
    expect(screen.getByRole('button', {name:'＋ Add exercise'})).toBeTruthy();
    await act(() => vi.advanceTimersByTimeAsync(400));
    expect(document.activeElement).toBe(screen.getByRole('button', {name:'＋ Add exercise'}));
    expect(api).toHaveBeenCalledWith('/workouts/42', {method:'PATCH', body:JSON.stringify({...navigationWorkout,exercises:[], writer_id: workoutWriterId(), intent:"draft"})});
});

it('shows cross-routine last weight for an older workout without exercise ID links', async () => {
    vi.mocked(api).mockImplementation(async path => path.endsWith('/exercise-progress') ? {7: {
        exercise:{id:7,name:'Bench press',equipment:'Barbell'},
        sessions:[{workout_id:3,workout_name:'Different routine',performed_on:'2026-10-12',sets:[{weight:42.5,reps:8}]}],
        personal_best_weight:42.5,personal_best_1rm:54,
    }} : {});
    render(<WorkoutLogger {...props} editing={false} workout={{...original,completed:false,exercises:[{name:'  Bench press  ',sets:[]}]}}/>);
    expect(await screen.findByText('42.5 kg × 8')).toBeTruthy();
    expect(screen.getByText('Last time')).toBeTruthy();
});

it('suspends autosave and pagehide saves while cancellation is pending', async () => {
    vi.useFakeTimers();
    let resolveCancel!: () => void;
    const cancel = vi.fn(() => new Promise<void>(resolve => { resolveCancel = resolve; }));
    const fetchSpy = vi.spyOn(window, 'fetch').mockResolvedValue({} as Response);
    render(<WorkoutLogger {...props} editing={false} workout={{...original,completed:false}} cancel={cancel}/>);
    fireEvent.click(screen.getByLabelText('Workout actions'));
    fireEvent.click(screen.getByRole('button', {name:'Cancel workout'}));
    fireEvent(window, new Event('pagehide'));
    await act(() => vi.advanceTimersByTimeAsync(500));
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(vi.mocked(api).mock.calls.some(([, options]) => options?.method === 'PATCH')).toBe(false);
    await act(async () => resolveCancel());
    fetchSpy.mockRestore();
});

it('waits for in-flight autosave before finishing and suppresses further saves', async () => {
    vi.useFakeTimers();
    let resolveSave!: () => void;
    const saved = new Promise<void>(resolve => { resolveSave = resolve; });
    vi.mocked(api).mockImplementation(async (_path, options) => options?.method === 'PATCH' ? saved : {});
    const finish = vi.fn().mockResolvedValue(undefined);
    render(<WorkoutLogger {...props} editing={false} workout={{...original,completed:false}} finish={finish}/>);
    await act(() => vi.advanceTimersByTimeAsync(400));
    fireEvent.click(screen.getByRole('button', {name:'Finish workout ✓'}));
    expect(finish).not.toHaveBeenCalled();
    await act(() => vi.advanceTimersByTimeAsync(500));
    expect(vi.mocked(api).mock.calls.filter(([,options]) => options?.method === 'PATCH')).toHaveLength(1);
    await act(async () => resolveSave());
    expect(finish).toHaveBeenCalledOnce();
});

it('switches progress segments in place while Next still scrolls to the exercise heading', async () => {
    const descriptor = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'scrollIntoView');
    const scrollIntoView = vi.fn();
    Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { configurable:true, value:scrollIntoView });
    try {
        render(<NavigationHarness/>);
        fireEvent.click(screen.getByRole('button', {name:/Exercise 2: Bench/}));
        await act(async () => { await new Promise(resolve => requestAnimationFrame(resolve)); });
        expect(screen.getByText('Exercise 2 of 3')).toBeTruthy();
        expect(scrollIntoView).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole('button', {name:/Next exercise/}));
        await act(async () => { await new Promise(resolve => requestAnimationFrame(resolve)); });
        expect(screen.getByText('Exercise 3 of 3')).toBeTruthy();
        expect(scrollIntoView).toHaveBeenCalledExactlyOnceWith({block:'start'});
    } finally {
        if (descriptor) Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', descriptor);
        else Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView');
    }
});


it.each([
    { selected: 'Bench', move: 'Bench', direction: 'up', order: ['Bench', 'Squat', 'Row'], position: 1 },
    { selected: 'Bench', move: 'Bench', direction: 'down', order: ['Squat', 'Row', 'Bench'], position: 3 },
    { selected: 'Bench', move: 'Squat', direction: 'down', order: ['Bench', 'Squat', 'Row'], position: 1 },
    { selected: 'Bench', move: 'Row', direction: 'up', order: ['Squat', 'Row', 'Bench'], position: 3 },
])('keeps $selected selected when moving $move $direction and autosaves the order', async ({selected, move, direction, order, position}) => {
    vi.useFakeTimers();
    render(<NavigationHarness/>);
    fireEvent.click(screen.getByRole('button', {name: /Exercise 2: Bench/}));
    fireEvent.change(screen.getByLabelText('Bench set 1 weight in kg'), {target: {value: '42.5'}});
    fireEvent.click(screen.getByLabelText('Complete Bench set 1'));
    fireEvent.click(screen.getByRole('button', {name: /Rest 1:30/}));
    fireEvent.click(screen.getByRole('button', {name: /Exercise 2 of 3/}));
    fireEvent.keyDown(screen.getByRole('button', {name: 'Reorder Squat'}), {key: 'ArrowUp'});
    fireEvent.keyDown(screen.getByRole('button', {name: 'Reorder Row'}), {key: 'ArrowDown'});
    fireEvent.keyDown(screen.getByRole('button', {name: 'Reorder ' + move}), {key: direction === 'up' ? 'ArrowUp' : 'ArrowDown'});
    expect(screen.getByRole('dialog', {name: 'Exercise overview'})).toBeTruthy();
    expect([...document.querySelectorAll('.session-overview-row b')].map(item => item.textContent)).toEqual(order);
    fireEvent.keyDown(document, {key: 'Escape'});
    expect(screen.getByText('Exercise ' + position + ' of 3')).toBeTruthy();
    expect(screen.getByRole('button', {name: new RegExp('Exercise ' + position + ': ' + selected)})).toHaveAttribute('aria-current', 'step');
    expect(screen.getByLabelText('Bench set 1 weight in kg')).toHaveValue('42.5');
    expect(screen.getByLabelText('Complete Bench set 1')).toBeChecked();
    expect(screen.getByRole('timer')).toBeTruthy();
    await act(() => vi.advanceTimersByTimeAsync(400));
    const saves = vi.mocked(api).mock.calls.filter(([, options]) => options?.method === 'PATCH');
    const saved = JSON.parse(saves.at(-1)![1]!.body as string) as Workout;
    expect(saved.exercises.map(item => item.name)).toEqual(order);
    expect(saved.exercises.find(item => item.name === 'Bench')?.sets).toEqual([{weight: 42.5, reps: 8, completed: true}]);
    expect(saved.completed).toBe(false);
    expect(JSON.parse(localStorage.getItem('workout-position:42')!).index).toBe(position - 1);
});

it('retains the exact selected entry when a session contains duplicate exercises', () => {
    function Harness() {
        const [workout, update] = useState<Workout>({...navigationWorkout, exercises: [
            {exercise_id: 7, name: 'Bench', sets: [{weight: 40, reps: 8}]},
            {exercise_id: 7, name: 'Bench', sets: [{weight: 50, reps: 6}]},
        ]});
        return <WorkoutLogger {...props} workout={workout} setWorkout={update} editing={false}/>;
    }
    render(<Harness/>);
    fireEvent.click(screen.getByRole('button', {name: /Exercise 2: Bench/}));
    fireEvent.click(screen.getByRole('button', {name: /Exercise 2 of 2/}));
    fireEvent.keyDown(screen.getAllByRole('button', {name: 'Reorder Bench'})[1], {key: 'ArrowUp'});
    fireEvent.keyDown(document, {key: 'Escape'});
    expect(screen.getByText('Exercise 1 of 2')).toBeTruthy();
    expect(screen.getByLabelText('Bench set 1 weight in kg')).toHaveValue('50');
});

function LiveHarness({ initial, onSave = () => undefined }: { initial: Workout; onSave?: (workout: Workout) => void }) {
    const [workout, update] = useState(initial);
    return <WorkoutLogger {...props} workout={workout} setWorkout={next => { onSave(next); update(next); }} editing={false}/>;
}
const liveSquat: Workout = { ...original, completed: false, exercises: [{ cached_exercise_id: 7, name: 'Squat', rest_seconds: 60, sets: [
    { weight: 0, reps: 0, is_warmup: true }, { weight: 0, reps: 8 }, { weight: 0, reps: 8 }, { weight: 50, reps: 8 },
] }] };
const squatHistory = { 7: { sessions: [{ performed_on: '2026-10-12', sets: [{ weight: 60, reps: 8 }, { weight: 62.5, reps: 6 }] }], personal_best_weight: 62.5, personal_best_1rm: 75 } };

it('fills empty working sets with last session weights once, keeping target weights', async () => {
    vi.mocked(api).mockImplementation(async path => path === '/workouts/42/exercise-progress' ? squatHistory : {});
    let saved = liveSquat;
    render(<LiveHarness initial={liveSquat} onSave={next => { saved = next; }}/>);
    await waitFor(() => expect(saved.exercises[0].sets).toEqual([
        { weight: 0, reps: 0, is_warmup: true }, { weight: 60, reps: 8 }, { weight: 62.5, reps: 8 }, { weight: 50, reps: 8 },
    ]));
    fireEvent.change(screen.getByLabelText('Squat set 1 weight in kg'), { target: { value: '0' } });
    fireEvent.click(screen.getByRole('button', { name: /Add exercise/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Close add exercise panel' }));
    await act(async () => undefined);
    expect(saved.exercises[0].sets?.[1].weight).toBe(0);
});

it('leaves sets alone when filling set weights is off', async () => {
    setWorkoutPreferences({ setPrefill: 'off' });
    vi.mocked(api).mockImplementation(async path => path === '/workouts/42/exercise-progress' ? squatHistory : {});
    const onSave = vi.fn();
    render(<LiveHarness initial={liveSquat} onSave={onSave}/>);
    expect(await screen.findByText(/60 kg × 8/)).toBeTruthy();
    expect(onSave).not.toHaveBeenCalled();
});

it('copies the first set weight to the sets below it when matching the first set', () => {
    setWorkoutPreferences({ setPrefill: 'first' });
    let saved = liveSquat;
    render(<LiveHarness initial={liveSquat} onSave={next => { saved = next; }}/>);
    fireEvent.change(screen.getByLabelText('Squat set 1 weight in kg'), { target: { value: '70' } });
    expect(saved.exercises[0].sets?.map(set => set.weight)).toEqual([0, 70, 70, 50]);
    fireEvent.change(screen.getByLabelText('Squat set 2 weight in kg'), { target: { value: '72.5' } });
    expect(saved.exercises[0].sets?.map(set => set.weight)).toEqual([0, 70, 72.5, 50]);
});

it('adds a set with the weight and reps of the set above it', () => {
    setWorkoutPreferences({ setPrefill: 'off' });
    let saved = liveSquat;
    render(<LiveHarness initial={liveSquat} onSave={next => { saved = next; }}/>);
    fireEvent.click(screen.getByRole('button', { name: /Add set/ }));
    expect(saved.exercises[0].sets?.at(-1)).toEqual({ weight: 50, reps: 8, completed: false });
    expect(screen.getByLabelText('Squat set 4 weight in kg')).toHaveValue('50');
});

it('starts the rest timer when a working set is checked, not for warm-ups or when turned off', () => {
    render(<LiveHarness initial={liveSquat}/>);
    fireEvent.click(screen.getByLabelText('Complete Squat warm-up 1'));
    expect(screen.queryByRole('timer')).toBeNull();
    fireEvent.click(screen.getByLabelText('Complete Squat set 1'));
    expect(screen.getByRole('timer')).toHaveTextContent('1:00');
    fireEvent.click(screen.getByRole('button', { name: 'Skip' }));
    act(() => setWorkoutPreferences({ autoRest: false }));
    fireEvent.click(screen.getByLabelText('Complete Squat set 2'));
    expect(screen.queryByRole('timer')).toBeNull();
});

it('starts a superset rest only after both exercises finish the round', () => {
    const pair: Workout = { ...original, completed: false, exercises: [
        { name: 'Curl', superset_id: 'pair', rest_seconds: 75, sets: [{ weight: 10, reps: 10 }, { weight: 10, reps: 10 }] },
        { name: 'Pushdown', superset_id: 'pair', rest_seconds: 75, sets: [{ weight: 20, reps: 10 }, { weight: 20, reps: 10 }] },
    ] };
    render(<LiveHarness initial={pair}/>);
    fireEvent.click(screen.getByLabelText('Complete Curl set 1'));
    expect(screen.queryByRole('timer')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Switch exercise' }));
    fireEvent.click(screen.getByLabelText('Complete Pushdown set 1'));
    expect(screen.getByRole('timer')).toHaveTextContent('1:15');
});

it('vibrates when the rest ends, but not when it is skipped or alerts are off', async () => {
    vi.useFakeTimers();
    const vibrate = vi.fn();
    Object.defineProperty(navigator, 'vibrate', { value: vibrate, configurable: true });
    render(<LiveHarness initial={liveSquat}/>);
    fireEvent.click(screen.getByRole('button', { name: /Rest 1:00/ }));
    await act(() => vi.advanceTimersByTimeAsync(61_000));
    expect(screen.queryByRole('timer')).toBeNull();
    expect(vibrate).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: /Rest 1:00/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Skip' }));
    act(() => setWorkoutPreferences({ restAlert: false }));
    fireEvent.click(screen.getByRole('button', { name: /Rest 1:00/ }));
    await act(() => vi.advanceTimersByTimeAsync(61_000));
    expect(vibrate).toHaveBeenCalledTimes(1);
    Reflect.deleteProperty(navigator, 'vibrate');
});

it('changes a set type from the picker on its number and waits for the drop set before resting', () => {
    setWorkoutPreferences({ setPrefill: 'off' });
    let saved = liveSquat;
    render(<LiveHarness initial={liveSquat} onSave={next => { saved = next; }}/>);
    const firstSet = screen.getByRole('combobox', { name: 'Squat set 1 type' });
    expect([...firstSet.querySelectorAll('option')].map(option => option.value)).toEqual(['normal', 'amrap', 'failure']);
    fireEvent.change(screen.getByRole('combobox', { name: 'Squat set 3 type' }), { target: { value: 'drop' } });
    expect(saved.exercises[0].sets?.[3].set_type).toBe('drop');
    expect(screen.getByRole('combobox', { name: 'Squat set 3 type' }).closest('label')).toHaveTextContent(/^3Drop/);
    fireEvent.click(screen.getByLabelText('Complete Squat set 2'));
    expect(screen.queryByRole('timer')).toBeNull();
    fireEvent.click(screen.getByLabelText('Complete Squat set 3'));
    expect(screen.getByRole('timer')).toBeTruthy();
});

it('suggests adding weight after the top of the range and applies it', async () => {
    setWorkoutPreferences({ setPrefill: 'off' });
    const ranged: Workout = { ...liveSquat, exercises: [{ ...liveSquat.exercises[0], target_reps_min: 6, target_reps_max: 8, sets: [{ weight: 100, reps: 6 }, { weight: 100, reps: 6 }] }] };
    vi.mocked(api).mockImplementation(async path => path === '/workouts/42/exercise-progress'
        ? { 7: { exercise: { id: 7, name: 'Squat', equipment: 'Barbell' }, sessions: [{ performed_on: '2026-11-20', sets: [{ weight: 100, reps: 8, exertion: 8 }, { weight: 100, reps: 8, exertion: 7.5 }] }], personal_best_weight: 100, personal_best_1rm: 127 } }
        : {});
    let saved = ranged;
    render(<LiveHarness initial={ranged} onSave={next => { saved = next; }}/>);
    const note = await screen.findByRole('note', { name: 'Weight suggestion' });
    expect(note).toHaveTextContent('Raise weight');
    expect(note).toHaveTextContent('Up to RPE 8 · Aim for 6 reps');
    fireEvent.click(within(note).getByRole('button', { name: 'Use 102.5 kg' }));
    expect(saved.exercises[0].sets?.map(set => set.weight)).toEqual([102.5, 102.5]);
    expect(screen.queryByRole('note', { name: 'Weight suggestion' })).toBeNull();
});

it('remembers a custom increment for the selected exercise and resets it to the equipment default', async () => {
    setWorkoutPreferences({ setPrefill: 'off' });
    const squat = { ...liveSquat.exercises[0], target_reps_min: 6, target_reps_max: 8, sets: [{ weight: 100, reps: 6 }] };
    const press = { ...squat, name: 'Leg press', cached_exercise_id: 8 };
    const workout = { ...liveSquat, exercises: [squat, press] };
    const sessions = [{ performed_on: '2026-11-20', sets: [{ weight: 100, reps: 8 }] }];
    vi.mocked(api).mockImplementation(async path => path === '/workouts/42/exercise-progress' ? {
        7: { exercise: { id: 7, name: 'Squat', equipment: 'Barbell' }, sessions, personal_best_weight: 100, personal_best_1rm: 127 },
        8: { exercise: { id: 8, name: 'Leg press', equipment: 'Machine' }, sessions, personal_best_weight: 100, personal_best_1rm: 127 },
    } : {});
    const openIncrement = () => {
        fireEvent.click(screen.getByLabelText('Squat actions'));
        fireEvent.click(screen.getByRole('button', { name: 'Weight increment' }));
        return screen.getByRole('textbox', { name: 'Weight increment (kg)' });
    };
    const saveIncrement = () => fireEvent.click(screen.getByRole('button', { name: 'Save increment' }));

    const view = render(<LiveHarness initial={workout}/>);
    await screen.findByRole('button', { name: 'Use 102.5 kg' });
    const input = openIncrement();
    fireEvent.change(input, { target: { value: '0' } });
    saveIncrement();
    expect(screen.getByRole('alert')).toHaveTextContent('positive increment');
    fireEvent.change(input, { target: { value: '1,25' } });
    saveIncrement();
    expect(screen.getByRole('button', { name: 'Use 101.25 kg' })).toBeTruthy();
    expect(screen.getByRole('textbox', { name: 'Squat set 1 weight in kg' })).toHaveValue('100');

    fireEvent.click(screen.getByRole('button', { name: /Exercise 2: Leg press/ }));
    expect(screen.getByRole('button', { name: 'Use 102.5 kg' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /Exercise 1: Squat/ }));
    view.unmount();
    render(<LiveHarness initial={workout}/>);
    await screen.findByRole('button', { name: 'Use 101.25 kg' });
    const reopened = openIncrement();
    expect(reopened).toHaveValue('1.25');
    fireEvent.change(reopened, { target: { value: '' } });
    saveIncrement();
    expect(screen.getByRole('button', { name: 'Use 102.5 kg' })).toBeTruthy();
});

it('suggests going lighter after hard missed reps and only changes eligible set weights', async () => {
    setWorkoutPreferences({ setPrefill: 'off' });
    const sets = [
        { weight: 50, reps: 6, is_warmup: true }, { weight: 100, reps: 5, completed: true },
        { weight: 100, reps: 7 }, { weight: 0, reps: 6 }, { weight: 90, reps: 8 }, { weight: 80, reps: 8, set_type: 'drop' as const },
    ];
    const ranged: Workout = { ...liveSquat, exercises: [{ ...liveSquat.exercises[0], target_reps_min: 6, target_reps_max: 8, sets }] };
    vi.mocked(api).mockImplementation(async path => path === '/workouts/42/exercise-progress'
        ? { 7: { exercise: { id: 7, name: 'Squat', equipment: 'Barbell' }, sessions: [{ performed_on: '2026-11-20', sets: [{ weight: 100, reps: 5, exertion: 9 }, { weight: 100, reps: 4, exertion: 9.5 }] }], personal_best_weight: 100, personal_best_1rm: 127 } }
        : {});
    let saved = ranged;
    render(<LiveHarness initial={ranged} onSave={next => { saved = next; }}/>);
    const note = await screen.findByRole('note', { name: 'Weight suggestion' });
    expect(note).toHaveTextContent('Lower weight');
    expect(note).toHaveTextContent('Under 6 reps on 2/2 sets at 100 kg · Up to RPE 9.5');
    fireEvent.click(within(note).getByRole('button', { name: 'Use 97.5 kg' }));
    expect(saved.exercises[0].sets).toEqual([sets[0], sets[1], { weight: 97.5, reps: 7 }, { weight: 97.5, reps: 6 }, sets[4], sets[5]]);
    expect(screen.queryByRole('note', { name: 'Weight suggestion' })).toBeNull();
});

it.each([8, 5])('honors an earlier weight suggestion opt-out with %i reps in history', async reps => {
    localStorage.setItem('workout-preferences', JSON.stringify({ setPrefill: 'off', suggestIncrease: false }));
    const ranged: Workout = { ...liveSquat, exercises: [{ ...liveSquat.exercises[0], target_reps_min: 6, target_reps_max: 8 }] };
    vi.mocked(api).mockImplementation(async path => path === '/workouts/42/exercise-progress'
        ? { 7: { sessions: [{ performed_on: '2026-11-20', sets: [{ weight: 50, reps, exertion: 9 }] }], personal_best_weight: 50, personal_best_1rm: 63 } }
        : {});
    render(<LiveHarness initial={ranged}/>);
    expect(await screen.findByText(`50 kg × ${reps}`)).toBeTruthy();
    expect(screen.queryByRole('note', { name: 'Weight suggestion' })).toBeNull();
    act(() => setWorkoutPreferences({ weightSuggestions: true }));
    expect(screen.getByRole('note', { name: 'Weight suggestion' })).toBeTruthy();
});
