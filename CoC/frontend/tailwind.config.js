/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        ivory: '#FAF8F3',
        charcoal: '#20242C',
        'muted-navy': '#334155',
        'powder-blue': '#EAF2FF',
        'primary-blue': '#315FCE',
        'primary-blue-hover': '#274EAD',
        'soft-lavender': '#F0ECFA',
        'muted-sage': '#EAF4EC',
        'dusty-peach': '#F8EDE4',
        'light-rose': '#FAECEF',
        'neutral-border': '#DDE3EA',
        'secondary-text': '#64748B',
      },
      fontFamily: {
        sans: ['"Google Sans"', '"Plus Jakarta Sans"', '"Product Sans"', '-apple-system', 'BlinkMacSystemFont', '"Segoe UI"', 'Roboto', 'sans-serif'],
        mono: ['"JetBrains Mono"', '"IBM Plex Mono"', 'monospace'],
      },
    },
  },
  plugins: [],
}
