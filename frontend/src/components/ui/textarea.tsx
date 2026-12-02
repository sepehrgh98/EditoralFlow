import * as React from "react";

import { cn } from "@/lib/utils";

export function Textarea({ className, ...props }: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return (
    <textarea
      className={cn(
        "w-full rounded-lg border border-input bg-surface px-3 py-2 text-sm leading-relaxed text-foreground placeholder:text-muted-foreground",
        className,
      )}
      {...props}
    />
  );
}
