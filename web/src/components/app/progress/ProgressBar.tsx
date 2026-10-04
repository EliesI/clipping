/** Barre de progression accessible (0–100). */
export default function ProgressBar({ value, label }: { value: number; label: string }) {
  const v = Math.max(0, Math.min(100, Math.round(value)));
  return (
    <div role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={v}
      className="h-2 w-full overflow-hidden rounded-full bg-surface-raised">
      <div className="h-full rounded-full bg-accent transition-[width] duration-700" style={{ width: `${v}%` }} />
    </div>
  );
}
