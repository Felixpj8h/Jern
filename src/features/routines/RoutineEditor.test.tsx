// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { RoutineEditor } from './RoutineEditor';
import type { Routine } from './types';
import { api } from '../../shared/api/client';

vi.mock('../../shared/api/client', () => ({ api: vi.fn().mockResolvedValue({}) }));
afterEach(() => { cleanup(); vi.clearAllMocks(); });

const routine: Routine = { id: 7, name: 'Upper', folder_id: 2, exercises: [
    { exercise_id: 1, name: 'Bench', planned_sets: 3, target_reps_min: 6, target_reps_max: 8, rest_seconds: 120, target_weight: 40 },
    { exercise_id: 2, name: 'Row', planned_sets: 4, target_reps_min: 8, target_reps_max: 12, rest_seconds: 90, target_weight: 35 },
    { exercise_id: 3, name: 'Curl', planned_sets: 2, target_reps_min: 10, target_reps_max: 15, rest_seconds: 60 },
] };
const props = { folders: [{ id: 2, name: 'Strength', routines: [] }], close: vi.fn(), done: vi.fn().mockResolvedValue(undefined) };

it.each(['.desktop-rest-builder', '[aria-label="Sets and reps"]', '[aria-label="Rest times"]'])(
    'reorders from %s and saves the new order with every exercise target intact', async selector => {
        const { container } = render(<RoutineEditor {...props} routine={routine}/>);
        const list = within(container.querySelector<HTMLElement>(selector)!);
        fireEvent.keyDown(list.getByRole('button', { name: 'Reorder Bench' }), { key: 'ArrowUp' });
        fireEvent.keyDown(list.getByRole('button', { name: 'Reorder Curl' }), { key: 'ArrowDown' });
        fireEvent.keyDown(list.getByRole('button', { name: 'Reorder Row' }), { key: 'ArrowUp' });
        const bench = list.getByRole('button', { name: 'Reorder Bench' });
        bench.focus();
        fireEvent.keyDown(bench, { key: 'ArrowDown' });
        expect(bench).toHaveFocus();
        for (const view of ['.desktop-rest-builder', '[aria-label="Sets and reps"]', '[aria-label="Rest times"]']) {
            expect([...container.querySelectorAll(`${view} b`)].map(item => item.textContent)).toEqual(['Row', 'Curl', 'Bench']);
        }
        fireEvent.submit(screen.getByRole('dialog', { name: 'Routine editor' }));
        await waitFor(() => expect(props.done).toHaveBeenCalledOnce());
        expect(api).toHaveBeenCalledWith('/routines/7', { method: 'PUT', body: JSON.stringify({
            name: routine.name, folder_id: 2, exercises: [routine.exercises[1], routine.exercises[2], routine.exercises[0]].map(({ name: _name, ...targets }) => targets),
        }) });
        expect(routine.exercises.map(item => item.name)).toEqual(['Bench', 'Row', 'Curl']);
    },
);

it('saves reordering of a planned workout only to its calendar occurrence', async () => {
    const { container } = render(<RoutineEditor {...props} routine={{ ...routine, scheduled_on: '2026-11-06' }}/>);
    fireEvent.keyDown(within(container.querySelector<HTMLElement>('.desktop-rest-builder')!).getByRole('button', { name: 'Reorder Row' }), { key: 'ArrowUp' });
    fireEvent.submit(screen.getByRole('dialog'));
    await waitFor(() => expect(props.done).toHaveBeenCalledOnce());
    expect(vi.mocked(api).mock.calls[0][0]).toBe('/calendar/2026-11-06/routine/7');
    expect(JSON.parse(vi.mocked(api).mock.calls[0][1]!.body as string).exercises.map((item: {exercise_id: number}) => item.exercise_id)).toEqual([2, 1, 3]);
});

it('keeps a standalone workout outside folders when saving edits', async () => {
    render(<RoutineEditor {...props} routine={{ ...routine, folder_id: null }}/>);
    const dialog = screen.getByRole('dialog', { name: 'Routine editor' });
    expect(within(dialog).getByRole('combobox', { name: 'FOLDER' })).toHaveValue('');
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'DAY NAME' }), { target: { value: 'Revised' } });
    fireEvent.submit(dialog);
    await waitFor(() => expect(props.done).toHaveBeenCalledOnce());
    const [path, request] = vi.mocked(api).mock.calls[0];
    expect(path).toBe('/routines/7');
    expect(JSON.parse(request!.body as string)).toMatchObject({ name: 'Revised', folder_id: null });
});

