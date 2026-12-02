# Policy and modes

This file covers the pure decision rules that stand between a recognized fact
and a write (`domain/memory_policy.py`), the resolution of the effective memory
mode for one chat (`services/memory_mode.py`), and the blocked-memory lineage
every reader shares (`services/memory_eligibility.py`). The mode gates
permanent memory; temporary memory is written regardless of it.

## Where it sits

- `routes/worker.py` resolves the mode with `load_effective_memory_mode` on
  turn start and before every confirm / auto-save call, and consults
  `plan_for_proposal`/`decide` when it decides whether to arm a proposal.
- `routes/system.py` serves the per-chat override with
  `PUT /v1/conversations/{id}/memory-mode` and returns `memory_mode` and
  `effective_memory_mode` on each conversation in the `GET /v1/conversations`
  list, using `effective_memory_mode`; `services/actions.py` uses it for the
  `SetMemoryMode` action.
- `routes/memory.py` passes the loaded mode into the proposal resolution
  functions.
- `services/context_assembly.py` consumes `blocked_memory_ids_select` and
  `blocked_memory_rows`; `services/context_operations.py` consumes the
  `blocked_memory_ids` frozenset helper. Either way the compiled context and
  the preview never contain an excluded, hidden or deleted fact.

None of these modules performs I/O in the policy file, and none is on the path
to first audio: they run at turn start and at proposal/context time.

## `domain/memory_policy.py` — save, ask, skip

> `apps/api/app/domain/memory_policy.py`

Purpose: given the user's mode and what a fact is about, decide `save`, `ask` or
`skip`. The docstring records the safety direction: "The keyword net can only
raise sensitivity, never lower it, so a missed keyword can make the policy more
permissive than ideal but a model that labels a fact 'normal' can never talk it
past a credential."

### Types

| Symbol | Values |
|---|---|
| `Sensitivity` (`:14`, `StrEnum`) | `NORMAL = "normal"`, `THIRD_PARTY = "third_party"`, `HEALTH = "health"`, `FINANCE = "finance"`, `CREDENTIAL = "credential"` |
| `Decision` (`:22`, `StrEnum`) | `SAVE = "save"`, `ASK = "ask"`, `SKIP = "skip"` |
| `_ORDER` (`:29`) | `(NORMAL, THIRD_PARTY, HEALTH, FINANCE, CREDENTIAL)` — least to most sensitive; `combine` takes the maximum over this order. |

### Constants

| Constant | Value / meaning | Line |
|---|---|---|
| `_ARABIC_CREDENTIAL` | Arabic credential nouns: `كلمة المرور`, `كلمة السر`, `رمز التحقق`, `رمز الدخول`, `رمز الأمان`, `رمز سري`, `الرمز السري`, `الرقم السري`, `رقم الهوية`, `رقم البطاقة`, `عبارة الاسترداد`, `مفتاح سري`, `مفتاح الapi`, `مفتاح ssh`, with an optional leading proclitic `و/ف/ب/ل/ك` | `:43-47` |
| `_ARABIC_LETTER` | `\u0621-\u064A\u066E-\u06D3\u06FA-\u06FF` — bounds the Arabic marker words so `سهو` cannot read as `هو` | `:49` |
| `_ARABIC_MARKER` | whole-word `هو`, whole-word `هي`, `:` or `=` | `:50-54` |
| `_ARABIC_CREDENTIAL_VALUE` | a value within 20 characters after a marker, or 0–3 words followed by a digit/letter | `:56-59` |
| `_CREDENTIAL` | English credential nouns (`password`, `passcode`, `passphrase`, `pin code`, `pin number`, `cvv`, `cvc`, `api key`, `api secret`, `private key`, `ssh key`, `seed phrase`, `recovery code`, `recovery phrase`, `one-time code`, `one-time password`, `backup code`, `otp`, `social security`, `ssn`, `national id`, `passport number`, `safe combination`, `security code`, `2fa code`, `two-factor code`, plural allowed); `pin is/: /= <digit>`; token literals (`sk-…`, `ghp_…`, `AKIA…`, `xox[abprs]-`, `eyJ….`); `api key`/`token`/`secret` followed by `is`/`:`/`=` and 6+ non-space characters; the Arabic pattern with a value | `:61-74` |
| `_FINANCE` | salary, income, net worth, debt, loan, mortgage, credit card, card number, bank account, account number, iban, routing number, tax/taxes, bankrupt\*, invest\*, savings, `بطاقة الائتمان` | `:75-79` |
| `_HEALTH` | diagnos\*, medication, prescri\*, therapy, therapist, depress\*, anxiety, diabet\*, cancer, pregnan\*, hiv, allerg\*, surgery, disorder, illness, disease, doctor, medical, blood pressure, metformin, insulin | `:80-86` |
| `_DIGIT_TRANSLATION` | maps Arabic-Indic and Persian digits `٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹` to ASCII | `:87` |
| `_MONTH` | English month names and abbreviations | `:88` |
| `_DATE_TIME` | ISO-like dates, `d/m/y`, `H:MM(:SS)`, `Month d, yyyy`, `d Month yyyy` — removed before any digit-run count | `:89-97` |
| `_THIRD_PARTY` | `my <relation>` for boss, ex, wife, husband, partner, girlfriend, boyfriend, mother, father, mom, dad, sister, brother, friend, coworker, colleague, neighbour/neighbor, landlord, with an optional `'s` | `:138-143` |

