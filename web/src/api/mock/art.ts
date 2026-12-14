/**
 * Placeholder room photos for mock mode: a small SVG illustration per room type, as a data URL.
 * The real API serves uploaded photos (`PUT /room-types/{id}/image`, SPEC §8); the seed's stock
 * photos arrive with the API.
 */

interface Palette {
  sky: [string, string]
  wall: string
  bed: string
  accent: string
}

const PALETTES: Record<string, Palette> = {
  city: { sky: ['#fde68a', '#f97316'], wall: '#fff7ed', bed: '#1e3a8a', accent: '#334155' },
  suite: { sky: ['#c4b5fd', '#6d28d9'], wall: '#f5f3ff', bed: '#7c2d12', accent: '#1f2937' },
  garden: { sky: ['#bbf7d0', '#16a34a'], wall: '#f0fdf4', bed: '#065f46', accent: '#14532d' },
  lake: { sky: ['#bae6fd', '#0284c7'], wall: '#f0f9ff', bed: '#0c4a6e', accent: '#075985' },
  villa: { sky: ['#fecdd3', '#e11d48'], wall: '#fff1f2', bed: '#881337', accent: '#4c0519' },
}

export function roomArt(kind: keyof typeof PALETTES): string {
  const p = PALETTES[kind]
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 240">
<defs><linearGradient id="s" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${p.sky[0]}"/><stop offset="1" stop-color="${p.sky[1]}"/></linearGradient></defs>
<rect width="400" height="240" fill="${p.wall}"/>
<rect x="230" y="30" width="140" height="100" rx="6" fill="url(#s)" stroke="${p.accent}" stroke-width="6"/>
<line x1="300" y1="30" x2="300" y2="130" stroke="${p.accent}" stroke-width="4"/>
<circle cx="340" cy="60" r="12" fill="#fff" opacity=".8"/>
<rect x="0" y="200" width="400" height="40" fill="${p.accent}" opacity=".15"/>
<rect x="30" y="120" width="190" height="80" rx="10" fill="${p.bed}"/>
<rect x="30" y="95" width="30" height="105" rx="6" fill="${p.accent}"/>
<rect x="70" y="105" width="55" height="28" rx="10" fill="#fff"/>
<rect x="135" y="105" width="55" height="28" rx="10" fill="#fff"/>
<rect x="60" y="140" width="160" height="40" rx="6" fill="#fff" opacity=".35"/>
<rect x="240" y="160" width="40" height="40" rx="4" fill="${p.accent}" opacity=".7"/>
<circle cx="260" cy="150" r="10" fill="${p.sky[1]}"/>
</svg>`
  return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`
}
