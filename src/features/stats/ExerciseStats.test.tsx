// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Workout } from '../workout/types';
import { ExerciseStats } from './ExerciseStats';
import { clearExerciseMuscleMapCache } from './exerciseMuscleMap';
import { formatDate } from './progressStats';

const set = (weight: number, reps: number, extra = {}) => ({ weight, reps, completed: true, ...extra });
const bench = (...sets: ReturnType<typeof set>[]) => ({ exercise_id: 14, name: 'Bench Press', primary_muscle: 'Primary: Chest · Secondary: Shoulders, Triceps', secondary_muscles: ['Shoulders', 'Triceps'], muscle_group: 'Chest', sets });
const squat = (...sets: ReturnType<typeof set>[]) => ({ exercise_id: 20, name: 'Back squat', primary_muscle: 'Primary: Legs', secondary_muscles: [], muscle_group: 'Legs', sets });
const plank = (...sets: ReturnType<typeof set>[]) => ({ name: 'Plank', primary_muscle: 'Primary: Unmapped', secondary_muscles: [], sets });
const workout = (id: number, date: string, exercises: Workout['exercises']): Workout => ({ id, name: 'Training', performed_on: date, completed: true, tracks_set_completion: true, exercises });

const history = [
    workout(1, '2026-07-01', [squat(set(100, 5))]),
    workout(2, '2026-10-01', [plank(set(0, 40))]),
    workout(3, '2026-11-25', [bench(set(60, 10, { is_warmup: true }), set(75, 6), set(75, 6))]),
    workout(4, '2026-12-09', [bench(set(80, 6), set(77.5, 6)), squat(set(120, 5))]),
];
const maps: Record<string, unknown> = {
    'Bench Press': { primary: ['Chest'], secondary: ['Front delts', 'Triceps'], muscles: [
        { id: 4, name: 'Chest', is_front: true, image_url: 'https://wger.de/chest.svg', role: 'primary' },
        { id: 2, name: 'Front delts', is_front: true, image_url: 'https://wger.de/delts.svg', role: 'secondary' },
        { id: 5, name: 'Triceps', is_front: false, image_url: 'https://wger.de/triceps.svg', role: 'secondary' },
    ] },
    'Back squat': { primary: ['Quads'], secondary: ['Adductors'], muscles: [{ id: 10, name: 'Quads', is_front: true, image_url: 'https://wger.de/quads.svg', role: 'primary' }] },
    Plank: { primary: [], secondary: [], muscles: [] },
};

function mockApi() {
    const fetchMock = vi.fn(async (url: string) => ({ ok: true, json: async () => maps[new URL(url, 'https://jern.test').searchParams.get('name') ?? ''] }));
    vi.stubGlobal('fetch', fetchMock);
    return fetchMock;
}

beforeEach(() => { vi.useFakeTimers({ toFake: ['Date'] }); vi.setSystemTime(new Date('2026-12-09T15:00:00')); });
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); clearExerciseMuscleMapCache(); });

const tile = (label: string) => screen.getByText(label, { selector: 'dt' }).parentElement!;
const legend = (role: 'Primary' | 'Secondary') => within(screen.getByText(role, { selector: '.stats-muscle-legend dt' }).parentElement!).getAllByRole('button').map(chip => chip.textContent);

