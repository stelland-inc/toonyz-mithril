import { describe, expect, it } from 'vitest';

import { hiddenFaces } from './hiddenFace';

const NAMES: Record<string, string> = { BOY: '백은호', GIRL: '나린', MAN: 'Arthur', WOMAN: 'Mira' };
const of = (text: string, actors: string[]) =>
  Object.fromEntries(
    hiddenFaces(
      [{ scene_id: 'S', location_ref: '', time_context: '', purpose: '', beats: [{ beat_id: 'B', kind: 'action', delivery: 'visual', text, actor_refs: actors, source_refs: [] }] }],
      (id) => NAMES[id]
    )
  );

describe('hiddenFaces', () => {
  it('gives the face to the person named after it, with the script sentence', () => {
    const line = '옷이 흙투성이가 된 어린 나린과 역광에 얼굴이 가려진 어린 백은호가 마주 보며 웃는다.';
    expect(of(line, ['BOY', 'GIRL'])).toEqual({ BOY: line });
    expect(of('The hidden face of Arthur turns to Mira.', ['MAN', 'WOMAN'])).toEqual({ MAN: 'The hidden face of Arthur turns to Mira.' });
  });

  it('else to the one named before it, or the only one there', () => {
    expect(Object.keys(of('나린 앞에 선 은호는 얼굴이 잘 보이지 않는다.', ['BOY', 'GIRL']))).toEqual(['BOY']);
    expect(Object.keys(of("Arthur waits. Mira's face is never shown.", ['MAN', 'WOMAN']))).toEqual(['WOMAN']);
    expect(Object.keys(of('소년의 얼굴은 드러나지 않는다.', ['BOY']))).toEqual(['BOY']);
  });

  it('gives nothing for a face covered for a moment, a face shown, or nobody clear', () => {
    expect(of('나린이 두 손으로 얼굴을 가리고 운다.', ['GIRL'])).toEqual({});
    expect(of('His face is shown in the light.', ['MAN'])).toEqual({});
    expect(of('얼굴이 가려진 누군가가 서 있다.', ['BOY', 'GIRL'])).toEqual({});
  });
});
