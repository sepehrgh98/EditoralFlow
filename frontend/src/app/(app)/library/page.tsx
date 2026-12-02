import { BookOpen } from "lucide-react";

/** Sources and the house style guide arrive in commit 9 of Phase 6.5. */
export default function Library() {
  return (
    <main className="mx-auto w-full max-w-3xl px-10 py-10">
      <h1 className="text-2xl font-semibold tracking-tight">Library</h1>
      <div className="mt-8 flex flex-col items-center gap-2 rounded-xl border border-dashed border-border py-16 text-center">
        <BookOpen className="size-6 text-muted-foreground" />
        <p className="font-medium">Sources and the house style guide</p>
        <p className="text-sm text-muted-foreground">Coming soon.</p>
      </div>
    </main>
  );
}
