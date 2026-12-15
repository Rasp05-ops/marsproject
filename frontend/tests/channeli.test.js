// Tests for the Channel i login functions (api/auth/channeli). Run with: npm run test:api
import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";

import callback from "../api/auth/channeli/callback.js";
import login from "../api/auth/channeli/login.js";
import { profileFromChanneli, verifyToken } from "../api/_channeli.js";

const ENV = {
  CHANNELI_CLIENT_ID: "client-id",
  CHANNELI_CLIENT_SECRET: "client-secret",
  CHANNELI_REDIRECT_URI: "https://campusiq.example/api/auth/channeli/callback",
  SESSION_SECRET: "test-secret",
};

const USER = {
  userId: 4242,
  username: "21115001",
  person: { shortName: "Asha", fullName: "Asha Verma", roles: [{ role: "Student", activeStatus: "IsActive" }] },
  student: { enrolmentNumber: "21115001", currentYear: 3, branch: { name: "Mechanical Engineering" } },
  contactInformation: { instituteWebmailAddress: "asha@me.iitr.ac.in", primaryPhoneNumber: "999" },
  residentialInformation: { residence: { name: "Rajendra Bhawan" }, roomNumber: "B-101" },
};

let saved;
let calls;
let channeliUser;
const realFetch = globalThis.fetch;

beforeEach(() => {
  saved = { ...process.env };
  Object.assign(process.env, ENV);
  delete process.env.AUTH_ALLOWED_ROLES;
  calls = [];
  channeliUser = USER;
  globalThis.fetch = async (url, init = {}) => {
    calls.push({ url, init });
    const json = (status, body) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
    if (url.endsWith("/open_auth/token/")) {
      const form = new URLSearchParams(init.body);
      if (form.get("client_secret") !== "client-secret") return json(401, { error: "invalid_client" });
      return form.get("code") === "good" ? json(200, { access_token: "tok" }) : json(400, { error: "invalid_grant" });
    }
    if (url.endsWith("/open_auth/get_user_data/")) return json(200, channeliUser);
    if (url.endsWith("/open_auth/revoke_token/")) return json(200, {});
    throw new Error(`unexpected ${url}`);
  };
});

afterEach(() => {
  process.env = saved;
  globalThis.fetch = realFetch;
});

function fakeRes() {
  const headers = {};
  return {
    statusCode: 200,
    headers,
    setHeader(name, value) { headers[name.toLowerCase()] = value; },
    end() { this.ended = true; },
  };
}

async function runLogin() {
  const res = fakeRes();
  await login({ url: "/api/auth/channeli/login", headers: {} }, res);
  const location = new URL(res.headers.location);
  const cookie = res.headers["set-cookie"][0].split(";")[0];
  return { res, location, cookie };
}

async function runCallback(query, cookie) {
  const res = fakeRes();
  await callback({ url: `/api/auth/channeli/callback?${new URLSearchParams(query)}`, headers: { cookie } }, res);
  assert.equal(res.statusCode, 302);
  assert.ok(res.headers.location.startsWith("/#"));
  return new URLSearchParams(res.headers.location.slice(2));
}

test("login redirects to Channel i with the app's client id and a state", async () => {
  const { location, cookie } = await runLogin();
  assert.equal(`${location.origin}${location.pathname}`, "https://channeli.in/oauth/authorise/");
  assert.equal(location.searchParams.get("client_id"), "client-id");
  assert.equal(location.searchParams.get("redirect_uri"), ENV.CHANNELI_REDIRECT_URI);
  assert.ok(location.searchParams.get("state"));
  assert.ok(!location.href.includes("client-secret"));
  assert.match(cookie, /^campusiq_oauth_state=/);
});

test("callback signs the student in with only the fields CampusIQ shows", async () => {
  const { location, cookie } = await runLogin();
  const result = await runCallback({ code: "good", state: location.searchParams.get("state") }, cookie);
  const payload = verifyToken(result.get("session"), "test-secret");
  assert.equal(payload.iss, "campusiq");
  assert.equal(payload.sub, "4242");
  assert.equal(payload.profile.name, "Asha Verma");
  assert.equal(payload.profile.bhawan, "Rajendra Bhawan");
  assert.ok(!JSON.stringify(payload).includes("999"));
  assert.ok(!JSON.stringify(payload).includes("B-101"));
  assert.ok(calls.some((c) => c.url.endsWith("/open_auth/revoke_token/")), "Channel i token is revoked");
  const tokenCall = calls.find((c) => c.url.endsWith("/open_auth/token/"));
  assert.equal(tokenCall.init.headers["Content-Type"], "application/x-www-form-urlencoded");
});

