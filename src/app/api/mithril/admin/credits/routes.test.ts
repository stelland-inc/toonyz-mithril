import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockGetCurrentSession = vi.fn();
const mockFetch = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockGetCurrentSession() }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

import { GET as getGrants, POST as postGrant } from "./grants/route";
import { GET as getBalances } from "./balances/route";

const ADMIN = { userId: "a1", email: "a@b.c", role: "admin" };
const USER = { userId: "u2", email: "x@y.z", role: "user" };

const post = (body: unknown) =>
  new NextRequest("http://localhost/g", { method: "POST", body: JSON.stringify(body) });
const backendReturns = (data: unknown, ok = true, status = 200) =>
  mockFetch.mockResolvedValue({ ok, status, json: async () => data });

beforeEach(() => {
  mockGetCurrentSession.mockReset();
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
});

describe("admin credit proxies (#1053 S11)", () => {
  it("refuse a missing session and a non-admin before any backend call", async () => {
    mockGetCurrentSession.mockResolvedValue(null);
    expect((await getBalances()).status).toBe(401);
    mockGetCurrentSession.mockResolvedValue(USER);
    expect((await getBalances()).status).toBe(403);
    expect((await postGrant(post({ userId: "u2", amountUsd: 5 }))).status).toBe(403);
    expect((await getGrants(new NextRequest("http://localhost/g?userId=u2"))).status).toBe(403);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("POST maps the body to snake_case, sends the admin as X-User-Id, and allows a negative amount", async () => {
    mockGetCurrentSession.mockResolvedValue(ADMIN);
    backendReturns({ id: "g1", amount_usd: -2 });
    const response = await postGrant(post({ userId: "u2", amountUsd: -2, note: "fix" }));
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ grant: { id: "g1", amount_usd: -2 } });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toContain("/api/v1/credits/grants");
    expect(init.headers["X-User-Id"]).toBe("a1");
    expect(JSON.parse(init.body)).toEqual({ user_id: "u2", amount_usd: -2, note: "fix" });
  });

  it("POST rejects a missing user and a zero or non-numeric amount", async () => {
    mockGetCurrentSession.mockResolvedValue(ADMIN);
    expect((await postGrant(post({ amountUsd: 5 }))).status).toBe(400);
    expect((await postGrant(post({ userId: "u2", amountUsd: 0 }))).status).toBe(400);
    expect((await postGrant(post({ userId: "u2", amountUsd: "5" }))).status).toBe(400);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("passes a backend refusal through with its status", async () => {
    mockGetCurrentSession.mockResolvedValue(ADMIN);
    backendReturns({ detail: "Admin only" }, false, 403);
    const response = await postGrant(post({ userId: "u2", amountUsd: 5 }));
    expect(response.status).toBe(403);
    expect((await response.json()).error).toBe("Admin only");
  });

  it("GET grants requires userId and returns the list", async () => {
    mockGetCurrentSession.mockResolvedValue(ADMIN);
    expect((await getGrants(new NextRequest("http://localhost/g"))).status).toBe(400);
    backendReturns({ grants: [{ id: "g1" }] });
    const response = await getGrants(new NextRequest("http://localhost/g?userId=u2"));
    expect(await response.json()).toEqual({ grants: [{ id: "g1" }] });
    expect(mockFetch.mock.calls[0][0]).toContain("user_id=u2");
  });

  it("GET balances returns the list", async () => {
    mockGetCurrentSession.mockResolvedValue(ADMIN);
    backendReturns({ balances: [{ user_id: "u2", balance_usd: 3 }] });
    expect(await (await getBalances()).json()).toEqual({ balances: [{ user_id: "u2", balance_usd: 3 }] });
  });
});
