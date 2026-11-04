'use client';

import Rc3Script from '..';

/** RC3 stepper script step: the Script page alone, no Direction section below it (#991 D5). */
export default function Rc3ScriptStep() {
  return <Rc3Script nested={false} />;
}
