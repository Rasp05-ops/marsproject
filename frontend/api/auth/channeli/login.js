// GET /api/auth/channeli/login: send the student to Channel i's consent screen.
import crypto from "node:crypto";
import { config, makeState, missingSettings, redirect, stateCookie } from "../../_channeli.js";

export default function handler(req, res) {
  const cfg = config();
  const missing = missingSettings(cfg);
  if (missing.length) {
    console.error(`Channel i login is not configured on Vercel; missing: ${missing.join(", ")}`);
    return redirect(res, `/#${new URLSearchParams({ auth_error: "Sign-in is not set up yet. Try again later." })}`);
  }
  const nonce = crypto.randomBytes(24).toString("base64url");
  const query = new URLSearchParams({
    client_id: cfg.clientId,
    response_type: "code",
    redirect_uri: cfg.redirectUri,
    state: makeState(nonce, cfg.sessionSecret),
  });
  return redirect(res, `${cfg.baseUrl}/oauth/authorise/?${query}`, [
    stateCookie(nonce, 600, cfg.redirectUri.startsWith("https://")),
  ]);
}
