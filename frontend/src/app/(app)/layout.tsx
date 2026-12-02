import { Sidebar } from "@/components/app-shell/sidebar";

/** Every product page sits next to the sidebar (ADR 0034). */
export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-screen w-full">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">{children}</div>
    </div>
  );
}
