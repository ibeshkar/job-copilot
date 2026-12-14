# What: decides, with fixed rules on the server, what a message says about a job application:
#       a sent application, a receipt, an interview invitation, an offer, a rejection, recruiter
#       outreach, a job alert, or nothing relevant. It also pulls out the employer, the role and
#       a requisition id. German and English.
# Why: mailbox content is private. Rules run locally, are explainable (every result lists the
#      phrases it matched) and never send a message to a model. External model processing of
#      mail is deliberately absent from this build (docs/GMAIL.md, "External model processing").
# Used by: app/gmail/sync.py, tests/test_gmail_classify.py.
#
# Safety rules built into the tables below:
# - A rejection needs an explicit rejection phrase. No reply is never a rejection.
# - "We will invite you if your profile fits" is a receipt, not an invitation: interview and
#   offer phrases inside a conditional sentence don't count.
# - A recruiter's interest is not an application, whatever else the message says.

import re
from dataclasses import dataclass
from datetime import datetime

from app.gmail.models import SUBJECT_MAX_CHARS

APPLICATION_SENT = "application_sent"
APPLICATION_RECEIVED = "application_received"
INTERVIEW_INVITATION = "interview_invitation"
OFFER = "offer"
REJECTION = "rejection"
RECRUITER_OUTREACH = "recruiter_outreach"
JOB_ALERT = "job_alert"
OTHER = "other"

# Kinds that confirm a board stage (app/db/models.py JobStatus values).
STAGE_OF_KIND = {
    APPLICATION_SENT: "applied",
    APPLICATION_RECEIVED: "applied",
    INTERVIEW_INVITATION: "interview",
    OFFER: "offer",
    REJECTION: "rejected",
}
KIND_LABELS = {
    APPLICATION_SENT: "Application you sent",
    APPLICATION_RECEIVED: "Application receipt",
    INTERVIEW_INVITATION: "Interview invitation",
    OFFER: "Offer",
    REJECTION: "Rejection",
    RECRUITER_OUTREACH: "Recruiter outreach",
    JOB_ALERT: "Job alert",
    OTHER: "Not job-related",
}

# At or above this confidence a classification may move a card without asking.
CLEAR_CONFIDENCE = 0.8
BODY_MAX_CHARS = 20_000  # how much of a body the rules look at (never stored)
SIGNAL_MAX_CHARS = 80  # the matched words kept per signal

# Applicant-tracking systems and portals that send mail for many employers: the sender's
# domain says nothing about the employer, so the display name or the subject must.
ATS_DOMAINS = frozenset(
    {
        "greenhouse-mail.io",
        "greenhouse.io",
        "lever.co",
        "myworkday.com",
        "myworkdayjobs.com",
        "workday.com",
        "personio.de",
        "personio.com",
        "smartrecruiters.com",
        "linkedin.com",
        "join.com",
        "recruitee.com",
        "workable.com",
        "workablemail.com",
        "ashbyhq.com",
        "successfactors.com",
        "successfactors.eu",
        "softgarden.io",
        "softgarden.de",
        "icims.com",
        "taleo.net",
        "bamboohr.com",
        "teamtailor.com",
        "teamtailor-mail.com",
        "jobvite.com",
        "rexx-systems.com",
        "indeed.com",
        "stepstone.de",
        "xing.com",
    }
)
# Job portals by the first label of the sender's domain (any country domain). Discovery
# decides which sender is a portal whose alerts can be imported (`MailFacts.portal`); this
# list only adds: mail from a job portal that is not about an application is never
# evidence, also for a portal discovery does not import (Indeed).
PORTAL_LABELS = ("linkedin", "stepstone", "xing", "indeed")
FREEMAIL_DOMAINS = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "gmx.de",
        "gmx.net",
        "web.de",
        "outlook.com",
        "hotmail.com",
        "yahoo.com",
        "yahoo.de",
        "icloud.com",
        "t-online.de",
        "posteo.de",
        "mailbox.org",
        "proton.me",
        "protonmail.com",
    }
)
_TWO_PART_TLDS = frozenset(
    {"co.uk", "com.au", "co.at", "or.at", "co.jp", "com.br", "co.in", "co.nz", "com.tr"}
)