### Functions

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `_digit_runs` (`:99`) | Translates digits to ASCII, removes date/time matches, then walks characters: digits accumulate; a **letter** ends a run; every other character (comma, dash, slash, underscore, space, NBSP) is a separator. A `+` sets `pending_plus`, recorded when the next digit starts a run. Returns runs with a `plus` flag. | `text: str` → `list[tuple[str, bool]]` |
| `looks_like_phone` (`:124`) | True when any run has ≥ 9 digits, or carries a leading `+` and has ≥ 7 digits. | `text: str` → `bool` |
| `has_long_number` (`:129`) | Alias of `looks_like_phone`; the docstring records the known limitation that 9+ digit ordinary facts (IP addresses, ISBNs, coordinates, long decimals) are refused as well, including after the user says yes. | `text: str` → `bool` |
| `classify_sensitivity` (`:145`) | First hit wins: long number → `credential`; `_CREDENTIAL` → `credential`; `_FINANCE` → `finance`; `_HEALTH` → `health`; `_THIRD_PARTY` → `third_party`; else `normal`. | `text: str` → `Sensitivity` |
| `combine` (`:160`) | `max(labels, key=_ORDER.index, default=NORMAL)` — the most sensitive of several labels. | `*labels: Sensitivity` → `Sensitivity` |
| `decide` (`:165`) | The save/ask/skip rule below. | `mode: MemoryMode, sensitivity: Sensitivity, *, explicit: bool, negated: bool = False` → `Decision` |
| `plan_for_proposal` (`:189`) | `decide(mode, classify_sensitivity(text), explicit=…, negated=…)` — the decision for a proposed fact from its text. | `mode, text, *, explicit, negated=False` → `Decision` |

### Decision matrix

`decide` (`:165`) in order:

1. `mode == "off"` **or** the sensitivity is `CREDENTIAL` → `SKIP`.
2. `mode == "ask"` **or** `negated` → `ASK`.
3. Otherwise (`auto`) → `SAVE`, whatever the sensitivity.

| Mode | `normal` | `third_party` | `health` | `finance` | `credential` |
|---|---|---|---|---|---|
| `off` | skip | skip | skip | skip | skip |
| `ask` | ask | ask | ask | ask | skip |
| `auto` (explicit or not) | save | save | save | save | skip |
| any mode, `negated=True` | ask | ask | ask | ask | skip |

The rules, as the docstring states them:
- A credential is never saved in any mode, however it was asked for.
- A negated fact retracts something stored, so the policy never applies it
  silently. The background observer skips a retraction instead of asking.
- **Automatic mode never asks (owner decision, 2 Dec).** Every other fact,
  health, money and other people's details included, is saved permanently.
  The app shows "Remembered" (or "Updated") with Undo, and Undo is the consent
  step. Before 2 Dec, health and finance asked once, and so did a non-explicit
  third-party fact.

### Invariants and gotchas

- The keyword net is English plus Arabic credential patterns only. The shared
  auto-save gate therefore refuses a fact whose letters are not all Latin
  (`latin_only` in `services/memory_save.py`, used by both the reply flow and the
  background observer): such a fact keeps its proposal and the app asks instead
  of saving it silently.
- A missed keyword can only make the policy more permissive; a matching one can
  only raise the label (`combine` is monotonic).
- Date and time shapes are removed before digit counting, so `2024-01-01` and
  `12:30` are ordinary facts, while `4,012–8888–8888–1881` is not (separators do
  not break a run).
- `has_long_number` refuses some legitimate long numbers by design; the code
  comment says the behaviour is kept "on the safe side".

Tests: `tests/test_memory_policy.py` (credential never saved in any mode; `off`
never saves or asks; `ask` never saves; a permissive mode never turns save into
skip; `combine` monotonic; the keyword net can only raise a model label),
`tests/test_memory_policy_cases.py` (≥ 240 stored cases with per-category
minimum counts, Arabic cases, false-refusal cases, a baseline reproduction).

## `services/memory_mode.py` — effective mode

> `apps/api/app/services/memory_mode.py`

Purpose: one conversation may override the account default. `NULL` means
"follow the account default"; an unknown stored value fails closed to `off`.
The mode type is `MemoryMode = Literal["off", "ask", "auto"]`
(`domain/contracts.py:205`).

