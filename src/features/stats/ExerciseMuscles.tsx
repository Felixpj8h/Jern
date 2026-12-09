import { useEffect, useState } from 'react';
import { BodyFigures } from '../dashboard/muscles/BodyFigures';
import { cachedExerciseMuscleMap, exerciseMuscleMapKey, loadExerciseMuscleMap, type ExerciseMuscleMap } from './exerciseMuscleMap';
import type { MuscleSource } from './progressStats';

/** Front and back figures with the exercise's primary and secondary muscles, and a legend naming them. */
export function ExerciseMuscles({ exercise, readOnly = false }: { exercise: MuscleSource; readOnly?: boolean }) {
    const key = exerciseMuscleMapKey(readOnly, exercise);
    // The previous exercise's map stays (dimmed) while the next one loads, so the column does not jump.
    const [shown, setShown] = useState<{ key: string; map: ExerciseMuscleMap } | null>(() => { const cached = cachedExerciseMuscleMap(key); return cached && { key, map: cached }; });
    const [failedKey, setFailedKey] = useState<string | null>(null);
    const [retry, setRetry] = useState(0);
    // A new history load re-runs this with an equal exercise; the cached map answers it without a request.
    useEffect(() => {
        let active = true;
        loadExerciseMuscleMap(readOnly, exercise)
            .then(map => { if (active) { setShown({ key, map }); setFailedKey(null); } })
            .catch(() => { if (active) setFailedKey(key); });
        return () => { active = false; };
    }, [key, readOnly, exercise, retry]);

    if (failedKey === key) return <div className="stats-muscles-status" role="status"><span>Could not load the muscle map.</span><button type="button" onClick={() => { setFailedKey(null); setRetry(value => value + 1); }}>Retry</button></div>;
    if (!shown) return <div className="stats-muscles-status" role="status" aria-busy="true"><span className="stats-delayed">Loading muscles…</span></div>;
    const { map } = shown;
    if (!map.primary.length && !map.secondary.length) return <p className="stats-muscles-empty">No muscle data for this exercise.</p>;
    return <MuscleMap map={map} updating={shown.key !== key} />;
}

const ROLES = [['primary', 'Primary'], ['secondary', 'Secondary']] as const;

function MuscleMap({ map, updating }: { map: ExerciseMuscleMap; updating: boolean }) {
    // A muscle picked in the legend is spotlit on the figures; the others fade back.
    const [picked, setPicked] = useState<{ map: ExerciseMuscleMap; name: string; pinned: boolean } | null>(null);
    const spotlight = picked?.map === map ? picked.name : null;
    const pinned = picked?.map === map && picked.pinned ? picked.name : null;
    const pin = (name: string) => setPicked(current => current?.map === map && current.name === name && current.pinned ? null : { map, name, pinned: true });
    const preview = (name: string | null) => setPicked(current => current?.map === map && current.pinned ? current : name ? { map, name, pinned: false } : null);
    // Primary layers go on top, so a muscle listed in both roles shows as primary.
    const layers = [...map.muscles].sort((a, b) => (a.role === 'primary' ? 1 : 0) - (b.role === 'primary' ? 1 : 0));
    const drawn = new Set(map.muscles.map(muscle => muscle.name));
    const described = (view: 'front' | 'back') => map.muscles.filter(muscle => muscle.is_front === (view === 'front')).map(muscle => `${muscle.name} (${muscle.role})`).join(', ') || 'no highlighted muscles';
    return <div className={`exercise-muscle-map ${updating ? 'is-updating' : ''} ${spotlight ? 'has-spotlight' : ''}`} aria-busy={updating}>
        <BodyFigures solid
            layers={layers.map(muscle => ({ key: muscle.name, id: muscle.id, is_front: muscle.is_front, image_url: muscle.image_url, tone: muscle.role, opacity: spotlight && spotlight !== muscle.name ? .16 : 1 }))}
            label={view => `${view === 'front' ? 'Front' : 'Back'} view: ${described(view)}`}
        />
        <dl className="stats-muscle-legend">
            {ROLES.map(([role, title]) => map[role].length > 0 && <div key={role} data-role={role}>
                <dt><i aria-hidden="true" />{title}</dt>
                <dd>{map[role].map(name => <button type="button" key={name}
                    className={`stats-muscle-chip ${drawn.has(name) ? '' : 'not-drawn'}`}
                    aria-pressed={pinned === name} title={drawn.has(name) ? `Show ${name} on the map` : 'Not drawn on the map'}
                    onClick={() => pin(name)}
                    onPointerEnter={event => { if (event.pointerType === 'mouse') preview(name); }}
                    onPointerLeave={event => { if (event.pointerType === 'mouse') preview(null); }}
                >{name}{!drawn.has(name) && <span className="visually-hidden"> (not drawn on the map)</span>}</button>)}</dd>
            </div>)}
        </dl>
    </div>;
}
