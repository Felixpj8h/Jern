/** A round axis step (1, 2, 2.5, 4, 5 or 10 times a power of ten) at least as large as `value`. */
export function niceStep(value: number) {
    const magnitude = 10 ** Math.floor(Math.log10(value || 1));
    const normalized = value / magnitude;
    return (normalized <= 1 ? 1 : normalized <= 2 ? 2 : normalized <= 2.5 ? 2.5 : normalized <= 4 ? 4 : normalized <= 5 ? 5 : 10) * magnitude;
}
