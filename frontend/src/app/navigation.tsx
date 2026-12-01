import Link from "next/link";

export function Navigation({ current }: { current: "review" | "reviews" | "evaluation" }) {
  return (
    <nav aria-label="Workspace" className="flex flex-wrap gap-2 text-sm font-medium">
      {([["review", "/", "Review"], ["reviews", "/reviews", "Saved Reviews"], ["evaluation", "/evaluation", "Evaluation"]] as const).map(
        ([key, href, label]) => (
          <Link key={key} href={href} aria-current={key === current ? "page" : undefined}
            className={`rounded-md px-4 py-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-300 ${key === current ? "bg-sky-300/15 text-sky-200" : "text-zinc-300 hover:bg-white/10"}`}>
            {label}
          </Link>
        ),
      )}
    </nav>
  );
}
