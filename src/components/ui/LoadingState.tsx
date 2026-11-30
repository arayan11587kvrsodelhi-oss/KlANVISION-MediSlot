interface LoadingStateProps {
  lines?: number;
  label?: string;
}

/** Skeleton placeholder shown while service data loads. */
export function LoadingState({ lines = 3, label = "Loading" }: LoadingStateProps) {
  return (
    <div role="status" aria-live="polite" className="space-y-3 rounded-2xl border border-line bg-white p-5">
      <span className="sr-only">{label}…</span>
      {Array.from({ length: lines }, (_, i) => (
        <div key={i} className="flex animate-pulse items-center gap-4">
          <div className="h-12 w-12 shrink-0 rounded-xl bg-slate-200" />
          <div className="flex-1 space-y-2">
            <div className="h-3.5 w-2/5 rounded bg-slate-200" />
            <div className="h-3 w-3/5 rounded bg-slate-100" />
          </div>
        </div>
      ))}
    </div>
  );
}
