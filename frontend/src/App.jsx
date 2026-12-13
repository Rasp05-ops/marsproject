import { useEffect, useMemo, useRef, useState } from "react";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";
const MGCL_OPAC_SEARCH = "http://opac.mgcl.iitr.ac.in/cgi-bin/koha/opac-search.pl";

const NAV_ITEMS = [
  { id: "home", icon: "ti-layout-grid", label: "Overview" },
  { id: "library", icon: "ti-books", label: "Library" },
  { id: "cafeteria", icon: "ti-tools-kitchen-2", label: "Mess menu" },
  { id: "events", icon: "ti-calendar-event", label: "Events" },
  { id: "academics", icon: "ti-calendar-month", label: "Academic calendar" },
  { id: "notices", icon: "ti-speakerphone", label: "Notices" },
];

const PAGE_META = {
  home: { title: null, sub: null },
  library: { title: "Library", sub: "Search the Mahatma Gandhi Central Library catalogue." },
  cafeteria: { title: "Mess menu", sub: "What's being served today, and when." },
  events: { title: "Events", sub: "Dates published in the institute calendar." },
  academics: { title: "Academic calendar", sub: "Semester milestones, exam windows and holidays." },
  notices: { title: "Notices", sub: "Circulars and announcements from the institute." },
};

const STATUS_TAG = {
  available: "mint",
  borrowed: "peach",
  reserved: "sky",
  unknown: "",
};

const TOOL_LABELS = {
  "library.search_books": "Library",
  "library.stats": "Library",
  "cafeteria.get_menu": "Mess menu",
  "cafeteria.all_menus": "Mess menu",
  "events.list_events": "Events",
  "events.list_upcoming_events": "Events",
  "academics.summary": "Academic calendar",
  "notices.list_notices": "Notices",
};

const SUGGESTIONS = ["What's for lunch?", "Upcoming events", "When are end-terms?", "Latest notices"];

async function fetchJSON(path, options) {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || `Request failed: ${response.status}`);
  return data;
}

function parseDate(value) {
  if (!value) return null;
  const date = new Date(`${value}T00:00:00`);
  return Number.isNaN(date.getTime()) ? null : date;
}

function formatDate(value, opts = { month: "short", day: "numeric" }) {
  const date = parseDate(value);
  return date ? date.toLocaleDateString("en-US", opts) : value || "";
}

