// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { readUiScale, setUiScale, subscribeUiScale, uiZoom } from './uiScale';

const setScreen = (width: number, height: number) => {
    Object.defineProperty(window.screen, 'width', { configurable: true, value: width });
    Object.defineProperty(window.screen, 'height', { configurable: true, value: height });
};

afterEach(() => { localStorage.clear(); setScreen(1280, 800); });

describe('uiZoom', () => {
    it('keeps Auto filling large windows', () => {
        expect(uiZoom('auto', 2560, 1440)).toBeCloseTo(1.777, 3);
        expect(uiZoom('auto', 1280, 720)).toBe(1);
    });

    it('applies a fixed size on desktop windows, including on large screens', () => {
        expect(uiZoom(1, 2560, 1440)).toBe(1);
        expect(uiZoom(0.9, 1280, 720)).toBe(0.9);
        expect(uiZoom(1.25, 2560, 1440)).toBe(1.25);
    });

    it('never zooms the desktop layout narrower than its narrowest width', () => {
        expect(uiZoom(1.75, 1000, 900)).toBeCloseTo(1.314, 3);
        expect(uiZoom(1.5, 761, 900)).toBe(1);
    });

    it('leaves phone layouts at their normal size', () => {
        expect(uiZoom(0.9, 390, 844)).toBe(1);
        expect(uiZoom(1.5, 760, 1000)).toBe(1);
    });
});

describe('stored interface size', () => {
    it('defaults to Auto and remembers a choice for each screen', () => {
        setScreen(1280, 800);
        expect(readUiScale()).toBe('auto');
        setUiScale(1.1);
        expect(readUiScale()).toBe(1.1);
        setScreen(2560, 1440);
        expect(readUiScale()).toBe('auto');
        setUiScale(1);
        expect(readUiScale()).toBe(1);
        setScreen(800, 1280);
        expect(readUiScale()).toBe(1.1);
    });

    it('forgets the screen when set back to Auto and ignores unknown values', () => {
        setUiScale(1.5);
        setUiScale('auto');
        expect(JSON.parse(localStorage.getItem('ui-scale')!)).toEqual({});
        localStorage.setItem('ui-scale', JSON.stringify({ '1280x800': 3 }));
        expect(readUiScale()).toBe('auto');
        localStorage.setItem('ui-scale', 'not json');
        expect(readUiScale()).toBe('auto');
    });

    it('notifies subscribers of a new choice', () => {
        const listener = vi.fn();
        const unsubscribe = subscribeUiScale(listener);
        setUiScale(1.25);
        expect(listener).toHaveBeenCalled();
        unsubscribe();
    });
});
