import { plannedSetTypes, setTypeOptions, type SetType } from '../exercises/setTypes';

export function SetTypesField({ name, count, types, readOnly, onChange }: {
    name: string; count: number; types?: SetType[]; readOnly: boolean; onChange: (index: number, type: SetType) => void;
}) {
    const sets = plannedSetTypes(types, Math.min(count, 20));
    if (!sets.length) return null;

    return <details className={`set-types-field${sets.some(type => type !== 'normal') ? ' active' : ''}`}>
        <summary aria-label={`${name} set types`}>Set types</summary>
        <div className="set-types-fields">
            {sets.map((type, index) => <label key={index}>
                <span>Set {index + 1}</span>
                <select disabled={readOnly} aria-label={`${name} set ${index + 1} type`} value={type} onChange={event => onChange(index, event.target.value as SetType)}>
                    {setTypeOptions(index === 0).map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
                </select>
            </label>)}
        </div>
    </details>;
}
