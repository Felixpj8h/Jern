import { useId, useState } from 'react';
import { niceStep } from '../../shared/lib/chartScale';
import { dateKey } from '../../shared/lib/format';
import { formatDate } from './progressStats';

export type ChartPoint = { id: string; date: string; value: number };

const dayTime = (date: string) => new Date(`${date}T12:00:00`).getTime();
const TICKS = 4;

/** Round y-axis values that bracket the data with one step of room above and below. */
function yScale(values: number[]) {
    const low = Math.min(...values), high = Math.max(...values);
    const step = niceStep(Math.max((high - low) / (TICKS - 1), high * .02, 1e-9));
    const floor = Math.floor(low / step) * step, ceiling = Math.ceil(high / step) * step;
    const min = Math.max(0, floor === low ? floor - step : floor), max = ceiling === high ? ceiling + step : ceiling;
    return { min, max, ticks: Array.from({ length: Math.round((max - min) / step) + 1 }, (_, index) => min + index * step) };
}

/**
 * One point per session along the selected period, drawn like the dashboard's bodyweight chart.
 * Hovering or tapping anywhere on the plot picks the nearest session; each session is also a
 * focusable point for keyboard and screen reader users.
 */
export function ProgressChart({ points, start, end, format, label }: { points: ChartPoint[]; start: string; end: string; format: (value: number) => string; label: string }) {
    const gradient = `stats-area-${useId().replace(/:/g, '')}`;
    const [active, setActive] = useState<string | null>(null);
    const startTime = dayTime(start), span = Math.max(1, dayTime(end) - startTime);
    const { min, max, ticks } = yScale(points.map(point => point.value));
    const x = (date: string) => 1.5 + (dayTime(date) - startTime) / span * 97;
    const y = (value: number) => 96 - (value - min) / (max - min || 1) * 92;
    const plotted = points.map(point => ({ ...point, x: x(point.date), y: y(point.value) }));
    const curve = plotted.slice(1).reduce((path, point, index) => {
        const previous = plotted[index], bend = (point.x - previous.x) / 3;
        return `${path} C ${previous.x + bend},${previous.y} ${point.x - bend},${point.y} ${point.x},${point.y}`;
    }, plotted.length ? `M ${plotted[0].x},${plotted[0].y}` : '');
    const area = plotted.length > 1 ? `${curve} L ${plotted.at(-1)!.x},100 L ${plotted[0].x},100 Z` : '';
    const dates = Array.from({ length: 5 }, (_, index) => dateKey(new Date(startTime + span * index / 4)));
    const shown = plotted.find(point => point.id === active) ?? null;
    const pickNearest = (event: React.PointerEvent<HTMLDivElement>) => {
        const box = event.currentTarget.getBoundingClientRect();
        if (!box.width || !plotted.length) return;
        const at = (event.clientX - box.left) / box.width * 100;
        setActive(plotted.reduce((best, point) => Math.abs(point.x - at) < Math.abs(best.x - at) ? point : best).id);
    };

    return <div className="stats-chart" role="figure" aria-label={label}>
        <div className="stats-chart-axis" aria-hidden="true">{ticks.map(value => <span key={value} style={{ top: `${y(value)}%` }}>{format(value)}</span>)}</div>
        <div className="stats-chart-plot" onPointerMove={pickNearest} onPointerDown={pickNearest} onPointerLeave={event => { if (event.pointerType === 'mouse') setActive(null); }}>
            <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
                <defs><linearGradient id={gradient} x1="0" y1="0" x2="0" y2="1"><stop offset="0" style={{ stopColor: 'var(--stats-chart-color)', stopOpacity: .24 }} /><stop offset="1" style={{ stopColor: 'var(--stats-chart-color)', stopOpacity: 0 }} /></linearGradient></defs>
                <g className="stats-chart-grid">
                    {ticks.map(value => <line key={`y${value}`} x1="0" x2="100" y1={y(value)} y2={y(value)} />)}
                    {dates.map((_, index) => <line key={`x${index}`} x1={1.5 + index * 97 / 4} x2={1.5 + index * 97 / 4} y1="0" y2="100" />)}
                </g>
                {area && <path className="stats-chart-area" d={area} style={{ fill: `url(#${gradient})` }} />}
                {plotted.length > 1 && <path className="stats-chart-line" d={curve} />}
                {shown && <line className="stats-chart-guide" x1={shown.x} x2={shown.x} y1="0" y2="100" />}
            </svg>
            {plotted.map((point, index) => <button
                type="button" key={point.id}
                className={`stats-chart-point ${point.id === active ? 'active' : ''} ${plotted.length === 1 ? 'only' : ''}`}
                style={{ left: `${point.x}%`, top: `${point.y}%` }}
                aria-label={`${formatDate(point.date)}: ${format(point.value)}`}
                onFocus={() => setActive(point.id)} onBlur={() => setActive(null)}
                onKeyDown={event => {
                    const next = event.key === 'ArrowRight' ? index + 1 : event.key === 'ArrowLeft' ? index - 1 : -1;
                    if (next < 0 || next >= plotted.length) return;
                    event.preventDefault();
                    (event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>('.stats-chart-point')[next])?.focus();
                }}
            />)}
            {shown && <div aria-hidden="true" className={`weight-point-popover ${shown.x < 14 ? 'at-start' : shown.x > 86 ? 'at-end' : ''} ${shown.y < 30 ? 'below' : ''}`} style={{ left: `${shown.x}%`, top: `${shown.y}%` }}>
                <b>{format(shown.value)}</b><small>{formatDate(shown.date)}</small>
            </div>}
        </div>
        <div className="stats-chart-dates" aria-hidden="true">{dates.map((date, index) => <span key={index}>{formatDate(date, false)}</span>)}</div>
    </div>;
}