@dataclass(frozen=True)
class MailFacts:
    """What the rules may look at. `body` is only present for candidate messages and is
    dropped after classification."""

    message_id: str
    thread_id: str
    internal_date: datetime
    from_name: str
    from_address: str
    to_addresses: tuple[str, ...]
    subject: str
    snippet: str
    is_sent: bool
    body: str | None = None
    # Set by the sync from discovery (`app.discovery.alerts`), which owns both decisions:
    # the job portal the sender is ("linkedin" | "stepstone" | "xing", any of its domains),
    # and whether the subject is about an application the user already sent.
    portal: str | None = None
    application_subject: bool = False


@dataclass(frozen=True)
class Classification:
    """The result. `signals` are the matched phrases, e.g. "subject: Eingangsbestätigung"."""

    kind: str
    confidence: float
    signals: tuple[str, ...]
    needs_body: bool = False
    req_id: str | None = None
    employer: str | None = None
    role: str | None = None
    counterpart_domain: str = ""
    sender_name: str = ""  # only when the display name is the employer's name

    @property
    def stage(self) -> str | None:
        return STAGE_OF_KIND.get(self.kind)

    @property
    def clear(self) -> bool:
        return self.confidence >= CLEAR_CONFIDENCE


# ---------------------------------------------------------------- phrase tables


@dataclass(frozen=True)
class _Phrase:
    pattern: re.Pattern[str]
    strong: bool


def _table(strong: list[str], weak: list[str] | None = None) -> tuple[_Phrase, ...]:
    """Compile phrases. Each is a regex fragment matched on word boundaries, ignoring case.

    A part that matches free words of the message (a role, a company, "video" in "invite you
    to a video interview") is a capturing group, and only there: the kept signal shows it as
    "…", so a signal is always the rule's own wording (`_matched_words`)."""

    def one(fragment: str, is_strong: bool) -> _Phrase:
        return _Phrase(re.compile(rf"(?<!\w)(?:{fragment})(?!\w)", re.I), is_strong)

    return tuple([one(f, True) for f in strong] + [one(f, False) for f in weak or []])


