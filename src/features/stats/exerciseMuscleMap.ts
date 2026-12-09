import { api } from '../../shared/api/client';
import { demoApi } from '../demo/api';
import { decodeBodyImages } from '../dashboard/muscles/bodyMapData';
import type { MuscleSource } from './progressStats';

export type ExerciseMuscleMap = {
    primary: string[];
    secondary: string[];
    muscles: { id: number; name: string; is_front: boolean; image_url: string; role: 'primary' | 'secondary' }[];
};

type Entry = { promise: Promise<ExerciseMuscleMap>; result?: ExerciseMuscleMap };
const cache = new Map<string, Entry>();

/** The query sent for an exercise: its name and the muscle labels saved with its latest session. */
function muscleQuery(exercise: MuscleSource) {
    const query = new URLSearchParams({ name: exercise.name });
    if (exercise.primary_muscle) query.set('primary', exercise.primary_muscle);
    for (const muscle of exercise.secondary_muscles ?? []) query.append('secondary', muscle);
    if (exercise.muscle_group) query.set('group', exercise.muscle_group);
    return `?${query}`;
}

export const exerciseMuscleMapKey = (readOnly: boolean, exercise: MuscleSource) => `${readOnly ? 'demo' : 'account'}${muscleQuery(exercise)}`;

export const cachedExerciseMuscleMap = (key: string) => cache.get(key)?.result ?? null;

/** The muscles an exercise trains, with its artwork decoded so the figures appear in one step. Failures are not cached. */
export function loadExerciseMuscleMap(readOnly: boolean, exercise: MuscleSource): Promise<ExerciseMuscleMap> {
    const key = exerciseMuscleMapKey(readOnly, exercise);
    const existing = cache.get(key);
    if (existing) return existing.promise;
    const entry: Entry = { promise: (readOnly ? demoApi : api)<ExerciseMuscleMap>(`/dashboard/exercise-body-map${muscleQuery(exercise)}`).then(async data => {
        await decodeBodyImages(data.muscles.map(muscle => muscle.image_url));
        entry.result = data;
        return data;
    }) };
    entry.promise.catch(() => { if (cache.get(key) === entry) cache.delete(key); });
    cache.set(key, entry);
    return entry.promise;
}

/** Tests only. */
export const clearExerciseMuscleMapCache = () => cache.clear();
