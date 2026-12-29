import { useEffect, useMemo, useRef, useState } from "react";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";
const MGCL_OPAC_SEARCH = "http://opac.mgcl.iitr.ac.in/cgi-bin/koha/opac-search.pl";
const SESSION_KEY = "campusiq_session";
const SIGNED_OUT_EVENT = "campusiq:signed-out";

// The signed-in student's session token, kept only in this browser.
function readStoredSession() {
  try {
    const saved = JSON.parse(localStorage.getItem(SESSION_KEY) || "null");
    if (saved?.token && (!saved.expires || saved.expires * 1000 > Date.now())) return saved;
  } catch {
    // Unreadable value: fall through and clear it.
  }
  localStorage.removeItem(SESSION_KEY);
  return null;
}

// Channel i login comes back to the site as #session=...&expires=... or #auth_error=...
// Read it once, store the session, and clear it from the address bar.
function takeLoginResult() {
  const params = new URLSearchParams(window.location.hash.slice(1));
  if (!params.has("session") && !params.has("auth_error")) return "";
  window.history.replaceState(null, "", window.location.pathname + window.location.search);
  const token = params.get("session");
  if (token) {
    localStorage.setItem(SESSION_KEY, JSON.stringify({ token, expires: Number(params.get("expires")) || 0 }));
    return "";
  }
  return params.get("auth_error") || "Sign-in did not complete. Try again.";
}

const LOGIN_ERROR = takeLoginResult();

const NAV_ITEMS = [
  { id: "home", icon: "ti-home", label: "Home" },
  { id: "library", icon: "ti-books", label: "Library" },
  { id: "cafeteria", icon: "ti-tools-kitchen-2", label: "Cafeteria" },
  { id: "events", icon: "ti-calendar-event", label: "Events" },
  { id: "academics", icon: "ti-school", label: "Academics" },
  { id: "notices", icon: "ti-bell", label: "Notices" },
];

const PAGE_COPY = {
  library: { title: "Library", lead: "Search the live MGCL catalogue by title or author." },
  cafeteria: { title: "Cafeteria", lead: "Meals and timings for the day." },
  events: { title: "Campus events", lead: "Institute dates from the published academic calendar." },
  academics: { title: "Academics", lead: "Semester dates, exam windows and holidays for every student." },
  notices: { title: "Notices", lead: "The latest institute notifications." },
};

const toolLabels = {
  "library.search_books": "Library",
  "library.stats": "Library stats",
  "cafeteria.get_menu": "Menu",
  "cafeteria.all_menus": "Menu",
  "events.list_events": "Events",
  "events.list_upcoming_events": "Events",
  "academics.summary": "Personal record (not connected)",
  "academics.calendar": "Academic calendar",
  "academics.low_attendance": "Personal record (not connected)",
  "notices.list_notices": "Notices",
  "handbook.search_documents": "Official documents",
  "handbook.list_documents": "Official documents",
};

const SUGGESTED_QUESTIONS = ["Today's menu?", "Attendance policy?", "Events this week", "Library timings?"];
const HISTORY_TURNS = 8;

function timeGreeting(date = new Date()) {
  const hour = date.getHours();
  if (hour < 12) return "Good morning";
  if (hour < 17) return "Good afternoon";
  return "Good evening";
}

// One line under each assistant reply: how it was answered and what it cost.
function formatTrace(trace) {
  if (!trace) return "";
  const parts = [];
  const routing = { llm: "LLM", keyword: "keyword fallback", "keyword+history": "keyword fallback (used history)", canned: "canned" }[trace.routing] || trace.routing;
  if (routing) parts.push(routing);
  if (typeof trace.total_ms === "number") parts.push(trace.total_ms >= 1000 ? `${(trace.total_ms / 1000).toFixed(1)} s` : `${Math.round(trace.total_ms)} ms`);
  const tools = trace.tools?.length || 0;
  if (tools) parts.push(`${tools} tool call${tools === 1 ? "" : "s"}`);
  const tokens = (trace.tokens?.input || 0) + (trace.tokens?.output || 0);
  if (tokens) parts.push(`${tokens} tokens`);
  const check = { passed: "checked against sources", revised: "corrected after a source check", flagged: "parts not confirmed by sources" }[trace.check?.status];
  if (check) parts.push(check);
  return parts.join(" · ");
}

// Unique documents behind a reply, for the citation links.
function documentCitations(results) {
  const hits = results?.["handbook.search_documents"];
  if (!Array.isArray(hits)) return [];
  const seen = new Map();
  hits.forEach((hit) => {
    const key = `${hit.title}|${hit.page ?? ""}`;
    if (!seen.has(key)) seen.set(key, hit);
  });
  return [...seen.values()].slice(0, 3);
}

function formatSources(tools = []) {
  const labels = [...new Set(tools.map((tool) => toolLabels[tool] || tool))];
  return labels.join(" + ");
}

async function fetchJSON(path, options = {}) {
  const session = readStoredSession();
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(session ? { Authorization: `Bearer ${session.token}` } : {}),
      ...options.headers,
    },
  });
  if (response.status === 401 && session) {
    localStorage.removeItem(SESSION_KEY);
    window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || `Request failed: ${response.status}`);
  }
  return data;
}

