/*
 * Okno startu pokazane nad otwartą aplikacją. Kolory jasnego i ciemnego wyglądu są na głównym elemencie aplikacji (`.ka`),
 * dlatego okno trafia do jego środka. Element pojawia się razem z aplikacją, więc szukamy go dopiero po wyrysowaniu.
 */
import { useLayoutEffect, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';

export function NadAplikacja({ children }: { children: ReactNode }) {
  const [gdzie, setGdzie] = useState<Element | null>(null);
  useLayoutEffect(() => setGdzie(document.querySelector('.ka[data-motyw]') ?? document.body), []);
  if (!gdzie) return null;
  return createPortal(gdzie === document.body ? <div className="ka ka-samo">{children}</div> : children, gdzie);
}
