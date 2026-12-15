// Channel i (Omniport OAuth2) login, run as Vercel Functions in Mumbai (bom1, see vercel.json).
//
// IITR's servers do not accept connections from Render's data centres, so the backend cannot
// swap the login code for a token. These functions do that one step from an Indian region,
// then hand the browser a CampusIQ session token signed with SESSION_SECRET. The Render
// backend checks that same signature (backend/app/auth.py), so nothing else changes there.
//
// No student data is stored: the profile lives only inside the signed, expiring token.
import crypto from "node:crypto";

export const STATE_COOKIE = "campusiq_oauth_state";
const STATE_TTL_SECONDS = 600;
const SESSION_ISSUER = "campusiq";

export function config(env = process.env) {
  const baseUrl = (env.CHANNELI_BASE_URL || "https://channeli.in").replace(/\/+$/, "");
  const roles = (env.AUTH_ALLOWED_ROLES ?? "Student").trim();
  const hours = Number(env.SESSION_TTL_HOURS || 12);
  return {
    clientId: (env.CHANNELI_CLIENT_ID || "").trim(),
    clientSecret: (env.CHANNELI_CLIENT_SECRET || "").trim(),
    redirectUri: (env.CHANNELI_REDIRECT_URI || "").trim(),
    sessionSecret: (env.SESSION_SECRET || "").trim(),
    baseUrl,
    allowedRoles: roles === "*" ? [] : roles.split(",").map((r) => r.trim().toLowerCase()).filter(Boolean),
    sessionSeconds: Math.round(Math.max(0.25, Number.isFinite(hours) ? hours : 12) * 3600),
  };
}

export function missingSettings(cfg) {
  return ["clientId", "clientSecret", "redirectUri", "sessionSecret"].filter((key) => !cfg[key]);
}

// ---------- HS256 tokens (the same format PyJWT reads on the backend) ----------

const b64url = (input) => Buffer.from(input).toString("base64url");

export function signToken(payload, secret) {
  const head = b64url(JSON.stringify({ alg: "HS256", typ: "JWT" }));
  const body = b64url(JSON.stringify(payload));
  const sig = crypto.createHmac("sha256", secret).update(`${head}.${body}`).digest("base64url");
  return `${head}.${body}.${sig}`;
}

export function verifyToken(token, secret) {
  const parts = String(token || "").split(".");
  if (parts.length !== 3) return null;
  const expected = crypto.createHmac("sha256", secret).update(`${parts[0]}.${parts[1]}`).digest();
  const given = Buffer.from(parts[2], "base64url");
  if (given.length !== expected.length || !crypto.timingSafeEqual(given, expected)) return null;
  try {
    const header = JSON.parse(Buffer.from(parts[0], "base64url").toString());
    const payload = JSON.parse(Buffer.from(parts[1], "base64url").toString());
    if (header.alg !== "HS256") return null;
    if (typeof payload.exp === "number" && payload.exp < Date.now() / 1000) return null;
    return payload;
  } catch {
    return null;
  }
}

export function makeState(nonce, secret, now = Math.floor(Date.now() / 1000)) {
  return signToken({ nonce, purpose: "channeli-state", iat: now, exp: now + STATE_TTL_SECONDS }, secret);
}

export function checkState(state, cookieNonce, secret) {
  const payload = verifyToken(state, secret);
  if (!payload || payload.purpose !== "channeli-state" || !cookieNonce) return false;
  const a = Buffer.from(String(payload.nonce));
  const b = Buffer.from(String(cookieNonce));
  return a.length === b.length && crypto.timingSafeEqual(a, b);
}

export function issueSession(profile, cfg, now = Math.floor(Date.now() / 1000)) {
  const exp = now + cfg.sessionSeconds;
  return { token: signToken({ profile, sub: profile.sub, iss: SESSION_ISSUER, iat: now, exp }, cfg.sessionSecret), exp };
}

// ---------- Channel i profile: keep only what CampusIQ shows ----------

function pick(data, ...paths) {
  for (const path of paths) {
    let value = data;
    for (const key of path.split(".")) {
      value = value && typeof value === "object" && !Array.isArray(value) ? value[key] : undefined;
    }
    if (value !== undefined && value !== null && value !== "" && !(Array.isArray(value) && !value.length)) return value;
  }
  return undefined;
}

function roleNames(person) {
  const names = [];
  for (const role of Array.isArray(person.roles) ? person.roles : []) {
    if (typeof role === "string") {
      names.push(role);
    } else if (role && typeof role === "object") {
      const status = String(role.activeStatus || role.active_status || "").toLowerCase();
      // Omniport marks past roles (for example alumni) as inactive; ignore those.
      if (status && !["isactive", "active", "is_active"].includes(status)) continue;
      const name = role.role || role.name;
      if (name) names.push(String(name));
    }
  }
  return names;
}

