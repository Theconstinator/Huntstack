# Phase 3: browser worker design

> **Owner decisions (2026-12-07). They override anything below that says otherwise.**
> - **karriere.at "Bewerbung mit Profil" is fully automated** (decision 2, option b). No assisted mode for it.
> - **Captcha widgets are never touched.** The worker submits only if the widget passes by itself; otherwise the status is `needs_captcha`.
> - **Automatic submission, no approval step**, when Settings `dry_run` is FALSE (replaces the `review` mode, `awaiting_approval` and `approved` states of decision 6). When `dry_run` is TRUE the worker fills the form but never submits: status `filled_dry_run` plus a screenshot.
> - **LinkedIn and StepStone are never automated.**
> - **The worker runs on the owner's Mac.**
> - **Gateway instead of worker-side Google API.** The worker has no Google OAuth client and no Sheets, Drive or Gmail code. It calls the n8n workflow `Worker gateway` (`claim`, `result`, `llm` webhooks, header auth), which reads and writes the Sheet, exports the CV PDF, uploads screenshots and forwards model calls to the LLM Router (role `fast` only, capped per day). There is no email-code endpoint: a job that needs a 2FA or verification mail ends as `needs_human`. This replaces the sections "Accounts and credentials" (Google OAuth part), "2FA and verification mails via Gmail", "Model-agnostic layer", the PDF export in "Getting the PDF and the letter", and `sheet.py`, `drive.py`, `gmail.py` and `llm.py` below (each is marked **Superseded**), and the "Why not call the n8n router over a webhook" argument (accepted: the gateway uses n8n executions). Status names and endpoints: see README, section "Phase 3".
> - Phase 0 and the queue (`queued_portal`, `apply_url`, `cv_doc_id`, `worker_lock`, `worker_note`) are built in n8n; channel rules live in `n8n/src/shared/apply_channels.js` and automatable channels are fixed there, not in a Settings key `worker_channels`.

Status: the queue (Phase 0), the n8n Worker gateway and the worker are built but not live: nothing is uploaded or activated, and no real application has been sent. Date of research: 2026-12-07.
Not legal advice: the terms-of-service reading below is a plain reading of public pages.

## Decisions the owner must make first

1. **Volume target vs supply.** The pipeline currently produces about 12-13 candidate jobs per weekday
   (two days of data: 7 email applications, 18 portal rows). Automating every portal row still gives about
   13 a day, not 25-50. Reaching 25+ needs more sources, a higher `daily_cap` and possibly a lower
   `fit_floor`. That is Job Agent work, not worker work. Decide whether to do it before, with or after the worker.
2. **karriere.at "Bewerbung mit Profil" (33% of portal rows).** Its terms ban "automatisierte Auswertung"
   of the platform and allow account suspension. Choose: (a) assisted mode, recommended: the worker prepares
   everything and opens the form, and the owner clicks; (b) full automation, accepting the risk of losing the
   account on the main job source; (c) ask karriere.at for written permission first.
3. **What counts as a captcha.** Personio pages carry Cloudflare Turnstile, softgarden carries Friendly
   Captcha and SuccessFactors carries reCAPTCHA. These often pass on their own in a normal browser.
   - Strict rule: any captcha widget sends the job to the human queue. Little gets fully automated.
   - Recommended rule: the worker never touches a widget, never uses stealth plugins or solver services, and
     submits only when the widget already reports itself passed. Any visible challenge goes to the human queue.
4. **Accounts per employer.** Workday, eRecruiter and often SuccessFactors need a separate candidate account
   for every employer (tenant). "One account per site, created once by the owner" does not fit these. Choose:
   send these to the human queue (recommended for now), or let the worker create tenant accounts with
   generated passwords kept in the Keychain. Account creation means accepting each tenant's terms.
5. **Consent checkboxes.** Most forms require ticking a privacy consent for the application itself.
   Decide whether the worker may tick mandatory consent boxes that cover only processing this application.
   Talent-pool, job-alert and newsletter boxes are never ticked. A form that makes one of them mandatory
   goes to the human queue.
