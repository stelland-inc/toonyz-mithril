/**
 * M1-8 P2 order probe (first): test support only. Loaded before any module of the page graph. At the moment it loads, it records the
 * transports it sees through ESM named imports (`node:` and bare specifiers), through `createRequire` (both forms) and on
 * the global object. The test asserts that each one is already the guard's backstop (plan revision 7, section 6.1).
 *
 * `resolveTlsa` (Node 22.15 and later) is imported on lines of its own: the installed @types/node does not declare it.
 * At run time it is an ordinary named import; on a Node without it the binding is undefined and the guard patches nothing.
 */
import { createRequire } from 'node:module';
import { connect as node_net_connect, createConnection as node_net_createConnection } from 'node:net';
import { connect as bare_net_connect, createConnection as bare_net_createConnection } from 'net';
import { connect as node_tls_connect } from 'node:tls';
import { connect as bare_tls_connect } from 'tls';
import { request as node_http_request, get as node_http_get } from 'node:http';
import { request as bare_http_request, get as bare_http_get } from 'http';
import { request as node_https_request, get as node_https_get } from 'node:https';
import { request as bare_https_request, get as bare_https_get } from 'https';
import { connect as node_http2_connect } from 'node:http2';
import { connect as bare_http2_connect } from 'http2';
import { createSocket as node_dgram_createSocket } from 'node:dgram';
import { createSocket as bare_dgram_createSocket } from 'dgram';
import { Socket as node_net_Socket } from 'node:net';
import { Socket as bare_net_Socket } from 'net';
import { lookup as node_dns_lookup, lookupService as node_dns_lookupService, resolve as node_dns_resolve, resolve4 as node_dns_resolve4, resolve6 as node_dns_resolve6, resolveAny as node_dns_resolveAny, resolveCaa as node_dns_resolveCaa, resolveCname as node_dns_resolveCname, resolveMx as node_dns_resolveMx, resolveNaptr as node_dns_resolveNaptr, resolveNs as node_dns_resolveNs, resolvePtr as node_dns_resolvePtr, resolveSoa as node_dns_resolveSoa, resolveSrv as node_dns_resolveSrv, resolveTxt as node_dns_resolveTxt, reverse as node_dns_reverse, Resolver as node_dns_Resolver, promises as node_dns_promises } from 'node:dns';
import { lookup as bare_dns_lookup, lookupService as bare_dns_lookupService, resolve as bare_dns_resolve, resolve4 as bare_dns_resolve4, resolve6 as bare_dns_resolve6, resolveAny as bare_dns_resolveAny, resolveCaa as bare_dns_resolveCaa, resolveCname as bare_dns_resolveCname, resolveMx as bare_dns_resolveMx, resolveNaptr as bare_dns_resolveNaptr, resolveNs as bare_dns_resolveNs, resolvePtr as bare_dns_resolvePtr, resolveSoa as bare_dns_resolveSoa, resolveSrv as bare_dns_resolveSrv, resolveTxt as bare_dns_resolveTxt, reverse as bare_dns_reverse, Resolver as bare_dns_Resolver } from 'dns';
import { lookup as node_dnsp_lookup, lookupService as node_dnsp_lookupService, resolve as node_dnsp_resolve, resolve4 as node_dnsp_resolve4, resolve6 as node_dnsp_resolve6, resolveAny as node_dnsp_resolveAny, resolveCaa as node_dnsp_resolveCaa, resolveCname as node_dnsp_resolveCname, resolveMx as node_dnsp_resolveMx, resolveNaptr as node_dnsp_resolveNaptr, resolveNs as node_dnsp_resolveNs, resolvePtr as node_dnsp_resolvePtr, resolveSoa as node_dnsp_resolveSoa, resolveSrv as node_dnsp_resolveSrv, resolveTxt as node_dnsp_resolveTxt, reverse as node_dnsp_reverse, Resolver as node_dnsp_Resolver } from 'node:dns/promises';
import { lookup as bare_dnsp_lookup, lookupService as bare_dnsp_lookupService, resolve as bare_dnsp_resolve, resolve4 as bare_dnsp_resolve4, resolve6 as bare_dnsp_resolve6, resolveAny as bare_dnsp_resolveAny, resolveCaa as bare_dnsp_resolveCaa, resolveCname as bare_dnsp_resolveCname, resolveMx as bare_dnsp_resolveMx, resolveNaptr as bare_dnsp_resolveNaptr, resolveNs as bare_dnsp_resolveNs, resolvePtr as bare_dnsp_resolvePtr, resolveSoa as bare_dnsp_resolveSoa, resolveSrv as bare_dnsp_resolveSrv, resolveTxt as bare_dnsp_resolveTxt, reverse as bare_dnsp_reverse, Resolver as bare_dnsp_Resolver } from 'dns/promises';
// @ts-ignore -- declared by the Node runtime (22.15 and later), not by the installed @types/node.
import { resolveTlsa as node_dns_resolveTlsa } from 'node:dns';
// @ts-ignore -- declared by the Node runtime (22.15 and later), not by the installed @types/node.
import { resolveTlsa as bare_dns_resolveTlsa } from 'dns';
// @ts-ignore -- declared by the Node runtime (22.15 and later), not by the installed @types/node.
import { resolveTlsa as node_dnsp_resolveTlsa } from 'node:dns/promises';
// @ts-ignore -- declared by the Node runtime (22.15 and later), not by the installed @types/node.
import { resolveTlsa as bare_dnsp_resolveTlsa } from 'dns/promises';

