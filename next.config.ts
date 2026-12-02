import type { NextConfig } from "next";

const basePath = (process.env.NEXT_PUBLIC_BASE_PATH ?? "").replace(/\/$/, "");

const nextConfig: NextConfig = {
  output: "export",
  trailingSlash: true,
  // Stops `next dev` from appending its own block to AGENTS.md.
  agentRules: false,
  ...(basePath ? { basePath } : {}),
  images: {
    unoptimized: true
  }
};

export default nextConfig;
