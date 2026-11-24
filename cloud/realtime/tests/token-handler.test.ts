import { describe, expect, it, vi } from "vitest";
import {
  CLIENT_TOKEN_LIFETIME_SECONDS,
  REALTIME_MODEL,
  handleRealtimeTokenRequest,
} from "../src/token-handler.js";

const auth = vi.fn(async (_header: string | null) => ({ sub: "test-user" }));
const mint = vi.fn(async (_options: {
  model: string; expiresAfterSeconds: number;
}) => ({ token: "short-lived-secret", url: "wss://gateway.example/session" }));

function request(method = "POST", authorization = "Bearer valid-test-token") {
  return new Request("https://nova.example/api/v1/realtime/token", {
    method,
    headers: authorization ? { authorization } : {},
  });
}

describe("NOVA realtime token handler", () => {
  it("requires a verified user before minting a client token", async () => {
    auth.mockRejectedValueOnce(new Error("no auth"));
    const response = await handleRealtimeTokenRequest(request(), {
      authenticate: auth, mintToken: mint,
    });
    expect(response.status).toBe(401);
    expect(mint).not.toHaveBeenCalled();
  });

  it("mints a short-lived token for one fixed model", async () => {
    const response = await handleRealtimeTokenRequest(request(), {
      authenticate: auth, mintToken: mint,
    });
    const body = await response.json();
    expect(response.status).toBe(200);
    expect(body.model).toBe(REALTIME_MODEL);
    expect(body.expires_in).toBe(CLIENT_TOKEN_LIFETIME_SECONDS);
    expect(body.user_id).toBe("test-user");
    expect(mint).toHaveBeenLastCalledWith({
      model: REALTIME_MODEL,
      expiresAfterSeconds: CLIENT_TOKEN_LIFETIME_SECONDS,
    });
    expect(response.headers.get("cache-control")).toContain("no-store");
  });

  it("rejects non-POST methods", async () => {
    const response = await handleRealtimeTokenRequest(request("GET"), {
      authenticate: auth, mintToken: mint,
    });
    expect(response.status).toBe(405);
  });

  it("does not leak gateway errors", async () => {
    mint.mockRejectedValueOnce(new Error("sensitive gateway credential detail"));
    const response = await handleRealtimeTokenRequest(request(), {
      authenticate: auth, mintToken: mint,
    });
    expect(response.status).toBe(503);
    expect(await response.text()).not.toContain("sensitive gateway");
  });

  it("rejects insecure websocket destinations", async () => {
    mint.mockResolvedValueOnce({ token: "secret", url: "http://not-secure.example" });
    const response = await handleRealtimeTokenRequest(request(), {
      authenticate: auth, mintToken: mint,
    });
    expect(response.status).toBe(503);
  });
});
