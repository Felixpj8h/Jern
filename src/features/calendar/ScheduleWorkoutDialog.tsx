import { useId, useRef, useState, type FormEvent } from 'react';
import { api } from '../../shared/api/client';
import { useBackAction } from '../../shared/lib/backNavigation';
import { useModalFocus } from '../../shared/ui/useModalFocus';
import type { RoutineGroup } from '../routines/types';
import type { LoadCalendarMonth } from './types';

export function ScheduleWorkoutDialog({ date, folders, initialRoutine, loadMonth, close }: {
    date: string;
    folders: RoutineGroup[];
    initialRoutine: string;
    loadMonth: LoadCalendarMonth;
    close: () => void;
}) {
    const [routineId, setRoutineId] = useState(initialRoutine);
    const [busy, setBusy] = useState(false);
    const [saved, setSaved] = useState(false);
    const [error, setError] = useState('');
    const panel = useRef<HTMLFormElement>(null);
    const titleId = useId();
    const dateId = useId();
    const groups = folders.filter(folder => folder.routines.length > 0);
    const routineAvailable = groups.some(folder => folder.routines.some(routine => String(routine.id) === routineId));
    const day = new Date(`${date}T12:00:00`);
    const submitLabel = saved ? 'Refresh calendar' : 'Add to calendar';
    const dismiss = () => { if (!busy) close(); };
    useModalFocus(panel, true, dismiss);
    useBackAction(true, dismiss);

    const submit = async (event: FormEvent<HTMLFormElement>) => {
        event.preventDefault();
        if (busy || (!saved && !routineAvailable)) return;
        setBusy(true);
        setError('');
        try {
            if (!saved) {
                await api(`/calendar/${date}/workout`, { method: 'PUT', body: JSON.stringify({ routine_id: Number(routineId) }) });
                setSaved(true);
            }
            const month = await loadMonth(day.getFullYear(), day.getMonth() + 1, true);
            if (month) close();
            else setError('Workout added. Could not refresh the calendar.');
        } catch (cause) {
            setError(cause instanceof Error ? cause.message : 'Could not add workout. Try again.');
        } finally {
            setBusy(false);
        }
    };

    return <div className="back calendar-schedule-overlay" onPointerDown={event => { if (event.button === 0 && event.target === event.currentTarget) dismiss(); }}>
        <form ref={panel} className="modal calendar-schedule-panel" tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby={titleId} aria-describedby={dateId} onSubmit={submit}>
            <header>
                <h2 id={titleId}>Add workout</h2>
                <p id={dateId}><time dateTime={date}>{day.toLocaleDateString(undefined, { dateStyle: 'full' })}</time></p>
            </header>
            {groups.length ? <label>
                Workout
                <select data-initial-focus value={routineAvailable ? routineId : ''} disabled={busy || saved} onChange={event => { setRoutineId(event.target.value); setError(''); }}>
                    <option value="" disabled>Choose a workout</option>
                    {groups.map(folder => <optgroup key={folder.id ?? 'unfiled'} label={folder.name}>
                        {folder.routines.map(routine => <option key={routine.id} value={routine.id}>{routine.name}</option>)}
                    </optgroup>)}
                </select>
            </label> : <p>Create a workout day in Routines to add it here.</p>}
            {error && <p role="alert">{error}</p>}
            <footer>
                <button type="button" className="secondary" data-initial-focus={groups.length === 0 || undefined} disabled={busy} onClick={dismiss}>{saved ? 'Close' : 'Cancel'}</button>
                {(saved || groups.length > 0) && <button type="submit" className="primary" disabled={busy || (!saved && !routineAvailable)}>
                    {busy ? 'Loading…' : submitLabel}
                </button>}
            </footer>
        </form>
    </div>;
}
