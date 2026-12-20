import { useSyncExternalStore } from 'react';
import { accountKey } from '../auth/auth';
import type { Item } from '../exercises/types';

const PREFIX = 'workout-weight-increment:';
const listeners = new Set<() => void>();

export function weightIncrementKey(exercise: Item): string {
    const id = exercise.exercise_id ?? exercise.cached_exercise_id ?? exercise.exercise?.id;
    const name = exercise.name.trim().replace(/\s+/g, ' ').toLowerCase();
    return accountKey(PREFIX + (id == null ? `name:${encodeURIComponent(name)}` : `id:${id}`));
}

export function parseWeightIncrement(text: string): number | undefined {
    if (!/^(?:\d+(?:[.,]\d{1,2})?|[.,]\d{1,2})$/.test(text)) return undefined;
    const increment = Number(text.replace(',', '.'));
    return increment > 0 && Number.isSafeInteger(Math.round(increment * 100)) ? increment : undefined;
}

function subscribe(listener: () => void) {
    const onStorage = (event: StorageEvent) => {
        if (event.key === null || event.key.startsWith(PREFIX)) listener();
    };
    listeners.add(listener);
    window.addEventListener('storage', onStorage);
    return () => { listeners.delete(listener); window.removeEventListener('storage', onStorage); };
}

export function useWeightIncrement(key: string | undefined) {
    return useSyncExternalStore(subscribe, () => {
        if (!key) return undefined;
        try { return parseWeightIncrement(localStorage.getItem(key) ?? ''); }
        catch { return undefined; }
    });
}

export function saveWeightIncrement(key: string, increment: number | undefined) {
    if (increment === undefined) localStorage.removeItem(key);
    else localStorage.setItem(key, String(increment));
    listeners.forEach(listener => listener());
}
