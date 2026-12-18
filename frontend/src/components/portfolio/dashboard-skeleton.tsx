export function DashboardSkeleton() {
  return (
    <div role="status" className="mx-auto max-w-7xl px-4 pt-8 motion-safe:animate-pulse sm:px-8 sm:pt-10">
      <span className="sr-only">Loading your portfolio…</span>
      <div className="h-5 w-28 rounded bg-muted" />
      <div className="mt-3 h-9 w-52 rounded bg-muted" />
      <div className="mt-3 h-4 w-24 rounded bg-muted" />
      <div className="mt-8 grid items-start gap-8 lg:grid-cols-[minmax(0,1fr)_18rem] xl:grid-cols-[minmax(0,1fr)_20rem]">
        <div>
          <div className="mb-4 flex h-11 items-center justify-between">
            <div className="h-6 w-28 rounded bg-muted" />
            <div className="h-11 w-32 rounded-md bg-muted" />
          </div>
          <div className="product-panel divide-y">
            {[0, 1, 2].map((i) => (
              <div key={i} className="flex justify-between gap-4 p-6">
                <div className="h-10 w-32 rounded bg-muted" />
                <div className="h-10 w-24 rounded bg-muted" />
              </div>
            ))}
          </div>
        </div>
        <div className="product-panel h-64" />
      </div>
    </div>
  );
}
