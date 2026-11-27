/**
 * M1-8 P2 (plan revision 7, section 6.1): the network guard of the request-log test. Test support only.
 *
 * `installGuard()` is called from `vi.hoisted(...)`, before any module of the Step 3 page's graph is evaluated. It
 * installs two kinds of double:
 * - recording doubles, expected to be used: the `fetch` stub (scripted replies, every call recorded);
 * - fail-closed backstops, never to be used in a real run: `XMLHttpRequest`, `WebSocket`, `EventSource`,
 *   `navigator.sendBeacon`, Node's connection functions (`net`, `tls`, `http`, `https`, `http2`, `dgram`) and Node's
 *   name lookup (`dns`, `dns/promises`, both `Resolver` prototypes). Each records the attempt in the current phase and
 *   fails without calling the original. The Firebase SDK backstop is built by `wrapModule` for the test's `vi.mock`.
 * After patching Node's built-in module objects it calls `syncBuiltinESMExports()`, so ESM named imports of those
 * modules see the backstops too. `restore()` puts every original back and synchronizes again.
 */
import { createRequire, syncBuiltinESMExports } from 'node:module';

export interface Hit {
  phase: string;
  transport: string;
  fn: string;
  target: string;
}

export interface FetchCall {
  method: string;
  url: string;
  body: unknown;
}

export interface FetchReply {
  status: number;
  body: unknown;
}

type Responder = (call: FetchCall) => FetchReply | null;

const load = createRequire(import.meta.url);

/** Module-level connection functions patched on each built-in module object. */
export const NODE_CONNECTIONS: Record<string, string[]> = {
  net: ['connect', 'createConnection'],
  tls: ['connect'],
  http: ['request', 'get'],
  https: ['request', 'get'],
  http2: ['connect'],
  dgram: ['createSocket'],
};

/** Every Node name-lookup function that can send a query (resolve*, reverse) or ask the system's name service. */
export const DNS_QUERIES = [
  'lookup', 'lookupService', 'resolve', 'resolve4', 'resolve6', 'resolveAny', 'resolveCaa', 'resolveCname', 'resolveMx',
  'resolveNaptr', 'resolveNs', 'resolvePtr', 'resolveSoa', 'resolveSrv', 'resolveTlsa', 'resolveTxt', 'reverse',
];

const BLOCKED_HOST = 'p2-selfcheck.invalid';

function describeTarget(args: unknown[]): string {
  const first = args[0];
  if (typeof first === 'string') return first;
  if (first instanceof URL) return first.href;
  if (first && typeof first === 'object') {
    const o = first as Record<string, unknown>;
    return String(o.href ?? o.host ?? o.hostname ?? o.path ?? '(object)');
  }
  return String(first ?? '');
}

