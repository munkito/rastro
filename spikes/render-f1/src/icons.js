// 20 pictogramas SVG sencillos (rejilla 24x24, trazo 1.75, blanco sobre transparente).
const S = (inner) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="64" height="64" fill="none" stroke="#fff" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">${inner}</svg>`;
const F = '<g fill="#fff" stroke="none">';
export const ICONS = {
  domain: S('<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18"/>'),
  ip: S('<rect x="3" y="8" width="18" height="8" rx="2"/><path d="M7 12h.01M11 12h.01M15 12h2"/>'),
  server: S('<rect x="4" y="3" width="16" height="7" rx="1.5"/><rect x="4" y="14" width="16" height="7" rx="1.5"/><path d="M8 6.5h.01M8 17.5h.01"/>'),
  url: S('<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>'),
  malware: S('<path d="M12 4a5 5 0 0 1 5 5v4a5 5 0 0 1-10 0V9a5 5 0 0 1 5-5zM4 9l3 1M20 9l-3 1M4 17l3-1.5M20 17l-3-1.5M9 4L7 2M15 4l2-2M12 8v8"/>'),
  cve: S('<path d="M12 3l9 16H3z"/><path d="M12 10v4M12 17h.01"/>'),
  hash: S('<path d="M5 9h15M4 15h15M10 3L8 21M16 3l-2 18"/>'),
  person: S('<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4.4 3.6-7 8-7s8 2.6 8 7"/>'),
  email: S('<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 7l9 6 9-6"/>'),
  phone: S('<rect x="7" y="2" width="10" height="20" rx="2"/><path d="M11 18h2"/>'),
  company: S('<path d="M4 21V5l9-2v18M13 9h7v12M4 21h16M8 8h1M8 12h1M8 16h1M16 13h1M16 17h1"/>'),
  team: S('<circle cx="9" cy="8" r="3"/><circle cx="17" cy="9" r="2.5"/><path d="M3 20c0-3.5 2.7-6 6-6s6 2.5 6 6M15 14.5c3-.5 6 1.5 6 5"/>'),
  city: S('<path d="M3 21V9h6v12M9 21V3h7v18M16 21v-9h5v9M12 7h1M12 11h1M12 15h1"/>'),
  pin: S('<path d="M12 21s7-6.2 7-11.5A7 7 0 0 0 5 9.5C5 14.800 12 21 12 21z"/><circle cx="12" cy="9.500" r="2.500"/>'),
  profile: S('<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2.500"/><path d="M5.500 17c.5-2 2-3 3.500-3s3 1 3.500 3M15 9h3M15 13h3"/>'),
  chat: S('<path d="M4 5h16v11H10l-4 4v-4H4z"/><path d="M8 10h8"/>'),
  wallet: S('<path d="M3 7a2 2 0 0 1 2-2h13v4"/><rect x="3" y="7" width="18" height="13" rx="2"/><path d="M16 13.500h2"/>'),
  card: S('<rect x="2.500" y="5" width="19" height="14" rx="2"/><path d="M2.500 10h19M6 15h4"/>'),
  phone_dev: S('<rect x="3" y="4" width="14" height="10" rx="1.500"/><path d="M1 18h18M7 14v4M11 14v4"/><rect x="18" y="8" width="4" height="9" rx="1"/>'),
  camera: S('<path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13.500" r="3.500"/>'),
};
export const iconUrl = (id) => 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(ICONS[id]);
// PNG alternativo (para motores sin SVG) -> se genera en el navegador
export async function iconBitmaps(size = 64) {
  const out = {};
  for (const id of Object.keys(ICONS)) {
    const img = new Image(); img.src = iconUrl(id); await img.decode();
    const c = document.createElement('canvas'); c.width = c.height = size; c.getContext('2d').drawImage(img, 0, 0, size, size); out[id] = c;
  }
  return out;
}
