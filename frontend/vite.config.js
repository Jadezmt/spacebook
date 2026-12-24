import process from 'node:process'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The pages call the API under /api of their own address, as they do when deployed, so that the
// session cookie belongs to the same site as the pages. Here the dev server passes those
// requests on to the local API (backend: python -m local.server), which treats a path under
// /api the way the deployed site's front door does. The Host header is left as the browser
// sent it: that front door compares it with the request's Origin.
const api = { '/api': { target: process.env.API_TARGET || 'http://localhost:3000' } }

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: { proxy: api },
  preview: { proxy: api },
  test: {
    environment: 'jsdom',
  },
})