_REJECTION = _table(
    strong=[
        r"absage",
        r"leider müssen wir ihnen mitteilen",
        r"müssen (?:wir )?ihnen leider mitteilen",
        r"leider (?:eine )?absagen",
        r"nicht (?:weiter )?berücksichtig\w*",
        r"für (?:eine[nr]? )?andere[nr]? (?:bewerber\w*|kandidat\w*)",
        r"anderen kandidat\w* (?:den vorzug|entschieden)",
        r"nicht in die engere (?:aus)?wahl",
        r"(?:stelle|position) (?:wurde|ist) (?:bereits |inzwischen |anderweitig )*besetzt",
        r"haben uns (?:leider )?(?:gegen|anders|für (?:eine[nr]? )?andere)\w*",
        r"keine (?:positive )?(?:rückmeldung|zusage) geben",
        r"we regret to inform you",
        r"regret to inform",
        r"not (?:be )?moving forward",
        r"not to move forward",
        r"will not be (?:moving|proceeding|progressing)",
        r"won'?t be (?:moving|proceeding|progressing)",
        r"decided not to (?:proceed|move forward|progress)",
        r"(?:move|moving|proceed|proceeding) (?:forward )?with (?:other|another) "
        r"(?:candidates?|applicants?)",
        r"pursue other (?:candidates|applicants)",
        r"position has (?:been|now been) filled",
        r"not been (?:selected|successful|shortlisted)",
        r"(?:application|candidacy) (?:was|has been) (?:unsuccessful|rejected|declined)",
        r"unable to offer you",
        r"not (?:able to )?offer you (?:the|a|this) (?:position|role)",
    ],
    weak=[r"leider", r"unfortunately", r"bedauern", r"regret"],
)
_OFFER = _table(
    strong=[
        r"vertragsangebot",
        r"arbeitsvertrag",
        r"angebot (?:zu )?unterbreiten",
        r"freuen uns,? ihnen (?:ein angebot|die stelle|die position|mitteilen zu können, dass wir)",
        r"ihnen die (?:stelle|position) (?:als ([^.]{1,60}) )?anbieten",
        r"pleased to offer you",
        r"delighted to offer you",
        r"happy to offer you",
        r"excited to offer you",
        r"offer of employment",
        r"offer letter",
        r"would like to offer you the (?:position|role)",
        r"extend(?:ing)? (?:you )?an offer",
        r"your offer from",
    ],
    weak=[r"job offer", r"zusage", r"angebot", r"offer"],
)
# "Vorstellungs-", "Kennenlern-", … in front of "gespräch", "interview", "termin".
_TALK = r"(?:vorstellungs|bewerbungs|kennenlern|telefon|video)?"
_INTERVIEW = _table(
    strong=[
        rf"einladung zu[mr] (\w+ )?{_TALK}(?:gespräch|interview|termin|call)",
        rf"einladung zu einem (\w+ )?{_TALK}(?:gespräch|interview|termin|call)",
        rf"zu einem (\w+ )?{_TALK}(?:gespräch|interview|kennenlernen|call|telefonat) "
        r"einladen",
        r"(?:möchten|würden) (?:wir )?sie (?:sehr )?gerne? (\w+ )?kennenlernen",
        r"laden (?:wir )?sie (?:herzlich )?(?:zu|ein)",
        r"terminvorschl\w+",
        r"telefoninterview",
        r"interview invitation",
        r"invitation to (?:an? )?(\w+ )?interview",
        r"invite you (?:to|for) (?:an?|the|our) ((?:\w+ ){0,3})"
        r"(?:interview|call|conversation|meeting)",
        r"would like to (?:schedule|arrange|set up) (?:an?|your) ((?:\w+ ){0,2})(?:interview|call)",
        r"schedule (?:an?|your) ((?:\w+ ){0,2})interview",
        r"technical interview",
        r"phone screen",
        r"interview with (?:our|the) (?:team|hiring manager)",
    ],
    weak=[r"interview", r"vorstellungsgespräch", r"kennenlerngespräch", r"gespräch"],
)
_RECEIPT = _table(
    strong=[
        r"eingangsbestätigung",
        r"bewerbungseingang",
        r"eingang ihrer bewerbung",
        r"bewerbung ist (?:bei uns )?eingegangen",
        r"haben (?:wir )?(?:ihre|deine) bewerbung erhalten",
        r"(?:ihre|deine) bewerbung (?:haben wir |wurde )?(?:erhalten|übermittelt)",
        r"(?:vielen|herzlichen) dank für (?:ihre|deine) bewerbung",
        r"danke für (?:ihre|deine) bewerbung",
        r"application received",
        r"received your application",
        r"thank(?:s| you) for applying",
        r"thank(?:s| you) for your application",
        r"your application (?:was|has been) (?:sent|received|submitted)",
        r"application (?:confirmation|submitted)",
        r"(?:ihre|deine) bewerbung wurde (?:an ([^.]{1,80}) )?(?:gesendet|versendet)",
        r"successfully (?:applied|submitted)",
    ],
    weak=[r"review your application", r"prüfen ihre unterlagen", r"wir melden uns"],
)
_SENT_SUBJECT = _table(
    strong=[
        r"bewerbung (?:als|um|für|auf)",
        r"bewerbung\s*[:–-]",
        r"initiativbewerbung",
        r"meine bewerbung",
        r"application for",
        r"job application",
        r"applying for",
        r"application\s*[:–-]",
        r"my application",
    ]
)
_SENT_BODY = _table(
    strong=[
        r"hiermit bewerbe ich mich",
        r"bewerbe ich mich (?:als|um|für|auf)",
        r"i am writing to apply",
        r"i would like to apply for",
        r"i(?:'m| am) applying for",
    ],
    weak=[
        r"anbei (?:finden sie )?(?:meine|mein|meinen) (?:bewerbung\w*|lebenslauf|unterlagen)",
        r"please find (?:attached )?my (?:cv|résumé|resume|application)",
    ],
)
_RECRUITER = _table(
    strong=[
        r"auf ihr profil (?:aufmerksam|gestoßen)",
        r"ihr profil (?:hat|ist) (?:uns|mir|mich)",
        r"spannende (?:position|stelle|herausforderung|möglichkeit|vakanz)",
        r"interesse an einer neuen",
        r"offen für (?:neue|einen wechsel|eine neue)",
        r"für (?:einen|meinen|unseren) (?:kunden|mandanten)",
        r"came across your profile",
        r"your profile (?:caught|stood out)",
        r"exciting (?:new )?opportunity",
        r"are you open to",
        r"would you be (?:open|interested)",
        r"for (?:a|my|our|one of (?:my|our)) clients?",
        r"headhunter",
        r"personalberat\w+",
    ],
    weak=[r"opportunity", r"recruiter"],
)
_ALERT = _table(
    strong=[
        r"job[\s-]?alert\w*",
        r"job[\s-]?agent",
        r"neue (?:jobs|stellen\w*)",
        r"new jobs?",
        r"jobs für (?:dich|sie)",
        r"jobs for you",
        r"passende (?:jobs|stellen\w*)",
        r"jobs? (?:matching|match)",
        r"jobempfehlung\w*",
        r"recommended jobs",
        r"job recommendations?",
        r"stellenangebote",
    ]
)
# The message talks about an application the user made (not about a possible one).
_APPLICATION_CONTEXT = re.compile(
    r"(?<!\w)(?:your application|you applied|your candidacy|your recent application|"
    r"(?:ihre|ihrer|deine|deiner) bewerbung|sie sich beworben|du dich beworben|"
    r"ihre (?:bewerbungs)?unterlagen|thank(?:s| you) for applying)(?!\w)",
    re.I,
)
_SENT_CONTEXT = re.compile(r"(?<!\w)(?:bewerbung\w*|application|lebenslauf|cv|résumé)(?!\w)", re.I)
_REPLY_PREFIX = re.compile(r"^\s*(?:re|aw|wg|fwd?|antw|tr)\s*:", re.I)
_CONDITIONAL = re.compile(
    r"(?<!\w)(?:if|should|in case|falls|sofern|sollten?)(?!\w)|^\s*(?:wenn|when)(?!\w)", re.I
)
_SENTENCES = re.compile(r"[.!?\n]+")


