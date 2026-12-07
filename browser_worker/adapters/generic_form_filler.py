"""Why: fallback for any ATS without its own adapter, and the "fill what is left" step the Personio adapter reuses.
It reads the visible form fields with their labels, asks the gateway's model which candidate field answers each
one, fills them, and sends anything it cannot answer to a human.

UPSTREAM: AdapterContext (page, candidate, files, gateway.ask_llm), page_helpers (open_page, apply_checkbox_policy). The model only sees labels and key NAMES; personal values are filled in by this code.
DOWNSTREAM: adapters/__init__.py (run), adapters/personio_form.py (complete_remaining_fields), submit_flow.py.

Rules: required fields with no answer give needs_human; file uploads and checkboxes are decided by code, never by
the model; multi-step forms (Weiter/Next) give needs_human; a notice period is never typed into a start-date field;
the gateway's daily LLM cap (HTTP 429) gives needs_human.
"""
from __future__ import annotations

import re
from dataclasses import fields as dataclass_fields
from typing import Optional

from browser_worker.gateway_client import GatewayError
from browser_worker.page_helpers import apply_checkbox_policy, open_page, settle, type_into
from browser_worker.submit_flow import NEXT_STEP, finish_application
from browser_worker.worker_types import AdapterContext, Candidate, Outcome

CANDIDATE_SOURCES = [f.name for f in dataclass_fields(Candidate)]
SOURCES = CANDIDATE_SOURCES + ["full_name", "cover_letter", "unknown"]

# Why: reads every visible control once and tags it with data-hs-idx so it can be found again.
_COLLECT_JS = """() => {
  const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const skip = e => e.closest('[id*=onetrust],[id*=cookie],[class*=cookie],[class*=onetrust],[class*=g-recaptcha],[class*=cf-turnstile]');
  const text = e => (e ? (e.innerText || e.textContent || '').trim().replace(/\\s+/g, ' ') : '');
  const labelOf = e => { let l = (e.labels && e.labels[0]) ? text(e.labels[0]) : '';
    if (!l && e.getAttribute('aria-labelledby')) l = text(document.getElementById(e.getAttribute('aria-labelledby')));
    if (!l) l = e.getAttribute('aria-label') || (e.closest('label') ? text(e.closest('label')) : '');
    return l; };
  const out = []; const groups = {}; let n = 0;
  for (const e of document.querySelectorAll('input,select,textarea')) {
    const type = (e.type || e.tagName).toLowerCase();
    if (['hidden','submit','button','image','reset'].includes(type) || skip(e)) continue;
    if (type !== 'file' && !vis(e)) continue;
    if (e.name && /recaptcha|captcha|turnstile/i.test(e.name)) continue;
    const required = e.required || e.getAttribute('aria-required') === 'true' || /\\*|\\((erforderlich|required)\\)/i.test(labelOf(e));
    if (type === 'radio') {
      const key = e.name || ('r' + n);
      if (!groups[key]) { const fs = e.closest('fieldset'); groups[key] = {idx: String(n++), kind: 'radio', required,
        label: fs && fs.querySelector('legend') ? text(fs.querySelector('legend')) : (e.closest('[role=radiogroup]') ? (e.closest('[role=radiogroup]').getAttribute('aria-label') || '') : ''),
        options: [], value: ''}; out.push(groups[key]); }
      const g = groups[key]; e.setAttribute('data-hs-idx', g.idx); e.setAttribute('data-hs-opt', String(g.options.length));
      g.options.push(labelOf(e) || e.value); if (e.checked) g.value = e.value;
      continue;
    }
    const idx = String(n++); e.setAttribute('data-hs-idx', idx);
    let options = [];
    if (e.tagName === 'SELECT') options = [...e.options].filter(o => o.value).map(o => o.text.trim());
    out.push({idx, kind: type, label: labelOf(e), placeholder: e.getAttribute('placeholder') || '', name: e.name || '',
      required, options, value: type === 'file' ? String(e.files ? e.files.length : 0) : (type === 'checkbox' ? (e.checked ? 'on' : '') : (e.value || ''))});
  }
  return out;
}"""

