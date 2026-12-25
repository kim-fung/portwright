// Optional artwork tooling: npm install --no-save @resvg/resvg-js (outside the project).
// Run with NODE_PATH pointing at that node_modules directory on Windows.
const { Resvg } = require('@resvg/resvg-js');
const fs = require('node:fs');
const path = require('node:path');
const dir = path.join(__dirname, '../site/brand');
const logo = fs.readFileSync(path.join(dir, 'portwright.svg'), 'utf8');
const mark = logo
  .slice(logo.indexOf('<defs>'), logo.lastIndexOf('</svg>'))
  .replace(/<rect[^>]+\/>/, '');
const save = (file, data) => fs.writeFileSync(path.join(dir, file), data);
const png = (file, svg, width) =>
  save(
    file,
    new Resvg(svg, {
      fitTo: { mode: 'width', value: width },
      font: { defaultFontFamily: 'Segoe UI' },
    })
      .render()
      .asPng(),
  );
png('logo.png', logo, 1024);
png('icon.png', logo, 180);

// A set of offset curves gives the banner and preview the same folded ribbon.
const lines = Array.from({ length: 31 }, (_, i) => {
  const t = i / 30;
  return `<path opacity="${0.32 + t * 0.58}" d="M-60 ${350 - i * 6} C140 ${380 - i * 5} ${135 + i * 4} ${-140 + i * 6} 364 ${80 + i * 4} S595 ${170 - i * 9} 740 ${-155 + i * 6}"/>`;
}).join('');
const wave = `<defs><linearGradient id="wave" x2="1" y2="0"><stop offset=".12" stop-color="#5f6dff" stop-opacity="0"/><stop offset=".37" stop-color="#867dff"/><stop offset=".66" stop-color="#53c8ff"/><stop offset="1" stop-color="#62f5c8"/></linearGradient></defs><g fill="none" stroke="url(#wave)" stroke-width="1.55">${lines}</g>`;
save('wave.svg', `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 -120 700 500">${wave}</svg>`);
function panel(width, height, radius, content) {
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">
    <defs><clipPath id="clip"><rect width="100%" height="100%" rx="${radius}"/></clipPath>
    <radialGradient id="glow" cx="85%" cy="30%" r="75%"><stop stop-color="#14345a"/><stop offset="1" stop-color="#0b1526"/></radialGradient></defs>
    <g clip-path="url(#clip)" font-family="Segoe UI" fill="#f6faff"><rect width="100%" height="100%" fill="url(#glow)"/>${content}
    <rect width="100%" height="100%" rx="${radius}" fill="none" stroke="#466080" stroke-width="3"/></g></svg>`;
}
const wordmark = `<g transform="translate(70 61)">${mark}</g><text x="215" y="159" font-weight="700" font-size="95" letter-spacing="-4">Portwright</text>`;
png(
  'banner.png',
  panel(
    1280,
    330,
    38,
    `${wordmark}
  <text x="94" y="242" font-size="36" fill="#ceddf0">Electron release checks for Windows on Arm</text>
  <g transform="translate(868 32) scale(.78 1.13)">${wave}</g>`,
  ),
  1920,
);
png(
  'social.png',
  panel(
    1280,
    640,
    0,
    `<g transform="translate(785 177) scale(1.14 1.42)">${wave}</g>
  <g transform="translate(18 21) scale(.82)">${wordmark}</g>
  <text x="92" y="301" font-size="72" font-weight="700" letter-spacing="-2.5">Check your Electron app</text>
  <text x="92" y="389" font-size="72" font-weight="700" letter-spacing="-2.5">for <tspan fill="#73efd1">Windows on Arm.</tspan></text>
  <rect x="94" y="475" width="572" height="77" rx="19" fill="#15263e" stroke="#32485f"/>
  <text x="123" y="525" font-family="Cascadia Mono" font-size="30"><tspan fill="#73efd1">&gt;</tspan> portwright check owner/repo</text>`,
  ),
  1280,
);