@dataclass(frozen=True)
class _Hit:
    label: str
    where: str  # "subject" | "body"
    strong: bool

    @property
    def text(self) -> str:
        return f"{self.where}: {self.label}"


def _normalise(text: str) -> str:
    """One line per paragraph, plain quotes and dashes, single spaces."""
    text = text.replace("\r", "\n")
    for old, new in (("’", "'"), ("‘", "'"), ("“", '"'), ("”", '"'), ("„", '"'), ("\u00a0", " ")):
        text = text.replace(old, new)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def _matched_words(found: re.Match[str]) -> str:
    """The rule's words that matched, lower-cased and bounded: the evidence shown to the user
    ("subject: einladung zum vorstellungsgespräch"). The free parts of a phrase (its capturing
    groups) become "…" ("invite you to a … interview"), so no word of the message that is not
    in the rule itself is kept."""
    parts: list[str] = []
    position = found.start()
    for group in range(1, (found.re.groups or 0) + 1):
        start, end = found.span(group)
        if start < 0 or start == end:
            continue
        parts += [found.string[position:start], " … "]
        position = end
    parts.append(found.string[position : found.end()])
    return " ".join("".join(parts).lower().split())[:SIGNAL_MAX_CHARS]


def _find(
    table: tuple[_Phrase, ...], subject: str, body: str, *, skip_conditional: bool = False
) -> list[_Hit]:
    """Phrases of `table` found in the subject and in the body's sentences."""
    hits: list[_Hit] = []
    for phrase in table:
        if found := phrase.pattern.search(subject):
            hits.append(_Hit(_matched_words(found), "subject", phrase.strong))
    for sentence in _SENTENCES.split(body):
        if skip_conditional and _CONDITIONAL.search(sentence):
            continue
        for phrase in table:
            if found := phrase.pattern.search(sentence):
                hits.append(_Hit(_matched_words(found), "body", phrase.strong))
    return hits


_ALL_PHRASES: tuple[_Phrase, ...] = (
    _REJECTION + _OFFER + _INTERVIEW + _RECEIPT + _SENT_SUBJECT + _SENT_BODY + _RECRUITER + _ALERT
)
SIGNAL_PLACES = ("subject", "body")


def rule_phrase(signal: str) -> str | None:
    """A stored signal as the rule's own wording, or None when it is not one.

    Signals kept before the free parts were cut ("body: invite you to a video interview")
    still hold a message's words; read back, each is matched again against the phrase
    tables and comes out as "body: invite you to a … interview". A signal that no phrase
    matches whole is dropped. Applied to every signal the API returns."""
    where, separator, words = signal.partition(": ")
    if not separator or where not in SIGNAL_PLACES:
        return None
    # "…" stands for free words already cut: any word fills the gap again.
    probe = " ".join(words.replace("…", " x ").split())
    for phrase in _ALL_PHRASES:
        if found := phrase.pattern.fullmatch(probe):
            return f"{where}: {_matched_words(found)}"
    return None