function localISODate(date = new Date()) {
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

function greeting() {
  const hour = new Date().getHours();
  if (hour < 5) return "Up late?";
  if (hour < 12) return "Good morning";
  if (hour < 17) return "Good afternoon";
  return "Good evening";
}

function currentMeal() {
  const hour = new Date().getHours() + new Date().getMinutes() / 60;
  if (hour < 10) return "breakfast";
  if (hour < 15) return "lunch";
  if (hour < 18.5) return "snacks";
  return "dinner";
}

// Sample data carries a "(mock)" suffix on every string; the UI shows one
// "Sample data" tag instead.
function clean(text = "") {
  return String(text).replace(/\s*\(mock\)\s*/gi, " ").trim();
}

function DateChip({ value }) {
  const date = parseDate(value);
  if (!date) return null;
  return (
    <div className="date-chip" aria-hidden="true">
      <div className="m">{date.toLocaleDateString("en-US", { month: "short" })}</div>
      <div className="d">{date.getDate()}</div>
    </div>
  );
}

function SampleTag() {
  return <span className="tag butter" title="Placeholder data shown because the live source is unavailable">Sample data</span>;
}

function Section({ title, action, children }) {
  return (
    <section className="section">
      <div className="section-head">
        <h2 className="section-title">{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

export default function App() {
  const [active, setActive] = useState("home");
  const [aiOpen, setAiOpen] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const [provider, setProvider] = useState(() => {
    try { return localStorage.getItem("llm_provider") || ""; } catch { return ""; }
  });
  const [llmStatus, setLlmStatus] = useState({ mode: "unknown", provider: "none" });
  const [messages, setMessages] = useState([
    { role: "ai", text: "Ask me about the mess menu, library books, upcoming events, exam dates or recent notices." },
  ]);
  const [input, setInput] = useState("");
  const [typing, setTyping] = useState(false);
  const [menuTab, setMenuTab] = useState(currentMeal);
  const [libSearch, setLibSearch] = useState("");
  const [noticeFilter, setNoticeFilter] = useState("all");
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
  const chatEnd = useRef(null);
  const contentRef = useRef(null);

  async function loadCampusData() {
    setError("");
    const sources = [
      ["dashboard", "/api/dashboard"],
      ["mess menu", "/api/cafeteria/menu"],
      ["events", "/api/events"],
      ["academic calendar", "/api/academics"],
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
      if (source === "mess menu") {
        setMenus(data.menus || {});
        setTimings(data.timings || {});
        setMenuStatus(data);
      }
      if (source === "events") setEvents(data);
      if (source === "academic calendar") setAcademics(data);
      if (source === "notices") setNotices(data);
    });
    setSourceErrors(failures);
    if (failures.length === sources.length) setError(responses[0].reason.message);
  }

  useEffect(() => {
    let alive = true;
    setLoading(true);
    loadCampusData()
      .catch((err) => alive && setError(err.message))
      .finally(() => alive && setLoading(false));
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    chatEnd.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, typing]);

  useEffect(() => {
    contentRef.current?.scrollTo({ top: 0 });
  }, [active]);

  useEffect(() => {
    let alive = true;
    const query = libSearch.trim();
    if (!query) {
      setBooks([]);
      setLibraryError("");
      setLibraryLoading(false);
      return () => { alive = false; };
    }
    const timer = window.setTimeout(() => {
      setLibraryLoading(true);
      setLibraryError("");
      fetchJSON(`/api/library/books?query=${encodeURIComponent(query)}`)
        .then((data) => alive && setBooks(data))
        .catch((err) => {
          if (!alive) return;
          setBooks([]);
          setLibraryError(err.message);
        })
        .finally(() => alive && setLibraryLoading(false));
    }, 350);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [libSearch]);

  const today = localISODate();
  const campus = dashboard?.campus || {};
  const exams = academics.exams || [];
  const calendar = academics.public_calendar;

  const upcomingEvents = useMemo(() => {
    if (Array.isArray(dashboard?.upcoming_events)) return dashboard.upcoming_events;
    return events.filter((event) => event.date >= today);
  }, [dashboard, events, today]);

  const sortedEvents = useMemo(() => [...events].sort((a, b) => a.date.localeCompare(b.date)), [events]);

  const keyDates = useMemo(() => {
    if (!calendar) return [];
    const items = [
      { date: calendar.classes_begin, label: "Classes begin" },
      { date: calendar.first_year_classes_begin, label: "First-year classes begin" },
      calendar.mid_term_exams && { date: calendar.mid_term_exams[0], end: calendar.mid_term_exams[1], label: "Mid-term examinations" },
      { date: calendar.last_teaching_day, label: "Last teaching day" },
      calendar.end_term_exams && { date: calendar.end_term_exams[0], end: calendar.end_term_exams[1], label: "End-term examinations" },
      { date: calendar.foundation_day, label: "Foundation Day" },
      calendar.spring_registration && { date: calendar.spring_registration[0], end: calendar.spring_registration[1], label: "Spring registration" },
      { date: calendar.spring_classes_begin, label: "Spring classes begin" },
      calendar.re_exam && { date: calendar.re_exam[0], end: calendar.re_exam[1], label: "Re-examinations" },
    ].filter((item) => item && item.date);
    return items.sort((a, b) => a.date.localeCompare(b.date));
  }, [calendar]);

  const nextKeyDate = keyDates.find((item) => (item.end || item.date) >= today);
  const nextHoliday = (calendar?.holidays || []).filter((h) => h.date >= today).sort((a, b) => a.date.localeCompare(b.date))[0];

  const visibleNotices = noticeFilter === "urgent" ? notices.filter((n) => n.urgent) : notices;
  const menuIsSample = menuStatus.status === "mock";
  const mealKeys = Object.keys(menus);
  const activeMeal = menus[menuTab] ? menuTab : mealKeys[0];

  async function sendMsg(nextText = input) {
    const userMsg = nextText.trim();
    if (!userMsg || typing) return;
    setAiOpen(true);
    setMessages((items) => [...items, { role: "user", text: userMsg }]);
    setInput("");
    setTyping(true);
    try {
      const data = await fetchJSON("/api/assistant/query", {
        method: "POST",
        body: JSON.stringify({ message: userMsg, provider: provider || undefined }),
      });
      setLlmStatus(data.llm_status || { mode: "unknown", provider: provider || "auto" });
      setMessages((items) => [...items, { role: "ai", text: data.answer, sources: data.routed_tools || [] }]);
    } catch (err) {
      setMessages((items) => [...items, { role: "ai", text: `Couldn't reach the server: ${err.message}` }]);
    } finally {
      setTyping(false);
    }
  }

  function saveProvider() {
    try { localStorage.setItem("llm_provider", provider); } catch { /* storage unavailable */ }
    setShowSettings(false);
  }

  const meta = PAGE_META[active];
  const navLabel = NAV_ITEMS.find((item) => item.id === active)?.label;

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">C</div>
          <div>
            <div className="brand-name">CampusIQ</div>
            <div className="brand-sub">{campus.institute || "IIT Roorkee"}</div>
          </div>
        </div>

        <nav className="nav" aria-label="Sections">
          <div className="nav-label">Campus</div>
          {NAV_ITEMS.map((item) => (
            <button key={item.id} className={`nav-item${active === item.id ? " active" : ""}`}
              aria-current={active === item.id ? "page" : undefined} onClick={() => setActive(item.id)}>
              <i className={`ti ${item.icon}`} aria-hidden="true" />
              {item.label}
            </button>
          ))}
        </nav>

        <div className="sidebar-foot">
          <button className="nav-item" onClick={() => setAiOpen((open) => !open)}>
            <i className="ti ti-message-circle" aria-hidden="true" />
            Ask CampusIQ
          </button>
          <div className="nav-item" style={{ cursor: "default" }}>
            <i className="ti ti-calendar" aria-hidden="true" />
            <span className="muted small">{campus.semester || "Autumn 2026-27"}</span>
          </div>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <div className="crumbs">
            <span className="root">CampusIQ</span>
            <span className="sep">/</span>
            <strong>{navLabel}</strong>
          </div>
          <div className="topbar-actions">
            <button className="btn btn-ghost btn-icon" title="Refresh" aria-label="Refresh data"
              onClick={() => loadCampusData().catch((err) => setError(err.message))}>
              <i className="ti ti-refresh" aria-hidden="true" />
            </button>
            <button className="btn btn-primary" onClick={() => setAiOpen((open) => !open)}>
              <i className="ti ti-message-circle" aria-hidden="true" />
              <span className="btn-label">Ask</span>
            </button>
          </div>
        </header>

        <div className="content" ref={contentRef}>
          <div className="page">
            <div className="page-head">
              <h1 className="page-title">{meta.title || greeting()}</h1>
              <p className="page-sub">
                {meta.sub || formatDate(today, { weekday: "long", month: "long", day: "numeric" })}
              </p>
            </div>

            {error && (
              <div className="note error" style={{ marginBottom: 20 }}>
                <i className="ti ti-plug-connected-x" aria-hidden="true" />
                <div>Can't reach the CampusIQ server ({error}). Check that the backend is running at {API_BASE}.</div>
              </div>
            )}
            {!error && sourceErrors.length > 0 && (
              <div className="note" style={{ marginBottom: 20 }}>
                <i className="ti ti-alert-triangle" aria-hidden="true" />
                <div>Some sources didn't load: {sourceErrors.join(" · ")}</div>
              </div>
            )}

            {loading && (
              <div className="tiles">
                {[0, 1, 2].map((i) => (
                  <div key={i} className="card" style={{ padding: 18, minHeight: 172, display: "grid", gap: 10, alignContent: "start" }}>
                    <div className="skeleton" style={{ width: "40%" }} />
                    <div className="skeleton" style={{ width: "80%", height: 18 }} />
                    <div className="skeleton" style={{ width: "60%" }} />
                  </div>
                ))}
              </div>
            )}

            {!loading && active === "home" && (
              <>
                <div className="tiles">
                  <button className="tile lavender" onClick={() => setActive("events")}>
                    <div className="tile-kicker"><i className="ti ti-calendar-event" aria-hidden="true" />Next up</div>
                    {upcomingEvents[0] ? (
                      <>
                        <div className="tile-title">{clean(upcomingEvents[0].name)}</div>
                        <div className="tile-body">
                          {formatDate(upcomingEvents[0].date, { weekday: "short", month: "short", day: "numeric" })}
                          {upcomingEvents[0].venue ? ` · ${clean(upcomingEvents[0].venue)}` : ""}
                        </div>
                      </>
                    ) : nextKeyDate ? (
                      <>
                        <div className="tile-title">{nextKeyDate.label}</div>
                        <div className="tile-body">{formatDate(nextKeyDate.date, { weekday: "short", month: "short", day: "numeric" })}</div>
                      </>
                    ) : (
                      <div className="tile-body">Nothing scheduled.</div>
                    )}
                  </button>

                  <button className="tile peach" onClick={() => { setMenuTab(currentMeal()); setActive("cafeteria"); }}>
                    <div className="tile-kicker"><i className="ti ti-tools-kitchen-2" aria-hidden="true" /><span style={{ textTransform: "capitalize" }}>{currentMeal()}</span></div>
                    {(menus[currentMeal()] || []).length ? (
                      <ul>{menus[currentMeal()].slice(0, 4).map((item) => <li key={item}>{clean(item)}</li>)}</ul>
                    ) : (
                      <div className="tile-title" style={{ fontSize: 15, fontWeight: 500 }}>No menu published</div>
                    )}
                    <div className="tile-body">{clean(timings[currentMeal()] || "")}{menuIsSample ? " · sample menu" : ""}</div>
                  </button>

                  <button className="tile mint" onClick={() => setActive("academics")}>
                    <div className="tile-kicker"><i className="ti ti-calendar-month" aria-hidden="true" />Academic calendar</div>
                    {nextKeyDate ? (
                      <>
                        <div className="tile-title">{nextKeyDate.label}</div>
                        <div className="tile-body">
                          {formatDate(nextKeyDate.date)}{nextKeyDate.end ? ` – ${formatDate(nextKeyDate.end)}` : ""}
                          {nextHoliday ? ` · Next holiday: ${nextHoliday.name}, ${formatDate(nextHoliday.date)}` : ""}
                        </div>
                      </>
                    ) : (
                      <div className="tile-body">Calendar not loaded.</div>
                    )}
                  </button>
                </div>

                <div className="two-col" style={{ marginTop: 36 }}>
                  <Section title="Latest notices" action={<button className="link-btn" onClick={() => setActive("notices")}>View all</button>}>
                    <div className="list">
                      {notices.slice(0, 5).map((notice) => (
                        <NoticeRow key={notice.id} notice={notice} />
                      ))}
                      {!notices.length && <div className="empty">No notices right now.</div>}
                    </div>
                  </Section>

                  <Section title="Coming up" action={<button className="link-btn" onClick={() => setActive("events")}>All events</button>}>
                    <div className="list">
                      {upcomingEvents.slice(0, 4).map((event) => (
                        <div key={event.id} className="row">
                          <DateChip value={event.date} />
                          <div className="row-main">
                            <div className="row-title">{clean(event.name)}</div>
                            <div className="row-meta">{[clean(event.time), clean(event.venue)].filter(Boolean).join(" · ")}</div>
                          </div>
                          {event.data_source === "mock" && <SampleTag />}
                        </div>
                      ))}
                      {!upcomingEvents.length && <div className="empty">No upcoming events.</div>}
                    </div>
                  </Section>
                </div>
              </>
            )}

            {!loading && active === "library" && (
              <>
                <div className="search">
                  <i className="ti ti-search" aria-hidden="true" />
                  <input value={libSearch} onChange={(event) => setLibSearch(event.target.value)} autoFocus
                    placeholder="Search by title, author or subject" aria-label="Search the library catalogue" />
                </div>
                <div style={{ display: "flex", justifyContent: "space-between", gap: 12, margin: "12px 2px 0", fontSize: 13, flexWrap: "wrap" }}>
                  <span className={libraryError ? "" : "muted"} style={libraryError ? { color: "var(--rose-ink)" } : undefined}>
                    {libraryError || (libraryLoading ? "Searching…" : libSearch.trim() ? `${books.length} result${books.length === 1 ? "" : "s"}` : "Results come from the public MGCL OPAC.")}
                  </span>
                  <a className="link-btn" href={`${MGCL_OPAC_SEARCH}?q=${encodeURIComponent(libSearch.trim())}`} target="_blank" rel="noreferrer">
                    Open in OPAC <i className="ti ti-arrow-up-right" aria-hidden="true" />
                  </a>
                </div>

                {libSearch.trim() && !libraryLoading && (
                  <div className="list" style={{ marginTop: 16 }}>
                    {books.map((book) => {
                      const Row = book.url ? "a" : "div";
                      return (
                        <Row key={book.id} className="row" {...(book.url ? { href: book.url, target: "_blank", rel: "noreferrer" } : {})}>
                          <i className="ti ti-book-2 muted" style={{ fontSize: 20 }} aria-hidden="true" />
                          <div className="row-main">
                            <div className="row-title">{book.title}</div>
                            <div className="row-meta">
                              {book.author}
                              {book.availability && !book.availability.startsWith("MOCK") ? ` · ${book.availability}` : ""}
                            </div>
                          </div>
                          <div className="row-end">
                            {book.data_source === "mock" && <SampleTag />}
                            <span className={`tag ${STATUS_TAG[book.status] ?? ""}`}><span className="dot" />{book.status}</span>
                          </div>
                        </Row>
                      );
                    })}
                    {!books.length && !libraryError && <div className="empty">No matches in the catalogue.</div>}
                  </div>
                )}

                {!libSearch.trim() && (
                  <Section title="Try searching for">
                    <div className="suggestions">
                      {["Introduction to Algorithms", "Thermodynamics", "Operating Systems", "Premchand"].map((q) => (
                        <button key={q} onClick={() => setLibSearch(q)}>{q}</button>
                      ))}
                    </div>
                  </Section>
                )}
              </>
            )}

            {!loading && active === "cafeteria" && (
              <>
                {menuStatus.status !== "available" && menuStatus.status !== "mock" && (
                  <div className="note plain" style={{ marginBottom: 20 }}>
                    <i className="ti ti-info-circle" aria-hidden="true" />
                    <div>{menuStatus.message || "No official mess menu has been published."}</div>
                  </div>
                )}
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, marginBottom: 16, flexWrap: "wrap" }}>
                  <div className="segmented" role="tablist">
                    {mealKeys.map((tab) => (
                      <button key={tab} role="tab" aria-selected={activeMeal === tab} className={activeMeal === tab ? "on" : ""} onClick={() => setMenuTab(tab)}>
                        {tab}
                      </button>
                    ))}
                  </div>
                  {menuIsSample && <SampleTag />}
                </div>
                <div className="menu-grid">
                  <div className="list">
                    <ul className="menu-items">
                      {(menus[activeMeal] || []).map((item, index) => (
                        <li key={item}><span className="num">{String(index + 1).padStart(2, "0")}</span>{clean(item)}</li>
                      ))}
                    </ul>
                    {!(menus[activeMeal] || []).length && <div className="empty">Nothing listed for this meal.</div>}
                  </div>
                  <div className="list">
                    <div className="kv" style={{ fontWeight: 600 }}><span style={{ color: "var(--ink)" }}>Timings</span><span /></div>
                    {Object.entries(timings).map(([meal, time]) => (
                      <div key={meal} className={`kv${meal === currentMeal() ? " now" : ""}`}>
                        <span>{meal}{meal === currentMeal() ? " · now" : ""}</span>
                        <span>{clean(time)}</span>
                      </div>
                    ))}
                    {!Object.keys(timings).length && <div className="empty">Timings not published.</div>}
                  </div>
                </div>
              </>
            )}

            {!loading && active === "events" && (
              <>
                <div className="list">
                  {sortedEvents.map((event) => {
                    const past = event.date < today;
                    return (
                      <div key={event.id} className="row" style={past ? { opacity: 0.55 } : undefined}>
                        <DateChip value={event.date} />
                        <div className="row-main">
                          <div className="row-title">
                            {event.url ? <a href={event.url} target="_blank" rel="noreferrer">{clean(event.name)}</a> : clean(event.name)}
                          </div>
                          <div className="row-meta">{[clean(event.org), clean(event.time), clean(event.venue)].filter(Boolean).join(" · ")}</div>
                        </div>
                        <div className="row-end">
                          {event.data_source === "mock" ? <SampleTag /> : <span className="tag lavender">{event.tag}</span>}
                          {past && <span className="small">Past</span>}
                        </div>
                      </div>
                    );
                  })}
                  {!events.length && <div className="empty">No events published.</div>}
                </div>
                <p className="muted small" style={{ marginTop: 12 }}>From the official {campus.semester || "Autumn 2026-27"} calendar. There's no live campus-wide events feed yet.</p>
              </>
            )}

            {!loading && active === "academics" && (
              <>
                {calendar ? (
                  <div className="two-col">
                    <Section title={calendar.semester} action={
                      <a className="link-btn" href={calendar.calendar_url} target="_blank" rel="noreferrer">
                        Official PDF <i className="ti ti-arrow-up-right" aria-hidden="true" />
                      </a>
                    }>
                      <div className="list">
                        <ol className="timeline">
                          {keyDates.map((item) => {
                            const past = (item.end || item.date) < today;
                            const isNext = item === nextKeyDate;
                            return (
                              <li key={item.label} className={past ? "past" : isNext ? "next" : ""}>
                                <span className="when">{formatDate(item.date)}{item.end ? ` – ${formatDate(item.end, { day: "numeric" })}` : ""}</span>
                                <span className="pip" aria-hidden="true" />
                                <span className="what">{item.label}{isNext && <span className="tag mint" style={{ marginLeft: 8 }}>Next</span>}</span>
                              </li>
                            );
                          })}
                        </ol>
                      </div>
                    </Section>

                    <div>
                      <Section title="Exam windows">
                        <div className="list">
                          {exams.map((exam) => {
                            const end = exam.time?.startsWith("through ") ? exam.time.slice("through ".length) : null;
                            return (
                              <div key={`${exam.course_code}-${exam.date}`} className="row">
                                <div className="row-main">
                                  <div className="row-title">{exam.course}</div>
                                  <div className="row-meta">{formatDate(exam.date)}{end ? ` – ${formatDate(end)}` : ` · ${exam.time}`}</div>
                                </div>
                                <span className="mono muted">{exam.course_code}</span>
                              </div>
                            );
                          })}
                          {!exams.length && <div className="empty">No exam windows published.</div>}
                        </div>
                      </Section>

                      <Section title="Holidays">
                        <div className="list">
                          {(calendar.holidays || []).map((holiday) => (
                            <div key={holiday.name} className="row" style={holiday.date < today ? { opacity: 0.55 } : undefined}>
                              <DateChip value={holiday.date} />
                              <div className="row-main">
                                <div className="row-title">{holiday.name}</div>
                                <div className="row-meta">{formatDate(holiday.date, { weekday: "long" })}</div>
                              </div>
                            </div>
                          ))}
                        </div>
                      </Section>
                    </div>
                  </div>
                ) : (
                  <div className="list"><div className="empty">The academic calendar didn't load.</div></div>
                )}
              </>
            )}

            {!loading && active === "notices" && (
              <>
                <div style={{ marginBottom: 16 }}>
                  <div className="segmented" role="tablist">
                    {[["all", `All · ${notices.length}`], ["urgent", `Urgent · ${notices.filter((n) => n.urgent).length}`]].map(([id, label]) => (
                      <button key={id} role="tab" aria-selected={noticeFilter === id} className={noticeFilter === id ? "on" : ""} onClick={() => setNoticeFilter(id)}>
                        {label}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="list">
                  {visibleNotices.map((notice) => <NoticeRow key={notice.id} notice={notice} showDate />)}
                  {!visibleNotices.length && <div className="empty">{noticeFilter === "urgent" ? "Nothing urgent." : "No notices right now."}</div>}
                </div>
              </>
            )}
          </div>
        </div>
      </div>

      {aiOpen && (
        <aside className="assistant" aria-label="Assistant">
          <div className="assistant-head">
            <div>
              <div className="assistant-title">Ask CampusIQ</div>
              <div className={`status ${error ? "bad" : llmStatus?.mode === "llm" ? "ok" : ""}`} title={llmStatus?.reason || llmStatus?.last_error || ""}>
                <span className="dot" />
                {error ? "Offline" : llmStatus?.mode === "llm" ? `Using ${llmStatus.provider}` : "Basic mode"}
              </div>
            </div>
            <div style={{ display: "flex", gap: 2 }}>
              <button className="btn btn-ghost btn-icon" title="Model settings" aria-label="Model settings" onClick={() => setShowSettings((s) => !s)}>
                <i className="ti ti-adjustments-horizontal" aria-hidden="true" />
              </button>
              <button className="btn btn-ghost btn-icon" title="Close" aria-label="Close assistant" onClick={() => setAiOpen(false)}>
                <i className="ti ti-x" aria-hidden="true" />
              </button>
            </div>
          </div>

          {showSettings && (
            <div className="settings">
              <label htmlFor="provider">Model provider</label>
              <select id="provider" value={provider} onChange={(e) => setProvider(e.target.value)}>
                <option value="">Automatic</option>
                <option value="google">Google Gemini</option>
                <option value="openai">OpenAI</option>
              </select>
              <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
                <button className="btn btn-ghost" onClick={() => setShowSettings(false)}>Cancel</button>
                <button className="btn btn-primary" onClick={saveProvider}>Save</button>
              </div>
            </div>
          )}

          <div className="chat">
            {messages.map((msg, index) => (
              <div key={`${msg.role}-${index}`} className={`msg ${msg.role}`}>
                {msg.text}
                {msg.role === "ai" && msg.sources?.length > 0 && (
                  <div className="msg-src">
                    {[...new Set(msg.sources.map((tool) => TOOL_LABELS[tool] || tool))].map((label) => (
                      <span key={label} className="tag">{label}</span>
                    ))}
                  </div>
                )}
              </div>
            ))}
            {typing && <div className="typing" aria-label="Thinking"><span /><span /><span /></div>}
            <div ref={chatEnd} />
          </div>

          <div className="composer">
            {messages.length < 3 && (
              <div className="suggestions">
                {SUGGESTIONS.map((question) => (
                  <button key={question} onClick={() => sendMsg(question)}>{question}</button>
                ))}
              </div>
            )}
            <form className="composer-box" onSubmit={(event) => { event.preventDefault(); sendMsg(); }}>
              <input value={input} onChange={(event) => setInput(event.target.value)} placeholder="Ask about menus, books, dates…" aria-label="Message" />
              <button type="submit" className="btn btn-primary btn-icon" disabled={typing || !input.trim()} aria-label="Send">
                <i className="ti ti-arrow-up" aria-hidden="true" />
              </button>
            </form>
          </div>
        </aside>
      )}
    </div>
  );
}

function NoticeRow({ notice, showDate = false }) {
  const Row = notice.url ? "a" : "div";
  return (
    <Row className="row" {...(notice.url ? { href: notice.url, target: "_blank", rel: "noreferrer" } : {})}>
      <div className="row-main">
        <div className="row-title">{clean(notice.title)}</div>
        <div className="row-meta">{clean(notice.from)}{showDate ? "" : notice.date ? ` · ${formatDate(notice.date)}` : ""}</div>
      </div>
      <div className="row-end">
        {notice.data_source === "mock" && <SampleTag />}
        {notice.urgent && <span className="tag rose"><span className="dot" />Urgent</span>}
        {showDate && <span>{formatDate(notice.date)}</span>}
      </div>
    </Row>
  );
}
