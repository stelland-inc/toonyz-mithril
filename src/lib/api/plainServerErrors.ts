import { readStoredLanguage } from '@/lib/credits/refusal';
import { translate } from '@/lib/i18n';
import { BACKEND_UNREADABLE_CODE } from './backendReply';

/**
 * Puts the page's language on the one server error every route can answer with (`unreadableBackend`). Many screens show
 * the answer's `error` as it is, so it is worded here, once, instead of in each of them.
 */
export function withPlainServerErrors(base: typeof fetch): typeof fetch {
  return async (input, init) => {
    const response = await base(input, init);
    if (response.status !== 502) return response;
    const body = await response.clone().json().catch(() => null);
    if (body?.code !== BACKEND_UNREADABLE_CODE) return response;
    return new Response(JSON.stringify({ ...body, error: translate('error_server_problem', readStoredLanguage()) }), {
      status: response.status,
      statusText: response.statusText,
      headers: { 'Content-Type': 'application/json' },
    });
  };
}