| Symbol | Behaviour |
|---|---|
| `_VALID_MODES` (`:17`) | `frozenset({"off", "ask", "auto"})` |
| `effective_memory_mode` (`:20`) | `effective_memory_mode(conversation_mode: str \| None, account_mode: str \| None) -> MemoryMode`. The conversation override wins whenever it is not `None`; an unrecognised value there returns `"off"`. Else the account mode when not `None`, with an unrecognised value returning `"off"`. Else `"auto"`. |
| `load_effective_memory_mode` (`:32`) | `load_effective_memory_mode(db, conversation_id) -> MemoryMode`. Loads the conversation with `deleted_at IS NULL` and `populate_existing=True`; a missing or deleted conversation returns `"off"`. Loads the owner's `UserSetting` (`populate_existing=True`) and returns the matrix. Reads `conversations.memory_mode` and `user_settings.memory_mode`. |

Resolution table (rows: conversation value; columns: account value):

| conversation \ account | `NULL` | `off` | `ask` | `auto` | unknown |
|---|---|---|---|---|---|
| `NULL` | `auto` | `off` | `ask` | `auto` | `off` |
| `off` | `off` | `off` | `off` | `off` | `off` |
| `ask` | `ask` | `ask` | `ask` | `ask` | `ask` |
| `auto` | `auto` | `auto` | `auto` | `auto` | `auto` |
| unknown | `off` | `off` | `off` | `off` | `off` |

Notes:

- `load_effective_memory_mode` re-reads with `populate_existing` so a mode
  changed in the same session (for example by an action) is not served from the
  identity map.
- The per-chat override is stored on the conversation row and served by
  `routes/system.py`, which also refuses a chat-scoped request from an owner-level
  endpoint.
- Switching a chat to `off` blocks an already armed proposal: the resolution
  functions re-read the mode and `resolve_proposal` raises `MEMORY_OFF` (409).
  A sibling chat is unaffected.
- Temporary memory ignores the mode: `off` does not stop the temporary writer or
  the background producer.

Tests: `tests/test_memory_mode_chat.py` (the matrix, a mid-chat switch blocking
an armed proposal, a sibling chat unaffected, a deleted chat having no mode, the
HTTP `PUT` and owner scoping) and `tests/test_memory_mode_routes.py` (turning
memory off blocks proposals).

## `services/memory_eligibility.py` — blocked lineage

> `apps/api/app/services/memory_eligibility.py`

Purpose: one conversation-scoped exclusion policy for memory and its tracked
descendants. Two rules combine: an **exclusion** is per conversation, and a
**hidden** or **deleted** memory is blocked in every conversation. The
correction lineage propagates both: if a fact is blocked, every correction that
supersedes it is blocked too, so a corrected fact cannot re-introduce an
excluded one.

```mermaid
flowchart LR
    A["seed: owner's memories<br/>excluded in this chat (active)<br/>OR status hidden/deleted"] --> B["recursive CTE<br/>blocked_memory_lineage"]
    B -->|"UNION: Memory.supersedes_id = blocked.id"| B
    B --> C["select blocked.id"]
    C --> D["blocked_memory_ids → frozenset"]
    C --> E["blocked_memory_ids_select → subquery"]
    C --> F["blocked_memory_rows → the rows, visible_in(chat)"]
```

| Symbol | Behaviour |
|---|---|
| `_blocked_query` (`:10`) | `select(Memory.id)` seeded by an outer join from `Memory` to `ContextExclusion` on `memory_id`, owner and conversation with `active IS TRUE`; the seed keeps a row when the exclusion exists **or** `Memory.status IN ("hidden", "deleted")`. A recursive CTE named `blocked_memory_lineage` unions descendants via `Memory.supersedes_id == blocked.c.id` (owner-scoped). `UNION` (not `UNION ALL`) removes duplicates and terminates even for cyclic legacy data. |
| `blocked_memory_ids` (`:37`) | The blocked ids as a `frozenset[str]`. |
| `blocked_memory_ids_select` (`:41`) | The same select for callers that combine reads (used by `memory_terms.search_all_memories`, `memory_terms.temporary_memories` and `context_assembly`). |
| `blocked_memory_rows` (`:46`) | The blocked rows themselves, owner-scoped and `visible_in(conversation_id)`, in one statement: ids, source turns and policy evidence together. |

Invariants:

- The seed is owner- and conversation-scoped for the exclusion half, but
  memory-level for the hidden/deleted half: a hidden or deleted fact blocks in
  every chat.
- The recursive member is owner-scoped so a foreign memory id in
  `supersedes_id` cannot enter the set.
- Hidden and deleted rows are blocked here as well as filtered by
  `status == "active"` in most readers; the double filter is what makes derived
  history (snapshots, source turns) drop them like an exclusion.

Tests: `tests/test_memory_scope.py`,
`tests/test_voice_memory_exclusion.py`, `tests/test_memory.py` (exclusion
lineage), `tests/test_memory_terms.py` (visibility/exclusion filters).