function formatDate(value, fallback = "") {
  if (!value) return fallback;
  const date = new Date(`${value}T00:00:00`);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

function dateParts(value) {
  const [month = "", day = ""] = formatDate(value).split(" ");
  return { month, day };
}

function formatExamWindow(exam) {
  const endDate = exam.time?.startsWith("through ") ? formatDate(exam.time.slice("through ".length)) : "";
  return endDate ? `${formatDate(exam.date)} – ${endDate}` : `${formatDate(exam.date)} at ${exam.time}`;
}

function localISODate(date = new Date()) {
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

function formatFullDate(value) {
  const date = value ? new Date(`${value}T00:00:00`) : new Date();
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric", year: "numeric" });
}

function Icon({ name, className = "" }) {
  return <i className={`ti ${name} ${className}`} aria-hidden="true" />;
}

function Card({ className = "", children, ...rest }) {
  return <div className={`card ${className}`} {...rest}>{children}</div>;
}

function CardTitle({ children, action }) {
  return (
    <div className="card-title">
      <span>{children}</span>
      {action}
    </div>
  );
}

function MockTag({ children = "Mock data" }) {
  return <span className="tag tag-mock">{children}</span>;
}

function Empty({ children }) {
  return <p className="empty">{children}</p>;
}

function tidyCase(text = "") {
  // Some IITR Google accounts store names in capitals ("ASHA VERMA"); show them as "Asha Verma".
  return text === text.toUpperCase()
    ? text.toLowerCase().replace(/(^|[\s'-])\p{L}/gu, (m) => m.toUpperCase())
    : text;
}

function firstName(user) {
  const name = (user?.short_name || user?.name || "").trim();
  return tidyCase(name.split(/\s+/)[0] || "");
}

function initials(name = "") {
  return name.split(" ").filter(Boolean).slice(0, 2).map((part) => part[0].toUpperCase()).join("") || "?";
}

function Avatar({ user, size = "" }) {
  const [broken, setBroken] = useState(false);
  if (user?.picture && !broken) {
    return <img className={`avatar ${size}`} src={user.picture} alt="" onError={() => setBroken(true)} />;
  }
  return <span className={`avatar ${size}`} aria-hidden="true">{initials(user?.name)}</span>;
}

const PROFILE_FIELDS = [
  ["enrolment_number", "Enrolment number"],
  ["branch", "Branch"],
  ["degree", "Degree"],
  ["department", "Department"],
  ["current_year", "Year"],
  ["current_semester", "Semester"],
  ["bhawan", "Bhawan"],
  ["webmail", "Institute webmail"],
];

function ProfileCard({ user, onSignOut }) {
  const fields = PROFILE_FIELDS.filter(([key]) => user[key] !== undefined && user[key] !== "");
  return (
    <Card className="profile-card">
      <div className="profile-head">
        <Avatar user={user} size="avatar-lg" />
        <div>
          <p className="eyebrow">{user.provider === "google" ? "Your account · Google" : "Your details · from Channel i"}</p>
          <h3>{tidyCase(user.name)}</h3>
          <small className="muted">Shown only to you. CampusIQ keeps no copy after you sign out.</small>
        </div>
      </div>
      {fields.length > 0 ? (
        <div className="kv-grid">
          {fields.map(([key, label]) => (
            <div key={key}><small>{label}</small><strong>{String(user[key])}</strong></div>
          ))}
        </div>
      ) : (
        <Empty>Channel i did not share any academic details for your account.</Empty>
      )}
      {onSignOut && (
        <div>
          <button className="btn btn-outline btn-sm" onClick={onSignOut}>
            <Icon name="ti-logout" /> Sign out
          </button>
        </div>
      )}
    </Card>
  );
}

function Splash({ children }) {
  return (
    <div className="backdrop">
      <div className="signin">
        <div className="signin-card compact">
          <span className="brand-mark"><Icon name="ti-cpu" /></span>
          <p className="lead">{children}</p>
        </div>
      </div>
    </div>
  );
}

// The backend says where logins start: in production, the Vercel functions on this site
// (frontend/api/auth/channeli), because only they can reach Channel i from India.
function loginHref(loginUrl) {
  if (!loginUrl) return `${API_BASE}/api/auth/channeli/login`;
  return /^https?:\/\//.test(loginUrl) ? loginUrl : `${API_BASE}${loginUrl}`;
}

const GOOGLE_SCRIPT_URL = "https://accounts.google.com/gsi/client";
let googleScript;

function loadGoogleScript() {
  if (window.google?.accounts?.id) return Promise.resolve();
  if (!googleScript) {
    googleScript = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = GOOGLE_SCRIPT_URL;
      script.async = true;
      script.onload = () => resolve();
      script.onerror = () => {
        googleScript = undefined;
        reject(new Error("Google sign-in could not load"));
      };
      document.head.appendChild(script);
    });
  }
  return googleScript;
}

// Google's own "Sign in with Google" button. It hands back an ID token, which the
// backend checks (signature, audience, IITR address) before it issues a session.
function GoogleButton({ clientId, onCredential, onError }) {
  const slot = useRef(null);
  const callbacks = useRef({ onCredential, onError });
  callbacks.current = { onCredential, onError };

  useEffect(() => {
    let alive = true;
    loadGoogleScript()
      .then(() => {
        if (!alive || !slot.current) return;
        window.google.accounts.id.initialize({
          client_id: clientId,
          callback: (response) => callbacks.current.onCredential(response.credential),
          ux_mode: "popup",
          auto_select: false,
          cancel_on_tap_outside: true,
        });
        window.google.accounts.id.renderButton(slot.current, {
          type: "standard",
          theme: "filled_black",
          size: "large",
          shape: "pill",
          text: "signin_with",
          logo_alignment: "left",
          width: Math.min(320, slot.current.offsetWidth || 320),
        });
      })
      .catch(() => alive && callbacks.current.onError("Google sign-in could not load. Check your connection and refresh."));
    return () => {
      alive = false;
    };
  }, [clientId]);

  return <div ref={slot} className="google-button" />;
}

function SignIn({ error, config, busy, onGoogleCredential, onError }) {
  const domains = (config.allowed_domains || []).map((domain) => `@${domain}`).join(" or ") || "IITR";
  return (
    <div className="backdrop">
      <main className="signin">
        <div className="signin-card">
          <div className="signin-brand">
            <span className="brand-mark"><Icon name="ti-cpu" /></span>
            <span className="brand-text">
              <strong>CampusIQ</strong>
              <small>IIT Roorkee</small>
            </span>
          </div>
          <h1>
            <span className="gradient-text">Your campus,</span><br />
            in one place.
          </h1>
          <p className="lead">
            {config.google_client_id
              ? `Sign in with your IIT Roorkee Google account (${domains}) for library search, mess menus, institute dates, official notices and an AI assistant.`
              : "Sign in with your Channel i account for library search, mess menus, institute dates, official notices, an AI assistant and your own student details."}
          </p>
          {error && (
            <div className="banner banner-bad" role="alert">
              <Icon name="ti-alert-circle" /> {error}
            </div>
          )}
          {config.google_client_id && (
            <div className="signin-actions" aria-busy={busy}>
              <GoogleButton clientId={config.google_client_id} onCredential={onGoogleCredential} onError={onError} />
              {busy && <span className="muted small">Signing you in…</span>}
            </div>
          )}
          {config.login_url && (
            <a className={`btn ${config.google_client_id ? "btn-outline" : "btn-primary"}`} href={loginHref(config.login_url)}>
              <span className="btn-icon"><Icon name="ti-arrow-right" /></span>
              Sign in with Channel i
            </a>
          )}
          <ul className="hero-points">
            <li>{config.google_client_id ? "IITR email accounts only" : "For IITR students"}</li>
            <li>Your details are shown only to you</li>
            <li>No student database</li>
          </ul>
        </div>
      </main>
    </div>
  );
}

function DateBadge({ value }) {
  const { month, day } = dateParts(value);
  return (
    <div className="date-badge">
      <strong>{day}</strong>
      <span>{month}</span>
    </div>
  );
}

export default function App() {
  const [authConfig, setAuthConfig] = useState(null);
  const [session, setSession] = useState(() => readStoredSession());
  const [user, setUser] = useState(null);
  const [authError, setAuthError] = useState(LOGIN_ERROR);

  useEffect(() => {
    let alive = true;
    fetchJSON("/api/auth/config")
      .then((data) => alive && setAuthConfig(data))
      // If the backend cannot be reached, show the app; its own banner explains the outage.
      .catch(() => alive && setAuthConfig({ enabled: false }));
    function onSignedOut() {
      setSession(null);
      setUser(null);
      setAuthError("Your session has ended. Sign in again.");
    }
    window.addEventListener(SIGNED_OUT_EVENT, onSignedOut);
    return () => {
      alive = false;
      window.removeEventListener(SIGNED_OUT_EVENT, onSignedOut);
    };
  }, []);

  useEffect(() => {
    if (!authConfig?.enabled || !session) return undefined;
    let alive = true;
    fetchJSON("/api/auth/me")
      .then((data) => alive && setUser(data))
      .catch(() => alive && setUser(null));
    return () => {
      alive = false;
    };
  }, [authConfig, session]);

  const [signingIn, setSigningIn] = useState(false);

  async function signInWithGoogle(credential) {
    setAuthError("");
    setSigningIn(true);
    try {
      const data = await fetchJSON("/api/auth/google", { method: "POST", body: JSON.stringify({ credential }) });
      const saved = { token: data.session, expires: data.expires };
      localStorage.setItem(SESSION_KEY, JSON.stringify(saved));
      setUser(data.user);
      setSession(saved);
    } catch (err) {
      setAuthError(err.message);
    } finally {
      setSigningIn(false);
    }
  }

  function signOut() {
    window.google?.accounts?.id?.disableAutoSelect();
    fetchJSON("/api/auth/logout", { method: "POST" }).catch(() => {});
    localStorage.removeItem(SESSION_KEY);
    setSession(null);
    setUser(null);
    setAuthError("");
  }

  const ready = Boolean(authConfig) && (!authConfig.enabled || Boolean(session));
  if (!authConfig) return <Splash>Connecting to CampusIQ… The server can take up to a minute to wake up.</Splash>;
  if (!ready) {
    return (
      <SignIn error={authError} config={authConfig} busy={signingIn}
        onGoogleCredential={signInWithGoogle} onError={setAuthError} />
    );
  }
  return <Dashboard user={user} onSignOut={authConfig.enabled ? signOut : null} />;
}

function Dashboard({ user, onSignOut }) {
  const [active, setActive] = useState("home");
  const [aiOpen, setAiOpen] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const [provider, setProvider] = useState(localStorage.getItem("llm_provider") || "");
  const [llmStatus, setLlmStatus] = useState({ mode: "unknown", provider: "none" });
  const [messages, setMessages] = useState([
    { role: "ai", text: "Hi! I can search the MGCL catalogue, answer questions from official IIT Roorkee documents with citations, check institute dates and find official notices. Anything built on sample data is labeled MOCK DATA." },
  ]);
  const [input, setInput] = useState("");
  const [typing, setTyping] = useState(false);
  const [menuTab, setMenuTab] = useState("lunch");
  const [libSearch, setLibSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [sourceErrors, setSourceErrors] = useState([]);
  const [libraryLoading, setLibraryLoading] = useState(false);
  const [libraryError, setLibraryError] = useState("");
  const [dashboard, setDashboard] = useState(null);
  const [books, setBooks] = useState([]);
  const [menus, setMenus] = useState({});
  const [timings, setTimings] = useState({});
  const [menuStatus, setMenuStatus] = useState({ status: "unavailable", message: "" });
  const [events, setEvents] = useState([]);
  const [academics, setAcademics] = useState({ exams: [] });
  const [notices, setNotices] = useState([]);
  const [assistantMetrics, setAssistantMetrics] = useState(null);
  const chatEnd = useRef(null);
  const chatInput = useRef(null);

  async function loadCampusData() {
    setError("");
    const sources = [
      ["dashboard", "/api/dashboard"],
      ["cafeteria", "/api/cafeteria/menu"],
      ["events", "/api/events"],
      ["academics", "/api/academics"],
      ["notices", "/api/notices"],
    ];
    const responses = await Promise.allSettled(sources.map(([, path]) => fetchJSON(path)));
    const failures = [];
    responses.forEach((result, index) => {
      const source = sources[index][0];
      if (result.status === "rejected") {
        failures.push(`${source}: ${result.reason.message}`);
        return;
      }
      const data = result.value;
      if (source === "dashboard") setDashboard(data);
      if (source === "cafeteria") {
        setMenus(data.menus || {});
        setTimings(data.timings || {});
        setMenuStatus(data);
      }
      if (source === "events") setEvents(data);
      if (source === "academics") setAcademics(data);
      if (source === "notices") setNotices(data);
    });
    setSourceErrors(failures);
    if (responses[0].status === "rejected") {
      setError(responses[0].reason.message);
    }
  }

  useEffect(() => {
    let alive = true;
    setLoading(true);
    loadCampusData()
      .catch((err) => alive && setError(err.message))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (chatEnd.current) chatEnd.current.scrollIntoView({ behavior: "smooth" });
  }, [messages, typing, aiOpen]);

  useEffect(() => {
    if (aiOpen && chatInput.current) chatInput.current.focus();
  }, [aiOpen]);

  useEffect(() => {
    let active = true;
    const query = libSearch.trim();
    if (!query) {
      setBooks([]);
      setLibraryError("");
      setLibraryLoading(false);
      return () => {
        active = false;
      };
    }

    const timer = window.setTimeout(() => {
      setLibraryLoading(true);
      setLibraryError("");
      fetchJSON(`/api/library/books?query=${encodeURIComponent(query)}`)
        .then((data) => active && setBooks(data))
        .catch((err) => {
          if (active) {
            setBooks([]);
            setLibraryError(err.message);
          }
        })
        .finally(() => active && setLibraryLoading(false));
    }, 350);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [libSearch]);

  useEffect(() => {
    if (!showSettings) return undefined;
    let alive = true;
    fetchJSON("/api/metrics")
      .then((data) => alive && setAssistantMetrics(data))
      .catch(() => alive && setAssistantMetrics(null));
    return () => {
      alive = false;
    };
  }, [showSettings]);

  const profile = dashboard?.profile || {};
  const exams = academics.exams || [];
  const calendar = academics.public_calendar;
  const personalRecord = academics.personal_record;

  // Home shows only events that have not happened yet. Prefer the backend's
  // already-filtered list; fall back to filtering the full list by date.
  const upcomingEvents = useMemo(() => {
    if (Array.isArray(dashboard?.upcoming_events)) return dashboard.upcoming_events;
    const today = localISODate();
    return events.filter((event) => event.date >= today);
  }, [dashboard, events]);

  const nextExam = useMemo(() => {
    const today = localISODate();
    return exams.find((exam) => {
      const end = exam.time?.startsWith("through ") ? exam.time.slice("through ".length) : exam.date;
      return end >= today;
    });
  }, [exams]);

  // Per-search status counts: these describe the catalogue results, not anyone's account.
  const bookCounts = useMemo(() => {
    const counts = { available: 0, borrowed: 0, reserved: 0 };
    books.forEach((book) => {
      if (book.status in counts) counts[book.status] += 1;
    });
    return counts;
  }, [books]);

  async function sendMsg(nextText = input) {
    if (typing || !nextText.trim()) return;
    const userMsg = nextText.trim();
    // Recent turns (skipping the opening greeting) so follow-ups like "and dinner?" resolve.
    const history = messages
      .slice(1)
      .filter((msg) => msg.text && !msg.failed)
      .slice(-HISTORY_TURNS)
      .map((msg) => ({ role: msg.role === "user" ? "user" : "assistant", text: msg.text.slice(0, 2000) }));
    setMessages((items) => [...items, { role: "user", text: userMsg }]);
    setInput("");
    setTyping(true);
    try {
      const data = await fetchJSON("/api/assistant/query", {
        method: "POST",
        body: JSON.stringify({ message: userMsg, provider: provider || undefined, history }),
      });
      // Canned greetings do not exercise the LLM, so they do not change the status badge.
      if (data.llm_status?.answer_source !== "canned") {
        setLlmStatus(data.llm_status || { mode: "unknown", provider: provider || "auto" });
      }
      setMessages((items) => [
        ...items,
        { role: "ai", text: data.answer, sources: data.routed_tools || [], trace: data.trace, citations: documentCitations(data.results) },
      ]);
    } catch (err) {
      setMessages((items) => [...items, { role: "ai", text: `I could not reach the backend: ${err.message}`, failed: true }]);
    } finally {
      setTyping(false);
    }
  }

  function askAssistant(question) {
    setAiOpen(true);
    if (question) sendMsg(question);
  }

  const lunch = menus.lunch || [];
  const latestNotice = notices[0];
  const assistantState = error ? { label: "Backend offline", tone: "bad" }
    : llmStatus?.mode === "llm" ? { label: `LLM: ${llmStatus.provider}`, tone: "good" }
    : { label: "Ready", tone: "warn" };

  return (
    <div className="backdrop">
      <div className={`shell ${aiOpen ? "with-assistant" : ""}`}>
        <header className="topbar">
          <button className="brand" onClick={() => setActive("home")} aria-label="CampusIQ home">
            <span className="brand-mark"><Icon name="ti-cpu" /></span>
            <span className="brand-text">
              <strong>CampusIQ</strong>
              <small>{profile.institute || "Campus"}</small>
            </span>
          </button>

          <nav className="nav" aria-label="Sections">
            {NAV_ITEMS.map((item) => (
              <button key={item.id} className={`nav-link ${active === item.id ? "active" : ""}`} onClick={() => setActive(item.id)}
                aria-current={active === item.id ? "page" : undefined}>
                <Icon name={item.icon} className="nav-icon" />
                <span>{item.label}</span>
              </button>
            ))}
          </nav>

          <div className="top-actions">
            {user && (
              <div className="user-chip" title={user.webmail || user.name}>
                <Avatar user={user} />
                <span className="user-name">{firstName(user)}</span>
              </div>
            )}
            {onSignOut && (
              <button className="signout-btn" title="Sign out of CampusIQ" aria-label="Sign out" onClick={onSignOut}>
                <Icon name="ti-logout" />
                <span className="signout-label">Sign out</span>
              </button>
            )}
            <button className="icon-btn refresh-btn" title="Refresh campus data" aria-label="Refresh campus data"
              onClick={() => loadCampusData().catch((err) => setError(err.message))}>
              <Icon name="ti-refresh" />
            </button>
            <button className={`icon-btn ${showSettings ? "on" : ""}`} title="Assistant settings" aria-label="Assistant settings"
              onClick={() => setShowSettings((value) => !value)}>
              <Icon name="ti-adjustments-horizontal" />
            </button>
            <button className={`icon-btn accent ${aiOpen ? "on" : ""}`} title="AI assistant" aria-label="Open AI assistant"
              onClick={() => setAiOpen((open) => !open)}>
              <Icon name="ti-sparkles" />
            </button>
          </div>
        </header>

        <div className="body">
          <main className="content">
            {showSettings && (
              <Card className="settings">
                <CardTitle>Assistant settings</CardTitle>
                <div className="settings-row">
                  <label htmlFor="provider">Provider</label>
                  <select id="provider" value={provider} onChange={(event) => setProvider(event.target.value)}>
                    <option value="">Auto (prefer Google)</option>
                    <option value="google">Google (Gemini)</option>
                    <option value="openai">OpenAI</option>
                  </select>
                  <button className="btn btn-ghost btn-sm" onClick={() => { setProvider(""); localStorage.removeItem("llm_provider"); }}>Clear</button>
                  <button className="btn btn-primary btn-sm" onClick={() => { localStorage.setItem("llm_provider", provider); setShowSettings(false); }}>Save</button>
                </div>
                {assistantMetrics && assistantMetrics.requests > 0 && (
                  <div className="metrics">
                    <strong>Assistant metrics (last {assistantMetrics.requests} requests)</strong>
                    <div>Latency p50 {Math.round(assistantMetrics.latency_ms?.p50 ?? 0)} ms · p95 {Math.round(assistantMetrics.latency_ms?.p95 ?? 0)} ms</div>
                    <div>Routing: {Object.entries(assistantMetrics.routing || {}).map(([key, count]) => `${key} ${count}`).join(" · ")}</div>
                    <div>LLM error rate {Math.round((assistantMetrics.llm_error_rate ?? 0) * 100)}% · tool error rate {Math.round((assistantMetrics.tool_error_rate ?? 0) * 100)}%</div>
                    {assistantMetrics.avg_tokens_per_llm_request?.input != null && (
                      <div>Avg tokens per LLM request: {assistantMetrics.avg_tokens_per_llm_request.input} in · {assistantMetrics.avg_tokens_per_llm_request.output} out</div>
                    )}
                  </div>
                )}
              </Card>
            )}

            {error && (
              <div className="banner banner-bad">
                <Icon name="ti-plug-connected-x" /> Backend error: {error}. Make sure FastAPI is running on {API_BASE}.
              </div>
            )}
            {!error && sourceErrors.length > 0 && (
              <div className="banner banner-warn">
                <Icon name="ti-alert-triangle" />
                <div>
                  Some sources could not be reached. Other campus information remains available.
                  {sourceErrors.map((message) => <div key={message} className="banner-detail">{message}</div>)}
                </div>
              </div>
            )}

            {active === "home" && (
              <>
                <section className="hero">
                  <div className="hero-copy">
                    <p className="eyebrow">{formatFullDate(profile.today)}</p>
                    <h1>
                      <span className="gradient-text">{timeGreeting()}{user ? `, ${firstName(user)}` : ""}.</span><br />
                      Your campus, in one place.
                    </h1>
                    <p className="lead">
                      Library search, mess menus, institute dates and official notices for every student,
                      with an AI assistant that answers from official documents and cites them.
                    </p>
                    <div className="hero-actions">
                      <button className="btn btn-primary" onClick={() => askAssistant()}>
                        <span className="btn-icon"><Icon name="ti-arrow-right" /></span>
                        Ask the assistant
                      </button>
                      <button className="btn btn-outline" onClick={() => setActive("library")}>Search the library</button>
                    </div>
                    <ul className="hero-points">
                      <li>Official calendar dates</li>
                      <li>Live catalogue and notices</li>
                      <li>No student database</li>
                    </ul>
                  </div>

                  <div className="hero-visual" aria-label="Today at a glance">
                    <div className="float float-main">
                      <div className="float-head">
                        <span>Next on campus</span>
                        <Icon name="ti-calendar-event" />
                      </div>
                      {loading && <Empty>Loading…</Empty>}
                      {!loading && upcomingEvents.slice(0, 2).map((event) => (
                        <div key={event.id} className="mini-row">
                          <DateBadge value={event.date} />
                          <div>
                            <strong>{event.name}</strong>
                            <small>{event.time}{event.data_source === "mock" ? " · mock data" : ""}</small>
                          </div>
                        </div>
                      ))}
                      {!loading && !upcomingEvents.length && <Empty>No upcoming institute dates.</Empty>}
                    </div>

                    <div className="float float-exam">
                      <span className="float-kicker"><Icon name="ti-pencil" /> Next exam window</span>
                      <strong>{nextExam ? nextExam.course : "None scheduled"}</strong>
                      {nextExam && <small>{formatExamWindow(nextExam)}</small>}
                    </div>

                    <div className="float float-notice">
                      <span className="float-kicker"><Icon name="ti-bell" /> Latest notice</span>
                      <strong>{latestNotice ? latestNotice.title : "No notices loaded"}</strong>
                      {latestNotice && <small>{latestNotice.from}</small>}
                    </div>

                    <button className="float float-ask" onClick={() => askAssistant("What's for lunch today?")}>
                      <span className="spark"><Icon name="ti-sparkles" /></span>
                      <span>“What's for lunch today?”</span>
                    </button>
                  </div>
                </section>

                <section className="band">
                  <div className="grid grid-3">
                    <Card>
                      <CardTitle action={<button className="link" onClick={() => setActive("cafeteria")}>Full menu</button>}>
                        Today's lunch
                      </CardTitle>
                      {lunch.length ? (
                        <ul className="dot-list">
                          {lunch.map((item) => <li key={item}>{item}</li>)}
                        </ul>
                      ) : (
                        <Empty>{menuStatus.message || "No official public menu is available."}</Empty>
                      )}
                      {menuStatus.status === "mock" && <MockTag>Mock data · sample menu</MockTag>}
                    </Card>

                    <Card>
                      <CardTitle action={<button className="link" onClick={() => setActive("academics")}>Calendar</button>}>
                        Exam windows
                      </CardTitle>
                      {exams.map((exam) => (
                        <div key={`${exam.course_code}-${exam.date}`} className="list-row">
                          <span>{exam.course}</span>
                          <small>{formatExamWindow(exam)}</small>
                        </div>
                      ))}
                      {!exams.length && <Empty>The academic calendar has not loaded.</Empty>}
                    </Card>

                    <Card>
                      <CardTitle action={<button className="link" onClick={() => setActive("notices")}>All notices</button>}>
                        Recent notices
                      </CardTitle>
                      {notices.slice(0, 4).map((notice) => (
                        <div key={notice.id} className="notice-row">
                          <span className={`tag ${notice.data_source === "mock" ? "tag-mock" : notice.urgent ? "tag-urgent" : "tag-info"}`}>
                            {notice.data_source === "mock" ? "Mock" : notice.urgent ? "Urgent" : "Info"}
                          </span>
                          <span className="notice-title">{notice.title}</span>
                        </div>
                      ))}
                      {!notices.length && <Empty>Official notices have not loaded.</Empty>}
                    </Card>
                  </div>
                </section>
              </>
            )}

            {active !== "home" && (
              <section className="page">
                <div className="page-head">
                  <h1 className="gradient-text">{PAGE_COPY[active].title}</h1>
                  <p className="lead">{PAGE_COPY[active].lead}</p>
                </div>

                {loading && <Card><Empty>Loading campus data…</Empty></Card>}

                {!loading && active === "library" && (
                  <>
                    <div className="search">
                      <Icon name="ti-search" />
                      <input value={libSearch} onChange={(event) => setLibSearch(event.target.value)}
                        placeholder="Search by title or author…" aria-label="Search the library catalogue" />
                      <a className="btn btn-outline btn-sm" href={`${MGCL_OPAC_SEARCH}?q=${encodeURIComponent(libSearch.trim())}`} target="_blank" rel="noreferrer">
                        Open MGCL OPAC
                      </a>
                    </div>
                    {books.length > 0 && (
                      <div className="chips">
                        <span className="chip chip-good">{bookCounts.available} available</span>
                        <span className="chip chip-warn">{bookCounts.borrowed} on loan</span>
                        <span className="chip chip-info">{bookCounts.reserved} reserved</span>
                        <span className="muted small">in these results</span>
                      </div>
                    )}
                    <p className={`small ${libraryError ? "error-text" : "muted"}`}>
                      {libraryError || (libraryLoading ? "Searching the live MGCL catalogue…" : "Availability reflects public catalogue results. Your own loans stay in your MGCL account.")}
                    </p>
                    <div className="grid grid-auto">
                      {books.map((book) => (
                        <Card key={book.id} className="book">
                          <div className="book-head">
                            <div>
                              <strong>{book.title}</strong>
                              <small>{book.author}</small>
                            </div>
                            <span className={`status status-${book.status}`}>{book.status}</span>
                          </div>
                          {book.data_source === "mock" && <MockTag />}
                          {book.availability && <p className="small muted">{book.availability}</p>}
                          {book.url && <a className="link" href={book.url} target="_blank" rel="noreferrer">View record at MGCL</a>}
                        </Card>
                      ))}
                    </div>
                    {!libraryLoading && !libraryError && !books.length && (
                      <Card className="empty-card">
                        <Icon name="ti-books" className="empty-icon" />
                        <Empty>
                          {libSearch.trim() ? "No matching records came back from the MGCL catalogue." : "Type a title or an author to search the live MGCL catalogue."}
                        </Empty>
                      </Card>
                    )}
                  </>
                )}

                {!loading && active === "cafeteria" && (
                  <>
                    {menuStatus.status !== "available" && (
                      <div className="banner banner-warn">
                        <Icon name="ti-info-circle" />
                        <div>
                          {menuStatus.message || "No official public mess menu is currently available."}
                          {menuStatus.source_url && (
                            <div className="banner-detail">
                              <a href={menuStatus.source_url} target="_blank" rel="noreferrer">Example bhawan information page (no menu published)</a>
                            </div>
                          )}
                        </div>
                      </div>
                    )}
                    <div className="segmented" role="tablist">
                      {Object.keys(menus).map((tab) => (
                        <button key={tab} role="tab" aria-selected={menuTab === tab} className={menuTab === tab ? "active" : ""} onClick={() => setMenuTab(tab)}>
                          {tab}
                        </button>
                      ))}
                    </div>
                    <div className="grid grid-auto-sm">
                      {(menus[menuTab] || []).map((item) => (
                        <Card key={item} className="meal">
                          <span className="meal-icon"><Icon name="ti-bowl" /></span>
                          <strong>{item}</strong>
                        </Card>
                      ))}
                    </div>
                    {Object.keys(timings).length > 0 && (
                      <Card className="spaced">
                        <CardTitle>Timings</CardTitle>
                        {Object.entries(timings).map(([meal, time]) => (
                          <div key={meal} className="list-row">
                            <span className="capitalize">{meal}</span>
                            <small>{time}</small>
                          </div>
                        ))}
                      </Card>
                    )}
                  </>
                )}

                {!loading && active === "events" && (
                  <>
                    <p className="small muted">A static snapshot of the official Autumn 2026-27 calendar; a consolidated live events feed was not found.</p>
                    <div className="grid grid-auto">
                      {events.map((event) => (
                        <Card key={event.id} className="event">
                          <div className="event-head">
                            <DateBadge value={event.date} />
                            <div className="event-tags">
                              <span className="tag tag-info">{event.tag}</span>
                              {event.data_source === "mock" && <MockTag>Mock · demo event</MockTag>}
                              {event.data_source === "official_static" && <span className="tag tag-official">Official calendar</span>}
                            </div>
                          </div>
                          <h3>{event.url ? <a href={event.url} target="_blank" rel="noreferrer">{event.name}</a> : event.name}</h3>
                          <p className="small muted">by {event.org}</p>
                          <div className="meta">
                            <span><Icon name="ti-clock" />{event.time}</span>
                            <span><Icon name="ti-map-pin" />{event.venue}</span>
                          </div>
                        </Card>
                      ))}
                    </div>
                    {!events.length && <Card><Empty>No events are available.</Empty></Card>}
                  </>
                )}

                {!loading && active === "academics" && (
                  <>
                    {user && <ProfileCard user={user} onSignOut={onSignOut} />}
                    <div className={`grid grid-2 ${user ? "spaced-top" : ""}`}>
                      <Card>
                        <CardTitle>Exam schedule</CardTitle>
                        {exams.map((exam) => (
                          <div key={`${exam.course_code}-${exam.date}`} className="timeline-row">
                            <DateBadge value={exam.date} />
                            <div>
                              <strong>{exam.course}</strong>
                              <small>{formatExamWindow(exam)}</small>
                            </div>
                          </div>
                        ))}
                        {!exams.length && <Empty>The exam schedule has not loaded.</Empty>}
                      </Card>

                      <Card className="private-card">
                        <span className="private-icon"><Icon name="ti-lock" /></span>
                        <h3>{user ? "Grades and attendance aren't shared" : "Your grades and attendance stay private"}</h3>
                        <p className="small">
                          {user
                            ? "CampusIQ does not receive your CGPA, grades or attendance, so it cannot show them. Check them on the institute's academic portal."
                            : personalRecord?.message || "CampusIQ is shared by every student, so it does not store or show anyone's CGPA, grades, attendance or courses."}
                        </p>
                        <button className="btn btn-outline btn-sm" onClick={() => askAssistant("What is the attendance policy?")}>
                          Ask about the attendance policy
                        </button>
                      </Card>
                    </div>

                    {calendar && (
                      <Card className="spaced">
                        <CardTitle action={<a className="link" href={calendar.calendar_url} target="_blank" rel="noreferrer">Official calendar PDF</a>}>
                          Academic calendar · {calendar.semester}
                        </CardTitle>
                        <div className="kv-grid">
                          <div><small>Classes begin</small><strong>{formatDate(calendar.classes_begin)}</strong></div>
                          <div><small>First-year classes</small><strong>{formatDate(calendar.first_year_classes_begin)}</strong></div>
                          <div><small>Last teaching day</small><strong>{formatDate(calendar.last_teaching_day)}</strong></div>
                          <div><small>Foundation Day</small><strong>{formatDate(calendar.foundation_day)}</strong></div>
                          <div><small>Grades released by</small><strong>{formatDate(calendar.grades_communicated_by)}</strong></div>
                          <div><small>Spring classes begin</small><strong>{formatDate(calendar.spring_classes_begin)}</strong></div>
                        </div>
                        {(calendar.holidays || []).length > 0 && (
                          <div className="chips">
                            {calendar.holidays.map((holiday) => (
                              <span key={holiday.name} className="chip chip-info">{holiday.name} · {formatDate(holiday.date)}</span>
                            ))}
                          </div>
                        )}
                      </Card>
                    )}
                  </>
                )}

                {!loading && active === "notices" && (
                  <div className="stack">
                    {notices.map((notice) => (
                      <Card key={notice.id} className={`notice ${notice.urgent ? "urgent" : ""}`}>
                        <div>
                          <div className="notice-tags">
                            {notice.urgent && <span className="tag tag-urgent">Urgent</span>}
                            {notice.data_source === "mock" && <MockTag />}
                          </div>
                          {notice.url
                            ? <a className="notice-link" href={notice.url} target="_blank" rel="noreferrer">{notice.title}</a>
                            : <strong>{notice.title}</strong>}
                          <small>Issued by {notice.from}</small>
                        </div>
                        <span className="muted small nowrap">{formatDate(notice.date)}</span>
                      </Card>
                    ))}
                    {!notices.length && (
                      <Card><Empty>No official notices are currently available. If this persists, check the source warning above.</Empty></Card>
                    )}
                  </div>
                )}
              </section>
            )}

            <p className="footnote">
              Sample data fills sources that have no public feed and is always labeled MOCK DATA. CampusIQ keeps no database of student records{user ? "; your Channel i details stay in your own session" : ""}.
            </p>
          </main>

          {aiOpen && (
            <aside className="assistant" aria-label="AI assistant">
              <div className="assistant-head">
                <span className="spark"><Icon name="ti-sparkles" /></span>
                <div>
                  <strong>Campus assistant</strong>
                  <small className={`state state-${assistantState.tone}`} title={llmStatus?.reason || llmStatus?.last_error || ""}>{assistantState.label}</small>
                </div>
                <button className="icon-btn small" onClick={() => setAiOpen(false)} aria-label="Close assistant">
                  <Icon name="ti-x" />
                </button>
              </div>

              <div className="chat">
                {messages.map((msg, index) => (
                  <div key={`${msg.role}-${index}`} className={`bubble-row ${msg.role === "user" ? "mine" : ""}`}>
                    <div className={`bubble ${msg.role === "user" ? "bubble-user" : "bubble-ai"} ${msg.failed ? "failed" : ""}`}>
                      {msg.text}
                      {msg.role === "ai" && msg.citations?.length > 0 && (
                        <div className="citations">
                          {msg.citations.map((hit) => (
                            hit.url
                              ? <a key={`${hit.title}-${hit.page}`} href={hit.url} target="_blank" rel="noreferrer"><Icon name="ti-file-text" />{hit.title}{hit.page ? `, p. ${hit.page}` : ""}</a>
                              : <span key={`${hit.title}-${hit.page}`}><Icon name="ti-file-text" />{hit.title}</span>
                          ))}
                        </div>
                      )}
                      {msg.role === "ai" && (msg.sources?.length > 0 || msg.trace) && (
                        <div className="trace">
                          {msg.sources?.length > 0 && <div>Source: {formatSources(msg.sources)}</div>}
                          {msg.trace && <div title={msg.trace.llm_error || ""}>{formatTrace(msg.trace)}</div>}
                        </div>
                      )}
                    </div>
                  </div>
                ))}
                {typing && (
                  <div className="bubble-row">
                    <div className="bubble bubble-ai typing">
                      <span /><span /><span />
                    </div>
                  </div>
                )}
                <div ref={chatEnd} />
              </div>

              <div className="composer">
                <div className="suggestions">
                  {SUGGESTED_QUESTIONS.map((question) => (
                    <button key={question} onClick={() => sendMsg(question)} disabled={typing}>{question}</button>
                  ))}
                </div>
                <form className="composer-row" onSubmit={(event) => { event.preventDefault(); sendMsg(); }}>
                  <input ref={chatInput} value={input} onChange={(event) => setInput(event.target.value)}
                    placeholder="Ask anything about campus…" aria-label="Message the assistant" />
                  <button type="submit" className="send" disabled={typing || !input.trim()} aria-label="Send">
                    <Icon name="ti-send" />
                  </button>
                </form>
              </div>
            </aside>
          )}
        </div>
      </div>
    </div>
  );
}
