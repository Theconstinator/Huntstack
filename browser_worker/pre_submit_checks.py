"""Why: the safety gate before anything is typed or sent: blocked channels and hosts, the CV file name, the cover
letter's company, the page's company and job title, and the rule for which checkboxes may be ticked.

UPSTREAM: worker_types.py (Job, JobFiles). Company-name rules are a Python port of normCompany and
          companyForFileName in n8n/shared/job_identity.js (keep them in step).
DOWNSTREAM: worker_main.py (channel refusal, cover letter, temp files), page_helpers.py (host check after page loads,
            checkbox rule), submit_flow.py (host, company and title checks).
"""
from __future__ import annotations

import base64
import math
import re
import shutil
import tempfile
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
from urllib.parse import urlparse

from browser_worker.worker_types import Job, JobFiles


class PreSubmitError(Exception):
    """A check failed; the job must go to a human (status needs_human)."""


BLOCKED_CHANNELS = ("linkedin", "stepstone")
BLOCKED_HOSTS = ("linkedin.com", "stepstone.")


def refuse_blocked_url(url: str) -> None:
    """Why: LinkedIn and StepStone ban bots; also catches a redirect there after a page has loaded."""
    host = (urlparse(url or "").hostname or "").lower()
    if any(b in host for b in BLOCKED_HOSTS):
        raise PreSubmitError("LinkedIn and StepStone are never automated; apply by hand")


def refuse_blocked_channel(job: Job) -> None:
    """Why: refuses a job before any page opens when its channel label or either of its URLs is LinkedIn/StepStone."""
    if job.channel.strip().lower() in BLOCKED_CHANNELS:
        raise PreSubmitError("LinkedIn and StepStone are never automated; apply by hand")
    refuse_blocked_url(job.apply_url)
    refuse_blocked_url(job.url)


