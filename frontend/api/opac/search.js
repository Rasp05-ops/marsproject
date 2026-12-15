// GET /api/opac/search?q=...: fetch MGCL OPAC search results from Mumbai (bom1, see vercel.json).
//
// The MGCL catalogue (opac.mgcl.iitr.ac.in) does not accept connections from Render, so the
// backend asks this function for the raw results page and parses it itself
// (backend/app/core/koha_parser.py). Only the backend may call it: it sends a short-lived
// token signed with the shared SESSION_SECRET. It only ever fetches the OPAC search page.
import { verifyToken } from "../_channeli.js";

const OPAC_SEARCH_URL = "http://opac.mgcl.iitr.ac.in/cgi-bin/koha/opac-search.pl";

export default async function handler(req, res) {
  const secret = (process.env.SESSION_SECRET || "").trim();
  const auth = req.headers?.authorization || "";
  const payload = secret && auth.startsWith("Bearer ") ? verifyToken(auth.slice(7), secret) : null;
  if (!payload || payload.purpose !== "opac-relay") {
    res.statusCode = 401;
    return res.end("Unauthorized");
  }

  const query = (new URL(req.url, "http://localhost").searchParams.get("q") || "").trim();
  if (!query || query.length > 200) {
    res.statusCode = 400;
    return res.end("Give a search query of 1 to 200 characters.");
  }

  let upstream;
  try {
    upstream = await fetch(`${OPAC_SEARCH_URL}?${new URLSearchParams({ q: query })}`, {
      headers: { "User-Agent": "CampusIQ/1.0 (public catalog search)", Accept: "text/html" },
      redirect: "follow",
      signal: AbortSignal.timeout(20000),
    });
  } catch (err) {
    console.error(`MGCL OPAC unreachable from Vercel: ${err?.name}: ${err?.message}`);
    res.statusCode = 502;
    return res.end("The MGCL catalogue could not be reached.");
  }

  const html = await upstream.text();
  res.statusCode = upstream.ok ? 200 : 502;
  res.setHeader("Content-Type", "text/html; charset=utf-8");
  res.setHeader("Cache-Control", "no-store");
  return res.end(html);
}
