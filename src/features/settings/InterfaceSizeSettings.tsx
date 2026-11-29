import { UI_SCALES, setUiScale, useAutoScalePercent, useUiScale } from '../../shared/lib/uiScale';

/** Interface zoom. Saved for each screen on this device, so a laptop and a monitor can differ. */
export function InterfaceSizeSettings() {
    const scale = useUiScale();
    const autoPercent = useAutoScalePercent();
    return <div className="settings-row settings-interface-size">
        <div><h2 id="settings-ui-scale">Interface size</h2><p>Auto enlarges Jern to fill large windows ({autoPercent}% in this window). Choose a size to keep it fixed. Saved for this screen, so a laptop and an external monitor can differ. Phones keep their normal size.</p></div>
        <div className="metric-toggle settings-segmented" role="radiogroup" aria-labelledby="settings-ui-scale">
            {UI_SCALES.map(option => <label key={option.label} className={scale === option.value ? 'active' : ''}><input type="radio" name="ui-scale" checked={scale === option.value} onChange={() => setUiScale(option.value)}/>{option.label}</label>)}
        </div>
    </div>;
}
