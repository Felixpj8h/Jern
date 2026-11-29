// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { SortHandle } from './SortHandle';
import { moveItem } from '../lib/moveItem';

afterEach(cleanup);

function List({ onMove = () => undefined, disabled = false }: { onMove?: (from: number, to: number) => void; disabled?: boolean }) {
    const [items, setItems] = useState(['Squat', 'Bench', 'Row', 'Curl']);
    return <ul>
        <li>Header</li>
        {items.map((name, index) => <li key={name} data-sort-item>
            <SortHandle name={name} index={index} count={items.length} disabled={disabled} onMove={(from, to) => { onMove(from, to); setItems(current => moveItem(current, from, to)); }}/>{name}
        </li>)}
    </ul>;
}
const rows = () => [...document.querySelectorAll<HTMLElement>('[data-sort-item]')];
const order = () => rows().map(row => row.textContent);
const transforms = () => rows().map(row => row.style.transform);
// Rows are 50px tall with 10px gaps, so a row's slot is 60px.
function layoutRows() {
    rows().forEach((row, i) => {
        const top = 100 + i * 60;
        row.getBoundingClientRect = () => ({ top, bottom: top + 50, height: 50, left: 0, right: 300, width: 300, x: 0, y: top, toJSON: () => ({}) });
    });
}
const pointer = (clientY: number) => ({ pointerId: 1, isPrimary: true, button: 0, clientY });

it('drags a row down past the rows it covers and drops it in their place', () => {
    const onMove = vi.fn();
    render(<List onMove={onMove}/>);
    layoutRows();
    const handle = screen.getByRole('button', { name: 'Reorder Squat' });
    fireEvent.pointerDown(handle, pointer(125));
    expect(rows()[0]).toHaveAttribute('data-sort-dragging');
    expect(rows()[0].parentElement).toHaveAttribute('data-sorting');
    fireEvent.pointerMove(handle, pointer(225));
    expect(transforms()).toEqual(['translate3d(0,100px,0)', 'translate3d(0,-60px,0)', 'translate3d(0,-60px,0)', '']);
    fireEvent.pointerUp(handle, pointer(225));
    expect(onMove).toHaveBeenCalledExactlyOnceWith(0, 2);
    expect(order()).toEqual(['Bench', 'Row', 'Squat', 'Curl']);
    expect(transforms()).toEqual(['', '', '', '']);
    expect(document.querySelector('[data-sorting], [data-sort-dragging]')).toBeNull();
});

it('keeps a row dragged past the top of the list in the first slot', () => {
    render(<List/>);
    layoutRows();
    const handle = screen.getByRole('button', { name: 'Reorder Curl' });
    fireEvent.pointerDown(handle, pointer(305));
    fireEvent.pointerMove(handle, pointer(100));
    expect(transforms()).toEqual(['translate3d(0,60px,0)', 'translate3d(0,60px,0)', 'translate3d(0,60px,0)', 'translate3d(0,-180px,0)']);
    fireEvent.pointerUp(handle, pointer(100));
    expect(order()).toEqual(['Curl', 'Squat', 'Bench', 'Row']);
});

it('leaves the order alone when a drag is cancelled or dropped in its own slot', () => {
    const onMove = vi.fn();
    render(<List onMove={onMove}/>);
    layoutRows();
    const handle = screen.getByRole('button', { name: 'Reorder Bench' });
    fireEvent.pointerDown(handle, pointer(185));
    fireEvent.pointerMove(handle, pointer(300));
    fireEvent.pointerCancel(handle, pointer(300));
    fireEvent.pointerDown(handle, pointer(185));
    fireEvent.pointerMove(handle, pointer(200));
    fireEvent.pointerUp(handle, pointer(200));
    expect(onMove).not.toHaveBeenCalled();
    expect(order()).toEqual(['Squat', 'Bench', 'Row', 'Curl']);
    expect(transforms()).toEqual(['', '', '', '']);
});

it('moves a row with the arrow keys and keeps focus on its handle', () => {
    const onMove = vi.fn();
    render(<List onMove={onMove}/>);
    const handle = screen.getByRole('button', { name: 'Reorder Squat' });
    handle.focus();
    fireEvent.keyDown(handle, { key: 'ArrowUp' });
    expect(onMove).not.toHaveBeenCalled();
    fireEvent.keyDown(handle, { key: 'ArrowDown' });
    fireEvent.keyDown(handle, { key: 'ArrowDown' });
    expect(order()).toEqual(['Bench', 'Row', 'Squat', 'Curl']);
    expect(handle).toHaveFocus();
});

it('ignores drags and keys while disabled', () => {
    const onMove = vi.fn();
    render(<List onMove={onMove} disabled/>);
    layoutRows();
    const handle = screen.getByRole('button', { name: 'Reorder Squat' });
    expect(handle).toBeDisabled();
    fireEvent.pointerDown(handle, pointer(125));
    fireEvent.pointerMove(handle, pointer(300));
    fireEvent.pointerUp(handle, pointer(300));
    fireEvent.keyDown(handle, { key: 'ArrowDown' });
    expect(onMove).not.toHaveBeenCalled();
    expect(document.querySelector('[data-sorting]')).toBeNull();
});
