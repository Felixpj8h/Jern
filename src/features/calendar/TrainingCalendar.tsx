import { demoApi } from '../demo/api';
import { useOutsideDismiss } from '../../shared/ui/useOutsideDismiss';
import { isRoutineFolder, type RoutineGroup, type Routine } from '../routines/types';
import type { Workout } from '../workout/types';
import type { CalendarMonth, LoadCalendarMonth, CalendarDay, RefreshWorkoutData } from './types';
import { useState, useEffect, useRef } from 'react';
import { useBackAction } from '../../shared/lib/backNavigation';
import { dateKey, today, duration } from '../../shared/lib/format';
import { api } from '../../shared/api/client';
import { RoutineEditor } from '../routines/RoutineEditor';
import { DayLabels } from './DayLabels';
import { ScheduleWorkoutDialog } from './ScheduleWorkoutDialog';
import { workoutCode, workoutType } from './workoutCode';

const TOUCH_HOLD_MS = 350;
const TOUCH_HOLD_SLOP = 8;
const DRAG_THRESHOLD = 6;

type WorkoutDrag = {
    source: string;
    pointerId: number;
    x: number;
    y: number;
    active: boolean;
    holdToDrag: boolean;
    holdTimer?: number;
};

export function TrainingCalendar({ folders, history, months, loadMonth, start, repeatWorkout, viewWorkout, editWorkout, addNote, onWorkoutSaved, readOnly = false }: { onWorkoutSaved: RefreshWorkoutData; readOnly?: boolean; folders: RoutineGroup[]; history: Workout[]; months: Record<string, CalendarMonth>; loadMonth: LoadCalendarMonth; start: (routine: Routine) => Promise<void>; repeatWorkout: (workout: Workout) => Promise<void>; viewWorkout: (workout: Workout) => void; editWorkout: (workout: Workout) => void; addNote: (workout: Workout) => void }) {
    const [draggedDate, setDraggedDate] = useState<string | null>(null);
    const [dropDate, setDropDate] = useState<string | null>(null);
    const [moving, setMoving] = useState(false);
    const [moveMessage, setMoveMessage] = useState('');
    const calendarGrid = useRef<HTMLDivElement>(null);
    const drag = useRef<WorkoutDrag | null>(null);
    const suppressClick = useRef(false);
    useEffect(() => () => window.clearTimeout(drag.current?.holdTimer), []);
    const routines = folders.flatMap(folder => folder.routines);
    const [plannedEdit, setPlannedEdit] = useState<Routine | null>(null);
    const [month, setMonth] = useState(() => new Date(new Date().getFullYear(), new Date().getMonth(), 1));
    const [selected, setSelected] = useState(today());
    const [scheduleDate, setScheduleDate] = useState<string | null>(null);
    const [editing, setEditing] = useState(false);
    const plannerRoot = useOutsideDismiss<HTMLElement>(editing, event => {
        if (!(event.target instanceof Element) || !event.target.closest('.calendar-plan-button')) setEditing(false);
    });
    const [menuOpen, setMenuOpen] = useState(false);
    const [manageLabels, setManageLabels] = useState(false);
    const [labelPicker, setLabelPicker] = useState(false);
    useEffect(() => { setLabelPicker(false); }, [selected]);
    const menuRoot = useOutsideDismiss<HTMLDivElement>(menuOpen, () => setMenuOpen(false));
    useBackAction(menuOpen, () => setMenuOpen(false));
    useBackAction(editing, () => setEditing(false));
    const [chosenRoutine, setChosenRoutine] = useState('');
    const [name, setName] = useState('My training week');
    const [assignments, setAssignments] = useState<Record<number, string>>({});
    const year = month.getFullYear();
    const monthNumber = month.getMonth() + 1;
    const monthKey = `${year}-${String(monthNumber).padStart(2, '0')}`;
    const data = months[monthKey];
    const plan = data?.plan ?? null;
    const days = data?.days ?? [];
    useEffect(() => { void loadMonth(year, monthNumber); }, [year, monthNumber, loadMonth]);
    useEffect(() => { if (plan) { setName(plan.name); setAssignments(Object.fromEntries(plan.days.map(item => [item.weekday, String(item.routine_id)]))); } }, [plan]);
    const changeMonth = (offset: number) => { const next = new Date(month.getFullYear(), month.getMonth() + offset, 1); setMonth(next); setSelected(`${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, '0')}-01`); };
    const save = async () => { if (readOnly) return; const monday = new Date(); monday.setDate(monday.getDate() - ((monday.getDay() + 6) % 7)); const payload = { name, starts_on: dateKey(monday), days: Object.entries(assignments).filter(([, value]) => value).map(([weekday, routine_id]) => ({ weekday: Number(weekday), routine_id: Number(routine_id) })) }; try { await api('/calendar/plan', { method: 'POST', body: JSON.stringify(payload) }); await loadMonth(month.getFullYear(), monthNumber, true); setEditing(false); } catch { setEditing(true); } };
    const selectedDay = days.find(day => day.date === selected);
    const [loadedWorkout, setLoadedWorkout] = useState<Workout | null>(null);
    const [chosenWorkoutId, setChosenWorkoutId] = useState<number | null>(null);
    const logged = selectedDay?.workouts ?? (selectedDay?.workout_id ? [{ id: selectedDay.workout_id, name: selectedDay.workout_name ?? 'Workout' }] : []);
    const selectedWorkout = logged.find(entry => entry.id === chosenWorkoutId) ?? logged[0];
    const workoutId = selectedWorkout?.id;
    const [detailsError, setDetailsError] = useState('');
    const [detailsRetry, setDetailsRetry] = useState(0);
    const cachedWorkout = history.find(item => item.completed && item.performed_on === selected && (workoutId == null || item.id === workoutId));
    useEffect(() => {
        setDetailsError('');
        if (!workoutId || cachedWorkout) return;
        const controller = new AbortController();
        const getWorkout = readOnly ? demoApi : api;
        void getWorkout<Workout>(`/workouts/${workoutId}`, { signal: controller.signal })
            .then(item => { if (!controller.signal.aborted) setLoadedWorkout(item); })
            .catch(() => { if (!controller.signal.aborted) setDetailsError('Could not load the selected workout.'); });
        return () => controller.abort();
    }, [readOnly, workoutId, cachedWorkout, detailsRetry]);
    const workout = cachedWorkout ?? (loadedWorkout?.id === workoutId ? loadedWorkout : null);
    const template = selectedDay?.routine_override ?? routines.find(item => item.id === selectedDay?.routine_id);
    const routine = template ? { ...template, scheduled_on: selected } : undefined;
    const completed = selectedDay?.status === 'completed';
    const eventName = completed ? selectedWorkout?.name ?? selectedDay.workout_name : selectedDay?.routine_name;
    const primaryLabel = workout || completed ? 'View workout' : routine || eventName ? 'Start workout' : 'Add workout';
    const primaryDisabled = !workout && (readOnly || completed || Boolean(eventName && !routine));
    const date = new Date(`${selected}T12:00:00`);
    const firstOffset = (new Date(month.getFullYear(), month.getMonth(), 1).getDay() + 6) % 7;
    const daysByDate = new Map(days.map(day => [day.date, day]));
    const selectedRoutine = routines.find(item => String(item.id) === chosenRoutine);
    const cells: { date: string; day?: CalendarDay; outside: boolean }[] = [];
    for (let index = 0; index < firstOffset; index++) { const d = new Date(month.getFullYear(), month.getMonth(), index - firstOffset + 1); cells.push({ date: dateKey(d), outside: true }); }
    const daysInMonth = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate();
    for (let dayNumber = 1; dayNumber <= daysInMonth; dayNumber++) { const key = dateKey(new Date(month.getFullYear(), month.getMonth(), dayNumber)); cells.push({ date: key, day: daysByDate.get(key), outside: false }); }
    while (cells.length % 7) { const d = new Date(month.getFullYear(), month.getMonth(), cells.length - firstOffset + 1); cells.push({ date: dateKey(d), outside: true }); }
    const legend = [...new Map(cells.filter(cell => !cell.outside).map(cell => workoutType(cell.day?.status === 'completed' ? cell.day.workout_name : cell.day?.routine_name)).filter((type): type is NonNullable<typeof type> => Boolean(type)).map(type => [type.code, type.label] as const)).entries()];
    const moveWorkout = async (source: string, target: string) => {
        if (readOnly || moving || source === target) return;
        setMoving(true); setMoveMessage('Moving workout…');
        try {
            const day = daysByDate.get(source);
            const workout_id = (day?.workouts?.length ?? 0) > 1 ? day?.workout_id : undefined;
            await api('/calendar/move', { method: 'POST', body: JSON.stringify({ source, target, workout_id }) });
            await onWorkoutSaved(target, source);
            setSelected(target); setMonth(new Date(target + 'T12:00:00'));
            setMoveMessage('Workout moved.');
        } catch (error) { setMoveMessage(error instanceof Error ? error.message : 'Could not move workout. Please try again.'); }
        finally { setMoving(false); }
    };
    const dragTarget = (x: number, y: number, source: string) => {
        const day = document.elementFromPoint(x, y)?.closest<HTMLElement>('.training-day');
        if (!day || !calendarGrid.current?.contains(day) || day.dataset.date === source || day.dataset.occupied !== 'false') return null;
        return day.dataset.date ?? null;
    };
    const clearDrag = (event: React.PointerEvent) => {
        const current = drag.current;
        if (!current || current.pointerId !== event.pointerId) return;
        window.clearTimeout(current.holdTimer);
        drag.current = null;
        setDraggedDate(null);
        setDropDate(null);
    };
    const startDrag = (event: React.PointerEvent<HTMLSpanElement>, source: string, planned: boolean) => {
        if (!event.isPrimary || event.button !== 0 || readOnly || moving || drag.current) return;
        event.currentTarget.setPointerCapture(event.pointerId);
        const holdToDrag = planned && event.pointerType === 'touch';
        const current: WorkoutDrag = {
            source, pointerId: event.pointerId, x: event.clientX, y: event.clientY, active: false, holdToDrag,
        };
        drag.current = current;
        if (holdToDrag) {
            current.holdTimer = window.setTimeout(() => {
                current.holdTimer = undefined;
                setDraggedDate(source);
            }, TOUCH_HOLD_MS);
        }
    };
    const updateDrag = (event: React.PointerEvent) => {
        const current = drag.current;
        if (!current || current.pointerId !== event.pointerId) return;
        if (!current.active) {
            const distance = Math.hypot(event.clientX - current.x, event.clientY - current.y);
            if (current.holdTimer !== undefined) {
                if (distance >= TOUCH_HOLD_SLOP) {
                    suppressClick.current = true;
                    clearDrag(event);
                }
                return;
            }
            if (distance < DRAG_THRESHOLD) return;
            current.active = true;
            setDraggedDate(current.source);
        }
        setDropDate(dragTarget(event.clientX, event.clientY, current.source));
    };
    const finishDrag = (event: React.PointerEvent) => {
        const current = drag.current;
        if (!current || current.pointerId !== event.pointerId) return;
        clearDrag(event);
        if (!current.active) {
            // Touch can release a captured pointer without dispatching a click.
            if (event.pointerType !== 'mouse') setSelected(current.source);
            return;
        }
        suppressClick.current = true;
        const target = dragTarget(event.clientX, event.clientY, current.source);
        if (target) void moveWorkout(current.source, target);
    };
    const removeWorkout = async () => {
        if (readOnly || moving || !eventName) return;
        const message = `Are you sure you want to remove "${eventName}" from ${selected}?` + (selectedDay?.status === 'completed' ? '\n\nThis will also delete its logged sets and workout history.' : '\n\nOnly this date will be removed from your plan.');
        if (!window.confirm(message)) return;
        const removedDate = selected;
        const targetWorkoutId = workoutId ?? workout?.id;
        setMoving(true); setMoveMessage('Removing workout…');
        try {
            await api('/calendar/' + removedDate + (targetWorkoutId != null ? '?workout_id=' + targetWorkoutId : ''), { method: 'DELETE' });
            await onWorkoutSaved(removedDate);
            setMoveMessage('Workout removed.');
        } catch (error) { setMoveMessage(error instanceof Error ? error.message : 'Could not remove workout. Please try again.'); }
        finally { setMoving(false); }
    };
    const primary = () => {
        if (primaryDisabled) return;
        if (workout) viewWorkout(workout);
        else if (routine) void start(routine);
        else setScheduleDate(selected);
    };
    return <section className="training-calendar">
        {scheduleDate && !readOnly && <ScheduleWorkoutDialog date={scheduleDate} folders={folders} initialRoutine={chosenRoutine} loadMonth={loadMonth} close={() => setScheduleDate(null)}/>}
        {plannedEdit && <RoutineEditor readOnly={readOnly} routine={plannedEdit} folders={folders.filter(isRoutineFolder)} close={() => setPlannedEdit(null)} done={async () => { await loadMonth(month.getFullYear(), monthNumber, true); setPlannedEdit(null); }}/>}
        <header className="training-calendar-header"><h1>{month.toLocaleDateString(undefined, { month: 'long', year: 'numeric' })}</h1><div className="training-calendar-tools"><button className="calendar-icon-button previous" aria-label="Previous month" onClick={() => changeMonth(-1)}>‹</button><button className="calendar-icon-button next" aria-label="Next month" onClick={() => changeMonth(1)}>›</button><select aria-label="Routine" value={chosenRoutine} onChange={event => setChosenRoutine(event.target.value)}><option value="">{plan?.name.replace(/\\s+Program$/i, '') ?? 'Choose a routine'}</option>{routines.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select><button disabled={readOnly} className="calendar-plan-button" onClick={() => setEditing(value => !value)}>{editing ? 'Close plan' : 'Plan week'}</button><div className="calendar-menu-wrap" ref={menuRoot}><button className="calendar-icon-button calendar-menu-button" aria-label="Calendar options" aria-expanded={menuOpen} onClick={() => setMenuOpen(value => !value)}>⋯</button>{menuOpen && <div className="calendar-menu"><label className="calendar-menu-routine"><span>Routine</span><select aria-label="Routine filter" value={chosenRoutine} onChange={event => setChosenRoutine(event.target.value)}><option value="">{plan?.name.replace(/\\s+Program$/i, '') ?? 'All routines'}</option>{routines.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label><button onClick={() => { setSelected(today()); setMonth(new Date(new Date().getFullYear(), new Date().getMonth(), 1)); setMenuOpen(false); }}>Go to today</button><button disabled={readOnly} onClick={() => { setEditing(true); setMenuOpen(false); }}>Edit weekly plan</button>{!readOnly && <button onClick={() => { setManageLabels(true); setMenuOpen(false); }}>Manage labels</button>}</div>}</div></div></header>
        {moveMessage && <p className="calendar-move-status" role="status">{moveMessage}</p>}
        {editing && <div className="week-planner-backdrop" aria-hidden="true"/>}
        {editing && <section className="week-planner" ref={plannerRoot}><header className="week-planner-head"><h2>Weekly plan</h2><button type="button" className="week-planner-close" aria-label="Close weekly plan" onClick={() => setEditing(false)}>×</button></header><label>WEEK NAME<input value={name} onChange={event => setName(event.target.value)}/></label><div>{['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((label, weekday) => <label key={label}><span>{label}</span><select value={assignments[weekday] ?? ''} onChange={event => setAssignments({ ...assignments, [weekday]: event.target.value })}><option value="">Rest day</option>{routines.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>)}</div><button className="primary" onClick={() => void save()}>Save weekly plan →</button></section>}
        <div className="training-calendar-layout">{detailsError && <p role="alert">{detailsError}<button onClick={() => setDetailsRetry(value => value + 1)}>Retry workout</button></p>}<div className="training-month" style={{ '--weeks': cells.length / 7 } as React.CSSProperties}><div className="training-weekdays">{['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map(label => <span key={label}>{label}</span>)}</div>
            <div className="training-days" ref={calendarGrid}
                onPointerDownCapture={event => { if (event.isPrimary) suppressClick.current = false; }}
                onContextMenu={event => { if (drag.current?.holdToDrag) event.preventDefault(); }}
                onPointerMove={updateDrag} onPointerUp={finishDrag}
                onPointerCancel={clearDrag} onLostPointerCapture={clearDrag}
            >{cells.map(cell => { const day = cell.day; const label = day?.status === 'completed' ? day.workout_name : day?.routine_name; const shortLabel = label ? (/full body/i.test(label) ? 'Full' : label.split(' · ')[0].split(' ')[0]) : ''; const loggedWorkout = history.find(item => item.completed && item.performed_on === cell.date); const dayNote = loggedWorkout?.note; const eventRoutineId = day?.status === 'completed' ? loggedWorkout?.routine_id : day?.routine_id; const matchesFilter = !chosenRoutine || !label || (eventRoutineId != null ? String(eventRoutineId) === chosenRoutine : label.trim().toLocaleLowerCase() === selectedRoutine?.name.trim().toLocaleLowerCase()); return <button key={cell.date} type="button" data-date={cell.date} data-occupied={Boolean(label)} className={`training-day ${day?.status ?? 'empty'} ${cell.outside ? 'outside' : ''} ${cell.date === selected ? 'selected' : ''} ${cell.date === today() ? 'today' : ''} ${matchesFilter ? '' : 'filtered-out'} ${dropDate === cell.date ? 'drop-target' : ''} ${draggedDate === cell.date ? 'drag-source' : ''}`} onClick={event => { if (event.detail > 0 && suppressClick.current) return; setSelected(cell.date); if (cell.outside) setMonth(new Date(`${cell.date}T12:00:00`)); }}><span className="training-date">{Number(cell.date.slice(-2))}</span>{dayNote && <span className="training-note-indicator" aria-label={`Workout note: ${dayNote}`}>✎<span className="training-note-tooltip" role="tooltip">{dayNote}</span></span>}{day?.label && <span className={`calendar-label-chip calendar-grid-label color-${day.label.color}`}>{day.label.name}</span>}{label && <span className="training-event" data-movable={!readOnly && !moving || undefined} onPointerDown={event => startDrag(event, cell.date, day?.status !== 'completed')} title={readOnly ? undefined : 'Drag to an empty day to move this workout'}><span className="training-code" aria-hidden="true">{workoutCode(label)}</span><b className="training-event-full">{label}</b><b className="training-event-short">{shortLabel}</b><small>{day?.status === 'completed' ? 'Completed' : day?.status === 'missed' ? 'Missed' : 'Planned'}</small><i aria-hidden="true">{day?.status === 'completed' ? '✓' : '●'}</i></span>}</button>; })}</div>{legend.length > 0 && <div className="training-legend" aria-label="Workout codes">{legend.map(([code, label]) => <span key={code}><b>{code}</b>{label}</span>)}</div>}</div>
        <aside className="training-detail"><div className="training-detail-head"><h2><span className="training-detail-desktop-date">{date.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' })}</span><span className="training-detail-mobile-date">{date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}</span></h2><p>{date.toLocaleDateString(undefined, { weekday: 'long' })}</p></div>{logged.length > 1 && <label className="training-workout-picker">Workout <select aria-label="Workout on this date" value={workoutId} onChange={event => setChosenWorkoutId(Number(event.target.value))}>{logged.map(item => <option value={item.id} key={item.id}>{item.name}</option>)}</select></label>}{eventName ? <div className="training-detail-workout"><span className="training-detail-icon" aria-hidden="true">{workout ? '✓' : '▤'}</span><div><h3>{eventName}{workout?.note && <span className="training-detail-note-indicator" tabIndex={0} aria-label={`Workout note: ${workout.note}`}>✎<span className="training-note-tooltip" role="tooltip">{workout.note}</span></span>}</h3><p>{workout ? `${workout.exercises.reduce((total, exercise) => total + (exercise.sets?.length ?? 0), 0)} sets · ${duration(workout.duration_seconds)}` : selectedDay?.status === 'completed' ? 'Completed workout' : selectedDay?.status === 'missed' ? 'Missed workout' : 'Planned workout'}</p></div><span className="training-detail-row-actions">{!workout && routine && <button type="button" className="training-detail-open" aria-label="Open planned workout details" title="Open planned workout" onClick={() => setPlannedEdit(routine)}><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M14 4h6v6"/><path d="M20 4 11 13"/><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/></svg></button>}<button type="button" className="training-detail-remove" aria-label="Remove from this day" title={selectedDay?.status === 'completed' ? 'Delete this completed workout' : 'Remove from this day'} disabled={readOnly || moving} onClick={() => void removeWorkout()}>×</button></span></div> : <><p className="training-detail-empty">No workout planned.</p><div className="training-detail-workout training-detail-rest"><span className="training-detail-icon" aria-hidden="true">–</span><div><h3>Rest day</h3><p>Nothing planned for this day</p></div></div></>}<div className="training-detail-buttons"><button type="button" disabled={primaryDisabled} className="training-detail-primary" aria-haspopup={primaryLabel === 'Add workout' ? 'dialog' : undefined} onClick={primary}>{primaryLabel}</button><button type="button" className="training-detail-label" disabled={readOnly} aria-label={selectedDay?.label ? `Change day label (${selectedDay.label.name})` : 'Add day label'} onClick={() => setLabelPicker(true)}>{selectedDay?.label ? <span className={`calendar-label-chip color-${selectedDay.label.color}`}>{selectedDay.label.name}</span> : <><svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20.6 13.4 13.4 20.6a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8Z"/><circle cx="7.5" cy="7.5" r="1.2"/></svg>Label</>}</button></div><div className="training-detail-actions">{workout && <><button disabled={readOnly} onClick={() => void repeatWorkout(workout)}>↻ <span>Log again</span>›</button><button disabled={readOnly} onClick={() => editWorkout(workout)}>✎ <span>Edit workout</span>›</button><button disabled={readOnly} onClick={() => addNote(workout)}>▤ <span>{workout.note ? 'Edit note' : 'Add note'}</span>›</button></>}{!workout && routine && <button className="training-open-planned" onClick={() => setPlannedEdit(routine)}>▤ <span>Open planned workout</span>›</button>}{eventName && <button className="calendar-remove-workout" disabled={readOnly || moving} title={selectedDay?.status === 'completed' ? 'Delete this completed workout and its logged sets' : 'Remove this workout from this date'} onClick={() => void removeWorkout()}>× <span>Remove workout</span>›</button>}</div><DayLabels selected={selected} label={selectedDay?.label} months={months} loadMonth={loadMonth} readOnly={readOnly} manageOpen={manageLabels} openManage={() => setManageLabels(true)} closeManage={() => setManageLabels(false)} pickerOpen={labelPicker} closePicker={() => setLabelPicker(false)}/></aside></div>
    </section>;
}

