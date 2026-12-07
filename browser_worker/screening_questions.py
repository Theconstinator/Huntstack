"""Why: the one scanner of a form's visible fields (label, kind, required, empty, options), plus the answers to the
common employer screening questions (start date, salary, German level, citizenship, notice period, work permit) from
the Profile, and the list of required fields still empty, so a form is never submitted with a question nobody answered.

UPSTREAM: a Playwright page and AdapterContext.candidate (Profile values via the gateway claim); page_helpers.type_into.
DOWNSTREAM: submit_flow.finish_application (empty_required_fields guard), adapters/karriere_at_form.py (per step) and
          adapters/generic_form_filler.py (scan_fields, locate_field, describe_field; answers before the model maps the rest).

Custom dropdowns (a button with aria-haspopup=listbox, as on karriere.at, or any non-input role=combobox) are scanned
as kind "select" with custom=True and no options until opened; they are answered by clicking the option and counted
as answered only once the trigger shows it. A dropdown still showing its placeholder is empty.

Rules: only an empty required field is answered, and only from a Profile value; the one default is the start date,
which becomes today (the owner's stated availability) when no available_from is set. Any other unknown or
unanswerable required question stays empty and the guard hands the job to a human. Only labels are logged.
"""
from __future__ import annotations

import logging
import re
from datetime import date
from typing import Optional

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import expect

from browser_worker.page_helpers import squash, type_into
from browser_worker.worker_types import AdapterContext

