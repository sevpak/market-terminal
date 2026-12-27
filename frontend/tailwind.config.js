/** @type {import('tailwindcss').Config} */
export default {
	darkMode: ['class'],
	content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
	// Custom classes defined in src/index.css's @layer components are subject
	// to the same content-based purge as generated utilities. .h-section and
	// .h-panel have no JSX consumer yet (later tasks wire them in), so without
	// this they'd silently vanish from the production build in the meantime.
	safelist: ['h-section', 'h-panel', 'eyebrow', 'panel-table', 'tk-cell', 'chart-axis', 'chart-key', 'section-head', 'section-note'],
	theme: {
		extend: {
			fontFamily: {
				display: ['Archivo', '"Helvetica Neue"', 'Arial', 'sans-serif'],
				sans: ['Manrope', 'system-ui', '-apple-system', 'sans-serif'],
				mono: ['"IBM Plex Mono"', 'ui-monospace', '"SF Mono"', 'Menlo', 'monospace'],
			},
			transitionTimingFunction: {
				instrument: 'cubic-bezier(.22,.7,.28,1)',
			},
			borderRadius: {
				// Corner scale (see docs/frontend-design-notes.md): standalone
				// controls 10px, grouped controls 7px, chips 5px. These used to
				// be shadcn's var(--radius)-derived 20/18/16px, which turned
				// every small input/select/button using them into a pill.
				lg: '10px',
				md: '7px',
				sm: '5px'
			},
			colors: {
				background: 'hsl(var(--background) / <alpha-value>)',
				foreground: 'hsl(var(--foreground) / <alpha-value>)',
				card: {
					DEFAULT: 'hsl(var(--card) / <alpha-value>)',
					foreground: 'hsl(var(--card-foreground) / <alpha-value>)'
				},
				popover: {
					DEFAULT: 'hsl(var(--popover) / <alpha-value>)',
					foreground: 'hsl(var(--popover-foreground) / <alpha-value>)'
				},
				primary: {
					DEFAULT: 'hsl(var(--primary) / <alpha-value>)',
					foreground: 'hsl(var(--primary-foreground) / <alpha-value>)'
				},
				secondary: {
					DEFAULT: 'hsl(var(--secondary) / <alpha-value>)',
					foreground: 'hsl(var(--secondary-foreground) / <alpha-value>)'
				},
				muted: {
					DEFAULT: 'hsl(var(--muted) / <alpha-value>)',
					foreground: 'hsl(var(--muted-foreground) / <alpha-value>)'
				},
				accent: {
					DEFAULT: 'hsl(var(--accent) / <alpha-value>)',
					foreground: 'hsl(var(--accent-foreground) / <alpha-value>)'
				},
				destructive: {
					DEFAULT: 'hsl(var(--destructive) / <alpha-value>)',
					foreground: 'hsl(var(--destructive-foreground) / <alpha-value>)'
				},
				border: 'hsl(var(--border) / <alpha-value>)',
				input: 'hsl(var(--input) / <alpha-value>)',
				ring: 'hsl(var(--ring) / <alpha-value>)',
				chart: {
					'1': 'hsl(var(--chart-1) / <alpha-value>)',
					'2': 'hsl(var(--chart-2) / <alpha-value>)',
					'3': 'hsl(var(--chart-3) / <alpha-value>)',
					'4': 'hsl(var(--chart-4) / <alpha-value>)',
					'5': 'hsl(var(--chart-5) / <alpha-value>)',
					// Bklit chart primitives (src/charts/*) -- each var is already a
					// complete color, so these are read directly, no hsl()/<alpha> wrap.
					background: 'var(--chart-background)',
					foreground: 'var(--chart-foreground)',
					'foreground-muted': 'var(--chart-foreground-muted)',
					label: 'var(--chart-label)',
					'line-primary': 'var(--chart-line-primary)',
					'line-secondary': 'var(--chart-line-secondary)',
					crosshair: 'var(--chart-crosshair)',
					grid: 'var(--chart-grid)',
					'indicator-color': 'var(--chart-indicator-color)',
					'indicator-secondary-color': 'var(--chart-indicator-secondary-color)',
					'marker-background': 'var(--chart-marker-background)',
					'marker-border': 'var(--chart-marker-border)',
					'marker-foreground': 'var(--chart-marker-foreground)',
					'marker-badge-background': 'var(--chart-marker-badge-background)',
					'marker-badge-foreground': 'var(--chart-marker-badge-foreground)',
					'segment-background': 'var(--chart-segment-background)',
					'segment-line': 'var(--chart-segment-line)',
					'brush-border': 'var(--chart-brush-border)',
					'tooltip-background': 'var(--chart-tooltip-background)',
					'tooltip-foreground': 'var(--chart-tooltip-foreground)',
					'tooltip-muted': 'var(--chart-tooltip-muted)',
				},
				// Material tokens -- used directly by the momentum/chart system where the
				// literal material (not a semantic shadcn role) is what matters.
				// Named "palette"/"haze" rather than "lime"/"slate" to avoid colliding
				// with Tailwind's own default lime/slate palettes.
				obsidian: {
					950: 'hsl(var(--obsidian-950) / <alpha-value>)',
					900: 'hsl(var(--obsidian-900) / <alpha-value>)',
					800: 'hsl(var(--obsidian-800) / <alpha-value>)',
					700: 'hsl(var(--obsidian-700) / <alpha-value>)',
					600: 'hsl(var(--obsidian-600) / <alpha-value>)',
				},
				palette: {
					300: 'hsl(var(--palette-300) / <alpha-value>)',
					500: 'hsl(var(--palette-500) / <alpha-value>)',
					700: 'hsl(var(--palette-700) / <alpha-value>)',
				},
				forest: {
					500: 'hsl(var(--forest-500) / <alpha-value>)',
				},
				haze: {
					400: 'hsl(var(--haze-400) / <alpha-value>)',
				},
				dust: {
					500: 'hsl(var(--dust-500) / <alpha-value>)',
				},
				ember: {
					500: 'hsl(var(--ember-500) / <alpha-value>)',
				},
				violet: {
					300: 'hsl(var(--violet-300) / <alpha-value>)',
					500: 'hsl(var(--violet-500) / <alpha-value>)',
					700: 'hsl(var(--violet-700) / <alpha-value>)',
				},
				azure: {
					500: 'hsl(var(--azure-500) / <alpha-value>)',
				},
				pearl: {
					500: 'hsl(var(--pearl-500) / <alpha-value>)',
				},
				gold: {
					500: 'hsl(var(--gold-500) / <alpha-value>)',
				},
				parchment: {
					100: 'hsl(var(--parchment-100) / <alpha-value>)',
				},
			}
		}
	},
	plugins: [require("tailwindcss-animate")],
}
