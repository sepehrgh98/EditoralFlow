"use client";

import { ThemeProvider as NextThemesProvider } from "next-themes";

/** System, Light or Dark; stored per browser by next-themes (ADR 0033). */
export function ThemeProvider({ children }: { children: React.ReactNode }) {
  return (
    <NextThemesProvider attribute="class" defaultTheme="system" enableSystem disableTransitionOnChange>
      {children}
    </NextThemesProvider>
  );
}