_CV_LABEL = re.compile(r"lebenslauf|\bcv\b|resume|curriculum", re.I)
_LETTER_LABEL = re.compile(r"anschreiben|cover\s*letter|motivation", re.I)
_SUBMIT = re.compile(r"^\s*(jetzt\s+)?(bewerbung\s+)?(absenden|senden|abschicken|bewerben|abschlie(ß|ss)en|"
                     r"submit(\s+application)?|send(\s+application)?|apply(\s+now)?)\s*$", re.I)
# Why: single-line text kinds are typed so the page's own validation sees the events; textarea/date use fill().
_TYPED_KINDS = ("text", "email", "tel", "url")
_START_DATE_LABEL = re.compile(r"verf(ü|ue)gbar|available|availability|eintritt|start|beginn|ab\s+wann", re.I)
_APPLY_ENTRY = re.compile(r"^\s*(jetzt\s+)?(bewerben|apply(\s+now)?)\s*$", re.I)

_SCHEMA = {
    "type": "object",
    "properties": {"fields": {"type": "array", "items": {
        "type": "object",
        "properties": {"idx": {"type": "string"}, "source": {"type": "string", "enum": SOURCES},
                       "option": {"type": "string"}},
        "required": ["idx", "source", "option"], "additionalProperties": False}}},
    "required": ["fields"], "additionalProperties": False}

_SYSTEM = (
    "You map job application form fields to candidate data keys. You never see the candidate's values. "
    "For each field return {idx, source, option}. source must be one of the allowed keys, or 'unknown' when the "
    "available keys do not clearly answer the field. Use 'full_name' for one single field asking for the whole name, "
    "'cover_letter' only for a free-text area asking for a cover letter, motivation or message. "
    "For select and radio fields, option must be the exact option text that the chosen key's answer would select "
    "(e.g. the option for the candidate's country, only if you can tell it from the key name such as 'country' and the "
    "options); otherwise source is 'unknown' and option is ''. For text fields option is ''. "
    "Only use keys listed as available. Never guess salary, dates, yes/no eligibility or anything personal that no key covers."
)


def collect_fields(page) -> list[dict]:
    """Why: returns the form's visible fields (label, kind, required, options, current value) for mapping and checks."""
    return page.evaluate(_COLLECT_JS)


def _locator(page, field: dict, option_index: Optional[int] = None):
    """Why: finds a collected field again by the data-hs-idx tag (and radio option) that _COLLECT_JS set on it."""
    sel = f"[data-hs-idx='{field['idx']}']"
    if option_index is not None:
        sel += f"[data-hs-opt='{option_index}']"
    return page.locator(sel).first


def _value_for(source: str, ctx: AdapterContext) -> str:
    """Why: turns a source key from the model into the real value; the model never outputs personal data."""
    c = ctx.candidate
    if source == "full_name":
        return f"{c.first_name} {c.last_name}".strip()
    if source == "cover_letter":
        return ctx.job.cover_letter
    return getattr(c, source, "") if source in CANDIDATE_SOURCES else ""


def _describe(field: dict) -> str:
    """Why: a short human-readable name for a field, used in needs_human notes."""
    return (field["label"] or field["placeholder"] or field["name"] or field["kind"])[:60]


def _handle_file(ctx: AdapterContext, field: dict, missing: list) -> None:
    """Why: CV and cover letter uploads are chosen by label in code; any other required upload needs a human."""
    label = field["label"] or field["name"]
    if _CV_LABEL.search(label):
        path = ctx.files.cv_path
    elif _LETTER_LABEL.search(label):
        path = ctx.files.letter_path
    else:
        path = None
    if path is not None and field["value"] == "0":
        _locator(ctx.page, field).set_input_files(str(path))
    elif field["value"] == "0" and field["required"]:
        missing.append(_describe(field))


def _handle_checkbox(ctx: AdapterContext, field: dict, missing: list) -> None:
    """Why: applies the shared checkbox rule; a box a human must decide is added to `missing`."""
    problem = apply_checkbox_policy(_locator(ctx.page, field))
    if problem:
        missing.append(problem)


