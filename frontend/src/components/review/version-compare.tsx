import type { DraftVersion } from "@/app/(app)/reviews/reviews-api";

/**
 * Two versions side by side with the changed passage marked: everything between the
 * shared beginning and the shared ending (same comparison the page used before 6.5).
 */
export function VersionCompare({ current, previous }: { current: DraftVersion; previous: DraftVersion }) {
  const before = Array.from(previous.text);
  const after = Array.from(current.text);
  const shared = Math.min(before.length, after.length);
  let start = 0;
  while (start < shared && before[start] === after[start]) start++;
  let suffix = 0;
  while (suffix < shared - start && before[before.length - 1 - suffix] === after[after.length - 1 - suffix]) suffix++;

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      {[
        { version: previous, chars: before, mark: "bg-contradicted-bg text-contradicted line-through decoration-1" },
        { version: current, chars: after, mark: "bg-supported-bg text-supported" },
      ].map(({ version, chars, mark }) => (
        <section key={version.version} className="min-w-0">
          <h2 className="mb-2 text-[13px] font-semibold text-muted-foreground">
            Version {version.version} · {version.created_by === "writer" ? "Writer draft" : "AI revision"}
          </h2>
          <p className="whitespace-pre-wrap break-words font-serif text-[17px] leading-[1.75] text-article">
            {chars.slice(0, start).join("")}
            <mark className={mark}>{chars.slice(start, chars.length - suffix).join("")}</mark>
            {chars.slice(chars.length - suffix).join("")}
          </p>
        </section>
      ))}
    </div>
  );
}
