/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "standalone",
  reactStrictMode: true,
  // No X-Powered-By header, which would tell every visitor which software and so
  // which advisories to try.
  poweredByHeader: false,
  // API proxying is now handled by API Route Handlers in app/api/v1/[...path]/route.ts
  // Trigger rebuild
};

export default nextConfig;
