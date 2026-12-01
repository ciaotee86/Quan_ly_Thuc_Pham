import path from 'node:path';
import { fileURLToPath } from 'node:url';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

const currentDir = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  base: '/mobile/',
  plugins: [react()],
  resolve: {
    alias: {
      '@food-mgmt/shared-sim': path.resolve(currentDir, '../shared-sim/src/index.ts'),
    },
  },
  build: {
    outDir: path.resolve(currentDir, '../../client/mobile'),
    emptyOutDir: true,
  },
  server: {
    port: 5174,
    strictPort: true,
  },
  preview: {
    port: 5174,
    strictPort: true,
  },
});