def rule_phrases(signals: list[str]) -> list[str]:
    """`rule_phrase` over a stored list: the rule wordings, each once, in their order."""
    kept: list[str] = []
    for signal in signals:
        phrase = rule_phrase(signal) if isinstance(signal, str) else None
        if phrase and phrase not in kept:
            kept.append(phrase)
    return kept


def _strong(hits: list[_Hit]) -> list[_Hit]:
    return [hit for hit in hits if hit.strong]


def _confidence(hits: list[_Hit]) -> float:
    """0.95 for a strong phrase in the subject, 0.85 in the body, less for weak phrases."""
    strong = _strong(hits)
    if any(hit.where == "subject" for hit in strong):
        return 0.95
    if strong:
        return 0.85
    return 0.6 if len(hits) >= 2 else 0.45


def _signals(hits: list[_Hit]) -> tuple[str, ...]:
    seen: list[str] = []
    for hit in sorted(hits, key=lambda h: (not h.strong, h.where != "subject")):
        if hit.text not in seen:
            seen.append(hit.text)
    return tuple(seen[:6])


# ---------------------------------------------------------------- addresses and names


def domain_of(address: str) -> str:
    """The registrable domain of an email address: "jobs@mail.acme.co.uk" → "acme.co.uk"."""
    host = address.rsplit("@", 1)[-1].strip().strip(">").lower() if "@" in address else ""
    labels = [label for label in host.split(".") if label]
    if len(labels) < 2:
        return host
    if len(labels) >= 3 and ".".join(labels[-2:]) in _TWO_PART_TLDS:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def portal_of(domain: str) -> str | None:
    """ "linkedin" | "stepstone" | "xing" | "indeed" for a portal's sender domain, else None."""
    label = domain.split(".")[0]
    return label if label in PORTAL_LABELS else None


def is_ats_domain(domain: str) -> bool:
    return domain in ATS_DOMAINS or portal_of(domain) is not None


def _name_from_domain(domain: str) -> str | None:
    """ "nordlicht-robotics.example" → "Nordlicht Robotics" (None for shared domains)."""
    if not domain or domain in FREEMAIL_DOMAINS or is_ats_domain(domain):
        return None
    label = domain.split(".")[0]
    words = [word for word in re.split(r"[-_]+", label) if word]
    return " ".join(word.capitalize() for word in words) or None


_NAME_NOISE = re.compile(
    r"(?:\s+|^)(?:recruiting|recruitment|careers?|karriere|jobs?|hiring(?: team)?|team|talent"
    r"(?: acquisition)?|hr|human resources|people(?: team)?|personalabteilung|personal|"
    r"bewerbermanagement|notifications?|no-?reply|mailer)$",
    re.I,
)


def _employer_from_display_name(name: str) -> str | None:
    """ "Aurelia Health Recruiting via Greenhouse" → "Aurelia Health"."""
    cleaned = re.sub(r"\s+(?:via|über|@)\s+.*$", "", name.strip().strip("\"'"), flags=re.I)
    cleaned = re.sub(r"\s*[|(].*$", "", cleaned)
    previous = None
    while cleaned and cleaned != previous:
        previous = cleaned
        cleaned = _NAME_NOISE.sub("", cleaned).strip(" -–|,")
    if not cleaned or "@" in cleaned or len(cleaned) > 80:
        return None
    return cleaned


# ---------------------------------------------------------------- extraction

_REQ_LABELLED = re.compile(
    r"(?<!\w)(?:req(?:uisition)?(?:[\s-]*id)?|job[\s-]?id|job[\s-]?(?:ref(?:erence)?|number|no|nr)|"
    r"ref(?:erence)?(?:[\s-]*(?:number|no|nr|code|id))?|referenz(?:nummer|[\s-]*nr)?|kennziffer|"
    r"kennzahl|stellen[\s-]?(?:id|nr|nummer)|ausschreibungs[\s-]?(?:nummer|nr)|vacancy[\s-]*(?:id|no))"
    # The label must end here: "Referenz NR-2041" is "Referenz" + id, not "Ref" + "erenz".
    r"(?![A-Za-zäöüß])\.?\s*[:#]?\s*(?P<id>[A-Za-z0-9][A-Za-z0-9_/-]{2,24})",
    re.I,
)
_REQ_BARE = re.compile(r"(?<![\w-])(?P<id>(?:JR|REQ|R)[-_]?\d{4,8})(?![\w-])")
_REQ_PAREN = re.compile(r"\((?P<id>[A-Z]{1,6}-\d{2,8})\)")


