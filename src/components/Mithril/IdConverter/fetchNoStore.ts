/**
 * Audit D (MITH-AUD-48): a stored story text read as stored now. The applied story, the draft and the prepared text
 * keep fixed addresses (…/id-converter/source.txt, pending.txt), so after "Apply changes" a kept copy can be the
 * previous story. Two caches can keep one: the browser's (the proxy allows an hour) and the proxy server's own
 * (Next.js keeps its upstream fetch). `cache: "no-store"` skips the first, `fresh=1` the second. RC3 only.
 */
const PROXY_PATH = "/api/mithril/s3/proxy?";

export const fetchNoStore: typeof fetch = (input, init) =>
  fetch(typeof input === "string" && input.startsWith(PROXY_PATH) ? `${input}&fresh=1` : input, {
    ...init,
    cache: "no-store",
  });
