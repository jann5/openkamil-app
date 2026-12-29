const test = require('node:test');
const assert = require('node:assert');
const { wyslijDoStrony } = require('./miedzy-stronami');

const strona = (...odpowiedzi) => {
  const wyslane = [];
  const sendCommand = async (metoda, parametry) => {
    wyslane.push([metoda, parametry]);
    const o = odpowiedzi.length > 1 ? odpowiedzi.shift() : odpowiedzi[0];
    if (o instanceof Error) throw o;
    return o;
  };
  return { wyslane, isDestroyed: () => false, debugger: { sendCommand } };
};
const zmiana = () => new Error('Not attached to an active page');

test('polecenie odrzucone przy zmianie strony idzie jeszcze raz', async () => {
  const wc = strona(zmiana(), zmiana(), { currentIndex: 0 });
  assert.deepStrictEqual(await wyslijDoStrony(wc, 'Page.getNavigationHistory', {}, 1000, 1), { currentIndex: 0 });
  assert.strictEqual(wc.wyslane.length, 3);
});

test('inny błąd wraca od razu: kliknięcie nigdy nie idzie dwa razy', async () => {
  const wc = strona(new Error('Internal error'));
  await assert.rejects(wyslijDoStrony(wc, 'Input.dispatchMouseEvent', {}, 1000, 1), /Internal error/);
  assert.strictEqual(wc.wyslane.length, 1);
});

test('strona, która nie wraca, oddaje błąd po czasie', async () => {
  await assert.rejects(wyslijDoStrony(strona(zmiana()), 'Page.getNavigationHistory', {}, 20, 1), /active page/);
});
