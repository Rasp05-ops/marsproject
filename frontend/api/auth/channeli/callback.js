// GET /api/auth/channeli/callback: Channel i sends the student back here with a code.
// Swap it for the profile, keep only what CampusIQ shows, and hand the browser a session.
import {
  LoginError,
  STATE_COOKIE,
  checkAllowed,
  checkState,
  config,
  exchangeCode,
  fetchUserData,
  issueSession,
  missingSettings,
  profileFromChanneli,
  queryOf,
  readCookie,
  redirect,
  revokeToken,
  stateCookie,
} from "../../_channeli.js";

export default async function handler(req, res) {
  const cfg = config();
  const clearState = stateCookie("", 0, cfg.redirectUri.startsWith("https://"));
  // The fragment (#...) is never sent to a server, so the token stays out of access logs.
  const back = (fields) => redirect(res, `/#${new URLSearchParams(fields)}`, [clearState]);

  if (missingSettings(cfg).length) return back({ auth_error: "Sign-in is not set up yet. Try again later." });
  const params = queryOf(req);
  const code = params.get("code");
  if (params.get("error") || !code) return back({ auth_error: "Channel i login was cancelled." });

  try {
    if (!checkState(params.get("state"), readCookie(req, STATE_COOKIE), cfg.sessionSecret)) {
      throw new LoginError("Login expired or was started elsewhere. Try again.");
    }
    const accessToken = await exchangeCode(code, cfg);
    let profile;
    try {
      profile = profileFromChanneli(await fetchUserData(accessToken, cfg), cfg.baseUrl);
    } finally {
      await revokeToken(accessToken, cfg);
    }
    checkAllowed(profile, cfg);
    const { token, exp } = issueSession(profile, cfg);
    return back({ session: token, expires: String(exp) });
  } catch (err) {
    if (err instanceof LoginError) return back({ auth_error: err.message });
    console.error("Channel i login failed unexpectedly", err);
    return back({ auth_error: "Sign-in failed on the server. Try again, and tell the CampusIQ team if it keeps happening." });
  }
}
