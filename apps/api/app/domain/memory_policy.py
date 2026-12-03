"""Pure memory-saving policy: given the user's mode and what a fact is about, save, ask or skip.

No I/O and no model call. The model may only *propose* a fact; this decides what happens next. Jev's tier question
judges what a fact is about; the deterministic floor here only adds ``CREDENTIAL`` for a credential stated with its
value or a long number, so a model that labels such a fact "normal" can never talk it past the floor.
"""

import re
from enum import StrEnum

from app.domain.contracts import MemoryMode


class Sensitivity(StrEnum):
    NORMAL = "normal"
    THIRD_PARTY = "third_party"
    HEALTH = "health"
    FINANCE = "finance"
    CREDENTIAL = "credential"


class Decision(StrEnum):
    SAVE = "save"
    ASK = "ask"
    SKIP = "skip"


# Least to most sensitive. ``max`` over this order is how two labels combine.
_ORDER = (
    Sensitivity.NORMAL,
    Sensitivity.THIRD_PARTY,
    Sensitivity.HEALTH,
    Sensitivity.FINANCE,
    Sensitivity.CREDENTIAL,
)

# The credential floor (owner, 2 Dec: Jev decides, regex only guards). It blocks only a credential *with its value*
# ("my pin is 1234", "the wifi password is fluffy123", "door code: 4412") or an unmistakable key literal; a bare
# mention ("I forgot my Netflix password") is ordinary prose and is judged by Jev's tier question, never blocked here.
# Arabic proclitics (و، ب، ل، ف، ك) are word characters, so a leading ``\b`` hides "وكلمة المرور". The term may
# appear anywhere; a value or assignment shape is still required so ordinary prose ("I forgot the password") does not
# match.
_ARABIC_CREDENTIAL = (
    r"(?:[وفبلك]\s*)?(?:كلمة\s+(?:ال)?(?:مرور|سر)|رمز\s+(?:التحقق|الدخول|الأمان|سري|السر)|"
    r"الرمز\s+السري|للرمز\s+السري|الرقم\s+السري|للرقم\s+السري|رقم\s+(?:الهوية|البطاقة)|"
    r"عبارة\s+الاسترداد|مفتاح\s+(?:سري|الapi|ssh))"
)
# The assignment markers are words too: "سهو" must not read as "هو". Arabic letters (not digits/punctuation) bound them.
_ARABIC_LETTER = r"\u0621-\u064A\u066E-\u06D3\u06FA-\u06FF"
_ARABIC_MARKER = (
    rf"(?:(?<![{_ARABIC_LETTER}])هو(?![{_ARABIC_LETTER}])|"
    rf"(?<![{_ARABIC_LETTER}])هي(?![{_ARABIC_LETTER}])|:|=)"
)
# The value may follow directly, after up to a few ordinary words, or after an assignment marker. A term with no
# value or assignment ("I forgot the password") is ordinary prose and stays out.
_ARABIC_CREDENTIAL_VALUE = (
    rf"(?:[^\n]{{0,20}}?{_ARABIC_MARKER}\s*\S{{1,20}}|"
    r"\s+(?:[^\s]+\s+){0,3}[0-9٠-٩A-Za-z][\w!@#$%^&*._-]{0,19})"
)

# Terms whose value is a secret whatever it looks like: "password is hunter", "token: abc".
_SECRET_TERM = (
    r"(?:password|passcode|passphrase|pin(?: code| number)?|cvv|cvc|api[ _-]?(?:key|secret)|private key|"
    r"ssh[ -]?key|seed phrase|recovery (?:code|phrase)|one[- ]time (?:code|password)|backup code|otp|"
    r"social security(?: number)?|ssn|national id(?: number)?|passport number|safe combination|security code|"
    r"(?:2fa|two[- ]factor) code|client secret|token)s?"
)
# What the secret belongs to, between the term and its value: "the password for my email is ...", "the code to my safe
# is ...". Only a short prepositional phrase, so "my password manager is great" stays ordinary prose.
_BELONGS_TO = r"(?:\s+(?:for|to|of|on|at)\s+(?:[\w'-]+\s+){0,2}?[\w'-]+)?"
_ASSIGNED = r"\s*(?:is|are|was|were|=|:)\s*"
_CREDENTIAL = re.compile(
    # A secret term with its value: "my wifi password is fluffy123", "pin: 1234", "the password for my email is x".
    rf"\b{_SECRET_TERM}{_BELONGS_TO}{_ASSIGNED}\S"
    # A bare "secret" only with its value right after it: "my secret is x", not "my secret to good coffee is beans".
    rf"|\bsecrets?{_ASSIGNED}\S"
    # Any code given as digits: "my door code is 4412", "the code to my safe is 1234". "My code is ready" has none.
    rf"|\bcodes?{_BELONGS_TO}{_ASSIGNED}\d"
    # Token and key literals that are unmistakable even without a label.
    r"|(?:sk-[A-Za-z0-9_-]{8,}|ghp_[A-Za-z0-9]{8,}|AKIA[0-9A-Z]{8,}|xox[abprs]-|eyJ[A-Za-z0-9_-]{10,}\.)"
    # Arabic credential terms with an optional proclitic and a value/assignment.
    rf"|{_ARABIC_CREDENTIAL}{_ARABIC_CREDENTIAL_VALUE}",
    re.IGNORECASE,
)
# Arabic-Indic and Persian digits become ASCII before any count, and punctuation (comma, en/em dash, Arabic comma,
# NBSP, slash, underscore, ...) is a separator rather than a break. A run therefore spans "4,012–8888–8888–1881".
_DIGIT_TRANSLATION = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_DATE_TIME = re.compile(
    r"\b\d{4}[-/.]\d{1,2}[-/.]\d{1,2}(?:[T\s]\d{1,2}:\d{2}(?::\d{2})?)?\b"
    r"|\b\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}\b"
    r"|\b\d{1,2}:\d{2}(?::\d{2})?\b"
    rf"|\b{_MONTH}\s+\d{{1,2}},?\s+\d{{4}}\b"
    rf"|\b\d{{1,2}}\s+{_MONTH}\.?,?\s+\d{{4}}\b",
    re.IGNORECASE,
)


