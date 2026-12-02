import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

const headers = {'X-Frame-Options': 'DENY', 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer'};

function directoryPattern(url: URL) {
  const pathname = decodeURIComponent(url.pathname);
  const path = url.hostname ? '//' + url.hostname + pathname : pathname.replace(/^\/(?=[a-z]:\/)/i, '');
  return path.replace(/[?*[\]{}()!+]/g, '\\$&');
}

const frontendDir = directoryPattern(new URL('.', import.meta.url));
const runtimeDir = directoryPattern(new URL('../var/', import.meta.url));

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173, strictPort: true, proxy: { '/api': 'http://127.0.0.1:8000' }, headers,
    fs: {
      allow: ['.'],
      deny: ['.env', '.env.*', '*.{crt,pem,key,p12,pfx,cer,der}', '.npmrc', '.yarnrc.yml',
        '**/.git/**', '**/*.db', '**/*.db-*', '**/*.sqlite*', runtimeDir + '**', frontendDir + '**/var/**'],
    },
  },
  preview: { port: 4173, strictPort: true, proxy: { '/api': 'http://127.0.0.1:8000' }, headers },
  test: { environment: 'jsdom', setupFiles: ['./tests/setup.ts'], restoreMocks: true },
});
