"use client";

import { Check, ChevronDown } from "lucide-react";

import type { DraftVersion } from "@/app/(app)/reviews/reviews-api";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { fullTime } from "@/lib/time";

/** Switch between draft versions; the newest is the one the findings describe. */
export function VersionMenu({
  versions,
  current,
  viewed,
  onChange,
}: {
  versions: DraftVersion[];
  current: number;
  viewed: number;
  onChange: (version: number) => void;
}) {
  if (versions.length < 2) return <span className="text-[13px] text-muted-foreground">v{viewed}</span>;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger className="inline-flex items-center gap-0.5 rounded-md px-1.5 py-1 text-[13px] text-muted-foreground hover:bg-muted hover:text-foreground">
        v{viewed}
        <ChevronDown className="size-3.5" />
        <span className="sr-only">Choose a version</span>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-64">
        {[...versions].reverse().map((version) => (
          <DropdownMenuItem key={version.version} onSelect={() => onChange(version.version)}>
            <span className="w-4">{version.version === viewed && <Check />}</span>
            <span className="flex-1">
              <span className="block font-medium">
                Version {version.version}
                {version.version === current && <span className="font-normal text-muted-foreground"> · current</span>}
              </span>
              <span className="block text-xs text-muted-foreground">
                {version.created_by === "writer" ? "Writer draft" : "AI revision"} · {fullTime(version.created_at)}
              </span>
            </span>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
