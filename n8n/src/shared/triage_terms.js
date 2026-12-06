// WHY: Inbox triage decides in two places what counts as an application mail: the Gmail search (server side, so only
//      a few mails are fetched) and the prefilter (exact check after fetching). Both read the same lists from here.
// UPSTREAM: none (pure function) fed with the settings object (triage_keywords, triage_ignore_senders); uses
//           settingList from shared/settings_rows.js.
// DOWNSTREAM: inbox_triage/plan_gmail_search.js, inbox_triage/prefilter_application_emails.js.
// @include shared/settings_rows.js

// Why: words that mark a mail as application related when they appear in its subject or sender name.
const DEFAULT_KEYWORDS = 'bewerbung,application,absage,leider,interview,vorstellungsgespräch,vorstellungsgespraech,einladung,candidate,kandidat,ihre unterlagen';
// Why: phrases specific enough to count even when they appear only in the body.
const STRONG_PHRASES = ['ihre bewerbung', 'your application', 'absage', 'vorstellungsgespräch', 'vorstellungsgespraech', 'interview'];
// Why: notification and newsletter senders that never carry application replies.
const DEFAULT_IGNORE_SENDERS = 'github.com, noreply.github.com, ycombinator.com';

// Why: the effective keyword, strong phrase and ignored sender lists for this run.
function triageTerms(settings) {
  return { keywords: settingList(settings.triage_keywords || DEFAULT_KEYWORDS), strong: STRONG_PHRASES,
    ignore: settingList(settings.triage_ignore_senders || DEFAULT_IGNORE_SENDERS) };
}
