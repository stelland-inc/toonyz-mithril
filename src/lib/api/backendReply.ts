/**
 * The backend answered with something that is not JSON (a crash page, a gateway's HTML). The person gets a plain
 * sentence; the raw text goes to the server log only. Before, 109 routes put it on the screen as
 * "Backend returned invalid JSON: Internal Server Error".
 */
export const BACKEND_UNREADABLE_CODE = 'backend_unreadable';

/** English, for a caller outside the page; the page shows `error_server_problem` in its own language. */
const PLAIN_MESSAGE = 'The server had a problem. Please try again in a moment.';

export function unreadableBackend(raw: string): { error: string; code: typeof BACKEND_UNREADABLE_CODE } {
  console.error('[backend] unreadable answer:', raw.slice(0, 200));
  return { error: PLAIN_MESSAGE, code: BACKEND_UNREADABLE_CODE };
}