export function installGuard() {
  let phase = 'install';
  const history: Record<string, Hit[]> = {};
  const backstops = new WeakSet<object>();
  const setupCalls: Array<{ module: string; fn: string }> = [];
  const order: string[] = [];
  const restorers: Array<() => void> = [];
  const patched: Array<{ module: string; fn: string }> = [];
  const hitsOf = (name: string) => (history[name] ??= []);

  const record = (transport: string, fn: string, args: unknown[]) =>
    hitsOf(phase).push({ phase, transport, fn, target: describeTarget(args) });

  /** A backstop that records the attempt and fails, synchronously or (for promise APIs) as a rejected promise. */
  function failClosed(transport: string, fn: string, mode: 'throw' | 'reject' = 'throw') {
    const backstop = function blocked(this: unknown, ...args: unknown[]) {
      record(transport, fn, args);
      const error = new Error(`M1-8 P2: blocked ${transport}.${fn}`);
      if (mode === 'reject') return Promise.reject(error);
      throw error;
    };
    backstops.add(backstop);
    return backstop;
  }

  function patch(owner: Record<string, unknown>, name: string, value: unknown, label: string) {
    const had = Object.prototype.hasOwnProperty.call(owner, name);
    const original = owner[name];
    owner[name] = value;
    patched.push({ module: label, fn: name });
    restorers.push(() => {
      if (had) owner[name] = original;
      else delete owner[name];
    });
  }

  // --- Node's connection functions, on the built-in module objects themselves.
  for (const [mod, fns] of Object.entries(NODE_CONNECTIONS)) {
    const obj = load(mod) as Record<string, unknown>;
    for (const fn of fns) patch(obj, fn, failClosed(`node:${mod}`, fn), `node:${mod}`);
  }
  const net = load('net') as { Socket: { prototype: Record<string, unknown> } };
  patch(net.Socket.prototype, 'connect', failClosed('node:net', 'Socket.prototype.connect'), 'node:net Socket.prototype');

  // --- Node's name lookup: dns, dns/promises (the same object as dns.promises on this Node: checked, not assumed).
  const dns = load('dns') as Record<string, unknown> & { Resolver: { prototype: Record<string, unknown> }; promises: unknown };
  const dnsPromises = load('dns/promises') as Record<string, unknown> & { Resolver: { prototype: Record<string, unknown> } };
  const promisesShared = dns.promises === dnsPromises;
  for (const fn of DNS_QUERIES) {
    if (typeof dns[fn] === 'function') patch(dns, fn, failClosed('node:dns', fn), 'node:dns');
    if (typeof dnsPromises[fn] === 'function') patch(dnsPromises, fn, failClosed('node:dns/promises', fn, 'reject'), 'node:dns/promises');
    if (typeof dns.Resolver.prototype[fn] === 'function') {
      patch(dns.Resolver.prototype, fn, failClosed('node:dns Resolver', fn), 'node:dns Resolver.prototype');
    }
    if (typeof dnsPromises.Resolver.prototype[fn] === 'function') {
      patch(dnsPromises.Resolver.prototype, fn, failClosed('node:dns/promises Resolver', fn, 'reject'), 'node:dns/promises Resolver.prototype');
    }
  }
  if (!promisesShared) {
    const separate = dns.promises as Record<string, unknown>;
    for (const fn of DNS_QUERIES) {
      if (typeof separate[fn] === 'function') patch(separate, fn, failClosed('node:dns.promises', fn, 'reject'), 'node:dns.promises');
    }
  }
  syncBuiltinESMExports();
  order.push('syncBuiltinESMExports');

  // --- Browser-side transports of the test environment (jsdom), and fetch.
  const g = globalThis as unknown as Record<string, unknown> & { navigator?: Record<string, unknown> };
  const originalFetch = g.fetch as typeof fetch;
  const fetchLog: FetchCall[] = [];
  const unexpected: FetchCall[] = [];
  let responder: Responder = () => null;
  const recordingFetch = async (input: RequestInfo | URL, init?: RequestInit) => {
    const body = init?.body == null ? undefined : (() => {
      try {
        return JSON.parse(String(init.body));
      } catch {
        return String(init.body);
      }
    })();
    const call: FetchCall = { method: (init?.method ?? 'GET').toUpperCase(), url: String(input), body };
    fetchLog.push(call);
    const reply = responder(call);
    if (!reply) {
      unexpected.push(call);
      throw new TypeError(`M1-8 P2: unexpected request ${call.method} ${call.url}`);
    }
    return {
      ok: reply.status >= 200 && reply.status < 300,
      status: reply.status,
      json: async () => JSON.parse(JSON.stringify(reply.body)),
    } as unknown as Response;
  };
  patch(g, 'fetch', recordingFetch, 'globalThis');
  const blockedClass = (transport: string) => {
    const Blocked = function (...args: unknown[]) {
      record(transport, 'new', args);
      throw new Error(`M1-8 P2: blocked new ${transport}`);
    };
    backstops.add(Blocked);
    return Blocked;
  };
  patch(g, 'XMLHttpRequest', blockedClass('XMLHttpRequest'), 'globalThis');
  patch(g, 'WebSocket', blockedClass('WebSocket'), 'globalThis');
  patch(g, 'EventSource', blockedClass('EventSource'), 'globalThis');
  if (g.navigator) patch(g.navigator, 'sendBeacon', failClosed('navigator', 'sendBeacon'), 'navigator');
  order.push('globals');

  return {
    BLOCKED_HOST,
    promisesShared,
    patched,
    order,
    setupCalls,
    originalFetch,
    fetchLog,
    unexpected,
    failClosed,
    isBackstop: (value: unknown) => typeof value === 'function' && backstops.has(value as object),
    /** Start a phase: a fresh hit counter under the phase's own name; earlier phases are kept apart. */
    startPhase(name: string) {
      phase = name;
      history[name] = [];
      fetchLog.length = 0;
      unexpected.length = 0;
    },
    get phase() {
      return phase;
    },
    hits: (name: string = phase) => [...hitsOf(name)],
    history: () => JSON.parse(JSON.stringify(history)) as Record<string, Hit[]>,
    setResponder(next: Responder) {
      responder = next;
    },
    /**
     * The Firebase SDK backstop for a test's `vi.mock(..., importOriginal)`: every function export fails closed, except
     * the named set-up calls (recorded on their own list) and classes (constructing one opens no connection).
     */
    wrapModule(name: string, actual: Record<string, unknown>, allowed: string[]) {
      const out: Record<string, unknown> = {};
      for (const [key, value] of Object.entries(actual)) {
        if (typeof value !== 'function') out[key] = value;
        else if (/^class[\s{]/.test(Function.prototype.toString.call(value))) out[key] = value;
        else if (allowed.includes(key)) {
          out[key] = (...args: unknown[]) => {
            setupCalls.push({ module: name, fn: key });
            return (value as (...a: unknown[]) => unknown)(...args);
          };
        } else out[key] = failClosed(name, key);
      }
      return out;
    },
    restore() {
      for (const undo of restorers.reverse()) undo();
      restorers.length = 0;
      syncBuiltinESMExports();
    },
  };
}

export type Guard = ReturnType<typeof installGuard>;