test("a forged state or missing cookie is rejected", async () => {
  const { location } = await runLogin();
  const noCookie = await runCallback({ code: "good", state: location.searchParams.get("state") }, "");
  assert.ok(noCookie.get("auth_error") && !noCookie.get("session"));
  const { cookie } = await runLogin();
  const forged = await runCallback({ code: "good", state: "forged" }, cookie);
  assert.ok(forged.get("auth_error") && !forged.get("session"));
});

test("non-students are turned away", async () => {
  channeliUser = { userId: 7, person: { fullName: "Prof X", roles: [{ role: "FacultyMember", activeStatus: "IsActive" }] } };
  const { location, cookie } = await runLogin();
  const result = await runCallback({ code: "good", state: location.searchParams.get("state") }, cookie);
  assert.match(result.get("auth_error"), /students only/);
});

test("Channel i being unreachable gives a message, not a crash", async () => {
  const { location, cookie } = await runLogin();
  globalThis.fetch = async () => { throw new TypeError("fetch failed"); };
  const result = await runCallback({ code: "good", state: location.searchParams.get("state") }, cookie);
  assert.match(result.get("auth_error"), /could not reach Channel i/);
});

test("a wrong client secret is reported", async () => {
  process.env.CHANNELI_CLIENT_SECRET = "wrong";
  const { location, cookie } = await runLogin();
  const result = await runCallback({ code: "good", state: location.searchParams.get("state") }, cookie);
  assert.match(result.get("auth_error"), /client ID or secret/);
});

test("missing settings send the student back with a message", async () => {
  delete process.env.SESSION_SECRET;
  const res = fakeRes();
  await login({ url: "/api/auth/channeli/login", headers: {} }, res);
  assert.ok(res.headers.location.startsWith("/#auth_error="));
});

test("relative display pictures become absolute", () => {
  const profile = profileFromChanneli({ userId: 1, person: { displayPicture: "/media/a.jpg" } }, "https://channeli.in");
  assert.equal(profile.picture, "https://channeli.in/media/a.jpg");
});

// ---------- MGCL OPAC relay ----------

import { signToken } from "../api/_channeli.js";
import opacSearch from "../api/opac/search.js";

function relayToken(secret = "test-secret", purpose = "opac-relay") {
  const now = Math.floor(Date.now() / 1000);
  return signToken({ purpose, iat: now, exp: now + 60 }, secret);
}

async function runOpac(query, authorization) {
  const res = fakeRes();
  res.body = "";
  res.end = function end(chunk) { this.body = chunk || ""; this.ended = true; };
  await opacSearch({ url: `/api/opac/search?${new URLSearchParams({ q: query })}`, headers: authorization ? { authorization } : {} }, res);
  return res;
}

test("OPAC relay fetches the search page for the backend", async () => {
  globalThis.fetch = async (url) => {
    calls.push({ url });
    return new Response("<html>results</html>", { status: 200 });
  };
  const res = await runOpac("thermodynamics", `Bearer ${relayToken()}`);
  assert.equal(res.statusCode, 200);
  assert.equal(res.body, "<html>results</html>");
  assert.equal(calls[0].url, "http://opac.mgcl.iitr.ac.in/cgi-bin/koha/opac-search.pl?q=thermodynamics");
});

test("OPAC relay refuses callers without the backend's token", async () => {
  assert.equal((await runOpac("x")).statusCode, 401);
  assert.equal((await runOpac("x", `Bearer ${relayToken("wrong")}`)).statusCode, 401);
  // A student's session token is not a relay token.
  assert.equal((await runOpac("x", `Bearer ${relayToken("test-secret", "session")}`)).statusCode, 401);
  assert.equal(calls.length, 0);
});

test("OPAC relay reports an unreachable catalogue", async () => {
  globalThis.fetch = async () => { throw new TypeError("fetch failed"); };
  assert.equal((await runOpac("x", `Bearer ${relayToken()}`)).statusCode, 502);
});
