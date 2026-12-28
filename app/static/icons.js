const paths = {
  camera: 'M3 6h12v12H3z M15 10l6-3v10l-6-3',
  pulse: 'M1 12h5l4-9 4 18 4-9h5',
  stack: 'M2 7l10-5 10 5-10 5z M2 12l10 5 10-5 M2 17l10 5 10-5',
  play: 'M6 4l13 8-13 8z',
  pause: 'M6 4h4v16H6z M14 4h4v16h-4z',
  step: 'M4 5l11 7-11 7z M19 5v14',
  reset: 'M3 4v6h6 M3 10a9 9 0 1 1 2 8',
  plus: 'M12 4v16 M4 12h16',
  expand: 'M6 18L18 6 M7 6h11v11',
  timeline: 'M5 5h.1 M5 12h.1 M5 19h.1 M10 5h11 M10 12h11 M10 19h11',
  search: 'M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0 M16 16l6 6',
  analyst: 'M3 4h18v13H9l-6 4z M7 11h2l2-4 2 7 2-3h2',
  send: 'M12 20V4 M5 11l7-7 7 7',
  close: 'M5 5l14 14M5 19L19 5',
  shield: 'M12 2l8 3v6q0 7-8 11-8-4-8-11V5z M8 12l3 3 5-6',
  location: 'M19 9q0 5-7 13Q5 14 5 9a7 7 0 1 1 14 0 M14 9a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
  height: 'M12 3v17M7 8l5-5 5 5M4 21h16',
  speed: 'M3 18a10 10 0 1 1 18 0H3 M12 15l5-6 M5 13h1 M12 7v1',
  compass: 'M22 12A10 10 0 1 1 2 12a10 10 0 1 1 20 0 M17 7l-3 7-7 3 3-7z',
  battery: 'M2 6h17v12H2zM22 10v4 M5 9v6 M8 9v6 M11 9v6',
  truck: 'M2 16V6h12v10H8M14 9h4l4 4v3h-2M8 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0 M20 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
  car: 'M3 17v-6l3-5h12l3 5v6zM4 11h16M6 14h1m10 0h1M5 17v2m14-2v2',
  person: 'M16 6a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21v-2a8 6 0 0 1 16 0v2z',
  smoke: 'M5 21C12 14 0 11 6 4 M12 21c7-7-5-10 1-19M18 21c7-7-5-10 1-16',
  drone: 'M2 5h6m8 0h6M2 19h6m8 0h6 M5 5l14 14M19 5L5 19M9 9h6v6H9z',
};
export function icon(name) {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns,'svg');
  svg.setAttribute('viewBox','0 0 24 24');
  svg.setAttribute('aria-hidden','true');
  const path = document.createElementNS(ns,'path');
  path.setAttribute('d', paths[name] || paths.car);
  if (['play','pause','step'].includes(name)) path.setAttribute('fill','currentColor');
  svg.append(path);
  return svg;
}