def normalize_company(name: str) -> str:
    """Why: Python port of normCompany, so 'Foo GmbH' and 'FOO AG' compare equal."""
    s = str(name or "").lower()
    s = re.sub(r"\b(?:gesellschaft|ges)\.?\s*m\.?\s*b\.?\s*h\.?", " ", s)
    s = re.sub(r"\b(gesmbh|gmbh|ag|kg|og|se|e\.?u\.?|inc|ltd|llc|sa|s\.a\.|bv|nv|plc|co|& co|und co)\b\.?", " ", s)
    s = re.sub(r"[^a-z0-9äöüß ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def company_file_slug(name: str) -> str:
    """Why: Python port of companyForFileName: the company in a form safe for file names."""
    s = unicodedata.normalize("NFKD", str(name or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")[:60]


def _fold(text: str) -> str:
    """Why: lower case without accents, so 'Müller' in a title and 'Muller' in a file name compare equal."""
    s = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def _tokens(text: str) -> list[str]:
    """Why: splits text into lower-case words for whole-word comparisons."""
    return [t for t in re.split(r"[^a-z0-9ß]+", _fold(text)) if t]


def _has_word_run(have: list[str], want: list[str]) -> bool:
    """Why: true when the non-empty word list `want` appears in `have` as consecutive whole words."""
    return bool(want) and any(have[i:i + len(want)] == want for i in range(len(have) - len(want) + 1))


def file_name_has_company(file_name: str, company: str) -> bool:
    """Why: the company slug must appear as whole words in the file name, so 'Foo' does not match 'CV_Foobar.pdf'."""
    want, have = _tokens(company_file_slug(company)), _tokens(Path(file_name).stem)
    return _has_word_run(have, want)


def compact(text: str) -> str:
    """Why: compares names while ignoring case and separators (Foo_Bar == foo bar)."""
    return re.sub(r"[^a-z0-9]", "", _fold(text))


def page_shows_company(page_text: str, company: str) -> bool:
    """Why: proves the form we are about to submit belongs to the target employer, not another one."""
    wanted = normalize_company(company)
    if not wanted:
        return False
    return f" {wanted} " in f" {normalize_company(page_text)} "


# Why: words that say nothing about which job a page is for (gender markers, articles, working-time words).
TITLE_STOPWORDS = frozenset(
    "und and oder or the der die das den dem des fur for mit with bei at in im am von of als zur zum ein eine a an "
    "mwd wmd mfd dmw all gender vollzeit teilzeit fulltime parttime full part time remote hybrid".split())
TITLE_MIN_SHARE = 0.6


def page_shows_title(page_text: str, title: str) -> bool:
    """Why: proves the page is for this job, not a generic careers page or an open application (Initiativbewerbung):
    at least 60% of the title's meaningful words must appear on the page as whole words ('java' is not found in
    'javascript'); German -in/-innen forms count ('Softwareentwicklerin' shows 'Softwareentwickler'). No meaningful words means not proven."""
    words = [w for w in dict.fromkeys(_tokens(title)) if len(w) >= 3 and w not in TITLE_STOPWORDS]
    if not words:
        return False
    on_page = set(_tokens(page_text))
    found = sum(1 for w in words if any(p == w or p in (w + "in", w + "innen") for p in on_page))
    return found >= math.ceil(TITLE_MIN_SHARE * len(words))


def letter_names_company(letter: str, company: str) -> bool:
    """Why: a letter may say "MUSTER-Team" for "MUSTER IT GmbH"; it passes when it contains the company's full
    normalized name or its first significant word (legal forms like GmbH/AG are dropped, real name words kept), as
    whole words, ignoring case, accents and punctuation. First words under 3 characters need the full name."""
    words = _tokens(normalize_company(company))
    have = _tokens(letter)
    if not words:
        return False
    if _has_word_run(have, words):
        return True
    return len(words[0]) >= 3 and words[0] in have


def check_cover_letter(job: Job) -> None:
    """Why: a letter that does not name the target company was probably written for another employer."""
    if job.cover_letter.strip() and not letter_names_company(job.cover_letter, job.company):
        raise PreSubmitError("cover letter does not mention the target company; not using it")


@contextmanager
def prepared_job_files(job: Job) -> Iterator[JobFiles]:
    """Why: writes the CV PDF into a fresh temp dir, refuses a file name without the company, always deletes it."""
    name = Path(job.cv_file_name).name
    if not file_name_has_company(name, job.company):
        raise PreSubmitError("CV file name does not contain the company name; refusing to upload")
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    try:
        pdf = base64.b64decode(job.cv_pdf_base64, validate=False)
    except ValueError:
        raise PreSubmitError("CV PDF is not valid base64")
    if not pdf.startswith(b"%PDF"):
        raise PreSubmitError("CV payload is not a PDF")
    directory = Path(tempfile.mkdtemp(prefix="huntstack_job_"))
    try:
        cv_path = directory / name
        cv_path.write_bytes(pdf)
        yield JobFiles(directory=directory, cv_path=cv_path)
    finally:
        shutil.rmtree(directory, ignore_errors=True)


# Why: boxes that subscribe the candidate to something beyond this application; never ticked.
OPT_IN = re.compile(
    r"job[\s-]?(alert|abo|agent|mail)|jobabo|newsletter|talent[\s-]?(pool|netzwerk|community|datenbank)"
    r"|bewerber(pool|datenbank)|kandidatenpool"
    r"|weitere(n)?\s+(stellen|jobs|positionen|angebote)|andere(n)?\s+(stellen|positionen)|zuk(ü|ue)nftige"
    r"|future\s+(positions|openings|roles|opportunit)|evidenz|(similar|ähnliche)\s+(jobs|stellen)"
    r"|marketing|werbe|informiert\s+(werden|bleiben)|keep\s+me\s+(posted|updated)|stay\s+in\s+touch"
    r"|benachrichtigung(en)?\s+(über|zu|ueber)\s+(neue|weitere)", re.I)

# Why: consent that goes beyond processing this one application (terms, accounts, sharing with third parties or the
#      group, longer retention, candidate pools); a human must read it, so it is never ticked automatically.
EXTRA_CONSENT = re.compile(
    r"agb|nutzungsbedingung|terms|konto|account|registrier|profil|weitergabe|dritte|third.part|konzern|gruppe"
    r"|partner|affiliat|aufbewahr|speicher\w*.{0,40}(monat|jahr)|retention|talent\w*|bewerber(pool|datenbank)"
    r"|kandidatenpool", re.I)

# Why: privacy wording that covers processing of the application itself.
PRIVACY = re.compile(
    r"datenschutz|privacy|data\s+protection|datenverarbeitung|verarbeitung\s+(meiner|ihrer|deiner)"
    r"|processing\s+of\s+(my|your)\s+(personal\s+)?data|personal\s+data|personenbezogene", re.I)


def checkbox_decision(label: str, required: bool) -> str:
    """Why: the one rule for checkboxes: 'tick' (required privacy consent for this application only), 'leave'
    (optional, opt-in or extra consent), or 'needs_human' (a required box that is an opt-in, an extra consent or
    something we do not understand)."""
    if OPT_IN.search(label) or EXTRA_CONSENT.search(label):
        return "needs_human" if required else "leave"
    if required and PRIVACY.search(label):
        return "tick"
    return "needs_human" if required else "leave"