6. **Approval gate.** Start in `review` mode: the worker fills the form and takes a screenshot, the owner
   approves in the Sheet, and the next run submits. Choose when to switch a channel to `auto`.
   Suggestion: after 20 clean approvals on that channel.
7. **Excluded channels.** Recommendation: never automate LinkedIn or StepStone (both ban bots explicitly).
   Confirm.

## 1. Terms of service and robots.txt

Verdicts: **prohibited** means the user terms ban it in words that cover this use. **Unclear** means the
terms exist but do not clearly reach a candidate submitting their own application. **No candidate terms**
means the vendor has none for applicants, so the employer's own page terms govern.

| Channel | Verdict | Basis | robots.txt for the apply host |
| --- | --- | --- | --- |
| karriere.at (Bewerbung mit Profil) | Unclear, leaning prohibited | Nutzungsbedingungen §2.8.3: "Sämtliche Formen der automatisierten Auswertung unserer Plattform sind verboten." §2.8.5 allows account suspension for serious breaches. "Auswertung" (analysis) fits scraping better than submitting, but suspension is at karriere.at's discretion. §2.4.1 lets the user replace the generated CV with their own file before sending. https://www.karriere.at/nutzungsbedingungen | `www.karriere.at`: `User-agent: *` with empty `Disallow` (all allowed). `bewerben.karriere.at/robots.txt` returns 404 |
| StepStone | Prohibited | Nutzungsbedingungen §4.3.4 bans scraping. §4.3.5 bans bots, scripts, plugins and extensions that perform actions such as sending messages. §4.9 allows exclusion from the platform. https://www.stepstone.at/Ueber-StepStone/rechtliche-hinweise/nutzungsbedingungen/ | Blocked by Akamai for non-browser clients (403 on robots.txt) |
| LinkedIn Easy Apply | Prohibited | User Agreement §8.2 bans bots and unauthorised automated methods (https://www.linkedin.com/legal/user-agreement). The help page on prohibited software says third-party automation can get an account restricted (https://www.linkedin.com/help/linkedin/answer/a1341387). Restriction risk is real and has no published thresholds | `Disallow: /job-apply/` and `/jobs/view/externalApply/` |
| Personio | No candidate terms | Vendor terms are between Personio and employers. Pages carry Cloudflare Turnstile | `Allow: /` |
| softgarden | No candidate terms | Per-employer privacy notices only. Application page carries Friendly Captcha and an optional account | robots.txt returns 401 |
| rexx systems | No candidate terms | Per-employer portals | `User-agent: *` with no rules |
| eRecruiter (epunkt, `*.bewerberportal.at`) | No candidate terms | Per-employer portal with login or registration | `Disallow: /Login/` and `/Register/` (crawling rule; a submission is not crawling, but noted) |
| SAP SuccessFactors | No candidate terms | General SAP site terms only. Page carries reCAPTCHA | `Allow: /` (employer host seen) |
| Workday | No candidate terms | General Workday site terms cover workday.com only. Tenant account required | Tenant robots allows the job paths |
| Greenhouse | Unclear | The My Greenhouse user agreement §3 bans automated means. Whether it reaches a plain job-board application is unclear. https://my.greenhouse.io/users/agreement | Not checked (no rows seen) |
| join.com | Unclear | Its terms for companies ban accounts registered by bots. Candidates are not parties. https://join.com/terms | Not checked (no rows seen) |
| onlyfy, Lever | No candidate terms found | | Not checked (no rows seen) |

Two consequences:
- The existing Job Agent already fetches karriere.at listing and posting pages automatically. That is closer to
  "automatisierte Auswertung" than submitting is. Today it runs logged out from n8n Cloud. Automating the
  owner's logged-in karriere.at account would tie automated activity to an identifiable account.
- ATS pages that deploy a captcha are telling you that the vendor or employer wants humans. The recommended
  captcha rule (decision 3) respects that: no evasion, and any visible challenge goes to the owner.

## 2. Market map: where the "Apply manually" rows lead

Sample: all 18 rows with reason `needs portal or LinkedIn` from 2026-12-06 and 2026-12-07. Each posting page
was fetched. karriere.at embeds `applyAction.applyButton.applyUrl` and `isSmartApplyJob` in the page JSON,
so the channel is machine-readable. Redirects were followed to the final host.

| Rank | Channel | Rows | Share | Account needed | Captcha seen |
| --- | --- | --- | --- | --- | --- |
| 1 | karriere.at Bewerbung mit Profil (`isSmartApplyJob: true`) | 6 | 33% | karriere.at login | Unknown (form is JS-only) |
| 2 | Personio (`*.jobs.personio.de/.com`) | 3 | 17% | No | Cloudflare Turnstile |
| 3 | rexx (company subdomain) | 2 | 11% | No | None in HTML |
| 3 | eRecruiter (`*.bewerberportal.at`, company domains) | 2 | 11% | Yes, per employer | None in HTML |
| 5 | softgarden | 1 | 6% | Optional | Friendly Captcha |
| 5 | SAP SuccessFactors (via a redirect service) | 1 | 6% | Varies | reCAPTCHA |
| 5 | Workday | 1 | 6% | Yes, per employer | Not checked |
| 5 | Broadbean / aplitrak (recruitment agency) | 1 | 6% | No | Not checked |
| 5 | Company's own form | 1 | 6% | No | None in HTML |

Notes:
- StepStone produced 0 rows and LinkedIn is not a source. The reason text "needs portal or LinkedIn" is a label,
  not a measurement.
- 18 rows is a small sample. The top two ranks are fairly solid; ranks 3-5 could reorder with more data.
- Coverage by build order: Personio 17% → + rexx and softgarden 34% → + karriere.at, if decided, 67% →
  the generic filler for the tail.

## 3. Architecture

### Where it runs: the owner's Mac, under launchd

| Option | Cost | IP reputation and captchas | Reliability | Verdict |
| --- | --- | --- | --- | --- |
| Owner's Mac, launchd | 0 | Residential Vienna IP and a real Chrome profile. Likely the fewest challenges (inferred, not measured) | Only runs while the Mac is awake: use `pmset repeat wake` plus `caffeinate -i`, and launchd runs missed jobs on wake | **Recommended** |
| Small VPS (e.g. 2 vCPU, 4 GB) | about €5-10/month | Datacenter IP: more Turnstile and reCAPTCHA challenges, and some ATS block it outright | Always on | Fallback only |
| Hosted browser service | about $20-100+/month | Datacenter or proxy IPs. These services sell stealth and captcha solving, which would have to stay off | Good | No. It also puts credentials and CVs with a third party (karriere.at §2.8.4 bans passing login data to third parties) |

The owner is at the Mac for the daily human-finish session anyway (see Captcha queue).

### Shape

> **Superseded in part:** `sheet.py`, `drive.py`, `gmail.py` and `llm.py` do not exist; the gateway does that work.

```
worker/                      (new top-level dir, Python 3.12, Playwright, uv for deps)
  main.py                    CLI: run | session | doctor
  sheet.py                   Sheets read/claim/write-back, Log rows
  drive.py                   Doc → PDF export, proof upload
  gmail.py                   code/link fetch (read-only)
  llm.py                     provider-neutral router (mirrors n8n LLM Router rules)
  secrets.py                 macOS Keychain via `keyring`
  checks.py                  pre-submit checks (company, attachments, opt-ins, required fields)
  journal.py                 local SQLite idempotency journal
  adapters/base.py           Adapter interface: detect, open, fill, verify, submit, confirm
  adapters/personio.py, rexx.py, softgarden.py, karriere.py (assisted), generic.py (LLM mapping)
  tests/                     synthetic local HTML forms + unit tests
```

Personal data (form answers, profile) stays in the private Sheet, the Keychain or `~/.huntstack/`, never in `worker/`.

### Picking up work

> **Superseded:** the queue is built as described in README "Phase 3" (statuses `queued_portal` -> `claimed` -> result status; `claimed_at`, `proof_link`, `worker_channels`, `awaiting_approval`, `approved` and the 30-minute claim expiry below were not built). A claim sets the row to `claimed` with a `worker_lock`, and a `claimed` row is never re-queued automatically: the Evening summary lists rows stuck in `claimed`.

Use the `Applications` tab as the queue, so there stays one status column:

1. **Job Agent change (Phase 0).** `extract_job_descriptions.js` already holds the posting HTML. It also reads
   `applyAction.applyButton` and sets `job.apply_url` and `job.apply_channel`. The channel comes from the final
   host pattern: `karriere`, `personio`, `rexx`, `softgarden`, `erecruiter`, `successfactors`, `workday`,
   `other`. A `bewerben.karriere.at` link with `isSmartApplyJob: true` maps to `karriere`.
2. On the `Apply by email?` false branch, if `apply_channel` is listed in the new Settings key `worker_channels`,
   process_job appends an Applications row with status `queued_portal`, `platform` = channel and `apply_url`.
   Otherwise it appends to Apply manually as today. Cooldown, re-apply and Inbox triage keep working, because
   they already read Applications.
3. New Applications columns: `apply_url`, `claimed_at`, `proof_link`, `worker_note`.
4. Worker status lifecycle:

```
queued_portal → claimed → filled           (review mode, or dry_run: screenshot, nothing sent)
                        → awaiting_approval → (owner sets) approved → claimed → applied
                        → applied           (auto mode)
                        → needs_captcha | needs_human  (also appended to Apply manually with the reason)
                        → failed            (worker_note says why; retried at most 2 times on transient errors)
                        → submitted_unconfirmed (clicked, but no confirmation detected: never retried)
```

5. **Claiming.** Only one worker runs, on one Mac, so a local file lock (`fcntl`) is the real lock.
   `claimed_at` is for visibility and crash recovery: a claim older than 30 minutes with no journal entry
   returns to `queued_portal`. A compare-and-swap lock in Sheets is unnecessary while there is one worker.
6. Evening summary: also count `queued_portal`, `filled`, `awaiting_approval`, `needs_*` and `applied` from
   the worker.

### Getting the PDF and the letter

> **Superseded for the PDF:** the gateway exports the CV Doc as PDF and sends it base64 in the claim response, after the same company-name guard. The worker does not call Drive.

- Letter: the `cover_letter` column of the row.
- PDF: the worker exports `cv_link` (the Google Doc) with Drive `files/{id}/export?mimeType=application/pdf`,
  as process_job does. It names the file `<CV name>_<companyForFileName(company)>.pdf` and refuses to continue
  if the Doc's name does not contain the company, the same guard as `name_pdf_and_check_company.js`.
- The file goes in a temp dir and is deleted after the run. `.gitignore` already blocks `*.pdf`.
- `normCompany` and `companyForFileName` are ported to Python. A shared JSON file of test vectors is run by both
  the JS build and the Python tests, so the two copies cannot drift.
- Forms that want the letter as a file get a PDF rendered from the letter text, named the same way.

### Adapters: hand-written for the top channels, generic for the tail

- Hand-written adapters for Personio, rexx, softgarden, and karriere.at in assisted mode. Their forms are
  stable per vendor and selectors are cheap to keep up. They use no model except for free-text screening
  questions.
- `generic.py` for the tail:
  1. Read the form's accessibility tree into a field list (label, type, options, required).
  2. The `fast` model maps each field to a profile key, a literal, or `ASK_HUMAN`.
  3. Playwright fills the fields deterministically.
  4. Read the values back.
  Generic forms are never auto-submitted: always `awaiting_approval`.
- Answers come from a private `Form answers` tab (key/value): address, phone, salary expectation per CV variant,
  earliest start, notice period, work permit, driving licence, links. Yes/no eligibility and salary answers come
  only from this tab, never from a model. A required field with no answer gives `needs_human`.
- Free-text screening questions ("Why us?"): the `writer` model answers from the fact bank, with the existing
  letter checks (umlauts, unsupported claims, self-undermining). If unsure, it gives `ASK_HUMAN`.

### Accounts and credentials

> **Superseded for Google:** the worker has no Google OAuth client; only the ATS passwords below apply.

- Passwords, the Google OAuth refresh token and LLM API keys live in the macOS Keychain (`keyring`,
  service `huntstack-worker`, account = host). On a VPS fallback, use an `age`-encrypted file whose key is
  supplied at boot. Nothing goes in the repo or `.env`.
- The browser profile is a persistent Playwright context with `channel="chrome"` at `~/.huntstack/chrome-profile`,
  so logins persist and logins are rare.
- Google access: a Google Cloud OAuth desktop client owned by the owner, with scopes `spreadsheets`,
  `drive.readonly` (Doc export), `drive.file` (proof uploads) and `gmail.readonly`. Set the consent screen to
  **In production**: in "Testing" status refresh tokens expire after 7 days and the worker would stop weekly.
  The unverified-app warning is acceptable for single-user use.

### 2FA and verification mails via Gmail

> **Superseded:** the `code` endpoint was removed (it let the worker read the owner's mail). A job that needs an emailed code or link ends as `needs_human`.

- `gmail.wait_for(sender_domains, since, timeout=10min)` polls `messages.list` with
  `from:(<domains>) newer_than:15m` every 15 s. It extracts a 4-8 digit code or a verification link.
- Only links whose host is on the channel's allowlist (the ATS or tenant host) are opened. Anything else goes to
  `needs_human`.
- Read-only scope: the worker never sends, labels or deletes mail. Inbox triage stays the only mail writer.

### Captcha queue (the brief's "solve once a day" needs a change)

Captcha tokens expire within minutes (reCAPTCHA about 2 minutes, Turnstile about 5), so the owner cannot solve a
queue of detached captchas once a day. The queue therefore holds jobs, not captchas:

- An unattended run that meets a visible challenge sets `needs_captcha` and moves on.
- `worker session` runs once a day in a headed Chrome window, with the owner at the Mac. For each `needs_captcha`
  and `approved` job it re-fills the form, runs the pre-submit checks, then pauses at the captcha. The owner
  solves it, or presses Enter in the terminal if it already passed. The worker re-checks and submits.
  Assisted karriere.at jobs use the same session: the worker opens the form and shows the PDF path and letter,
  and the owner submits.
- Expected owner time: about 1-2 minutes per job.
- The worker never clicks inside a captcha frame, never uses solver services, and never uses stealth or
  fingerprint patches.

### Pre-submit checks (all must pass, else `needs_human`)

1. **Company and title.** The page's employer name and job title, read from the form header or the ATS JSON,
   match the row: `normCompany` equal, or a token overlap of at least 0.8 with title similarity of at least 0.6.
   A recruitment agency (aplitrak and others) is matched against the agency name with a flag.
2. **Attachments.** Remove every file already attached in the form or stored in a profile (karriere.at stored CV,
   ATS profile resumes). Upload exactly this job's CV PDF (and letter PDF if asked). Read back the listed file
   names: each must contain the company part.
3. **Letter.** It contains the target company name and no other company from the Companies tab. Language matches
   the row.
4. **Opt-ins.** Every checkbox or toggle whose label matches job alerts, newsletter, talent pool, "für weitere
   Stellen", "Evidenz", "Jobabo" or "Job-Agent" is unchecked. If such a box is required, the job goes to
   `needs_human`. Mandatory privacy consent is ticked only if decision 5 allows it.
5. **Completeness.** Every required field has a value, and no value is a placeholder or `ASK_HUMAN`.
6. A full-page screenshot is taken immediately before the submit click.

### Pacing and limits

- New Settings key `worker_daily_cap`: start at 5, then 15, then up to the owner's target.
- At least 3 minutes between submissions and at most 1 submission per employer tenant per day (the 30-day
  cooldown already covers this).
- Runs at about 09:30, 11:30, 14:00 and 16:00 on weekdays.
- Pacing is for politeness and stability, not disguise. Use Playwright's normal `fill`, plus `press_sequentially`
  only where a widget needs real key events. No fake mouse jitter or keystroke timing.
- Stop the run on 2 consecutive failures on the same channel, or on any HTTP 403/429 or block page, and report it.

### Proof, idempotency, logging

- **Proof.** Screenshots before and after submit, plus the HTML of the confirmation page. They go to a private
  `proof/` subfolder of `applications_folder` (`drive.file` upload) with a link in `proof_link`. A local copy is
  kept for 90 days and then deleted.
- **Idempotency.** A local SQLite journal `~/.huntstack/journal.db` keyed by row `id` records
  `filled → submitting → submitted`. `submitting` is written before the click.
  - A crash after `submitting` gives `submitted_unconfirmed`, and the job is never re-submitted. The Inbox triage
    acknowledgement mail later confirms it.
  - Before any submit, the worker also re-reads the Sheet row and the journal.
- **Confirmation.** The adapter checks a URL or text pattern. The generic adapter asks the `fast` model to
  classify the post-submit page text (`confirmed` / `error` / `unknown`).
- **Logging.** One `Log` row per LLM call (same columns as the router; `workflow` = `Browser worker`) and one per
  submission (`step` = `submit:<channel>`, `cost_usd` = 0, `note` = outcome). Uncaught errors are mailed to
  `error_report_email`, as the n8n error handler does.

### Dry run

> **Superseded:** the gate is Settings `dry_run` only (see the top of this file); status `filled_dry_run`, not `filled`. A dry run still uploads the CV and contact data to the employer's ATS when the form has file or contact fields that are filled, because nothing is sent only at the final click.

The worker submits only if `dry_run` is FALSE, the channel is in `worker_channels`, the channel's mode is `auto`
(or the row is `approved`), and the CLI was not started with `--dry-run`. Otherwise it fills the form, takes the
screenshot, sets `filled`, and stops before the click. The submit call sits behind one function, `Adapter.submit()`,
which checks all four conditions itself (defence in depth).

### Model-agnostic layer

> **Superseded:** no `worker/llm.py`. The worker posts to the gateway `llm` endpoint (role `fast`, at most `worker_llm_daily_cap` calls a day) and the LLM Router logs each call under workflow "Worker gateway".

`worker/llm.py` reads the `Models` tab (roles `fast` and `writer` mapped to provider, model and prices) and calls
`anthropic`, `openai`, `openrouter` or `gemini` over HTTP. It mirrors the router rules: JSON-only answers with a
schema, one retry on invalid JSON, a per-job cost cap (`cost_cap_per_app`), em dash and middle dot removal, and
a Log row per call.

Why not call the n8n router over a webhook: every model call would be an n8n Cloud execution. At about 5 calls
per application × 50 per day, that would use up a small plan's monthly execution quota. It would also expose a
new public endpoint.

Accepted risk: two routers can drift. Mitigation: shared prompt files under `n8n/src/prompts/`, and one smoke
test that runs both.

### Error handling

| Error | Status | Retry |
| --- | --- | --- |
| Transient (timeout, navigation error, 5xx) | `failed` | Up to 2 times in later runs |
| Posting closed or expired | `failed` with note `closed` | None |
| Selector missing (adapter broken) | `needs_human` | The channel is paused automatically after 2 in a row and the owner is mailed |
| Login failure | Channel paused; the password is never retried more than once | None |
| Anything unclassified | `needs_human` | None |

## 4. Phased build plan

| Phase | Scope | Acceptance tests | Effort |
| --- | --- | --- | --- |
| 0 | Job Agent: `apply_url` and `apply_channel` from posting JSON, `queued_portal` branch behind `worker_channels` (empty means no change), new Applications columns, evening summary counts | A replayed run on saved posting HTML classifies the 18 sampled channels correctly. With `worker_channels` empty, output is identical to today | 1 day |
| 1 | Worker skeleton (Sheet claim and write-back, Drive PDF export, Keychain, journal, Log, launchd plist), Personio adapter, **dry run only** | A synthetic Personio-like form on localhost is filled, all checks pass, and no submit happens. Wrong-company and stale-attachment fixtures are rejected. 5 live Personio rows reach `filled` with screenshots the owner accepts | 4 days |
| 2 | Review mode, `worker session` (headed, human-finish queue), real submit for Personio, confirmation detection, `submitted_unconfirmed` path | 10 approved Personio submissions with a confirmation page, a matching acknowledgement mail and 0 duplicates. A kill -9 during submit gives `submitted_unconfirmed` and no re-submit | 2 days |
| 3 | rexx and softgarden adapters, karriere.at assisted mode (or the full adapter if decision 2 says so), Gmail code and link fetcher | Each adapter has a synthetic test plus 5 live dry runs. The opt-in fixture (talent pool box pre-ticked) ends unticked, or `needs_human` if required | 3-4 days |
| 4 | Generic LLM field mapper for the tail (review-only), `Form answers` coverage report | 10 tail forms: at least 70% reach `awaiting_approval` with every field correct on owner review, and the rest are `needs_human` with a clear reason. 0 eligibility answers come from the model | 4-5 days |
| 5 (optional) | Per-tenant accounts (Workday, eRecruiter) if decision 4 allows | Account created, verification mail link followed, password in the Keychain | 3-5 days |

Total to Phase 3: about 10-11 working days. Phase 4 adds about a week.

### What the owner does by hand

- Make decisions 1-7.
- Create a Google Cloud project with an OAuth desktop client, set it to In production, and consent once on the Mac.
- Put the LLM API key(s) and any site passwords in the Keychain, using a one-off `worker secrets set` prompt.
- Create the karriere.at account (if used), plus any accounts decision 4 requires.
- Fill the `Form answers` tab.
- Approve every early submission, until the per-channel switch to `auto`.
- Run `worker session` once a weekday (about 10-20 minutes).
- Keep the Mac on power on weekdays, and allow the `pmset` wake schedule.

## 5. Risks and recommendation

| Risk | Likelihood / impact | Mitigation |
| --- | --- | --- |
| karriere.at account suspended | Medium if fully automated / high (main source) | Assisted mode; no logged-in automation without permission |
| Application sent to the wrong company, or with the wrong CV | Low / high | Company guard on the Doc name, the PDF name, the page header and the letter; attachments re-read before submit |
| Duplicate submission | Low / medium | Journal written before the click; `submitted_unconfirmed` is never retried |
| Model invents an answer (salary, permit, skills) | Medium / high | Eligibility answers only from `Form answers`; `ASK_HUMAN` default; letter checks reused |
| Adapters break when an ATS changes its UI | High over months / low | Auto-pause the channel and mail the owner; synthetic tests per adapter |
| Google refresh token stops working | Medium / medium | In-production consent screen; `worker doctor` checks tokens each morning |
| Mac asleep or offline | Medium / low | `pmset` wake; launchd runs missed jobs; the evening summary shows the queue size |
| Mass applying hurts reputation in a small market (same agencies and recruiters) | Medium / medium | Keep the fit floor; 30-day company cooldown; per-day cap |
| Screenshots hold personal data | Certain / low | Private Drive folder only; 90-day local retention; nothing in the repo |

**Recommendation:**
- Build the worker on the owner's Mac.
- Start with Phase 0 and Personio (Phases 1-2) in review mode, then add rexx and softgarden.
- Run karriere.at in assisted mode (the owner clicks submit in the daily session) unless karriere.at grants
  written permission.
- Exclude LinkedIn and StepStone from automation entirely: both ban bots in their user terms, and both would put
  the owner's own account at risk.
- Send per-tenant-account ATS (Workday, eRecruiter) to the human queue until volume justifies Phase 5.
- Do the source expansion from decision 1 in parallel. Without it the worker cannot reach 25 applications a day,
  however well it works.
