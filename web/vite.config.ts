import { fileURLToPath, URL } from 'node:url'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
  },
  server: {
    // Used only when VITE_API_MODE=http: the FastAPI app on :8000 (CLAUDE.md §8). `/media`
    // serves uploaded room photos; demo photos stay in web/public/rooms/.
    proxy: {
      '/api': { target: 'http://localhost:8000', ws: true },
      '/media': { target: 'http://localhost:8000' },
    },
  },
  test: {
    environment: 'node',
    include: ['src/**/*.test.ts'],
  },
})
