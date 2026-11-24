import { gateway } from "@ai-sdk/gateway";
import { verifyUserAccessToken } from "../../../../src/auth.js";
import { handleRealtimeTokenRequest } from "../../../../src/token-handler.js";

export async function POST(request: Request): Promise<Response> {
  return handleRealtimeTokenRequest(request, {
    authenticate: verifyUserAccessToken,
    mintToken: async (options) => {
      const result = await gateway.experimental_realtime.getToken(options);
      return { token: result.token, url: result.url };
    },
  });
}
