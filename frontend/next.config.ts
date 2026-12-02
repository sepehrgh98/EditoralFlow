import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // The floating dev badge covers the sidebar footer.
  devIndicators: false,
  // Phase 6.5 moved these pages; keep old links working.
  async redirects() {
    return [
      { source: "/quick-review", destination: "/quick-check", permanent: true },
      { source: "/evaluation", destination: "/settings/evaluation", permanent: true },
      { source: "/settings/mcp", destination: "/settings/integrations", permanent: true },
    ];
  },
};

export default nextConfig;