export function profileFromChanneli(data, baseUrl) {
  const person = data && typeof data.person === "object" && data.person && !Array.isArray(data.person) ? data.person : {};
  const profile = {
    sub: String(data?.userId ?? data?.user_id ?? data?.username ?? ""),
    username: pick(data, "username"),
    name: pick(person, "fullName", "full_name", "shortName", "short_name") || pick(data, "username"),
    short_name: pick(person, "shortName", "short_name"),
    picture: pick(person, "displayPicture", "display_picture"),
    roles: roleNames(person),
    enrolment_number: pick(data, "student.enrolmentNumber", "student.enrolment_number"),
    branch: pick(data, "student.branch.name"),
    degree: pick(data, "student.branch.degree.name"),
    department: pick(data, "student.branch.department.name"),
    current_year: pick(data, "student.currentYear", "student.current_year"),
    current_semester: pick(data, "student.currentSemester", "student.current_semester"),
    webmail: pick(data, "contactInformation.instituteWebmailAddress", "contact_information.institute_webmail_address"),
    bhawan: pick(data, "residentialInformation.residence.name", "residential_information.residence.name"),
  };
  if (typeof profile.picture === "string" && profile.picture.startsWith("/")) profile.picture = `${baseUrl}${profile.picture}`;
  if (profile.sub === "undefined") profile.sub = "";
  return Object.fromEntries(
    Object.entries(profile).filter(([, v]) => v !== undefined && v !== null && v !== "" && !(Array.isArray(v) && !v.length)),
  );
}

export class LoginError extends Error {}

export function checkAllowed(profile, cfg) {
  if (!profile.sub) throw new LoginError("Channel i did not return a user id.");
  if (cfg.allowedRoles.length) {
    const mine = (profile.roles || []).map((r) => r.toLowerCase());
    if (!mine.some((r) => cfg.allowedRoles.includes(r))) {
      throw new LoginError("CampusIQ is open to current IIT Roorkee students only.");
    }
  }
}

// ---------- Channel i API calls ----------

const HEADERS = { Accept: "application/json", "User-Agent": "CampusIQ/1.0 (+https://github.com/Rasp05-ops/marsproject)" };

async function channeli(cfg, path, step, init = {}) {
  let resp;
  try {
    resp = await fetch(`${cfg.baseUrl}${path}`, { ...init, headers: { ...HEADERS, ...init.headers }, signal: AbortSignal.timeout(20000) });
  } catch (err) {
    console.error(`Channel i ${step}: could not reach ${cfg.baseUrl} (${err?.name}: ${err?.message})`);
    throw new LoginError("The server could not reach Channel i. Try again in a minute.");
  }
  const text = await resp.text();
  let body = null;
  try {
    body = JSON.parse(text);
  } catch {
    console.error(`Channel i ${step}: HTTP ${resp.status}, non-JSON body: ${text.slice(0, 300)}`);
  }
  return { status: resp.status, body };
}

const form = (fields) => ({
  method: "POST",
  headers: { "Content-Type": "application/x-www-form-urlencoded" },
  body: new URLSearchParams(fields).toString(),
});

export async function exchangeCode(code, cfg) {
  const { status, body } = await channeli(cfg, "/open_auth/token/", "token exchange", form({
    client_id: cfg.clientId,
    client_secret: cfg.clientSecret,
    grant_type: "authorization_code",
    redirect_uri: cfg.redirectUri,
    code,
  }));
  const token = status === 200 && body && typeof body === "object" ? body.access_token : null;
  if (!token) {
    const error = body && typeof body === "object" ? body.error : undefined;
    console.error(`Channel i token exchange failed: HTTP ${status}, error=${error}`);
    if (error === "invalid_client") throw new LoginError("Channel i rejected the app's client ID or secret. Check the Vercel settings.");
    throw new LoginError("Channel i did not accept the login. Try again.");
  }
  return token;
}

export async function fetchUserData(accessToken, cfg) {
  const { status, body } = await channeli(cfg, "/open_auth/get_user_data/", "user data", {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
  if (status !== 200 || !body || typeof body !== "object" || Array.isArray(body)) {
    console.error(`Channel i user data request failed: HTTP ${status}`);
    throw new LoginError("Could not read your Channel i profile. Try again.");
  }
  return body;
}

export async function revokeToken(accessToken, cfg) {
  // CampusIQ reads the profile once, so it gives the Channel i token back straight away.
  try {
    await channeli(cfg, "/open_auth/revoke_token/", "token revocation", form({
      client_id: cfg.clientId,
      client_secret: cfg.clientSecret,
      token: accessToken,
      token_type_hint: "access_token",
    }));
  } catch {
    // The token expires on its own.
  }
}

// ---------- HTTP helpers ----------

export function readCookie(req, name) {
  const header = req.headers?.cookie || "";
  for (const part of header.split(";")) {
    const [key, ...rest] = part.trim().split("=");
    if (key === name) return decodeURIComponent(rest.join("="));
  }
  return undefined;
}

export function redirect(res, location, cookies = []) {
  res.statusCode = 302;
  res.setHeader("Location", location);
  res.setHeader("Cache-Control", "no-store");
  if (cookies.length) res.setHeader("Set-Cookie", cookies);
  res.end();
}

export function stateCookie(value, maxAge, secure) {
  return `${STATE_COOKIE}=${encodeURIComponent(value)}; Path=/api/auth/channeli; Max-Age=${maxAge}; HttpOnly; SameSite=Lax${secure ? "; Secure" : ""}`;
}

export function queryOf(req) {
  return new URL(req.url, "http://localhost").searchParams;
}
