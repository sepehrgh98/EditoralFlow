import Link from "next/link";

export function Navigation({ current }: { current: "review" | "reviews" | "evaluation" }) {
  const utility = "rounded-md px-3 py-2 text-sm text-zinc-400 hover:bg-white/5 hover:text-white aria-[current=page]:text-sky-200";

  return (
    <nav aria-label="Workspace" className="flex flex-wrap items-center justify-between gap-3 border-b border-white/10 pb-4">
      <Link href="/" className="inline-flex items-center gap-3 font-semibold tracking-tight text-white">
        <span aria-hidden className="grid size-8 place-items-center rounded-lg bg-sky-300 font-mono text-sm text-slate-950">E</span>
        EditorialFlow
      </Link>
      <div className="flex flex-wrap items-center gap-1">
        <Link href="/quick-review" aria-current={current === "review" ? "page" : undefined} className={utility}>Quick Review</Link>
        <Link href="/evaluation" aria-current={current === "evaluation" ? "page" : undefined} className={utility}>Evaluation</Link>
      </div>
    </nav>
  );
}
