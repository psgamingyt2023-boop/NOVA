import { gateway } from "@ai-sdk/gateway";
import { verifyUserAccessToken } from "../../../../src/auth.js";
import { handleRealtimeTokenRequest } from "../../../../src/token-handler.js";

type VercelRequest = {
  method?: string;
  headers: Record<string, string | string[] | undefined>;
};
type VercelResponse = {
  status(code: number): VercelResponse;
  setHeader(name: string, value: string): void;
  json(body: unknown): void;
};

export default async function handler(
  request: VercelRequest,
  response: VercelResponse,
): Promise<void> {
  const rawAuthorization = request.headers.authorization;
  const authorization = Array.isArray(rawAuthorization)
    ? rawAuthorization[0] ?? null
    : rawAuthorization ?? null;
  const webRequest = new Request(
    "https://nova.invalid/api/v1/realtime/token",
    { method: request.method ?? "GET", headers: authorization
      ? { authorization } : {} },
  );

  const result = await handleRealtimeTokenRequest(webRequest, {
    authenticate: verifyUserAccessToken,
    mintToken: async (options) => {
      const issued = await gateway.experimental_realtime.getToken(options);
      return { token: issued.token, url: issued.url };
    },
  });

  response.status(result.status);
  for (const [name, value] of result.headers.entries()) {
    response.setHeader(name, value);
  }
  response.json(await result.json());
}
