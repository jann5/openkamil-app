import type { Slownik } from '../pl/index.ts';

export const szukaj: Slownik['szukaj'] = {
  szukaj: 'Search',
  pole: 'Search tasks, scheduled tasks, files and settings',
  wyniki: 'Results',
  szybkieAkcje: 'Quick actions',
  noweZlecenie: 'New task',
  slowaStron: {
    zlecenia: 'conversations chats threads history jobs',
    zaplanowane: 'scheduled tasks routines recurring reminders schedule automations automatic daily weekly',
    panele: 'dashboard numbers charts chart sales report statistics data metrics',
    pliki: 'documents attachments results library spreadsheets pdf',
    wiedza: 'memory agreements skills company sources',
  },
  grupy: {
    strony: 'Go to',
    zlecenia: 'Tasks',
    najnowsze: 'Recent tasks',
    rutyny: 'Scheduled tasks',
    pliki: 'Files',
    ustawienia: 'Settings',
    wiedza: 'Knowledge',
  },
  nicNieZnalazlem: (q: string) => `Nothing found for “${q}”.`,
};
