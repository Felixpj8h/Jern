import { useId, useLayoutEffect, useRef, useState } from 'react';
import { parseWeightIncrement, saveWeightIncrement } from './weightIncrements';

export function WeightIncrementEditor({ storageKey, increment, defaultIncrement, close }: {
    storageKey: string; increment: number | undefined; defaultIncrement: number; close: () => void;
}) {
    const [text, setText] = useState(increment?.toString() ?? '');
    const [error, setError] = useState('');
    const input = useRef<HTMLInputElement>(null);
    const id = useId();
    useLayoutEffect(() => { input.current?.focus(); }, []);

    return <form className="session-weight-increment" onKeyDown={event => {
        if (event.key === 'Escape') { event.stopPropagation(); close(); }
    }} onSubmit={event => {
        event.preventDefault();
        const value = text.trim();
        const next = parseWeightIncrement(value);
        if (value && next === undefined) {
            setError('Enter a positive increment with up to two decimal places.');
            input.current?.focus();
            return;
        }
        try { saveWeightIncrement(storageKey, next); }
        catch { setError('Could not save the increment on this device.'); return; }
        close();
    }}>
        <label htmlFor={id}>Weight increment (kg)</label>
        <div>
            <input ref={input} id={id} inputMode="decimal" value={text} placeholder={String(defaultIncrement)} aria-describedby={`${id}-hint`}
                onChange={event => { setText(event.target.value); setError(''); }}/>
            <button type="submit">Save increment</button>
            <button type="button" onClick={close}>Cancel</button>
        </div>
        <small id={`${id}-hint`}>Leave blank to use the default of {defaultIncrement} kg. Saved on this device.</small>
        {error && <small role="alert">{error}</small>}
    </form>;
}
