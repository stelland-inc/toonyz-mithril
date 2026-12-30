import { expect, it } from 'vitest';
import { insertInReadingOrder } from '../panelOrder';

const panel = (id: string, box_2d: number[]) => ({ id, box_2d });
const ids = (panels: Array<{ id: string }>) => panels.map((p) => p.id);

it('puts a drawn panel in its row, in the reading direction', () => {
  const left = panel('left', [0, 0, 300, 300]);
  const right = panel('right', [0, 700, 300, 1000]);
  const below = panel('below', [500, 0, 900, 1000]);
  const drawn = panel('drawn', [20, 350, 310, 650]);
  expect(ids(insertInReadingOrder([right, left, below], drawn, 'rtl'))).toEqual(['right', 'drawn', 'left', 'below']);
  expect(ids(insertInReadingOrder([left, right, below], drawn, 'ltr'))).toEqual(['left', 'drawn', 'right', 'below']);
});

it('reads a strip top to bottom, and puts the lowest panel last', () => {
  const strip = [panel('1', [0, 0, 200, 600]), panel('3', [600, 300, 800, 1000])];
  expect(ids(insertInReadingOrder(strip, panel('2', [300, 500, 500, 900]), 'ltr'))).toEqual(['1', '2', '3']);
  expect(ids(insertInReadingOrder(strip, panel('4', [850, 0, 950, 400]), 'ltr'))).toEqual(['1', '3', '4']);
});
