import type { NextConfig } from 'next';
// Static export: FastAPI serves these files, so the app has one origin and one port.
const config: NextConfig = { output: 'export', trailingSlash: true, images: { unoptimized: true } };
export default config;
