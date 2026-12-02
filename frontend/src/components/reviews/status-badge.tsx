import type { Status } from "@/app/(app)/reviews/reviews-api";
import { Badge, type BadgeProps } from "@/components/ui/badge";

/** Plain-language status labels (Phase 6.5 microcopy). */
export const STATUS: Record<Status, { label: string; tone: NonNullable<BadgeProps["tone"]> }> = {
  waiting_for_editor: { label: "Needs you", tone: "review" },
  queued: { label: "Queued", tone: "neutral" },
  running: { label: "Checking", tone: "running" },
  revising: { label: "Revising", tone: "running" },
  approved: { label: "Approved", tone: "supported" },
  rejected: { label: "Rejected", tone: "contradicted" },
  failed: { label: "Failed", tone: "neutral" },
};

export function StatusBadge({ status }: { status: Status }) {
  const { label, tone } = STATUS[status];
  return (
    <Badge tone={tone} dot>
      {label}
    </Badge>
  );
}