def complete_remaining_fields(ctx: AdapterContext) -> Optional[Outcome]:
    """Why: fills every still-empty field it can answer, and returns a needs_human Outcome naming the required
    fields it cannot answer (None means the form is complete)."""
    page = ctx.page
    fields = collect_fields(page)
    missing: list = []
    to_map = []
    for f in fields:
        if f["kind"] == "file":
            _handle_file(ctx, f, missing)
        elif f["kind"] == "checkbox":
            _handle_checkbox(ctx, f, missing)
        elif not f["value"].strip():
            to_map.append(f)
    if to_map:
        keys = ctx.candidate.available_keys() + (["full_name"] if ctx.candidate.first_name else [])
        user = ("Available candidate keys: " + ", ".join(keys) + "\nFields:\n" + "\n".join(
            f"- idx={f['idx']} kind={f['kind']} required={f['required']} label={f['label']!r} "
            f"placeholder={f['placeholder']!r} options={f['options']}" for f in to_map))
        if ctx.job.cover_letter.strip():
            user += "\ncover_letter is available."
        try:
            mapped = ctx.gateway.ask_llm(_SYSTEM, user, _SCHEMA)
        except GatewayError as e:
            if e.status_code == 429:
                return Outcome("needs_human", "llm daily cap reached")
            raise
        answers = {a["idx"]: a for a in mapped.get("fields", [])}
        for f in to_map:
            a = answers.get(f["idx"], {"source": "unknown", "option": ""})
            if not _fill_one(ctx, f, a):
                if f["required"]:
                    missing.append(_describe(f))
    # Why: read back, so a field the page silently reset is caught before submit.
    for f in collect_fields(page):
        if f["required"] and f["kind"] not in ("checkbox", "file") and not f["value"].strip():
            if _describe(f) not in missing:
                missing.append(_describe(f))
    if missing:
        return Outcome("needs_human", "required fields not filled automatically: " + "; ".join(missing)[:400])
    return None


def _fill_one(ctx: AdapterContext, field: dict, answer: dict) -> bool:
    """Why: fills one field from the model's source key; False when there is nothing safe to put in."""
    source = answer.get("source", "unknown")
    if source == "unknown":
        return False
    kind = field["kind"]
    if source == "notice_period" and (kind == "date" or _START_DATE_LABEL.search(f"{field['label']} {field['name']}")):
        return False  # "1 Monat" is not a start date; leave it for a human
    if kind in ("select-one", "select"):
        option = answer.get("option", "")
        if option not in field["options"]:
            return False
        _locator(ctx.page, field).select_option(label=option)
        return True
    if kind == "radio":
        option = answer.get("option", "")
        if option not in field["options"]:
            return False
        _locator(ctx.page, field, field["options"].index(option)).check(force=True)
        return True
    value = _value_for(source, ctx)
    if not value.strip():
        return False
    target = _locator(ctx.page, field)
    if kind in _TYPED_KINDS:
        type_into(target, value)
    else:
        target.fill(value)
    return True


def _find_submit(page):
    """Why: finds the single submit button, looking first inside the one form that holds the collected fields (so a
    search or newsletter "Senden" elsewhere on the page cannot make it ambiguous), else on the whole page; None if
    there is none or it is ambiguous."""
    forms = page.locator("form:has([data-hs-idx])")
    if forms.count() == 1:
        buttons = forms.first.get_by_role("button", name=_SUBMIT)
        if buttons.count():
            return buttons.first if buttons.count() == 1 else None
    buttons = page.get_by_role("button", name=_SUBMIT)
    return buttons.first if buttons.count() == 1 else None


def _apply_entry(page):
    """Why: the "Bewerben" link or button on a posting page; never a submit-type button, which could send a form."""
    links = page.get_by_role("link", name=_APPLY_ENTRY)
    if links.count():
        return links.first
    for button in page.get_by_role("button", name=_APPLY_ENTRY).all():
        if button.evaluate("e => e.type !== 'submit'"):
            return button
    return None


def run(ctx: AdapterContext) -> Outcome:
    """Why: the whole generic flow: open the page, fill what the model can map, then hand over to finish_application."""
    page = ctx.page
    open_page(ctx, ctx.job.apply_url or ctx.job.url)
    if not collect_fields(page):  # a posting page: click the apply entry once
        entry = _apply_entry(page)
        if entry is not None:
            entry.click()
            settle(page)
    if not collect_fields(page):
        return Outcome("needs_human", "no application form found on the page")
    problem = complete_remaining_fields(ctx)
    if problem:
        return problem
    submit = _find_submit(page)
    if submit is None:
        multi = page.get_by_role("button", name=NEXT_STEP).count()
        return Outcome("needs_human", "multi-step form (Next button); not supported" if multi
                       else "could not identify a single submit button")
    return finish_application(ctx, submit)
