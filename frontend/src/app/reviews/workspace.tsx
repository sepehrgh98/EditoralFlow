import type { ReactNode } from "react";

import { Navigation } from "../navigation";

export default function ReviewsWorkspace({ children }: { children: ReactNode }) {
  return (
    <main className="min-h-screen bg-[#101215] text-zinc-100">
      <div className="mx-auto flex w-full max-w-7xl flex-col gap-8 px-5 py-6 sm:px-8 lg:px-10">
        <Navigation current="reviews" />
        {children}
      </div>
    </main>
  );
}
