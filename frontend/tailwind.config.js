/** @type {import('tailwindcss').Config} */
export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['Sahel', 'Tahoma', 'system-ui', 'sans-serif'],
        mono: ['JetBrains Mono', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
      fontSize: {
        xs: ['0.75rem', { lineHeight: '1.85' }],
        sm: ['0.875rem', { lineHeight: '1.85' }],
        base: ['1rem', { lineHeight: '1.85' }],
        lg: ['1.125rem', { lineHeight: '1.75' }],
        xl: ['1.25rem', { lineHeight: '1.7' }],
        '2xl': ['1.5rem', { lineHeight: '1.6' }],
      },
      colors: {
        slate: {
          50: '#F8FAFC',
          100: '#F1F5F9',
          200: '#E2E8F0',
          300: '#CBD5E1',
          400: '#7D899B',
          500: '#64748B',
          600: '#475569',
          700: '#232B38',
          800: '#131820',
          900: '#0D1117',
          950: '#07090D',
        },
        emerald: {
          300: '#4CE8C8',
          400: '#00D4AA',
          500: '#00D4AA',
          600: '#00B38F',
          700: '#008C70',
          950: '#02261E',
        },
        rose: {
          300: '#FF8599',
          400: '#FF4D6A',
          500: '#FF4D6A',
          600: '#E11D48',
          700: '#BE123C',
        },
      },
    },
  },
  plugins: [],
};