it('drags an exercise to a new position in the builder', () => {
    const { container } = render(<RoutineEditor {...props} routine={routine}/>);
    const rows = [...container.querySelectorAll<HTMLElement>('.desktop-rest-builder [data-sort-item]')];
    rows.forEach((row, i) => { const top = 100 + i * 80; row.getBoundingClientRect = () => ({ top, bottom: top + 72, height: 72, left: 0, right: 600, width: 600, x: 0, y: top, toJSON: () => ({}) }); });
    const handle = within(rows[0]).getByRole('button', { name: 'Reorder Bench' });
    fireEvent.pointerDown(handle, { pointerId: 1, isPrimary: true, button: 0, clientY: 130 });
    fireEvent.pointerMove(handle, { pointerId: 1, isPrimary: true, clientY: 230 });
    fireEvent.pointerUp(handle, { pointerId: 1, isPrimary: true, clientY: 230 });
    for (const view of ['.desktop-rest-builder', '[aria-label="Sets and reps"]', '[aria-label="Rest times"]']) {
        expect([...container.querySelectorAll(`${view} b`)].map(item => item.textContent)).toEqual(['Row', 'Bench', 'Curl']);
    }
});

it('hides drag handles for read-only routines and a single exercise', () => {
    const view = render(<RoutineEditor {...props} routine={routine} readOnly/>);
    expect(screen.queryByRole('button', { name: /^Reorder / })).toBeNull();
    view.rerender(<RoutineEditor {...props} routine={routine}/>);
    expect(screen.getAllByRole('button', { name: 'Reorder Row' })).toHaveLength(3);
    view.unmount();
    render(<RoutineEditor {...props} routine={{ ...routine, exercises: routine.exercises.slice(0, 1) }}/>);
    expect(screen.queryByRole('button', { name: /^Reorder / })).toBeNull();
});

it('saves types by set number and gives added sets the normal type', async () => {
    const { container } = render(<RoutineEditor {...props} routine={routine}/>);
    const desktop = within(container.querySelector<HTMLElement>('.desktop-rest-builder')!);
    const summary = desktop.getByLabelText('Bench set types');
    fireEvent.click(summary);
    expect(summary.closest('details')).toHaveAttribute('open');
    const benchType = (set: number) => desktop.getByRole('combobox', { name: `Bench set ${set} type` });
    expect([...benchType(1).querySelectorAll('option')].map(option => option.value)).toEqual(['normal', 'amrap', 'failure']);
    fireEvent.change(benchType(1), { target: { value: 'amrap' } });
    fireEvent.change(benchType(2), { target: { value: 'failure' } });
    fireEvent.change(benchType(3), { target: { value: 'drop' } });
    fireEvent.change(desktop.getByLabelText('Bench sets'), { target: { value: '4' } });
    expect(benchType(3)).toHaveValue('drop');
    expect(benchType(4)).toHaveValue('normal');
    fireEvent.submit(screen.getByRole('dialog', { name: 'Routine editor' }));
    await waitFor(() => expect(props.done).toHaveBeenCalledOnce());
    const body = JSON.parse(vi.mocked(api).mock.calls[0][1]!.body as string);
    expect(body.exercises[0]).toMatchObject({ planned_sets: 4, set_types: ['amrap', 'failure', 'drop'] });
    expect(body.exercises[1].set_types).toBeUndefined();
});

it('edits saved per-set types from the mobile builder and omits removed sets on save', async () => {
    const custom: Routine = { ...routine, exercises: [{ ...routine.exercises[0], set_types: ['normal', 'amrap', 'drop'] }] };
    const { container } = render(<RoutineEditor {...props} routine={custom}/>);
    const mobile = within(container.querySelector<HTMLElement>('[aria-label="Sets and reps"]')!);
    fireEvent.click(mobile.getByLabelText('Bench set types'));
    const benchType = (set: number) => mobile.getByRole('combobox', { name: `Bench set ${set} type` });
    expect(benchType(2)).toHaveValue('amrap');
    expect(benchType(3)).toHaveValue('drop');
    fireEvent.change(benchType(1), { target: { value: 'failure' } });
    fireEvent.change(mobile.getByLabelText('Bench sets'), { target: { value: '2' } });
    expect(mobile.queryByRole('combobox', { name: 'Bench set 3 type' })).toBeNull();
    expect(benchType(2)).toHaveValue('amrap');
    fireEvent.submit(screen.getByRole('dialog', { name: 'Routine editor' }));
    await waitFor(() => expect(props.done).toHaveBeenCalledOnce());
    const body = JSON.parse(vi.mocked(api).mock.calls[0][1]!.body as string);
    expect(body.exercises[0]).toMatchObject({ planned_sets: 2, set_types: ['failure', 'amrap'] });
});
