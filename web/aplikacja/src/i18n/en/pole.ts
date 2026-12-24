import type { Slownik } from '../pl/index.ts';

export const pole: Slownik['pole'] = {
  wysilek: {
    low: 'Low',
    medium: 'Medium',
    high: 'High',
    xhigh: 'xHigh',
    max: 'Max',
    ultra: 'Ultra',
    persistent: 'Persistent',
  },
  wysilekPodgladu: { niski: 'Low', sredni: 'Medium', wysoki: 'High', bardzo: 'xHigh' },
  jakZwykle: 'Default',
  modelZPlanu: 'Plan’s model',
  narzedzia: {
    siec: { nazwa: 'Web', dopisek: 'Check up-to-date information on the web and list your sources (links).' },
    badanie: {
      nazwa: 'Deep research',
      dopisek: 'This is deep research: search many sources on the web, compare them and give back a well-organised report with links to the sources.',
    },
  },
  umiejetnosc: {
    przedrostek: 'Skill: ',
    samo: (nazwa) => `Use the skill “${nazwa}”.`,
    dopisek: (nazwa) => `Do this with the skill “${nazwa}”: read it first (procedura_czytaj), then follow its steps.`,
  },
};