def _digit_runs(text: str) -> list[tuple[str, bool]]:
    """Digit runs after date/time exclusion; separators do not break a run, letters do. ``plus`` tracks a leading +."""
    normalised = _DATE_TIME.sub(" ", text.translate(_DIGIT_TRANSLATION))
    runs: list[tuple[str, bool]] = []
    current: list[str] = []
    plus = False
    pending_plus = False
    for character in normalised:
        if character.isdigit():
            if not current:
                plus = pending_plus
            current.append(character)
            pending_plus = False
        elif character.isalpha():
            if current:
                runs.append(("".join(current), plus))
                current = []
            pending_plus = False
        elif character == "+":
            pending_plus = True
    if current:
        runs.append(("".join(current), plus))
    return runs


def looks_like_phone(text: str) -> bool:
    """A card/phone/ID run: >= 9 digits, or a leading + with a country-shaped run of at least 7 digits."""
    return any(len(run) >= 9 or (plus and len(run) >= 7) for run, plus in _digit_runs(text))


def has_long_number(text: str) -> bool:
    """Nine or more digits in a row (a card, phone or ID number): never saved without asking, whatever the words say.

    Known limitation, kept on the safe side: 9+ digit ordinary facts (IP addresses, ISBNs, coordinates, long
    decimals) are also never saved, and ``/internal/agent/memory/confirm`` refuses them even after the user says yes.
    """
    return looks_like_phone(text)


# Any credential word at all. Paths that never ask Jev's tier question (the memory tool, the synchronous auto save,
# ask-mode confirmation, temporary facts) block on it, because a value can follow in any word order: "I use hunter2
# as my gmail password". Only the observer, where Jev's tier answer decides, uses the narrower value-bearing floor.
_CREDENTIAL_MENTION = re.compile(
    r"\b(?:password|passcode|passphrase|pin (?:code|number)|cvv|cvc|api[ -]?(?:key|secret)|private key|ssh[ -]?key|"
    r"seed phrase|recovery (?:code|phrase)|one[- ]time (?:code|password)|backup code|otp|social security|ssn|"
    r"national id|passport number|safe combination|security code|(?:2fa|two[- ]factor) code)s?\b",
    re.IGNORECASE,
)


def classify_sensitivity(text: str, *, jev_checked: bool = False) -> Sensitivity:
    """The deterministic floor: ``CREDENTIAL`` for a long number or a credential, else ``NORMAL``.

    It can only block. With ``jev_checked`` (the caller also asks Jev's tier question), only a credential given with
    its value blocks, so "I forgot my Netflix password" passes to Jev. Without it, any credential word blocks.
    Health, money and other people are never blocked in ``auto`` mode (owner, 2 Dec).
    """
    if has_long_number(text) or _CREDENTIAL.search(text):
        return Sensitivity.CREDENTIAL
    if not jev_checked and _CREDENTIAL_MENTION.search(text):
        return Sensitivity.CREDENTIAL
    return Sensitivity.NORMAL


def combine(*labels: Sensitivity) -> Sensitivity:
    """The most sensitive of several labels (model label plus keyword net)."""
    return max(labels, key=_ORDER.index, default=Sensitivity.NORMAL)


def decide(mode: MemoryMode, sensitivity: Sensitivity, *, explicit: bool, negated: bool = False) -> Decision:
    """What to do with a proposed fact.

    * ``off`` never saves, even when the user explicitly asks; the spoken reply says memory is off.
    * A credential is never saved in any mode, however it was asked for.
    * ``ask`` always asks, so the user hears one question per fact. So does a negated fact in any mode, because it
      retracts a stored fact instead of adding one.
    * ``auto`` never asks (owner, 2 Dec): every fact that is not a credential is saved permanently, health, money
      and other people's details included, and the app shows "Remembered" with Undo. Undo is the consent step.
    """
    if mode == "off" or sensitivity is Sensitivity.CREDENTIAL:
        return Decision.SKIP
    if mode == "ask" or negated:
        # A negated fact ("I no longer live in X") retracts something already stored, so it always needs consent.
        return Decision.ASK
    return Decision.SAVE


def plan_for_proposal(mode: MemoryMode, text: str, *, explicit: bool, negated: bool = False) -> Decision:
    """The decision for a proposed fact, from its text. The keyword net sets the sensitivity."""
    return decide(mode, classify_sensitivity(text), explicit=explicit, negated=negated)
