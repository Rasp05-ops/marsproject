# CampusIQ: information needed for production integrations (IIT Roorkee, filled from public sources)

Compiled 24 Nov 2026 from public IIT Roorkee pages only. `Unknown` means I could not find it publicly. Items marked **[you / IITR to confirm]** cannot be answered from public sources. No credentials or student data are included.


## 1. Requirements and acceptance criteria

All of this section is a project decision, not something a public source can answer. **[you to confirm]**

- Required features or specs beyond `file.txt`: Unknown
- Dashboard sections that must be live on the first release: Unknown. Based on what is publicly available, the easiest to make live are **Academics (calendar, holidays)**, **Library (catalog search)** and **Notices (academic notifications)**. Cafeteria and Events have no public feed (see below).
- Behavior when a source has no answer or is unavailable: Use synthetic fallback fixtures only when they are explicitly labeled **MOCK DATA** in the API, UI, and assistant; never present them as official or real student data.
- Languages / accessibility / design references: The official site offers English and Hindi (हिन्दी). Other requirements Unknown.
- Release-complete criteria: Unknown
## 2. Campus data sources

### Library (Mahatma Gandhi Central Library, MGCL)

- Catalog / OPAC name and URL: Web OPAC at http://opac.mgcl.iitr.ac.in/ . Its "My Account" link points to `/cgi-bin/koha/opac-user.pl`, so the catalog appears to run on **Koha** (inferred from the URL pattern, not stated by the library).
- Library website: https://mgcl.iitr.ac.in/ . FAQs: https://mgcl.iitr.ac.in/faqs.php
- API or integration documentation: None published by MGCL that I could find. Koha has standard REST and OAI/SRU interfaces, but whether MGCL enables them is Unknown. Ask the library.
- Required operations: search and availability are the realistic scope. The library FAQ says users search the OPAC, note the call number, and pick the book from the shelf.
- Reservation via authorized API: Unknown. Authentication would be a library member account (IITR students, faculty and staff are members once membership is activated at the circulation counter).
- Other library resources: eBooks portal http://ebooks.mgcl.iitr.ac.in ; eLibrary remote access https://elibrary.mgcl.iitr.ac.in/user#/home (credentials by request form); e-resources overview PDF https://mgcl.iitr.ac.in/uploads/ReadyReckoner.pdf
- "Live Seat Availability" is linked at `http://10.41.1.3/IIT/read.php`. This is a **private IP, so campus-network only**. It is not usable from Render.
- Stale links to avoid: the FAQ text still mentions `library.iitr.ac.in` and `lms.iitr.ac.in:8080` for account/fines. These look like legacy systems.
- Timings (from FAQ, verify before shipping): Mon-Fri 8:30 am-10:00 pm; weekends/holidays 9:45 am-6:30 pm; extended to midnight during exams.
- Contact: library@iitr.ac.in, +91-1332-285239
- Sanitized example / test environment: Unknown (public OPAC search works without login).
### Cafeteria / Mess

