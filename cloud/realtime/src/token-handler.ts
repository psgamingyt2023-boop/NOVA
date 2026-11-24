import type { AuthenticatedUser } from "./auth.js";

export const REALTIME_MODEL = "openai/gpt-realtime-2";
export const CLIENT_TOKEN_LIFETIME_SECONDS = 600;

export type TokenResult = { token: string; url: string };

export async function handleRealtimeTokenRequest(
  request: Request,
  dependencies: {
    authenticate: (authorization: string | null) => Promise<AuthenticatedUser>;
    mintToken: (options: {
      model: string;
      expiresAfterSeconds: number;
    }) => Promise<TokenResult>;
  },
): Promise<Response> {
  const headers = {
    "Cache-Control": "no-store, private",
    "Pragma": "no-cache",
    "X-Content-Type-Options": "nosniff",
  };

  if (request.method !== "POST") {
    return Response.json({ error: "Method not allowed." }, {
      status: 405, headers: { ...headers, Allow: "POST" },
    });
  }

  try {
    await dependencies.authenticate(request.headers.get("authorization"));
  } catch (error) {
    const status = error instanceof Error &&
      error.name === "AuthConfigurationError" ? 503 : 401;
    return Response.json(
      { error: status === 503
        ? "Realtime voice authentication is not configured."
        : "Authentication required." },
      { status, headers },
    );
  }

  try {
    const issued = await dependencies.mintToken({
      model: REALTIME_MODEL,
      expiresAfterSeconds: CLIENT_TOKEN_LIFETIME_SECONDS,
    });
    let websocketUrl: URL;
    try {
      websocketUrl = new URL(issued.url);
    } catch {
      throw new Error("Invalid realtime token response.");
    }
    if (
      typeof issued.token !== "string" || !issued.token ||
      websocketUrl.protocol !== "wss:" ||
      websocketUrl.hostname !== "ai-gateway.vercel.sh" ||
      websocketUrl.username || websocketUrl.password
    ) {
      throw new Error("Invalid realtime token response.");
    }
    return Response.json({
      token: issued.token,
      url: websocketUrl.toString(),
      model: REALTIME_MODEL,
      expires_in: CLIENT_TOKEN_LIFETIME_SECONDS,
    }, { status: 200, headers });
  } catch {
    return Response.json(
      { error: "Realtime voice is temporarily unavailable." },
      { status: 503, headers },
    );
  }
}