def extract_req_id(*texts: str) -> str | None:
    """A requisition / reference id such as "NR-2041", from the first text that has one."""
    for text in texts:
        for pattern in (_REQ_LABELLED, _REQ_PAREN, _REQ_BARE):
            for found in pattern.finditer(text):
                value = found.group("id").strip("-_/").upper()
                if any(ch.isdigit() for ch in value) and len(value) >= 3:
                    return value
    return None


_END = r"(?=\s*(?:$|[\n|!?:;(\[,]|\s[-–—]\s|\.(?:\s|$)))"
_ROLE_END = (
    r"(?=\s*(?:$|[\n|!?:;(\[,]|\s[-–—]\s|\.(?:\s|$)|"
    r"\s(?i:bei|at|with|und|and|wurde|was|has|ist|is|haben|vom|from|role|position|stelle)(?!\w)))"
)
_EMPLOYER_EXPLICIT = [
    re.compile(pattern)
    for pattern in (
        r"(?i:your application (?:was|has been) sent to)\s+(?P<e>.{2,80}?)" + _END,
        r"(?i:bewerbung wurde an)\s+(?P<e>.{2,80}?)\s+(?i:gesendet|versendet)",
        r"(?i:thank(?:s| you) for applying (?:to|at|with))\s+(?P<e>.{2,80}?)" + _END,
        r"(?i:(?:your|my) application (?:to|at|with))\s+(?P<e>.{2,80}?)" + _END,
        r"(?i:(?:ihre|ihrer|deine|deiner|meine) bewerbung bei(?: der| dem| den)?)\s+(?P<e>.{2,80}?)"
        + _END,
        r"(?i:your offer from|offer from|angebot von|angebot der)\s+(?P<e>.{2,80}?)" + _END,
    )
]
_EMPLOYER_LOOSE = [
    re.compile(pattern)
    for pattern in (
        r"(?i:bewerbung)[^.\n]{0,100}?\s(?i:bei(?: der| dem| den)?)\s+(?P<e>[A-ZÄÖÜ0-9].{1,80}?)"
        + _END,
        r"(?i:application|interview|position|role)[^.\n]{0,100}?\s(?i:at|with)\s+"
        r"(?P<e>[A-ZÄÖÜ0-9].{1,80}?)" + _END,
    )
]
_ROLE_PATTERNS = [
    re.compile(pattern)
    for pattern in (
        r"(?i:bewerbung (?:als|um die (?:stelle|position)(?: als)?|für die (?:stelle|position)"
        r"(?: als)?|auf die (?:stelle|position)(?: als)?|auf|für|um))\s+(?P<r>.{3,80}?)"
        + _ROLE_END,
        r"(?i:bewerbe ich mich (?:als|um die (?:stelle|position)(?: als)?|auf die "
        r"(?:stelle|position)(?: als)?))\s+(?P<r>.{3,80}?)" + _ROLE_END,
        r"(?i:application for(?: the| our)?(?: position| role)?(?: of| as)?)\s+(?P<r>.{3,80}?)"
        + _ROLE_END,
        r"(?i:(?:applying|applied|apply) for(?: the| our)?(?: position| role)?(?: of| as)?)\s+"
        r"(?P<r>.{3,80}?)" + _ROLE_END,
        r"(?i:for (?:the|our)|für (?:die|unsere)|to (?:the|our))\s+(?P<r>.{3,80}?)\s+"
        r"(?i:role|position|stelle|opening)(?!\w)",
        r"(?i:(?:interview(?: invitation)?|vorstellungsgespräch|kennenlerngespräch|"
        r"vertragsangebot|job offer|offer|absage|eingangsbestätigung))\s*[:–—-]\s*"
        r"(?P<r>.{3,80}?)" + _ROLE_END,
        r"(?i:(?:stelle|position|rolle|role)(?: als| of| as)?)\s*:?\s+(?P<r>[A-ZÄÖÜ].{2,80}?)"
        + _ROLE_END,
    )
]
_GENDER_MARK = re.compile(
    r"\s*\(?\b(?:[mwfdx]\s*/\s*[mwfdx](?:\s*/\s*[mwfdx])?|all genders|gn)\b\)?", re.I
)
_LEADING_ARTICLE = re.compile(r"^(?:the|a|an|our|die|der|den|eine[nr]?|unsere[nr]?)\s+", re.I)
_NOT_A_NAME = frozenset(
    {
        "uns",
        "us",
        "our company",
        "unserem unternehmen",
        "unserem haus",
        "ihnen",
        "you",
        "your",
        "the team",
        "our team",
    }
)
_NOT_A_ROLE = re.compile(
    r"(?<!\w)(?:bewerbung\w*|application|unterlagen|interview|gespräch|ihre[rnm]?|your|unsere[rnm]?"
    r"|our|uns|you|sie|wahl|choice)(?!\w)",
    re.I,
)


