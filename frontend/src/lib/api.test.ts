import { describe, expect, it } from "vitest";
import { http, HttpResponse, server } from "../test/msw-server";
import { ApiError, getSettings, getSummary, listHosts, sampleNow } from "./api";

describe("api client", () => {
  it("getSummary returns parsed JSON", async () => {
    server.use(
      http.get("/api/summary", () =>
        HttpResponse.json({
          last_sample_ts: 1700000000,
          counts: { BUSY: 1, OCCUPIED: 0, IDLE_R: 0, FREE: 4, UNREACH: 0, AUTHFAIL: 0, STALE: 0 },
          total: 5,
        }),
      ),
    );
    const s = await getSummary();
    expect(s.total).toBe(5);
    expect(s.counts.FREE).toBe(4);
  });

  it("listHosts builds query string", async () => {
    let received: URL | undefined;
    server.use(
      http.get("/api/hosts", ({ request }) => {
        received = new URL(request.url);
        return HttpResponse.json({ hosts: [], total: 0, limit: 200, offset: 0 });
      }),
    );
    await listHosts({ category: ["zhly"], state: ["BUSY", "FREE"], window: "7d" });
    expect(received?.searchParams.get("category")).toBe("zhly");
    expect(received?.searchParams.getAll("state")).toEqual(["BUSY", "FREE"]);
    expect(received?.searchParams.get("window")).toBe("7d");
  });

  it("listHosts forwards limit/offset", async () => {
    let received: URL | undefined;
    server.use(
      http.get("/api/hosts", ({ request }) => {
        received = new URL(request.url);
        return HttpResponse.json({ hosts: [], total: 50, limit: 50, offset: 100 });
      }),
    );
    const r = await listHosts({ limit: 50, offset: 100 });
    expect(received?.searchParams.get("limit")).toBe("50");
    expect(received?.searchParams.get("offset")).toBe("100");
    expect(r.total).toBe(50);
  });

  it("throws ApiError on 4xx with body", async () => {
    server.use(
      http.get("/api/settings", () =>
        HttpResponse.json({ error: "bad", trace_id: "deadbeef" }, { status: 422 }),
      ),
    );
    await expect(getSettings()).rejects.toBeInstanceOf(ApiError);
    try {
      await getSettings();
    } catch (e) {
      const err = e as ApiError;
      expect(err.status).toBe(422);
      expect((err.body as { error: string }).error).toBe("bad");
    }
  });

  it("sampleNow POSTs", async () => {
    let method = "";
    server.use(
      http.post("/api/hosts/1/sample-now", ({ request }) => {
        method = request.method;
        return HttpResponse.json({ ok: true, state: "FREE", ts: 1, error: null });
      }),
    );
    const r = await sampleNow(1);
    expect(method).toBe("POST");
    expect(r.state).toBe("FREE");
  });
});
