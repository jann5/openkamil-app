// Wygląd maila: zwykły tekst i prosty HTML, który rozumie każdy program pocztowy.

export const naTekst = m => [
  ...(m.powitanie ? [m.powitanie] : []),
  ...m.tekst,
  ...(m.kod ? [m.kod] : []),
  ...(m.lista ? [m.lista.map(([k, v]) => `${k}: ${v}`).join('\n')] : []),
  ...(m.przycisk ? [`${m.przycisk[0]}:\n${m.przycisk[1]}`] : []),
  ...(m.drugi?.[2] ? [m.drugi[2]] : []),
  ...(m.drugi ? [`${m.drugi[0]}:\n${m.drugi[1]}`] : []),
  ...(m.po || []),
  'Kamil\nopenkamil.com',
].join('\n\n');

const b = t => String(t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);

const STYL = `:root{color-scheme:light dark;supported-color-schemes:light dark}
@media(prefers-color-scheme:dark){.tlo{background:#10131f!important}.karta{background:#1b1f33!important;border-color:#2c3252!important}.t{color:#eef0fa!important}.s{color:#aab0cc!important}.s a{color:#9aabff!important}.k{border-color:#2c3252!important}}
@media(max-width:480px){.karta{padding:24px 20px!important}.guzik{display:block!important;text-align:center!important}}`;

/** Proste tabele i style w linii, bo tyle rozumie każdy program pocztowy. `znak` to adres obrazka: w mailu `cid:`, w podglądzie `data:`. */
export function naHtml(m, jezyk, znak = 'cid:znak') {
  const akapit = (t, klasa, styl) => `<p class="${klasa}" style="margin:0 0 16px;${styl}">${b(t)}</p>`;
  const DUZY = 'font-size:16px;line-height:1.55;color:#0c1030';
  const MALY = 'font-size:13px;line-height:1.55;color:#5a6080';
  return `<!doctype html><html lang="${jezyk}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta name="color-scheme" content="light dark"><meta name="supported-color-schemes" content="light dark"><title>${b(m.temat)}</title><style>${STYL}</style></head>
<body class="tlo" style="margin:0;padding:0;background:#f4f5fb"><table role="presentation" class="tlo" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f5fb"><tr><td align="center" style="padding:32px 12px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:520px;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;text-align:left"><tr><td style="padding:0 4px 16px">
<img src="${znak}" width="32" height="32" alt="" style="vertical-align:middle;border:0;border-radius:8px"> <span class="t" style="vertical-align:middle;font-size:16px;font-weight:600;color:#0c1030;padding-left:6px">OpenKamil</span></td></tr>
<tr><td class="karta" style="background:#ffffff;border:1px solid #e3e6f4;border-radius:16px;padding:32px">
<h1 class="t" style="margin:0 0 12px;font-size:22px;line-height:1.3;font-weight:650;color:#0c1030">${b(m.powitanie || m.naglowek || m.temat)}</h1>
${m.tekst.map(t => akapit(t, 't', DUZY)).join('\n')}
${m.kod ? `<p class="t k" style="margin:4px 0 20px;padding:14px 0;border:1px solid #e3e6f4;border-radius:10px;text-align:center;font-family:ui-monospace,Menlo,Consolas,monospace;font-size:28px;line-height:36px;font-weight:600;letter-spacing:2px;color:#0c1030">${b(m.kod)}</p>` : ''}
${m.lista ? `<table width="100%" cellpadding="0" cellspacing="0" style="margin:4px 0 20px">${m.lista.map(([k, v]) => `<tr><td class="s k" valign="top" width="34%" style="padding:9px 12px 9px 0;border-top:1px solid #e3e6f4;${MALY}">${b(k)}</td><td class="t k" valign="top" style="padding:9px 0;border-top:1px solid #e3e6f4;font-size:14px;line-height:1.5;color:#0c1030">${b(v)}</td></tr>`).join('')}</table>` : ''}
${m.przycisk ? `<p style="margin:8px 0 20px"><a class="guzik" href="${b(m.przycisk[1])}" style="display:inline-block;background:#2340e8;color:#ffffff;text-decoration:none;font-size:16px;font-weight:600;line-height:20px;padding:13px 22px;border-radius:10px">${b(m.przycisk[0])}</a></p>` : ''}
${m.drugi ? `<p class="s" style="margin:0 0 12px;${MALY}">${m.drugi[2] ? `${b(m.drugi[2])} ` : ''}<a href="${b(m.drugi[1])}" style="color:#2340e8">${b(m.drugi[0])}</a></p>` : ''}
${(m.po || []).map(t => akapit(t, 's', MALY).replace('16px', '10px')).join('\n')}
</td></tr><tr><td class="s" style="padding:16px 4px 0;${MALY}">Kamil · <a href="https://openkamil.com" style="color:#5a6080">openkamil.com</a></td></tr></table>
</td></tr></table></body></html>`;
}
