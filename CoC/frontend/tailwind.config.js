/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      // The landing page's palette. Green and red mean something; everything else is neutral.
      colors: {
        page: '#080909', well: '#0D0F0E', panel: '#141716', raised: '#1E2321', hover: '#262C2A',
        line: { DEFAULT: '#2B312F', strong: '#4A524F' },
        ink: '#F5F7F6', soft: '#CDD2D0', mute: '#A3A8A6',
        accent: { DEFAULT: '#8FB8AA', deep: '#4E7265' }, tint: '#1A2320',
        solid: { DEFAULT: '#F5F7F6', hover: '#8FB8AA' }, 'on-solid': '#080909',
        good: { DEFAULT: '#7FD3A2', tint: '#12241B', line: '#28503A', solid: '#2E7D32', 'solid-hover': '#25632A' },
        bad: { DEFAULT: '#FF8375', tint: '#2B1512', line: '#64302A', solid: '#B3261E' },
        warn: { DEFAULT: '#EFB56E', tint: '#281E11', line: '#5E4522', solid: '#8A5214' },
      },
      borderRadius: { DEFAULT: '2px', md: '2px', lg: '2px', xl: '2px', '2xl': '2px' },
      fontSize: { xs: ['0.8125rem', '1.2rem'] },
      fontFamily: {
        sans: ['"Familjen Grotesk"', 'Arial', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'monospace'],
      },
    },
  },
  plugins: [],
}
