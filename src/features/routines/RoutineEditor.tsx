import type { Routine, Folder } from './types';
import { useState, useRef, useEffect } from 'react';
import { useModalFocus } from '../../shared/ui/useModalFocus';
import { useBackAction } from '../../shared/lib/backNavigation';
import type { Item, Exercise } from '../exercises/types';
import { api } from '../../shared/api/client';
import type { FormEvent, ReactNode } from 'react';
import { RestTimeField } from './RestTimeField';
import { SetTypesField } from './SetTypesField';
import { compactSetTypes, plannedSetTypes, type SetType } from '../exercises/setTypes';
import { SortHandle } from '../../shared/ui/SortHandle';
import { moveItem } from '../../shared/lib/moveItem';

export function RoutineEditor({ routine, folders, close, done, readOnly = false }: { routine: Routine; folders: Folder[]; close: () => void; done: () => Promise<void>; readOnly?: boolean }) {
    const initialFolder = String(routine.folder_id ?? '');
    const [name, setName] = useState(routine.name), [folder, setFolder] = useState(initialFolder), [items, setItems] = useState<Item[]>(routine.exercises), [q, setQ] = useState(''), [results, setResults] = useState<Exercise[]>([]);
    const [builderPage, setBuilderPage] = useState(0), mobilePages = useRef<HTMLDivElement>(null);
    const panel = useRef<HTMLFormElement>(null);
    const [searchError, setSearchError] = useState('');
    const [saveError, setSaveError] = useState('');
    const [saving, setSaving] = useState(false);
    useEffect(() => {
        setResults([]);
        setSearchError('');
        const query = q.trim();
        if (readOnly || query.length < 2) return;
        const controller = new AbortController();
        const timer = setTimeout(() => {
            void api<Exercise[]>(`/exercises?q=${encodeURIComponent(query)}`, { signal: controller.signal })
                .then(found => { if (!controller.signal.aborted) setResults(found); })
                .catch(() => { if (!controller.signal.aborted) setSearchError('Could not search exercises. Try again.'); });
        }, 250);
        return () => { clearTimeout(timer); controller.abort(); };
    }, [q, readOnly]);
    const update = (index: number, field: keyof Item, value: number) => setItems(items.map((item, i) => i === index ? { ...item, [field]: value } : item));
    // Saving replaces the routine, so an exercise without set types is sent without the field.
    const withSetTypes = (item: Item) => { const set_types = compactSetTypes(item.set_types, Math.min(item.planned_sets ?? 3, 20)); return set_types.length ? { set_types } : {}; };
    const updateSetType = (index: number, setIndex: number, type: SetType) => setItems(current => current.map((item, i) => {
        if (i !== index) return item;
        // Keep staged types by set number while the count is being edited. Save trims to the final count.
        const types = plannedSetTypes(item.set_types, Math.max(item.set_types?.length ?? 0, setIndex + 1));
        types[setIndex] = type;
        return { ...item, set_types: compactSetTypes(types, types.length) };
    }));
    const rowTools = (item: Item, index: number) => <div className="builder-row-tools">
        <SetTypesField name={item.name} count={item.planned_sets ?? 3} types={item.set_types} readOnly={readOnly} onChange={(setIndex, type) => updateSetType(index, setIndex, type)}/>
    </div>;
    const targetFields = (item: Item, index: number) => item.exercise?.tracking === 'hold'
        ? <label className="rest-reps"><input disabled={readOnly} aria-label={`${item.name} hold seconds`} inputMode="numeric"
            value={item.target_seconds ?? 30} onChange={event => update(index, 'target_seconds', Number(event.target.value))}/>s</label>
        : <div className="rest-reps"><input disabled={readOnly} aria-label={`${item.name} minimum reps`} inputMode="numeric" value={item.target_reps_min ?? item.target_reps ?? ''} onChange={event => update(index, 'target_reps_min', Number(event.target.value))}/><span>–</span><input disabled={readOnly} aria-label={`${item.name} maximum reps`} inputMode="numeric" value={item.target_reps_max ?? item.target_reps ?? ''} onChange={event => update(index, 'target_reps_max', Number(event.target.value))}/></div>;
    const addExercise = (exercise: Exercise) => { if (!items.some(item => item.exercise_id === exercise.id || item.exercise?.id === exercise.id)) setItems([...items, { exercise_id: exercise.id, exercise, name: exercise.name, planned_sets: 3, ...(exercise.tracking === 'hold' ? { target_seconds: 30 } : {}), target_reps_min: 8, target_reps_max: 12, rest_seconds: 90 }]); setQ(''); setResults([]); };
    const save = async (event: FormEvent) => { event.preventDefault(); if (readOnly || saving) return; setSaving(true); setSaveError(''); try { await api(routine.scheduled_on ? `/calendar/${routine.scheduled_on}/routine/${routine.id}` : routine.id ? `/routines/${routine.id}` : '/routines', { method: routine.id ? 'PUT' : 'POST', body: JSON.stringify({ name, folder_id: folder ? Number(folder) : null, exercises: items.map(item => ({ exercise_id: item.exercise_id ?? item.exercise?.id, planned_sets: item.planned_sets ?? 3, target_reps_min: item.target_reps_min ?? item.target_reps ?? 8, target_reps_max: item.target_reps_max ?? item.target_reps ?? 12, rest_seconds: item.rest_seconds ?? 90, target_weight: item.target_weight, target_seconds: item.exercise?.tracking === 'hold' ? item.target_seconds ?? 30 : undefined, ...withSetTypes(item) })) }) }); await done(); } catch (error) { setSaveError(error instanceof Error ? error.message : 'Could not save this workout day.'); } finally { setSaving(false); } };
    const dismiss = () => {
        if (saving) return;
        const dirty = name !== routine.name || folder !== initialFolder || JSON.stringify(items) !== JSON.stringify(routine.exercises);
        if (readOnly || !dirty || window.confirm('Discard unsaved workout day changes?')) close();
    };
    useBackAction(true, dismiss);
    useModalFocus(panel, true, dismiss);
    const exerciseName = (item: Item) => item.exercise?.name ?? item.name;
    const muscleName = (item: Item) => item.exercise?.primary_muscle ?? item.primary_muscle ?? 'Unmapped muscle';
    const moveExercise = (from: number, to: number) => { if (!readOnly) setItems(current => moveItem(current, from, to)); };
    const sortHandle = (item: Item, index: number) => !readOnly && items.length > 1 && <SortHandle name={exerciseName(item)} index={index} count={items.length} onMove={moveExercise}/>;
    // Each list shows a drag handle before the exercise name.
    const exerciseCell = (item: Item, index: number, className = '', tools?: ReactNode) => <div className={`builder-exercise ${className}`.trim()}>{sortHandle(item, index)}<div><b>{exerciseName(item)}</b><small>{muscleName(item)}</small>{tools}</div></div>;
    const emptyText = readOnly ? 'No exercises in this workout day.' : 'No exercises yet. Search above to add one.';
    const goToPage = (page: number) => { const pages = mobilePages.current; if (pages) pages.scrollTo({ left: page * pages.clientWidth, behavior: 'smooth' }); setBuilderPage(page); };
    return <div className="back" onPointerDown={event => { if (event.button === 0 && event.target === event.currentTarget) dismiss(); }}><form ref={panel} tabIndex={-1} role="dialog" aria-modal="true" aria-label={readOnly ? "Routine details" : "Routine editor"} className="modal routine-editor rest-editor" onSubmit={save}><div className="modal-head"><div><p className="overline">WORKOUT DAY BUILDER</p><h2>{routine.scheduled_on ? 'Edit planned workout' : routine.id ? 'Edit workout day' : 'New workout day'}</h2>{routine.scheduled_on && <p>{routine.scheduled_on} · Changes apply only to this workout.</p>}</div><button type="button" aria-label="Close details" onClick={dismiss}>×</button></div><div className="builder-basics"><label>DAY NAME<input disabled={readOnly} value={name} onChange={event => setName(event.target.value)}/></label><label>{routine.scheduled_on ? 'DATE' : 'FOLDER'}{routine.scheduled_on ? <input disabled={readOnly} readOnly value={routine.scheduled_on}/> : <select disabled={readOnly} value={folder} onChange={event => setFolder(event.target.value)}>
            {!initialFolder && <option value="">No folder</option>}
            {folders.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>}</label></div><label className="add-exercise-label">ADD EXERCISE<input disabled={readOnly} value={q} onChange={event => setQ(event.target.value)} placeholder="Search exercises, e.g. bench press"/></label>{searchError && <p role="alert">{searchError}</p>}{saveError && <p role="alert">{saveError}</p>}<div className="search">{results.map(item => <button type="button" key={item.id} onClick={() => addExercise(item)}><span><b>{item.name}</b><small>{item.primary_muscle ?? 'Unmapped'} · {item.equipment}</small></span>＋</button>)}</div>
        <div className="rest-builder-list desktop-rest-builder"><div className="rest-builder-head"><span>EXERCISE</span><span>SETS</span><span>{items.some(item => item.exercise?.tracking === 'hold') ? 'REPS / SEC' : 'REPS'}</span><span>REST</span><span /></div>{!items.length && <p className="builder-empty">{emptyText}</p>}{items.map((item, index) => <div className="rest-builder-row" data-sort-item key={item.exercise_id ?? item.exercise?.id ?? item.name}>{exerciseCell(item, index, '', rowTools(item, index))}<input disabled={readOnly} aria-label={`${item.name} sets`} inputMode="numeric" value={item.planned_sets ?? ''} onChange={event => update(index, 'planned_sets', Number(event.target.value))}/>{targetFields(item, index)}<RestTimeField readOnly={readOnly} seconds={item.rest_seconds ?? 90} name={item.name} onChange={seconds => update(index, 'rest_seconds', seconds)}/><button disabled={readOnly} type="button" aria-label={`Remove ${item.name}`} onClick={() => setItems(items.filter((_, i) => i !== index))}>×</button></div>)}</div>
        <div className="mobile-rest-builder"><div className="mobile-builder-pages" ref={mobilePages} onScroll={event => { const element = event.currentTarget; setBuilderPage(Math.round(element.scrollLeft / element.clientWidth)); }}>
            <section className="mobile-builder-page" aria-label="Sets and reps">{!items.length && <p className="builder-empty">{emptyText}</p>}{items.map((item, index) => <div className="mobile-builder-row mobile-builder-targets" data-sort-item key={item.exercise_id ?? item.exercise?.id ?? item.name}>{exerciseCell(item, index, 'mobile-builder-exercise')}<label className="mobile-builder-field">Sets<input disabled={readOnly} aria-label={`${item.name} sets`} inputMode="numeric" value={item.planned_sets ?? ''} onChange={event => update(index, 'planned_sets', Number(event.target.value))}/></label><div className="mobile-builder-field"><span>{item.exercise?.tracking === 'hold' ? 'Hold' : 'Reps'}</span>{targetFields(item, index)}</div><button disabled={readOnly} type="button" aria-label={`Remove ${item.name}`} onClick={() => setItems(items.filter((_, i) => i !== index))}>×</button>{rowTools(item, index)}</div>)}</section>
            <section className="mobile-builder-page" aria-label="Rest times"><div className="mobile-builder-head mobile-rest-head"><span>EXERCISE</span><span>REST</span></div>{!items.length && <p className="builder-empty">{emptyText}</p>}{items.map((item, index) => <div className="mobile-builder-row mobile-builder-rest" data-sort-item key={item.exercise_id ?? item.exercise?.id ?? item.name}>{exerciseCell(item, index)}<RestTimeField readOnly={readOnly} seconds={item.rest_seconds ?? 90} name={item.name} onChange={seconds => update(index, 'rest_seconds', seconds)}/></div>)}</section>
        </div><div className="mobile-builder-nav" aria-label="Workout builder pages"><button type="button" className={builderPage === 0 ? 'active' : ''} aria-label="Show sets and reps" aria-current={builderPage === 0 ? 'page' : undefined} onClick={() => goToPage(0)}><span />SETS &amp; REPS</button><button type="button" className={builderPage === 1 ? 'active' : ''} aria-label="Show rest times" aria-current={builderPage === 1 ? 'page' : undefined} onClick={() => goToPage(1)}><span />REST</button></div><p className="mobile-swipe-hint">Swipe sideways to switch pages</p><button disabled={readOnly || saving} className="primary wide mobile-builder-save">{saving ? 'Saving…' : 'Save workout day →'}</button></div>
        <p className="builder-tip">Choose the rest period for each exercise. The workout timer will use it after a set.</p><button disabled={readOnly || saving} className="primary wide desktop-builder-save">{saving ? 'Saving…' : 'Save workout day →'}</button></form></div>;
}
