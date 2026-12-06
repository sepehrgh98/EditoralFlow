import type { AgentMetrics } from "@/lib/metrics-api";
import { agentName, count, duration, modelCost } from "@/lib/metrics-format";

export function AgentTable({ agents }: { agents: AgentMetrics[] }) {
  if (!agents.length) {
    return <p className="py-5 text-sm text-muted-foreground">No model calls in this view.</p>;
  }

  const showCache = agents.some((agent) => (agent.cached_calls ?? 0) > 0);

  return (
    <div className="overflow-x-auto">
      <table className="w-full whitespace-nowrap text-left text-sm tabular-nums">
        <caption className="sr-only">Model cost, usage, and latency by agent</caption>
        <thead className="border-b text-xs text-muted-foreground">
          <tr>
            <th scope="col" className="py-3 pr-4 font-medium">Agent</th>
            <th scope="col" className="px-3 text-right font-medium">Cost</th>
            <th scope="col" className="px-3 text-right font-medium">Calls</th>
            {showCache && <th scope="col" className="px-3 text-right font-medium">Cache hits</th>}
            <th scope="col" className="px-3 text-right font-medium">Tokens in / out</th>
            <th scope="col" className="px-3 text-right font-medium">p50</th>
            <th scope="col" className="pl-3 text-right font-medium">p95</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {agents.map((agent) => (
            <tr key={agent.agent}>
              <th scope="row" className="py-3 pr-4 font-medium">{agentName(agent.agent)}</th>
              <td className="px-3 text-right">{modelCost(agent)}</td>
              <td className="px-3 text-right">{count.format(agent.calls)}</td>
              {showCache && <td className="px-3 text-right">{count.format(agent.cached_calls ?? 0)}</td>}
              <td className="px-3 text-right text-muted-foreground">
                {count.format(agent.input_tokens)} / {count.format(agent.output_tokens)}
              </td>
              <td className="px-3 text-right">{duration(agent.latency_p50_ms)}</td>
              <td className="pl-3 text-right">{duration(agent.latency_p95_ms)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
