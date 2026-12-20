import { OptionsMenu } from '../../shared/ui/OptionsMenu';
import { isRoutineFolder, type Folder, type Routine, type RoutineGroup } from './types';
import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { api } from '../../shared/api/client';
import { routineMuscles } from './routineMuscles';
import { PageHeader } from '../../shared/ui/PageHeader';
import { RoutineEditor } from './RoutineEditor';
import { WorkoutTransfer } from './WorkoutTransfer';
import { hasWorkoutLink } from './sharing';

export function Routines({ folders, refresh, start, note, readOnly = false }: {
    readOnly?: boolean;
    folders: RoutineGroup[];
    refresh: () => Promise<void>;
    start: (r: Routine) => void;
    note: (s: string) => void;
}) {
    const [error, setError] = useState('');
    const [edit, setEdit] = useState<Routine | null>(null), [folder, setFolder] = useState(''); const add = async (e: FormEvent) => { e.preventDefault(); if (readOnly || !folder.trim())
    return; await api('/folders', { method: 'POST', body: JSON.stringify({ name: folder.trim() }) }); setFolder(''); await refresh(); }; const renameFolder = async (f: Folder) => { if (readOnly) return; const name = window.prompt('Folder name', f.name); if (name?.trim()) {
    await api(`/folders/${f.id}`, { method: 'PUT', body: JSON.stringify({ name: name.trim() }) });
    await refresh();
    note('Folder renamed');
} };
    const remove = async (path: string, description: string, confirmation: string) => {
        if (readOnly || !window.confirm(`${description}? Scheduled occurrences will be removed. Logged workouts stay in History.`)) return;
        setError('');
        try {
            await api(path, { method: 'DELETE' });
            await refresh();
            note(confirmation);
        } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not delete. Try again.'); }
    };
    const realFolders = folders.filter(isRoutineFolder);
    const [openFolders, setOpenFolders] = useState<(number | null)[] | null>(null);
    const expanded = openFolders ?? (folders[0] ? [folders[0].id] : []);
    const toggleFolder = (id: number | null) => setOpenFolders(current => { const open = current ?? (folders[0] ? [folders[0].id] : []); return open.includes(id) ? open.filter(value => value !== id) : [...open, id]; });
    const defaultFolderId = expanded.find(id => id !== null) ?? realFolders[0]?.id;
    const newDay = (folderId: number) => setEdit({ id: 0, name: 'New workout day', folder_id: folderId, exercises: [] });
    const [transfer, setTransfer] = useState<{ routine?: Routine; sharedFolder?: Folder; initialLink?: string } | null>(() => !readOnly && hasWorkoutLink() ? { initialLink: window.location.href } : null);
    const [message, setMessage] = useState('');
    useEffect(() => {
        const openLink = () => { if (!readOnly && hasWorkoutLink()) setTransfer({ initialLink: window.location.href }); };
        window.addEventListener('hashchange', openLink);
        return () => window.removeEventListener('hashchange', openLink);
    }, [readOnly]);
    const muscles = routineMuscles;
    return <div className="routine-manager">
        <PageHeader action={<div className="routine-header-actions">
            <button disabled={readOnly} type="button" className="routine-import" onClick={() => { setMessage(''); setTransfer({}); }}>Import from link</button>
            {defaultFolderId !== undefined && <button disabled={readOnly} type="button" className="routine-new-day" onClick={() => newDay(defaultFolderId)}>New workout day <span aria-hidden="true">＋</span></button>}
        </div>}><h1>Workout routines</h1></PageHeader>
        {error && <p role="alert">{error}</p>}
        {message && <p className="transfer-success" role="status">{message}</p>}
        <form className="routine-create" onSubmit={add}>
            <label htmlFor="routine-folder-name">New routine folder</label>
            <input disabled={readOnly} id="routine-folder-name" placeholder="e.g. Push / Pull / Legs" value={folder} onChange={event => setFolder(event.target.value)}/>
            <button disabled={readOnly} type="submit">Create folder</button>
        </form>
        {folders.length === 0 && <div className="empty">Create a folder to organize your workout days.</div>}
        <div className="routine-folder-list">{folders.map(f => { const isOpen = expanded.includes(f.id); return <section className={`routine-group ${isOpen ? 'open' : ''}`} key={f.id ?? 'unfiled'}>
            <div className="routine-group-head">
                <button type="button" className="routine-folder-toggle" aria-expanded={isOpen} onClick={() => toggleFolder(f.id)}>
                    <svg className="folder-chevron" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="m9 6 6 6-6 6" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/></svg>
                    <span className="routine-folder-copy"><span className="routine-folder-title">{f.name}</span><small>{f.routines.length} workout {f.routines.length === 1 ? 'day' : 'days'}</small></span>
                </button>
                {isRoutineFolder(f) && <div className="routine-group-actions">
                    {isOpen && <button disabled={readOnly} type="button" className="routine-add-day" onClick={() => newDay(f.id)}><span aria-hidden="true">＋</span> Add day</button>}
                    <OptionsMenu label={`More options for ${f.name}`}><button disabled={readOnly} type="button" onClick={() => { setTransfer({ sharedFolder: f }); setMessage(''); }}>Share folder and workouts</button><button disabled={readOnly} type="button" onClick={() => void renameFolder(f)}>Rename folder</button><button disabled={readOnly} type="button" className="danger" onClick={() => void remove(`/folders/${f.id}`, `Delete “${f.name}” and its ${f.routines.length} workout day(s)`, 'Folder removed')}>Delete folder</button></OptionsMenu>
                </div>}
            </div>
            {isOpen && <div className="routine-day-list">{f.routines.map((r, index) => <div className="routine-day-row" key={r.id}>
                <button type="button" className="routine-day-open" onClick={() => setEdit(r)}>
                    <span className="routine-day-number">Day {index + 1}</span>
                    <span className="routine-day-copy"><strong>{r.name}</strong><small>{r.exercises.length} {r.exercises.length === 1 ? 'exercise' : 'exercises'}{muscles(r) ? ` · ${muscles(r)}` : ''}</small></span>
                </button>
                <div className="routine-day-actions">
                    <button disabled={readOnly} type="button" className="routine-start" onClick={() => start(r)}>Start <span aria-hidden="true">→</span></button>
                    <OptionsMenu label={`More options for ${r.name}`}><button disabled={readOnly} type="button" onClick={() => { setTransfer({ routine: r }); setMessage(''); }}>Share workout</button><button disabled={readOnly} type="button" onClick={() => setEdit(r)}>Edit day</button><button disabled={readOnly} type="button" className="danger" onClick={() => void remove(`/routines/${r.id}`, `Delete workout day “${r.name}”`, 'Workout day removed')}>Delete day</button></OptionsMenu>
                </div>
            </div>)}{!f.routines.length && <div className="routine-list-empty">No workout days yet. Add your first day to this folder.</div>}</div>}
        </section>; })}</div>
        {transfer && <WorkoutTransfer key={transfer.sharedFolder ? `folder-${transfer.sharedFolder.id}` : transfer.routine?.id ?? transfer.initialLink ?? 'paste'} {...transfer} folders={realFolders} close={() => setTransfer(null)} imported={async saved => { setTransfer(null); setOpenFolders(current => [...new Set([...(current ?? expanded), saved.folder_id!])]); setMessage(`“${saved.name}” imported. Ready to edit or start.`); await refresh(); }}/>}
        {edit && <RoutineEditor readOnly={readOnly} routine={edit} folders={realFolders} close={() => setEdit(null)} done={async () => { setEdit(null); await refresh(); note('Workout day saved'); }}/>}
    </div>;
}
