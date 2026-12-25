import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [react()],
  // On Vercel the API is reached through this site's own address (see vercel.json).
  // Browsers drop the sign-in cookie when the page and the API are different sites.
  define: process.env.VERCEL ? { 'import.meta.env.VITE_API_BASE_URL': '"/api"' } : {},
  server: {
    port: 5173,
    host: true,
  }
})
