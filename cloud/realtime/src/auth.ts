import { createRemoteJWKSet, jwtVerify } from "jose";

export type AuthenticatedUser = { sub: string };

export class AuthConfigurationError extends Error {}

export async function verifyUserAccessToken(
  authorization: string | null,
): Promise<AuthenticatedUser> {
  const issuer = process.env.NOVA_OIDC_ISSUER?.trim() ?? "";
  const audience = process.env.NOVA_OIDC_AUDIENCE?.trim() ?? "";
  const jwksUrl = process.env.NOVA_OIDC_JWKS_URL?.trim() ?? "";

  if (!issuer || !audience || !jwksUrl) {
    throw new AuthConfigurationError("Realtime voice authentication is not configured.");
  }

  let issuerUrl: URL;
  let jwks: URL;
  try {
    issuerUrl = new URL(issuer);
    jwks = new URL(jwksUrl);
  } catch {
    throw new AuthConfigurationError("Realtime voice authentication is misconfigured.");
  }
  if (
    issuerUrl.protocol !== "https:" || jwks.protocol !== "https:" ||
    issuerUrl.username || issuerUrl.password || jwks.username || jwks.password
  ) {
    throw new AuthConfigurationError("OIDC issuer and JWKS must use HTTPS.");
  }

  const match = /^Bearer ([^\s]+)$/i.exec(authorization ?? "");
  if (!match || match[1].length > 16384) {
    throw new Error("Authentication required.");
  }

  const keySet = createRemoteJWKSet(jwks);
  const { payload } = await jwtVerify(match[1], keySet, {
    issuer,
    audience,
    algorithms: ["RS256"],
    requiredClaims: ["exp", "iat", "sub"],
    clockTolerance: 30,
  });

  if (typeof payload.sub !== "string" || !payload.sub || payload.sub.length > 255) {
    throw new Error("Authentication required.");
  }
  return { sub: payload.sub };
}
