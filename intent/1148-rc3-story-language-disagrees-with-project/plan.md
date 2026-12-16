# Plan: Ask when the story's language disagrees with the project's

Source: intent.md, spec.md
Issue: #1148
Status: draft
Date: 2026-12-16

| File | Change | Req |
|---|---|---|
| `src/lib/rc3/outputLanguage.ts` + test | `readsAsKorean` | R1, R4 |
| `services/firestore/types.ts` | `outputLanguageKept` on the project and its update input | R3 |
| `IdConverter/useOutputLanguageAsk.ts` + test | The mismatch check, Keep and Switch | R1–R7 |
| `IdConverter/OutputLanguageAskDialog.tsx` + test | The mismatch text and buttons | R1 |
| `public/translations.csv`, generated translations | Spec §2 | R1 |
| `__tests__/IdConverter.storySetup.test.tsx` | Both upload paths | R1–R5 |
| `firestore/__tests__/projects.copy.test.ts` | Copies | R8 |

Check: the tests above, the full frontend suite, type check, lint on changed files, `i18n:check` and
`i18n:generate -- --check`.