- Official menu page or PDF: **None found.** Each bhawan (hostel) runs its own mess (Wikipedia: "Each bhawan has a mess"). Individual bhawan sites exist, e.g. Azad Bhawan https://www.iitr.ac.in/azadbhawan/mess.html , but that page lists only the mess council and facilities, with no menu.
- Stable feed/API or documents only: Unknown. The only menus I found online were old third-party uploads (e.g. a 2016 Kasturba Bhawan menu on Scribd), which are not official or current.
- Menu change frequency / missing-menu behavior: Unknown. **[you / IITR to confirm]**
- Who to ask: Dean of Students Welfare (DoSW, https://www.iitr.ac.in/dosw/ , page did not render for me) and the Mess Warden / Mess Secretary of each bhawan. IMG's GitHub lists a `omniport-frontend-bhawan-app`; whether it exposes menus is unverified.
- Sanitized example: Unknown
### Events

- Official calendar/page URL: **No single public institute-wide events calendar found.** Events are scattered across department pages (e.g. https://civil.iitr.ac.in/CurrentEvent.aspx ), club/fest pages and the Channel i intranet.
- Calendar provider / public iCal / API: Unknown.
- Calendar IDs or feed links: Unknown.
- Institute-level dates that ARE official (from the Academic Calendar, see below): Convocation 2026 (19 or 26 Sep, final date to be notified), Sangram 3-4 Oct 2026, Thomso 9-11 Oct 2026, Institute Foundation Day 25 Nov 2026. One older copy of the calendar on a centre page shows Thomso as 23-25 Oct, so use the main PDF.
- Sanitized example: Unknown
### Academics

- Public academic calendar page: https://iitr.ac.in/Academics/Academic%20Calendar.html
- Autumn 2026-27 calendar (all programs except MBA): https://iitr.ac.in/Academics/static/Calendar/Autumn%202026-27/Autumn_Calander_2026-27_All_Programme_other_than_MBA.pdf . MBA version: https://iitr.ac.in/Academics/static/Calendar/Autumn%202026-27/Academic_Calendar_2026-27-MBA.pdf . Approved by the Senate (108th meeting, 18.02.2026) per the notification PDF.
- Key Autumn 2026-27 dates (all programs except MBA):
  - Classes begin 16 Jul 2026 (UG year I: 27 Jul)
  - Mid-term exams 10-15 Sep 2026
  - Last date of teaching 11 Nov 2026
  - End-term exams 13-24 Nov 2026
  - Foundation Day 25 Nov 2026
  - Grades communicated by 3 Dec 2026
  - UG winter vacation 5 Dec 2026-6 Jan 2027
  - Spring registration 7-8 Jan 2027; spring classes begin 11 Jan 2027
  - Re-exam/second exam for Autumn: 11-13 Jan 2027
  - Holidays listed in the PDF (e.g. Diwali 8 Nov, Guru Nanak's Birthday 24 Nov, Christmas 25 Dec)
- Spring 2026-27 calendar: not found yet; it should appear on the same page.
- Public handbook / regulations / timetables: Academic Affairs Office home https://iitr.ac.in/Academics/Home.html lists Academic Regulations, Programmes, Time Table, Exam Schedule, Fees. Department timetables are on department pages (e.g. Physics).
- SIS/LMS name: **Academic login** https://academics.iitr.ac.in and **OASIS** (Online Academic Support and Information System) https://queryportal.iitr.ac.in/ . Intranet: **Channel i**, https://channeli.in/ (built on open-source Omniport by IMG).
- API documentation for these: None public found. IMG (Information Management Group) maintains them; contact img@iitr.ac.in.
- Public vs student-specific: Calendar, holidays, programmes, fee structure and notifications are public. Registration, timetable by student, grades and attendance are behind login.
- Login/SSO method: Channel i account (restricted to enrolled students, faculty, staff, alumni). Details of any OAuth/SSO for third-party apps: Unknown. **[IMG to confirm]**
- Sanitized example: Unknown. The calendar PDFs above are good public test data.
### Notices

- Official notices page: https://iitr.ac.in/Academics/Notifications.html (categories: General, UG, PG, PhD). Recent items also appear under "What's New" on https://iitr.ac.in/Academics/Home.html (e.g. "UGTAs for Autumn Semester 2026-27", "Addition/Change of Courses (Autumn 2026-27)").
- Student noticeboard: **Channel i Noticeboard** (official digital noticeboard; has an iOS app by IMG). Login required.
- API, RSS/Atom, or pages/PDFs only: No RSS or public API found. The site is a CMS with dynamically loaded lists; notices are HTML pages and PDFs. A sitemap exists at https://iitr.ac.in/sitemap.txt .
- Identifying urgent notices: Unknown. **[you to decide]** (no official urgency flag found).
- Sanitized example: Unknown.
### Other campus services

- Placement and Internship Cell: https://pic.iitr.ac.in/ (Channel i login for students)
- Intern@IITR (SPARK): https://spark.iitr.ac.in
- Healthcare: https://iitr.ac.in/Resources/Healthcare/index.html
- Guest house booking: http://ghbooking.iitr.ac.in/
- Support / directory: https://www.iitr.ac.in/support/ , https://iitr.ac.in/support/td/
- Payments/fees: https://payment.iitr.ac.in/
- Wellness Centre: https://wellness.iitr.ac.in/
- Required operations / auth / examples for each: Unknown.
## 3. Access, privacy, and policies

All **[you / IITR to confirm]** unless noted.

- IIT Roorkee authorization to use each source/API: Not found. Public pages are readable, but I found no published permission for programmatic or third-party use.
- Authentication methods: Library OPAC: member account. Academics/Channel i: Channel i login. Public pages: none.
- Student-specific data in scope: Unknown. Note: the Channel i terms of service (as published by IMG) bar using the service for "accessing the Institute Database" or mass mailing, so any student-specific integration needs explicit written approval from IMG.
- Retention/deletion rules: Unknown
- Rate limits / terms: Unknown; the library site has a Terms and Conditions page https://mgcl.iitr.ac.in/tandc.php
- Who configures production secrets in Render/Vercel: Unknown (you)
## 4. MCP expectations

All **[you to decide]**. No public IITR requirement exists for these.

- MCP clients/hosts, transport, tool names: Unknown
- One MCP server per domain: Unknown. The five domains above map naturally to separate servers.
- Sources that must stay inaccessible to unauthenticated users: Grades, attendance, student timetable, library account/holds, Channel i content.
## 5. Deployment and operations

All **[you to confirm]**.

- Vercel / Render names or URLs, domains, origins, Render plan, logging, ownership: Unknown
## 6. Safe test material

- Public docs / URLs: all links above.
- Sandbox URL / test account: None found. Request from IMG (img@iitr.ac.in) and MGCL (library@iitr.ac.in).
- Synthetic examples: the Autumn 2026-27 calendar PDF; public OPAC search results.
- Edge cases to test: library seat-availability host unreachable (private IP); no cafeteria menu available; calendar PDFs with revised dates; Thomso date mismatch between PDF copies; notices list loaded dynamically; Hindi/English pages.