describe('Exercise stats page', () => {
    it('opens on the most recent exercise with its all-time stats, sessions and muscles', async () => {
        const fetchMock = mockApi();
        render(<ExerciseStats history={history} historyLoaded />);
        expect(screen.getByRole('heading', { level: 2, name: 'Bench Press' })).toBeTruthy();
        expect(within(screen.getByRole('group', { name: 'Stats period' })).getByRole('button', { name: 'All' }).getAttribute('aria-pressed')).toBe('true');
        expect(tile('Est. 1RM').textContent).toContain('96 kg');
        expect(tile('Est. 1RM').textContent).toContain('+6 kg');
        expect(tile('Best set').textContent).toContain('80 kg × 6');
        expect(tile('Sessions').textContent).toContain('2');
        const rows = within(screen.getByRole('table')).getAllByRole('row').slice(1).map(row => row.textContent);
        expect(rows).toEqual([`${formatDate('2026-12-09')}80 kg × 62945 kg`, `${formatDate('2026-11-25')}75 kg × 62900 kg`]);
        expect(screen.getByRole('figure', { name: 'Est. 1RM by session, all time' })).toBeTruthy();
        expect(screen.getByRole('button', { name: `${formatDate('2026-12-09')}: 96 kg` })).toBeTruthy();
        expect(await screen.findByRole('button', { name: 'Chest' })).toBeTruthy();
        expect(legend('Primary')).toEqual(['Chest']);
        expect(legend('Secondary')).toEqual(['Front delts', 'Triceps']);
        expect(screen.getByRole('img', { name: 'Back view: Triceps (secondary)' })).toBeTruthy();
        expect(screen.getByRole('img', { name: 'Front view: Chest (primary), Front delts (secondary)' })).toBeTruthy();
        const query = new URL(fetchMock.mock.calls[0][0], 'https://jern.test');
        expect(query.pathname).toBe('/api/v1/dashboard/exercise-body-map');
        expect(query.searchParams.getAll('secondary')).toEqual(['Shoulders', 'Triceps']);
    });

    it('updates every section when another exercise or period is chosen', async () => {
        mockApi();
        render(<ExerciseStats history={history} historyLoaded />);
        await screen.findByRole('button', { name: 'Chest' });
        fireEvent.click(within(screen.getByRole('complementary', { name: 'Exercises' })).getByRole('button', { name: 'Back squat' }));
        expect(screen.getByRole('heading', { level: 2, name: 'Back squat' })).toBeTruthy();
        expect(tile('Best set').textContent).toContain('120 kg × 5');
        expect(tile('Sessions').textContent).toContain('2');
        expect(await screen.findByRole('button', { name: 'Quads' })).toBeTruthy();
        expect(legend('Secondary')).toEqual(['Adductors (not drawn on the map)']);

        fireEvent.click(screen.getByRole('button', { name: 'Volume' }));
        expect(screen.getByRole('button', { name: `${formatDate('2026-07-01')}: 500 kg` })).toBeTruthy();
        expect(screen.getByRole('button', { name: `${formatDate('2026-12-09')}: 600 kg` })).toBeTruthy();
        fireEvent.click(screen.getByRole('button', { name: '3M' }));
        expect(tile('Sessions').textContent).toContain('1');
        expect(screen.queryByRole('button', { name: `${formatDate('2026-07-01')}: 500 kg` })).toBeNull();
    });

    it('spotlights a muscle picked in the legend', async () => {
        mockApi();
        const { container } = render(<ExerciseStats history={history} historyLoaded />);
        const triceps = await screen.findByRole('button', { name: 'Triceps' });
        const opacities = () => Object.fromEntries([...container.querySelectorAll<HTMLImageElement>('.exercise-muscle-map .heatmap-layer')].map(layer => [layer.getAttribute('src')!.replace('https://wger.de/', ''), layer.style.opacity]));
        expect(opacities()).toEqual({ 'chest.svg': '1', 'delts.svg': '1', 'triceps.svg': '1' });
        fireEvent.click(triceps);
        expect(triceps.getAttribute('aria-pressed')).toBe('true');
        expect(opacities()).toEqual({ 'chest.svg': '0.16', 'delts.svg': '0.16', 'triceps.svg': '1' });
        fireEvent.click(triceps);
        expect(triceps.getAttribute('aria-pressed')).toBe('false');
        expect(opacities()).toEqual({ 'chest.svg': '1', 'delts.svg': '1', 'triceps.svg': '1' });
    });

    it('explains an empty period and offers all time', () => {
        mockApi();
        render(<ExerciseStats history={history} historyLoaded />);
        fireEvent.click(screen.getByRole('button', { name: 'Plank' }));
        fireEvent.click(screen.getByRole('button', { name: '1M' }));
        expect(screen.getByText('No sessions in the last month.')).toBeTruthy();
        expect(screen.getByText(`Last logged ${formatDate('2026-10-01')}.`)).toBeTruthy();
        fireEvent.click(screen.getByRole('button', { name: 'Show all time' }));
        expect(tile('Sessions').textContent).toContain('1');
    });

    it('shows reps instead of load for exercises logged without weight', async () => {
        mockApi();
        render(<ExerciseStats history={history} historyLoaded />);
        fireEvent.click(screen.getByRole('button', { name: 'Plank' }));
        fireEvent.click(screen.getByRole('button', { name: '6M' }));
        expect(tile('Est. 1RM').textContent).toContain('No load logged');
        expect(tile('Best set').textContent).toContain('40 reps');
        expect(within(screen.getByRole('group', { name: 'Progress metric' })).getAllByRole('button').map(button => button.textContent)).toEqual(['Best reps', 'Total reps']);
        expect(screen.getByRole('columnheader', { name: 'Reps' })).toBeTruthy();
        expect(await screen.findByText('No muscle data for this exercise.')).toBeTruthy();
    });

    it('filters the list and picks exercises from the phone sheet', async () => {
        mockApi();
        const { container } = render(<ExerciseStats history={history} historyLoaded />);
        const list = within(screen.getByRole('complementary', { name: 'Exercises' }));
        fireEvent.change(list.getByRole('searchbox', { name: 'Find an exercise' }), { target: { value: 'squ' } });
        expect(list.getAllByRole('listitem').map(item => item.textContent)).toEqual(['Back squat']);
        fireEvent.change(list.getByRole('searchbox', { name: 'Find an exercise' }), { target: { value: 'row' } });
        expect(list.getByText('No exercises match “row”.')).toBeTruthy();

        fireEvent.click(screen.getByRole('button', { name: 'Recent sessions' }));
        expect(container.querySelector('.exercise-stats')?.getAttribute('data-mobile-view')).toBe('sessions');
        fireEvent.click(screen.getByRole('button', { name: /^Exercise/ }));
        const sheet = within(screen.getByRole('dialog', { name: 'Choose exercise' }));
        fireEvent.click(sheet.getByRole('button', { name: 'Back squat' }));
        expect(screen.getByRole('heading', { level: 2, name: 'Back squat' })).toBeTruthy();
        await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    });

    it('renders loading and empty history cleanly', () => {
        mockApi();
        const { rerender } = render(<ExerciseStats history={[]} historyLoaded={false} />);
        expect(screen.getByRole('status').textContent).toBe('Loading your exercise history…');
        rerender(<ExerciseStats history={[]} historyLoaded />);
        expect(screen.getByRole('heading', { name: 'No exercise stats yet' })).toBeTruthy();
        expect(screen.queryByRole('table')).toBeNull();
    });
});
