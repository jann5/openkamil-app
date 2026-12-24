// W service workerach stron przeglądarki Kamila: plakietka aplikacji nic nie robi (jak w stronach).
'use strict';

const { contextBridge } = require('electron');

function bezPlakietki() {
  const proto = Reflect.getPrototypeOf(navigator);
  if (!proto) return;
  for (const f of ['setAppBadge', 'clearAppBadge']) {
    const opis = Object.getOwnPropertyDescriptor(proto, f);
    if (!opis || typeof opis.value !== 'function') continue;
    Object.defineProperty(proto, f, { ...opis, value: new Proxy(opis.value, { apply: () => Promise.resolve() }) });
  }
}

contextBridge.executeInMainWorld({ func: bezPlakietki });
