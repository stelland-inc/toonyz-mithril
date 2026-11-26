/**
 * Step 3 M1-8 (S3-103 part a; owner decision OQ-1 of 2026-11-26): the Step 3 page shows the story glossary's role, age
 * group and keywords on its cards, and groups the versions of one person in its list.
 *
 * A build-time setting, unset (off) by default, true only for the exact text `true`. Read only by `Rc3SheetsStep`;
 * independent of the server's switches (M0's three Step 3 switches, and M1-7's once it exists), so turning any of them
 * on cannot turn this on. It changes what the page shows, never a request.
 *
 * The literal property access lets Next.js put the value in at build time; reading it at call time lets tests set it.
 */
export function isRc3Step3GlossaryFieldsEnabled(): boolean {
  return process.env.NEXT_PUBLIC_RC3_STEP3_GLOSSARY_FIELDS_ENABLED === 'true';
}
