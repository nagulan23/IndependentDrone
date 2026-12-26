import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The page talks only to its own address; the backend (HTTP and WebSocket) sits behind it.
const target = process.env.BACKEND_URL || 'http://localhost:4000'
const proxy = {
  '/api': { target },
  '/ws': { target, ws: true },
}

export default defineConfig({
  plugins: [react()],
  server: { port: 3000, proxy },
  preview: { port: 3000, proxy },
})