const load = createRequire(import.meta.url);
type Seen = Record<string, unknown>;
const proto = (resolver: { prototype: unknown }) => resolver.prototype as Record<string, unknown>;

/** Functions by route: `named` (node: specifier), `bare` (bare specifier), `required` (createRequire, both forms). */
export const seen: { label: string; named: Seen; bare: Seen; required: Seen; globals: Seen; sameModule: Record<string, boolean> } = {
  label: 'first',
  named: {
    'node:net.connect': node_net_connect,
    'node:net.createConnection': node_net_createConnection,
    'node:tls.connect': node_tls_connect,
    'node:http.request': node_http_request,
    'node:http.get': node_http_get,
    'node:https.request': node_https_request,
    'node:https.get': node_https_get,
    'node:http2.connect': node_http2_connect,
    'node:dgram.createSocket': node_dgram_createSocket,
    'node:net.Socket.prototype.connect': node_net_Socket.prototype.connect,
    'node:dns.lookup': node_dns_lookup,
    'node:dns.lookupService': node_dns_lookupService,
    'node:dns.resolve': node_dns_resolve,
    'node:dns.resolve4': node_dns_resolve4,
    'node:dns.resolve6': node_dns_resolve6,
    'node:dns.resolveAny': node_dns_resolveAny,
    'node:dns.resolveCaa': node_dns_resolveCaa,
    'node:dns.resolveCname': node_dns_resolveCname,
    'node:dns.resolveMx': node_dns_resolveMx,
    'node:dns.resolveNaptr': node_dns_resolveNaptr,
    'node:dns.resolveNs': node_dns_resolveNs,
    'node:dns.resolvePtr': node_dns_resolvePtr,
    'node:dns.resolveSoa': node_dns_resolveSoa,
    'node:dns.resolveSrv': node_dns_resolveSrv,
    'node:dns.resolveTlsa': node_dns_resolveTlsa,
    'node:dns.resolveTxt': node_dns_resolveTxt,
    'node:dns.reverse': node_dns_reverse,
    'node:dns/promises.lookup': node_dnsp_lookup,
    'node:dns/promises.lookupService': node_dnsp_lookupService,
    'node:dns/promises.resolve': node_dnsp_resolve,
    'node:dns/promises.resolve4': node_dnsp_resolve4,
    'node:dns/promises.resolve6': node_dnsp_resolve6,
    'node:dns/promises.resolveAny': node_dnsp_resolveAny,
    'node:dns/promises.resolveCaa': node_dnsp_resolveCaa,
    'node:dns/promises.resolveCname': node_dnsp_resolveCname,
    'node:dns/promises.resolveMx': node_dnsp_resolveMx,
    'node:dns/promises.resolveNaptr': node_dnsp_resolveNaptr,
    'node:dns/promises.resolveNs': node_dnsp_resolveNs,
    'node:dns/promises.resolvePtr': node_dnsp_resolvePtr,
    'node:dns/promises.resolveSoa': node_dnsp_resolveSoa,
    'node:dns/promises.resolveSrv': node_dnsp_resolveSrv,
    'node:dns/promises.resolveTlsa': node_dnsp_resolveTlsa,
    'node:dns/promises.resolveTxt': node_dnsp_resolveTxt,
    'node:dns/promises.reverse': node_dnsp_reverse,
    'node:dns.Resolver.prototype.resolve': proto(node_dns_Resolver).resolve,
    'node:dns/promises.Resolver.prototype.resolve': proto(node_dnsp_Resolver).resolve,
    'node:dns.Resolver.prototype.resolve4': proto(node_dns_Resolver).resolve4,
    'node:dns/promises.Resolver.prototype.resolve4': proto(node_dnsp_Resolver).resolve4,
    'node:dns.Resolver.prototype.resolve6': proto(node_dns_Resolver).resolve6,
    'node:dns/promises.Resolver.prototype.resolve6': proto(node_dnsp_Resolver).resolve6,
    'node:dns.Resolver.prototype.resolveAny': proto(node_dns_Resolver).resolveAny,
    'node:dns/promises.Resolver.prototype.resolveAny': proto(node_dnsp_Resolver).resolveAny,
    'node:dns.Resolver.prototype.resolveCaa': proto(node_dns_Resolver).resolveCaa,
    'node:dns/promises.Resolver.prototype.resolveCaa': proto(node_dnsp_Resolver).resolveCaa,
    'node:dns.Resolver.prototype.resolveCname': proto(node_dns_Resolver).resolveCname,
    'node:dns/promises.Resolver.prototype.resolveCname': proto(node_dnsp_Resolver).resolveCname,
    'node:dns.Resolver.prototype.resolveMx': proto(node_dns_Resolver).resolveMx,
    'node:dns/promises.Resolver.prototype.resolveMx': proto(node_dnsp_Resolver).resolveMx,
    'node:dns.Resolver.prototype.resolveNaptr': proto(node_dns_Resolver).resolveNaptr,
    'node:dns/promises.Resolver.prototype.resolveNaptr': proto(node_dnsp_Resolver).resolveNaptr,
    'node:dns.Resolver.prototype.resolveNs': proto(node_dns_Resolver).resolveNs,
    'node:dns/promises.Resolver.prototype.resolveNs': proto(node_dnsp_Resolver).resolveNs,
    'node:dns.Resolver.prototype.resolvePtr': proto(node_dns_Resolver).resolvePtr,
    'node:dns/promises.Resolver.prototype.resolvePtr': proto(node_dnsp_Resolver).resolvePtr,
    'node:dns.Resolver.prototype.resolveSoa': proto(node_dns_Resolver).resolveSoa,
    'node:dns/promises.Resolver.prototype.resolveSoa': proto(node_dnsp_Resolver).resolveSoa,
    'node:dns.Resolver.prototype.resolveSrv': proto(node_dns_Resolver).resolveSrv,
    'node:dns/promises.Resolver.prototype.resolveSrv': proto(node_dnsp_Resolver).resolveSrv,
    'node:dns.Resolver.prototype.resolveTlsa': proto(node_dns_Resolver).resolveTlsa,
    'node:dns/promises.Resolver.prototype.resolveTlsa': proto(node_dnsp_Resolver).resolveTlsa,
    'node:dns.Resolver.prototype.resolveTxt': proto(node_dns_Resolver).resolveTxt,
    'node:dns/promises.Resolver.prototype.resolveTxt': proto(node_dnsp_Resolver).resolveTxt,
    'node:dns.Resolver.prototype.reverse': proto(node_dns_Resolver).reverse,
    'node:dns/promises.Resolver.prototype.reverse': proto(node_dnsp_Resolver).reverse,
  },
  bare: {
    'net.Socket.prototype.connect': bare_net_Socket.prototype.connect,
    'net.connect': bare_net_connect,
    'net.createConnection': bare_net_createConnection,
    'tls.connect': bare_tls_connect,
    'http.request': bare_http_request,
    'http.get': bare_http_get,
    'https.request': bare_https_request,
    'https.get': bare_https_get,
    'http2.connect': bare_http2_connect,
    'dgram.createSocket': bare_dgram_createSocket,
    'dns.lookup': bare_dns_lookup,
    'dns.lookupService': bare_dns_lookupService,
    'dns.resolve': bare_dns_resolve,
    'dns.resolve4': bare_dns_resolve4,
    'dns.resolve6': bare_dns_resolve6,
    'dns.resolveAny': bare_dns_resolveAny,
    'dns.resolveCaa': bare_dns_resolveCaa,
    'dns.resolveCname': bare_dns_resolveCname,
    'dns.resolveMx': bare_dns_resolveMx,
    'dns.resolveNaptr': bare_dns_resolveNaptr,
    'dns.resolveNs': bare_dns_resolveNs,
    'dns.resolvePtr': bare_dns_resolvePtr,
    'dns.resolveSoa': bare_dns_resolveSoa,
    'dns.resolveSrv': bare_dns_resolveSrv,
    'dns.resolveTlsa': bare_dns_resolveTlsa,
    'dns.resolveTxt': bare_dns_resolveTxt,
    'dns.reverse': bare_dns_reverse,
    'dns/promises.lookup': bare_dnsp_lookup,
    'dns/promises.lookupService': bare_dnsp_lookupService,
    'dns/promises.resolve': bare_dnsp_resolve,
    'dns/promises.resolve4': bare_dnsp_resolve4,
    'dns/promises.resolve6': bare_dnsp_resolve6,
    'dns/promises.resolveAny': bare_dnsp_resolveAny,
    'dns/promises.resolveCaa': bare_dnsp_resolveCaa,
    'dns/promises.resolveCname': bare_dnsp_resolveCname,
    'dns/promises.resolveMx': bare_dnsp_resolveMx,
    'dns/promises.resolveNaptr': bare_dnsp_resolveNaptr,
    'dns/promises.resolveNs': bare_dnsp_resolveNs,
    'dns/promises.resolvePtr': bare_dnsp_resolvePtr,
    'dns/promises.resolveSoa': bare_dnsp_resolveSoa,
    'dns/promises.resolveSrv': bare_dnsp_resolveSrv,
    'dns/promises.resolveTlsa': bare_dnsp_resolveTlsa,
    'dns/promises.resolveTxt': bare_dnsp_resolveTxt,
    'dns/promises.reverse': bare_dnsp_reverse,
    'dns.Resolver.prototype.resolve': proto(bare_dns_Resolver).resolve,
    'dns/promises.Resolver.prototype.resolve': proto(bare_dnsp_Resolver).resolve,
    'dns.Resolver.prototype.resolve4': proto(bare_dns_Resolver).resolve4,
    'dns/promises.Resolver.prototype.resolve4': proto(bare_dnsp_Resolver).resolve4,
    'dns.Resolver.prototype.resolve6': proto(bare_dns_Resolver).resolve6,
    'dns/promises.Resolver.prototype.resolve6': proto(bare_dnsp_Resolver).resolve6,
    'dns.Resolver.prototype.resolveAny': proto(bare_dns_Resolver).resolveAny,
    'dns/promises.Resolver.prototype.resolveAny': proto(bare_dnsp_Resolver).resolveAny,
    'dns.Resolver.prototype.resolveCaa': proto(bare_dns_Resolver).resolveCaa,
    'dns/promises.Resolver.prototype.resolveCaa': proto(bare_dnsp_Resolver).resolveCaa,
    'dns.Resolver.prototype.resolveCname': proto(bare_dns_Resolver).resolveCname,
    'dns/promises.Resolver.prototype.resolveCname': proto(bare_dnsp_Resolver).resolveCname,
    'dns.Resolver.prototype.resolveMx': proto(bare_dns_Resolver).resolveMx,
    'dns/promises.Resolver.prototype.resolveMx': proto(bare_dnsp_Resolver).resolveMx,
    'dns.Resolver.prototype.resolveNaptr': proto(bare_dns_Resolver).resolveNaptr,
    'dns/promises.Resolver.prototype.resolveNaptr': proto(bare_dnsp_Resolver).resolveNaptr,
    'dns.Resolver.prototype.resolveNs': proto(bare_dns_Resolver).resolveNs,
    'dns/promises.Resolver.prototype.resolveNs': proto(bare_dnsp_Resolver).resolveNs,
    'dns.Resolver.prototype.resolvePtr': proto(bare_dns_Resolver).resolvePtr,
    'dns/promises.Resolver.prototype.resolvePtr': proto(bare_dnsp_Resolver).resolvePtr,
    'dns.Resolver.prototype.resolveSoa': proto(bare_dns_Resolver).resolveSoa,
    'dns/promises.Resolver.prototype.resolveSoa': proto(bare_dnsp_Resolver).resolveSoa,
    'dns.Resolver.prototype.resolveSrv': proto(bare_dns_Resolver).resolveSrv,
    'dns/promises.Resolver.prototype.resolveSrv': proto(bare_dnsp_Resolver).resolveSrv,
    'dns.Resolver.prototype.resolveTlsa': proto(bare_dns_Resolver).resolveTlsa,
    'dns/promises.Resolver.prototype.resolveTlsa': proto(bare_dnsp_Resolver).resolveTlsa,
    'dns.Resolver.prototype.resolveTxt': proto(bare_dns_Resolver).resolveTxt,
    'dns/promises.Resolver.prototype.resolveTxt': proto(bare_dnsp_Resolver).resolveTxt,
    'dns.Resolver.prototype.reverse': proto(bare_dns_Resolver).reverse,
    'dns/promises.Resolver.prototype.reverse': proto(bare_dnsp_Resolver).reverse,
  },
  required: Object.fromEntries(
    (
      [
        ['net', ['connect', 'createConnection']],
        ['tls', ['connect']],
        ['http', ['request', 'get']],
        ['https', ['request', 'get']],
        ['http2', ['connect']],
        ['dgram', ['createSocket']],
        ['dns', ['lookup', 'lookupService', 'resolve', 'resolve4', 'resolve6', 'resolveAny', 'resolveCaa', 'resolveCname', 'resolveMx', 'resolveNaptr', 'resolveNs', 'resolvePtr', 'resolveSoa', 'resolveSrv', 'resolveTlsa', 'resolveTxt', 'reverse']],
        ['dns/promises', ['lookup', 'lookupService', 'resolve', 'resolve4', 'resolve6', 'resolveAny', 'resolveCaa', 'resolveCname', 'resolveMx', 'resolveNaptr', 'resolveNs', 'resolvePtr', 'resolveSoa', 'resolveSrv', 'resolveTlsa', 'resolveTxt', 'reverse']],
      ] as Array<[string, string[]]>
    ).flatMap(([mod, fns]) =>
      fns.flatMap((fn) => [
        [`require(node:${mod}).${fn}`, (load(`node:${mod}`) as Record<string, unknown>)[fn]],
        [`require(${mod}).${fn}`, (load(mod) as Record<string, unknown>)[fn]],
      ])
    )
  ),
  globals: {
    fetch: globalThis.fetch,
    XMLHttpRequest: (globalThis as unknown as Record<string, unknown>).XMLHttpRequest,
    WebSocket: (globalThis as unknown as Record<string, unknown>).WebSocket,
    EventSource: (globalThis as unknown as Record<string, unknown>).EventSource,
    sendBeacon: (globalThis.navigator as unknown as Record<string, unknown> | undefined)?.sendBeacon,
  },
  sameModule: Object.fromEntries(
    ['net', 'tls', 'http', 'https', 'http2', 'dgram', 'dns', 'dns/promises'].map((mod) => [mod, load(mod) === load(`node:${mod}`)])
  ),
};
seen.sameModule['dns.promises === dns/promises'] = (load('dns') as { promises: unknown }).promises === load('dns/promises');
seen.sameModule['named node:dns promises === dns/promises'] = node_dns_promises === load('dns/promises');
(globalThis as unknown as { __m18p2Order?: string[] }).__m18p2Order?.push(`probe:${seen.label}`);
