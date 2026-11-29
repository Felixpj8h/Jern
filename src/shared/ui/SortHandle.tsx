import { useEffect, useLayoutEffect, useRef, type KeyboardEvent, type PointerEvent } from 'react';
import './sort-handle.css';

// A drag handle for a row marked with data-sort-item. It reorders the row among the
// data-sort-item siblings in the same parent, so every rendered list sorts on its own.
// Rows move with inline transforms while dragging; the list itself changes only on drop.
type Drag = {
    pointerId: number; from: number; to: number; startY: number; y: number;
    list: HTMLElement; items: HTMLElement[]; tops: number[]; bottoms: number[]; centers: number[];
    up: number; down: number; min: number; max: number;
    scroller: HTMLElement; startScroll: number; frame: number;
};

const EDGE = 56, SPEED = 14;

function scrollParent(element: HTMLElement): HTMLElement {
    for (let node = element.parentElement; node; node = node.parentElement) {
        const { overflowY } = getComputedStyle(node);
        if ((overflowY === 'auto' || overflowY === 'scroll') && node.scrollHeight > node.clientHeight) return node;
    }
    return (document.scrollingElement as HTMLElement | null) ?? document.documentElement;
}

const offset = (drag: Drag) => Math.min(drag.max, Math.max(drag.min, drag.y - drag.startY + drag.scroller.scrollTop - drag.startScroll));

// The dragged row follows the pointer; rows it passes slide by its height to open its new slot.
function layout(drag: Drag) {
    const shift = offset(drag), last = drag.items.length - 1;
    let to = drag.from;
    if (shift > 0) while (to < last && drag.bottoms[drag.from] + shift > drag.centers[to + 1]) to++;
    else while (to > 0 && drag.tops[drag.from] + shift < drag.centers[to - 1]) to--;
    drag.to = to;
    drag.items.forEach((item, i) => {
        item.style.transform = i === drag.from ? `translate3d(0,${shift}px,0)`
            : i > drag.from && i <= to ? `translate3d(0,${-drag.down}px,0)`
            : i < drag.from && i >= to ? `translate3d(0,${drag.up}px,0)` : '';
    });
}

// Scrolls the list's scroll container while the pointer rests near its top or bottom edge.
function autoScroll(drag: Drag) {
    drag.frame = 0;
    const page = drag.scroller === document.scrollingElement || drag.scroller === document.documentElement;
    const rect = page ? null : drag.scroller.getBoundingClientRect();
    const top = Math.max(rect?.top ?? 0, 0), bottom = Math.min(rect?.bottom ?? window.innerHeight, window.innerHeight);
    const depth = drag.y < top + EDGE ? drag.y - top - EDGE : drag.y > bottom - EDGE ? drag.y - bottom + EDGE : 0;
    if (!depth) return;
    const before = drag.scroller.scrollTop;
    drag.scroller.scrollTop = before + Math.sign(depth) * Math.ceil(Math.min(1, Math.abs(depth) / EDGE) * SPEED);
    if (drag.scroller.scrollTop === before) return;
    layout(drag);
    drag.frame = requestAnimationFrame(() => autoScroll(drag));
}

function reset(drag: Drag) {
    cancelAnimationFrame(drag.frame);
    drag.list.removeAttribute('data-sorting');
    for (const item of drag.items) { item.style.transform = ''; item.removeAttribute('data-sort-dragging'); }
}

export function SortHandle({ name, index, count, disabled = false, onMove }: {
    name: string; index: number; count: number; disabled?: boolean; onMove: (from: number, to: number) => void;
}) {
    const button = useRef<HTMLButtonElement>(null);
    const drag = useRef<Drag | null>(null);
    const refocus = useRef(false);
    // Reordering can detach the focused handle from the page, so a keyboard move restores its focus.
    useLayoutEffect(() => {
        if (!refocus.current) return;
        refocus.current = false;
        if (document.activeElement !== button.current) button.current?.focus();
    });
    useEffect(() => () => { if (drag.current) reset(drag.current); }, []);

    const start = (event: PointerEvent<HTMLButtonElement>) => {
        if (disabled || drag.current || !event.isPrimary || event.button !== 0) return;
        const item = event.currentTarget.closest<HTMLElement>('[data-sort-item]'), list = item?.parentElement;
        if (!item || !list) return;
        const items = [...list.children].filter((child): child is HTMLElement => child instanceof HTMLElement && child.hasAttribute('data-sort-item'));
        const from = items.indexOf(item), last = items.length - 1;
        if (from < 0 || last < 1) return;
        event.preventDefault();
        try { event.currentTarget.setPointerCapture(event.pointerId); } catch { /* The pointer is already gone. */ }
        const rects = items.map(entry => entry.getBoundingClientRect());
        const tops = rects.map(rect => rect.top), bottoms = rects.map(rect => rect.bottom), scroller = scrollParent(list);
        drag.current = {
            pointerId: event.pointerId, from, to: from, startY: event.clientY, y: event.clientY, list, items, tops, bottoms,
            centers: rects.map(rect => rect.top + rect.height / 2),
            up: from > 0 ? bottoms[from] - bottoms[from - 1] : 0, down: from < last ? tops[from + 1] - tops[from] : 0,
            min: tops[0] - tops[from], max: bottoms[last] - bottoms[from], scroller, startScroll: scroller.scrollTop, frame: 0,
        };
        list.setAttribute('data-sorting', '');
        item.setAttribute('data-sort-dragging', '');
    };
    const move = (event: PointerEvent<HTMLButtonElement>) => {
        const current = drag.current;
        if (!current || current.pointerId !== event.pointerId) return;
        current.y = event.clientY;
        layout(current);
        if (!current.frame) autoScroll(current);
    };
    const finish = (event: PointerEvent<HTMLButtonElement>, commit: boolean) => {
        const current = drag.current;
        if (!current || current.pointerId !== event.pointerId) return;
        drag.current = null;
        reset(current);
        // Skip the move if the list re-rendered with different rows during the drag.
        const intact = current.items.every(item => item.parentElement === current.list);
        if (commit && intact && current.to !== current.from) onMove(current.from, current.to);
    };
    const key = (event: KeyboardEvent<HTMLButtonElement>) => {
        const to = event.key === 'ArrowUp' ? index - 1 : event.key === 'ArrowDown' ? index + 1 : null;
        if (to === null || disabled || drag.current) return;
        event.preventDefault();
        if (to < 0 || to >= count) return;
        refocus.current = true;
        onMove(index, to);
        requestAnimationFrame(() => { refocus.current = false; });
    };

    return <button ref={button} type="button" className="sort-handle" disabled={disabled} aria-label={`Reorder ${name}`} aria-keyshortcuts="ArrowUp ArrowDown" title="Drag to reorder"
        onPointerDown={start} onPointerMove={move} onPointerUp={event => finish(event, true)} onPointerCancel={event => finish(event, false)} onLostPointerCapture={event => finish(event, false)} onKeyDown={key}>
        <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="9" cy="6" r="1.7"/><circle cx="15" cy="6" r="1.7"/><circle cx="9" cy="12" r="1.7"/><circle cx="15" cy="12" r="1.7"/><circle cx="9" cy="18" r="1.7"/><circle cx="15" cy="18" r="1.7"/></svg>
    </button>;
}