def _clean_employer(raw: str) -> str | None:
    value = raw.strip().strip("\"'").rstrip(".,;:!")
    # "the Senior Data Engineer position at Aurelia Health" → "Aurelia Health"
    for joiner in (" at ", " bei "):
        if joiner in value.lower():
            value = value[value.lower().rindex(joiner) + len(joiner) :]
    value = _LEADING_ARTICLE.sub("", value).strip()
    if not value or value.lower() in _NOT_A_NAME or len(value) > 80:
        return None
    if not any(ch.isalpha() for ch in value) or len(value.split()) > 7:
        return None
    return value


def _clean_role(raw: str, employer: str | None) -> str | None:
    value = _GENDER_MARK.sub("", raw).strip().strip("\"'").rstrip(".,;:!-–")
    value = _LEADING_ARTICLE.sub("", value).strip()
    if not 3 <= len(value) <= 80 or len(value.split()) > 8:
        return None
    if not any(ch.isalpha() for ch in value) or _NOT_A_ROLE.search(value):
        return None
    if employer and value.lower() == employer.lower():
        return None
    return value


def _first(patterns: list[re.Pattern[str]], group: str, *texts: str) -> str | None:
    for text in texts:
        for pattern in patterns:
            found = pattern.search(text)
            if found:
                return found.group(group)
    return None


def _role_above_employer_line(body: str, employer: str | None) -> str | None:
    """Portal receipts list the job as "<title>" on one line and "<employer> · <city>" on the
    next. Returns that title."""
    if not employer:
        return None
    lines = body.split("\n")
    for above, line in zip(lines, lines[1:], strict=False):
        if line.lower().startswith(employer.lower()) and (role := _clean_role(above, employer)):
            return role
    return None


def _extract_employer(facts: MailFacts, subject: str, body: str, domain: str) -> tuple[str, str]:
    """(employer, sender_name). `sender_name` is set only when the display name was used."""
    for text in (subject, body):
        raw = _first(_EMPLOYER_EXPLICIT, "e", text)
        if raw and (employer := _clean_employer(raw)):
            return employer, ""
    if from_domain := _name_from_domain(domain):
        return from_domain, ""
    # An ATS sends for many employers: there the display name is the employer's name.
    if (
        not facts.is_sent
        and is_ats_domain(domain)
        and (employer := _employer_from_display_name(facts.from_name))
    ):
        return employer, employer
    for text in (subject, body):
        raw = _first(_EMPLOYER_LOOSE, "e", text)
        if raw and (employer := _clean_employer(raw)):
            return employer, ""
    return "", ""


def _extract_role(subject: str, body: str, employer: str | None) -> str | None:
    for text in (subject, body[:3000]):
        for pattern in _ROLE_PATTERNS:
            for found in pattern.finditer(text):
                if role := _clean_role(found.group("r"), employer):
                    return role
    return _role_above_employer_line(body, employer)


# ---------------------------------------------------------------- classification


def _counterpart(facts: MailFacts) -> str:
    """The other party's domain: the first recipient's for sent mail, else the sender's."""
    if facts.is_sent:
        return domain_of(facts.to_addresses[0]) if facts.to_addresses else ""
    return domain_of(facts.from_address)


