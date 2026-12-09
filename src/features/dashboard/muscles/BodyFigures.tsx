import { useId } from 'react';
import './body-map.css';

/** One muscle's artwork. `tone` picks its color; `opacity` scales it, as the heat map does by training volume. */
export type BodyLayer = { key?: string; id: number | string; is_front: boolean; image_url: string; tone?: 'primary' | 'secondary'; opacity?: number };
type View = 'front' | 'back';

/**
 * Front and back figures with muscle artwork laid over them. Each layer is recolored with
 * --heatmap-color (primary) or --heatmap-secondary-color (secondary), so the page sets the colors.
 * Wger draws its muscles half transparent; `solid` makes them opaque so a highlight reads at a glance.
 */
export function BodyFigures({ layers, label, solid = false }: { layers: BodyLayer[]; label: (view: View) => string; solid?: boolean }) {
    const filterId = `body-map-${useId().replace(/:/g, '')}`;
    return <>
        <svg className="heatmap-filters" aria-hidden="true" width="0" height="0">
            <defs>{(['primary', 'secondary'] as const).map(tone => <filter key={tone} id={`${filterId}-${tone}`} colorInterpolationFilters="sRGB">
                <feFlood style={{ floodColor: tone === 'primary' ? 'var(--heatmap-color, #315b40)' : 'var(--heatmap-secondary-color, var(--heatmap-color, #315b40))' }} />
                <feComposite in2="SourceAlpha" operator="in" />
                {solid && <feComponentTransfer><feFuncA type="linear" slope="2" /></feComponentTransfer>}
            </filter>)}</defs>
        </svg>
        <div className="heatmap-bodies">
            {(['front', 'back'] as const).map(view => <figure key={view}>
                <div className="heatmap-figure" role="img" aria-label={label(view)}>
                    <img className="heatmap-base" src={`/body-${view}.svg`} alt="" />
                    {layers.filter(layer => layer.is_front === (view === 'front')).map(layer => <img
                        className="heatmap-layer" key={layer.key ?? layer.id} src={layer.image_url} alt=""
                        style={{ filter: `url(#${filterId}-${layer.tone ?? 'primary'}) var(--heatmap-highlight-filter, brightness(1))`, opacity: layer.opacity }}
                    />)}
                </div>
                <figcaption>{view === 'front' ? 'Front' : 'Back'}</figcaption>
            </figure>)}
        </div>
    </>;
}
