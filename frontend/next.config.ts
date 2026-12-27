import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Keep the pre-existing generated .next directory untouched during Genie builds.
  distDir: ".genie-build",
  poweredByHeader: false,
};

export default nextConfig;