def _decide_sent(subject: str, body: str) -> tuple[str, list[_Hit], bool]:
    """(kind, hits, wants_body) for a message the user wrote."""
    if _REPLY_PREFIX.search(subject):
        return OTHER, [], False  # a reply in a conversation, not a new application
    hits = _find(_SENT_SUBJECT, subject, "") + _find(_SENT_BODY, "", body)
    if _strong(hits):
        return APPLICATION_SENT, hits, False
    if hits:
        return APPLICATION_SENT, hits, True
    return OTHER, [], bool(_SENT_CONTEXT.search(subject))


def _decide_received(
    subject: str, body: str, *, from_portal: bool, application_subject: bool
) -> tuple[str, list[_Hit], bool]:
    """(kind, hits, wants_body) for incoming mail. The order of the checks is the policy.

    Args:
        from_portal: the sender is a job portal (LinkedIn, Stepstone, XING, …).
        application_subject: the subject is about an application the user already sent.
    """
    text = f"{subject}\n{body}"
    rejection = _find(_REJECTION, subject, body)
    offer = _find(_OFFER, subject, body, skip_conditional=True)
    interview = _find(_INTERVIEW, subject, body, skip_conditional=True)
    receipt = _find(_RECEIPT, subject, body)
    recruiter = _find(_RECRUITER, subject, body)
    about_application = bool(_APPLICATION_CONTEXT.search(text)) or bool(_strong(receipt))

    # A portal sends alerts and application mail from the same addresses. Mail about an
    # application the user sent (a receipt, or a subject that says so) is judged by the rules
    # below like any employer's mail. Everything else from a portal (alerts, digests, "who
    # viewed your profile") is a job alert or nothing, never evidence.
    if from_portal and not _strong(receipt) and not application_subject:
        alert = _find(_ALERT, subject, body)
        return (JOB_ALERT, alert, False) if alert else (OTHER, [], False)
    if _strong(recruiter) and not about_application:
        return RECRUITER_OUTREACH, recruiter, False
    if _strong(rejection):
        return REJECTION, rejection, False
    if _strong(offer):
        return OFFER, offer, False
    if _strong(interview):
        return INTERVIEW_INVITATION, interview, False
    if _strong(receipt):
        return APPLICATION_RECEIVED, receipt, False
    if about_application:
        # Weak wording about a real application: worth reading the body, then a human look.
        for kind, hits in (
            (REJECTION, rejection),
            (INTERVIEW_INVITATION, interview),
            (OFFER, offer),
        ):
            if hits:
                return kind, hits, True
        return OTHER, [], True
    return OTHER, [], False


def classify(facts: MailFacts) -> Classification:
    """Classify one message from its headers, snippet and (if given) body.

    `needs_body=True` asks the caller to fetch the body and classify again; without a body
    the result is provisional. Nothing here stores or logs the text.
    """
    subject = _normalise(facts.subject)[: SUBJECT_MAX_CHARS * 2]
    has_body = facts.body is not None
    body = _normalise(facts.body if has_body else facts.snippet)[:BODY_MAX_CHARS]
    domain = _counterpart(facts)

    if facts.is_sent:
        kind, hits, wants_body = _decide_sent(subject, body)
    else:
        kind, hits, wants_body = _decide_received(
            subject,
            body,
            from_portal=facts.portal is not None or portal_of(domain) is not None,
            application_subject=facts.application_subject
            or bool(_APPLICATION_CONTEXT.search(subject)),
        )

    if kind in (OTHER, JOB_ALERT):
        confidence = 0.9 if kind == JOB_ALERT else 0.0
        return Classification(
            kind=kind,
            confidence=confidence,
            signals=_signals(hits),
            needs_body=wants_body and not has_body,
            counterpart_domain=domain,
        )

    employer, sender_name = _extract_employer(facts, subject, body, domain)
    role = _extract_role(subject, body, employer or None)
    confidence = _confidence(hits)
    req_id = extract_req_id(subject, body)
    # The headers and snippet are enough only when they already give everything the matching
    # uses; otherwise the caller reads the body once (it is not stored).
    incomplete = kind != RECRUITER_OUTREACH and (
        confidence < CLEAR_CONFIDENCE or not role or not req_id
    )
    return Classification(
        kind=kind,
        confidence=confidence,
        signals=_signals(hits),
        needs_body=not has_body and (wants_body or incomplete or not employer),
        req_id=req_id,
        employer=employer or None,
        role=role,
        counterpart_domain=domain,
        sender_name=sender_name,
    )
