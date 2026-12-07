"""Why: tells the worker whether a captcha is in the way, by reading the page only. It never clicks, focuses or
solves anything; no stealth, no solver services.

UPSTREAM: a Playwright page. DOWNSTREAM: submit_flow.py (decides submit vs needs_captcha).

States per widget: "solved" (a response token is already present), "invisible" (reCAPTCHA invisible or v3 only: it
runs by itself when the form is submitted), "unsolved" (anything else without a token).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

KIND_PATTERNS = {
    "recaptcha": re.compile(r"google\.com/recaptcha|recaptcha\.net|gstatic\.com/recaptcha|g-recaptcha", re.I),
    "hcaptcha": re.compile(r"hcaptcha\.com|h-captcha", re.I),
    "turnstile": re.compile(r"challenges\.cloudflare\.com|cf-turnstile", re.I),
    "friendlycaptcha": re.compile(r"friendlycaptcha|frc-captcha", re.I),
}
TOKEN_FIELDS = {
    "g-recaptcha-response": "recaptcha", "h-captcha-response": "hcaptcha",
    "cf-turnstile-response": "turnstile", "frc-captcha-solution": "friendlycaptcha",
    "frc-captcha-response": "friendlycaptcha",
}

# Why: read-only snapshot of everything captcha-related; runs inside the page, changes nothing.
_SNAPSHOT_JS = """() => {
  const visible = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 20 && r.height > 20 && s.visibility !== 'hidden' && s.display !== 'none'; };
  return {
    frames: [...document.querySelectorAll('iframe')].map(f => ({src: f.src || '', visible: visible(f),
      hcaptchaToken: f.getAttribute('data-hcaptcha-response') || ''})),
    scripts: [...document.querySelectorAll('script[src]')].map(s => s.src),
    containers: [...document.querySelectorAll('.g-recaptcha,.h-captcha,.cf-turnstile,.frc-captcha')]
      .map(e => ({cls: e.className, visible: visible(e)})),
    tokens: [...document.querySelectorAll('textarea,input')].filter(e => e.name).map(e => ({name: e.name, value: e.value || ''})),
  };
}"""


@dataclass(frozen=True)
class CaptchaWidget:
    kind: str
    state: str  # solved | invisible | unsolved


@dataclass
class CaptchaReport:
    widgets: list = field(default_factory=list)

    @property
    def blocking(self) -> bool:
        """Why: true when a visible, unsolved challenge stands between us and the submit button."""
        return any(w.state == "unsolved" for w in self.widgets)

    def describe(self) -> str:
        """Why: short text for the result note."""
        return ", ".join(f"{w.kind}:{w.state}" for w in self.widgets) or "none"


def _kind_of(text: str):
    """Why: names the captcha vendor a URL or class name belongs to (None for anything else)."""
    return next((k for k, p in KIND_PATTERNS.items() if p.search(text)), None)


def classify_snapshot(snap: dict) -> CaptchaReport:
    """Why: pure function from page snapshot to widget states, so it is testable without a browser."""
    present: set = set()
    visible_challenge: set = set()
    invisible_hint: set = set()
    solved: set = set()
    for f in snap["frames"]:
        kind = _kind_of(f["src"])
        if not kind:
            continue
        present.add(kind)
        if f["hcaptchaToken"]:
            solved.add("hcaptcha")
        if kind == "recaptcha" and "size=invisible" in f["src"]:
            invisible_hint.add(kind)
        elif f["visible"]:
            visible_challenge.add(kind)
    for src in snap["scripts"]:
        kind = _kind_of(src)
        if kind:
            present.add(kind)
    for c in snap["containers"]:
        kind = _kind_of(c["cls"])
        if kind:
            present.add(kind)
            if c["visible"] and kind not in invisible_hint:
                visible_challenge.add(kind)
    for t in snap["tokens"]:
        kind = TOKEN_FIELDS.get(t["name"])
        if kind:
            present.add(kind)
            if t["value"].strip() and not t["value"].startswith("."):
                solved.add(kind)
    widgets = []
    for kind in sorted(present):
        # Why: only reCAPTCHA has a documented invisible mode that runs by itself on submit; Turnstile, hCaptcha and
        #      Friendly Captcha without a token count as unsolved even when their frame is hidden or in a shadow root.
        invisible_ok = kind == "recaptcha" and kind not in visible_challenge
        state = "solved" if kind in solved else "invisible" if invisible_ok else "unsolved"
        widgets.append(CaptchaWidget(kind, state))
    return CaptchaReport(widgets)


def detect_captchas(page) -> CaptchaReport:
    """Why: reports which captcha widgets the page carries and whether each has already passed by itself."""
    return classify_snapshot(page.evaluate(_SNAPSHOT_JS))
