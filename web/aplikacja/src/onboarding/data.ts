/*
 * Dane onboardingu w jednym miejscu: ścieżki, komunikatory, konta AI i zlecenia na start.
 */
import { T } from '../i18n';
import type { BrandId } from '../ui/Brand';

export type Path = 'komputer' | 'serwer';
export type Chat = 'slack' | 'teams';
export type Ai = 'claude' | 'chatgpt' | 'gemini' | 'copilot' | 'cursor' | 'grok';
/** Poczta łączona w kreatorze. Inne usługi: katalog aplikacji (serwery MCP), wiedza (Obsidian, Notion, Confluence) i przeglądarka Kamila. */
export type ToolId = 'gmail' | 'outlook';
export type TaskId = 'poranny' | 'faktury' | 'raport' | 'maile';
export type ToolState = 'off' | 'laczy' | 'ok';

/** Teams jeszcze nie przyjmuje zleceń: w kreatorze nie ma „Dodaj do Teams”, a strona Teams pokazuje „Teams wkrótce”. */
export const TEAMS_GOTOWY = false;

export const AI_NAME: Record<Ai, string> = { claude: 'Claude', chatgpt: 'ChatGPT', gemini: 'Gemini', copilot: 'GitHub Copilot', cursor: 'Cursor', grok: 'Grok' };

export const TOOLS: { id: ToolId & BrandId; name: string; what: string }[] = [
  { id: 'gmail', name: 'Gmail', what: T.kreator.poczta },
  { id: 'outlook', name: 'Outlook', what: T.kreator.poczta },
];

/** Zlecenia na start i podpowiedzi w pustej skrzynce. Tylko to, co Kamil naprawdę umie: poczta i jego przeglądarka. */
export const TASKS: { id: TaskId; name: string; what: string; when: string }[] = (['poranny', 'faktury', 'raport', 'maile'] as const).map(
  (id) => ({ id, ...T.kreator.zadania[id] }),
);

export interface Setup {
  path: Path | null;
  firma: string;
  imie: string;
  email: string;
  autostart: boolean;
  czuwanie: boolean;
  chat: Chat | null;
  chatOk: boolean;
  kanal: 'kamil' | 'ogolny';
  ai: Ai | null;
  aiOk: boolean;
  tools: Record<ToolId, ToolState>;
  task: TaskId | 'sam' | null;
}

const NO_TOOLS = Object.fromEntries(TOOLS.map((t) => [t.id, 'off'])) as Record<ToolId, ToolState>;

/** Zmiana ustawień: gotowa łatka albo funkcja na najnowszym stanie (bezpieczna przy opóźnionych wywołaniach). */
export type UstawSetup = (p: Partial<Setup> | ((s: Setup) => Partial<Setup>)) => void;

export const EMPTY: Setup = {
  path: null,
  firma: '',
  imie: '',
  email: '',
  autostart: true,
  czuwanie: true,
  chat: null,
  chatOk: false,
  kanal: 'kamil',
  ai: null,
  aiOk: false,
  tools: NO_TOOLS,
  task: null,
};
