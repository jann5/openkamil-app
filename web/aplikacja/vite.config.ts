import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Względne ścieżki, żeby zbudowana makieta działała z dowolnego katalogu i hostingu.
// /ai to API serwera Kamila (łączenie konta AI): w trybie dev przekazujemy je na lokalny serwer (`uv run openkamil serwer`, port 8000).
// Zmienne środowiska bez typów Node (tsconfig ma tylko typy przeglądarki).
const env = (globalThis as { process?: { env: Record<string, string | undefined> } }).process?.env ?? {};

export default defineConfig({
  plugins: [react()],
  base: './',
  // OPENKAMIL_API: inny serwer Kamila, np. tryb deweloperski aplikacji na komputer (desktop/dev.sh, port 47625).
  server: { proxy: { '/ai': { target: env.OPENKAMIL_API || 'http://127.0.0.1:8000', ws: true } } },
});
