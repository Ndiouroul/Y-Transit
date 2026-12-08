import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// En développement, /api et /media sont relayés vers ytransit-api (même origine, aucun CORS).
export default defineConfig({
  plugins: [vue()],
  server: {
    proxy: {
      '/api': process.env.YTRANSIT_API_URL || 'http://localhost:50082',
      '/media': process.env.YTRANSIT_API_URL || 'http://localhost:50082',
    },
  },
  build: { outDir: 'dist', sourcemap: false },
})