log = logging.getLogger("huntstack.worker")
# Why: first match wins, so citizenship and salary are tested before the broad German-level pattern.
QUESTION_RULES = (
    ("available_from", re.compile(r"beginn|eintritt|start\s*-?\s*(date|datum)|\bavailable\s+from|verf(ü|ue)gbar\w*\s+ab|"
                                  r"when\s+can\s+you\s+start|earliest\s+start|fr(ü|ue)hest\w*\s+(start|eintritt)", re.I)),
    ("salary_expectation", re.compile(r"gehalt|salary|compensation|verdienst", re.I)),
    ("citizenship", re.compile(r"staatsb(ü|ue)rger|staatsangeh(ö|oe)rig|citizenship|nationality", re.I)),
    ("notice_period", re.compile(r"k(ü|ue)ndigungsfrist|notice\s+period", re.I)),
    ("work_permit", re.compile(r"arbeitserlaubnis|arbeitsgenehmigung|aufenthaltstitel|work\s+(permit|authori[sz]ation)|"
                               r"right\s+to\s+work", re.I)),
    ("german_level", re.compile(r"deutsch(kenntnisse|niveau|level)?\b|german", re.I)),
)
_ISO_PLACEHOLDER = re.compile(r"yyyy-mm-dd|jjjj-mm-tt", re.I)
_DATE_INPUTS = (
    (re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$"), lambda m: date(int(m[3]), int(m[2]), int(m[1]))),
    (re.compile(r"^(\d{4})-(\d{2})-(\d{2})$"), lambda m: date(int(m[1]), int(m[2]), int(m[3]))),
)
_SELECT_PLACEHOLDER = re.compile(r"^\s*(ausw(ä|ae)hlen|bitte\s+(ausw|w)(ä|ae)hlen|please\s+select|select|choose|-+|\.{3})", re.I)
_SALARY_NUMBER = re.compile(r"\d{1,3}(?:[.,' ]\d{3})+(?!\d)|\d+")
_LISTBOX_WAIT_MS = 3000
_TEXT_KINDS = ("text", "email", "tel", "url", "number", "search", "textarea")
_ANSWERABLE_KINDS = _TEXT_KINDS + ("date", "select")

# Why: one scan of every visible control, tagged data-hs-idx (and data-hs-opt per radio option) so it can be found
#      again, with its label, whether it is required (attribute, aria-required, label ending in "*" or "(erforderlich)")
#      and whether it is still empty (select on its placeholder option, file input without files, unchecked checkbox,
#      radio group with nothing chosen, custom dropdown showing its placeholder). File inputs are always listed,
#      because upload buttons hide the real input; `visible` says whether the input or its label shows.
_FIELDS_JS = """([placeholderPattern]) => {
  const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const clean = s => (s || '').trim().replace(/\\s+/g, ' ');
  const labelText = l => { const c = l.cloneNode(true);
    c.querySelectorAll('select,input,textarea,option').forEach(n => n.remove()); return clean(c.textContent); };
  const labelOf = e => {
    let l = (e.labels && e.labels[0]) ? labelText(e.labels[0]) : '';
    if (!l && e.getAttribute('aria-labelledby'))
      l = e.getAttribute('aria-labelledby').split(/\\s+/).map(id => { const n = document.getElementById(id); return n ? labelText(n) : ''; }).join(' ');
    if (!l) l = clean(e.getAttribute('aria-label'));
    for (let up = e.parentElement, i = 0; !l && up && i < 2; up = up.parentElement, i++) {
      if (up.querySelectorAll('input:not([type=hidden]),select,textarea').length > 1) break;
      const lab = up.querySelector('label,legend'); if (lab) l = labelText(lab);
    }
    return clean(l);
  };
  const skip = e => e.closest('[id*=onetrust],[id*=cookie],[class*=cookie],[class*=onetrust],[class*=g-recaptcha],[class*=cf-turnstile]');
  const ph = new RegExp(placeholderPattern, 'i');
  document.querySelectorAll('[data-hs-idx],[data-hs-opt]').forEach(e => { e.removeAttribute('data-hs-idx'); e.removeAttribute('data-hs-opt'); });
  const out = []; const groups = {}; let n = 0;
  const controls = e => e.querySelectorAll('input:not([type=hidden]),select,textarea,button[aria-haspopup=listbox],[role=combobox]').length;
  // Why: a custom dropdown's visible label sits in a sibling block above it (the sr-only <label> has no "*"), so walk
  //      up while the ancestor still holds only this control and take the first non-empty text outside the control.
  const customLabel = e => {
    for (let up = e.parentElement, i = 0; up && i < 3 && controls(up) <= 1; up = up.parentElement, i++) {
      const c = up.cloneNode(true);
      c.querySelectorAll('button,[role=listbox],[role=combobox],label.sr-only,.sr-only,svg').forEach(n => n.remove());
      const t = clean(c.textContent); if (t) return t;
    }
    const ids = (e.getAttribute('aria-labelledby') || '').split(/\\s+/).filter(id => id && id !== e.id);
    const named = ids.map(id => { const n = document.getElementById(id); return n ? clean(n.textContent) : ''; }).join(' ');
    return clean(named || e.getAttribute('aria-label'));
  };
  for (const e of document.querySelectorAll('input,select,textarea,button[aria-haspopup=listbox],[role=combobox]')) {
    const isCustom = !/^(INPUT|SELECT|TEXTAREA)$/.test(e.tagName);
    const type = isCustom || e.tagName === 'SELECT' ? 'select' : (e.type || 'text').toLowerCase();
    if (['hidden','submit','button','image','reset'].includes(type) || e.disabled || skip(e)) continue;
    if (e.name && /recaptcha|captcha|turnstile/i.test(e.name)) continue;
    const lab = e.labels && e.labels[0];
    const visible = vis(e) || (type === 'file' && !!lab && vis(lab));
    if (!visible && type !== 'file') continue;
    const label = (isCustom ? customLabel(e) : labelOf(e)) || clean(e.getAttribute('placeholder')) || e.name || '';
    const required = e.required || e.getAttribute('aria-required') === 'true' || /\\*\\s*$|\\((erforderlich|required)\\)/i.test(label);
    if (type === 'radio') {
      const key = e.name || ('r' + n);
      if (!groups[key]) {
        const fs = e.closest('fieldset'), legend = fs && fs.querySelector('legend'), rg = e.closest('[role=radiogroup]');
        groups[key] = {idx: String(n++), kind: type, label: legend ? labelText(legend) : (rg ? clean(rg.getAttribute('aria-label')) : ''),
          placeholder: '', name: key, required, empty: true, visible, options: []};
        out.push(groups[key]);
      }
      const g = groups[key]; e.setAttribute('data-hs-idx', g.idx); e.setAttribute('data-hs-opt', String(g.options.length));
      g.options.push(labelOf(e) || e.value); g.required = g.required || required; g.empty = g.empty && !e.checked;
      continue;
    }
    let empty, options = [];
    if (isCustom) {
      const shown = clean(e.innerText || e.textContent);
      empty = !shown || ph.test(shown);
    } else if (type === 'select') {
      options = [...e.options].filter(o => o.value && !o.disabled).map(o => clean(o.text));
      const picked = e.selectedIndex < 0 ? null : e.options[e.selectedIndex];
      empty = !e.value || (picked !== null && (picked.disabled || picked.hidden || (e.selectedIndex === 0 && ph.test(clean(picked.text)))));
    } else if (type === 'file') empty = !(e.files && e.files.length);
    else if (type === 'checkbox') empty = !e.checked;
    else empty = !e.value.trim();
    const idx = String(n++); e.setAttribute('data-hs-idx', idx);
    const numeric = type === 'number' || /^(numeric|decimal)$/i.test(e.getAttribute('inputmode') || '') || /^(\\[0-9\\]|\\\\d)/.test(e.getAttribute('pattern') || '');
    out.push({idx, kind: type, label, placeholder: e.getAttribute('placeholder') || '', name: e.name || '', required, empty, visible, options, numeric, custom: isCustom});
  }
  return out;
}"""


def scan_fields(page) -> list[dict]:
    """Why: the form's fields with label, kind, required, empty, visible and options, tagged for lookup by locate_field."""
    return page.evaluate(_FIELDS_JS, [_SELECT_PLACEHOLDER.pattern])


def locate_field(page, field: dict, option_index: Optional[int] = None):
    """Why: finds a scanned field again by its data-hs-idx tag (and the radio option's data-hs-opt)."""
    selector = f"[data-hs-idx='{field['idx']}']"
    if option_index is not None:
        selector += f"[data-hs-opt='{option_index}']"
    return page.locator(selector).first


def describe_field(field: dict) -> str:
    """Why: a short readable name for a field, without a trailing required star, for needs_human notes and logs."""
    return (field["label"].rstrip(" *") or field["placeholder"] or field["name"] or field["kind"])[:60]


def empty_required_fields(page) -> list[str]:
    """Why: the labels of visible required fields that are still empty (the pre-submit guard in submit_flow)."""
    return [describe_field(f) for f in scan_fields(page) if f["required"] and f["empty"] and f["visible"]]


def question_kind(field: dict) -> Optional[str]:
    """Why: which Profile-backed question a field asks, from its label (placeholder or name when it has none)."""
    text = field["label"] or field["placeholder"] or field["name"]
    return next((kind for kind, pattern in QUESTION_RULES if pattern.search(text)), None)


def pick_option(options: list[str], wanted: str) -> Optional[str]:
    """Why: the first option text containing one of the comma-separated wanted values (case-insensitive substring),
    trying the values in the order given ("Muttersprache, C2" prefers Muttersprache); None when nothing matches,
    so nothing is guessed."""
    for choice in (w.strip().lower() for w in wanted.split(",")):
        for text in options:
            if choice and choice in text.lower():
                return text
    return None


def _parse_date(value: str) -> Optional[date]:
    """Why: reads the Profile's available-from value (dd.mm.yyyy or yyyy-mm-dd); None when it is neither."""
    for pattern, build in _DATE_INPUTS:
        m = pattern.match(value.strip())
        if m:
            try:
                return build(m)
            except ValueError:
                return None
    return None


def _date_text(when: date, field: dict) -> str:
    """Why: formats a date the way the field wants it: yyyy-mm-dd for type=date or an ISO placeholder, else dd.mm.yyyy."""
    if field["kind"] == "date" or _ISO_PLACEHOLDER.search(field["placeholder"]):
        return when.isoformat()
    return when.strftime("%d.%m.%Y")


def _answer_text(kind: str, field: dict, candidate) -> str:
    """Why: the text to put into a field for a known question; "" when the Profile has nothing usable. A German
    level preference list gives its first entry to a text field; the start date defaults to today when unset."""
    value = getattr(candidate, kind, "").strip()
    if kind == "german_level" and field["kind"] != "select":
        return value.split(",")[0].strip()
    if kind == "salary_expectation" and field.get("numeric"):
        m = _SALARY_NUMBER.search(value)  # a number-only field takes "55000" from "EUR 55,000 gross per year"
        return re.sub(r"\D", "", m[0]) if m else ""
    if kind != "available_from":
        return value
    when = _parse_date(value) if value else date.today()
    if when is not None:
        return _date_text(when, field)
    return value if field["kind"] in _TEXT_KINDS else ""  # an unrecognised format is typed as written, never into a date input


def _write_listbox(trigger, page, text: str) -> bool:
    """Why: answers a custom dropdown the way a person does (open it, click the matching option) and reports True only
    once the trigger itself shows that option, never on the click alone."""
    trigger.click()
    controls = trigger.get_attribute("aria-controls")
    options = page.locator(f"[id='{controls}'] [role=option]" if controls else "[role=listbox]:visible [role=option]")
    try:
        options.first.wait_for(state="visible", timeout=_LISTBOX_WAIT_MS)
    except PlaywrightTimeoutError:
        page.keyboard.press("Escape")
        return False
    texts = [squash(t) for t in options.all_inner_texts()]
    choice = pick_option(texts, text)
    if choice is None:
        page.keyboard.press("Escape")
        return False
    options.nth(texts.index(choice)).click()
    try:
        expect(trigger).to_have_text(re.compile(rf"^\s*{re.escape(choice)}\s*$", re.I), timeout=_LISTBOX_WAIT_MS)
    except AssertionError:
        return False
    return True


def _write_answer(page, field: dict, text: str) -> bool:
    """Why: puts the answer into the field (native select by option text, custom dropdown by clicking, date input
    filled, anything else typed) and returns True only when the field then shows it; False when no option matches."""
    target = locate_field(page, field)
    if field["kind"] == "select" and field.get("custom"):
        return _write_listbox(target, page, text)
    if field["kind"] == "select":
        option = pick_option(field["options"], text)
        if option is None:
            return False
        target.select_option(label=option)
        return squash(target.evaluate("e => e.options[e.selectedIndex].text")) == option
    if field["kind"] == "date":
        target.fill(text)
        return target.input_value() == text
    return type_into(target, text)


def answer_screening_questions(ctx: AdapterContext) -> None:
    """Why: answers every empty required field that asks a known question and has an answer, and logs the labels."""
    answered = []
    for f in scan_fields(ctx.page):
        kind = question_kind(f) if f["empty"] and f["required"] and f["kind"] in _ANSWERABLE_KINDS else None
        text = _answer_text(kind, f, ctx.candidate) if kind else ""
        if text and _write_answer(ctx.page, f, text):
            answered.append(describe_field(f))
    if answered:
        log.info("screening questions answered: %s", "; ".join(answered))
