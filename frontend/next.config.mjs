/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  async redirects() {
    return [{source: "/bot-center/coliseo", destination: "/bot-center?tab=coliseum", permanent: false}];
  },
  async headers() {
    return [{
      source: "/sw.js",
      headers: [{"key": "Cache-Control", "value": "no-store, max-age=0, must-revalidate"}],
    }];
  },
};

export default nextConfig;
