import { useSyncExternalStore } from 'react';
import { viewportZoom } from './viewportUnits';

/** 'auto' enlarges the app to fill large windows; a number is a fixed zoom factor. */
export type UiScale = 'auto' | number;

export const UI_SCALES: { value: UiScale; label: string }[] = [
    { value: 'auto', label: 'Auto' },
    { value: 0.9, label: '90%' },
    { value: 1, label: '100%' },
    { value: 1.1, label: '110%' },
    { value: 1.25, label: '125%' },
    { value: 1.5, label: '150%' },
    { value: 1.75, label: '175%' },
];

/** Narrowest window, in CSS pixels, that gets the desktop layout (phone styles stop at 760px). */
const DESKTOP_MIN_WIDTH = 761;

/**
 * Zoom for a chosen scale in a window of this size. Phone layouts keep their normal size.
 * Media queries still see the real window, so a fixed scale never zooms the desktop layout
 * narrower than its narrowest supported width.
 */
export function uiZoom(scale: UiScale, width: number, height: number): number {
    if (scale === 'auto') return viewportZoom(width, height);
    if (width < DESKTOP_MIN_WIDTH) return 1;
    return Math.floor(Math.min(scale, Math.max(1, width / DESKTOP_MIN_WIDTH)) * 1000) / 1000;
}

const KEY = 'ui-scale';
const listeners = new Set<() => void>();
// Used when the browser blocks storage, so a choice still applies this session.
let unsaved: Record<string, UiScale> | null = null;

/** Screens are told apart by size, so a laptop and an external monitor keep separate choices. */
function screenKey(): string {
    const { width, height } = window.screen;
    return `${Math.max(width, height)}x${Math.min(width, height)}`;
}

function readAll(): Record<string, UiScale> {
    if (unsaved) return unsaved;
    try {
        const stored = JSON.parse(localStorage.getItem(KEY) ?? 'null') as unknown;
        if (!stored || typeof stored !== 'object') return {};
        return Object.fromEntries(Object.entries(stored).filter(([, value]) => UI_SCALES.some(option => option.value === value))) as Record<string, UiScale>;
    } catch { return {}; }
}

/** The scale chosen for the screen this window is on. */
export function readUiScale(): UiScale {
    return readAll()[screenKey()] ?? 'auto';
}

export function setUiScale(scale: UiScale) {
    const next = { ...readAll(), [screenKey()]: scale };
    if (scale === 'auto') delete next[screenKey()];
    try { localStorage.setItem(KEY, JSON.stringify(next)); unsaved = null; } catch { unsaved = next; }
    listeners.forEach(listener => listener());
}

/** Calls back when the choice changes here or in another tab, or the window may have moved screens. */
export function subscribeUiScale(listener: () => void) {
    listeners.add(listener);
    const onStorage = (event: StorageEvent) => { if (event.key === KEY) listener(); };
    window.addEventListener('storage', onStorage);
    window.addEventListener('resize', listener);
    return () => { listeners.delete(listener); window.removeEventListener('storage', onStorage); window.removeEventListener('resize', listener); };
}

export function useUiScale(): UiScale {
    return useSyncExternalStore(subscribeUiScale, readUiScale, () => 'auto');
}

/** What Auto zooms to in the current window, as a whole percentage. */
export function useAutoScalePercent(): number {
    return useSyncExternalStore(subscribeUiScale, () => Math.round(viewportZoom(window.innerWidth, window.innerHeight) * 100), () => 100);
}
