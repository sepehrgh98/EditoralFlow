import type { AgentResult, SavedResults } from "./reviews-api";
import { link, panel, verdictLabels } from "./review-ui";

export function SavedReviewResults({ results }: { results: SavedResults }) {
  const labels = ["Contradicted claims", "Claims needing review", "Style violations"];
  const brief = results.brief;
  const counts = brief ? [
    brief.counts.contradicted_claims,
    brief.counts.claims_needing_review,
    brief.counts.style_violations,
  ] : [];

  return (
    <div className="space-y-5">
      {(brief || results.summary || results.failed_sections?.editor_in_chief) && (
        <section className={panel}>
          <h2 className="text-xl font-semibold">Editor-in-chief</h2>
          {results.summary && <p className="mt-2 leading-7 text-zinc-200">{results.summary}</p>}
          {results.failed_sections?.editor_in_chief && (
            <p className="mt-2 text-amber-200">Summary unavailable. {results.failed_sections.editor_in_chief}</p>
          )}
          {brief && (
            <>
              <dl className="mt-4 flex flex-wrap gap-x-6 gap-y-3">
                {counts.map((count, index) => (
                  <div key={labels[index]}>
                    <dt className="text-sm text-zinc-400">{labels[index]}</dt>
                    <dd className="text-xl font-semibold">{count ?? "Unavailable"}</dd>
                  </div>
                ))}
              </dl>
              {brief.items.length > 0 && (
                <>
                  <h3 className="mt-5 font-semibold">To do</h3>
                  <ul className="mt-2 list-inside list-disc space-y-2 text-sm">
                    {brief.items.map((item) => item.kind === "claim" ? (
                      <li key={`claim-${item.claim_id}`}><a className={link} href={`#claim-${item.claim_id}`}>{item.text}</a></li>
                    ) : (
                      <li key={`style-${item.issue_index}`}><a className={link} href={`#style-${item.issue_index}`}>{item.rule_id} · {item.text}</a></li>
                    ))}
                  </ul>
                </>
              )}
            </>
          )}
        </section>
      )}

      <AgentSection title="Grammar" id="grammar" result={results.grammar_result} failure={results.failed_sections?.grammar} />
      <AgentSection title="Style" id="style" result={results.style_result} failure={results.failed_sections?.style} />

      <section className={panel}>
        <h2 className="text-xl font-semibold">Fact-check</h2>
        {results.failed_sections?.fact_check ? (
          <p className="mt-2 text-amber-200">{results.failed_sections.fact_check}</p>
        ) : results.fact_check_result ? (
          results.fact_check_result.results.length ? (
            <ul className="mt-3 space-y-3">
              {results.fact_check_result.results.map(({ claim, verdict, needs_review }) => (
                <li key={claim.id} id={`claim-${claim.id}`} className="rounded-md border border-white/10 p-4">
                  <h3 className="font-semibold">{claim.text}</h3>
                  <p className="mt-2 text-sm text-zinc-300">
                    {verdictLabels[verdict.label]}
                    {needs_review && <span className="ml-2 rounded bg-amber-300/15 px-2 py-1 text-amber-200">Needs review</span>}
                  </p>
                  <p className="mt-2 text-sm leading-6 text-zinc-300">{verdict.explanation}</p>
                  {verdict.citations.map((citation) => (
                    <figure key={`${citation.doc_id}-${citation.sentence_index}`} className="mt-3 border-l-2 border-sky-300/50 pl-3 text-sm">
                      <blockquote>{citation.text}</blockquote>
                      <figcaption className="mt-1 text-zinc-400">{citation.title}</figcaption>
                    </figure>
                  ))}
                </li>
              ))}
            </ul>
          ) : <p className="mt-2 text-zinc-400">No factual claims found.</p>
        ) : <p className="mt-2 text-zinc-400">Fact-check results unavailable.</p>}
      </section>
    </div>
  );
}

function AgentSection({ title, id, result, failure }: {
  title: string;
  id: string;
  result?: AgentResult | null;
  failure?: string;
}) {
  return (
    <section className={panel}>
      <h2 className="text-xl font-semibold">{title}</h2>
      {failure ? <p className="mt-2 text-amber-200">{failure}</p> : result ? (
        <>
          <p className="mt-2 text-zinc-300">{result.summary} <span className="text-zinc-400">Score {result.score}/100</span></p>
          {result.issues.length === 0 && <p className="mt-2 text-zinc-400">No issues reported.</p>}
          <ul className="mt-3 space-y-3">
            {result.issues.map((issue, index) => (
              <li key={index} id={`${id}-${index}`} className="rounded-md border border-white/10 p-4 text-sm leading-6">
                <blockquote className="border-l-2 border-amber-300/60 pl-3">{issue.text}</blockquote>
                <p className="mt-2 text-zinc-300">{issue.issue}</p>
                {issue.suggestion && <p className="mt-2 text-emerald-200">{issue.suggestion}</p>}
                {issue.rule && (
                  <p className="mt-2 text-zinc-300"><strong>{issue.rule.rule_id} · {issue.rule.title}</strong><br />{issue.rule.text}</p>
                )}
              </li>
            ))}
          </ul>
        </>
      ) : <p className="mt-2 text-zinc-400">Results unavailable.</p>}
    </section>
  );
}
