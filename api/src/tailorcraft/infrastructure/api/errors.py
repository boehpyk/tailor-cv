"""`DomainError` -> `HTTPException` translation for this API's whole HTTP surface — `identity`,
`intake`, `posting`, `tailoring`, `export` and `tracking`.

The domain never raises `HTTPException` and never carries a status code (CLAUDE.md, ADR-0004) — this
is the one module that assigns one, for every `DomainError` this slice's use cases can raise.

**Why this lives in its own module instead of only inside `routers/intake.py`.** `deps.py`'s
`require_guest_session` cookie dependency needs the exact same 401 shape `routers/intake.py` uses for
a `GuestSessionExpired`/`GuestSessionNotFound` raised deeper inside a use case — and a dependency's
own exception cannot be caught by a router handler's `try/except`, because FastAPI raises it before
the handler body ever runs. Sharing one mapping here, imported by both, is what keeps the two 401s
from drifting into two different messages for the same failure. This module is still squarely
"infrastructure" (it imports `fastapi` and the domain's error types, nothing the other direction) —
the architectural rule it satisfies is "the domain doesn't know HTTP exists", not "the translation
must be textually inside one specific file".
"""

from __future__ import annotations

from datetime import timedelta
from typing import Final, assert_never

import structlog
from fastapi import HTTPException, status

from tailorcraft.domain.billing.errors import CreditAccountNotFound, NoCreditsLeft
from tailorcraft.domain.export.errors import (
    DocumentRenderFailed,
    DocumentRenderTimedOut,
    ExportFormatNotInline,
    ExportFormatNotQueued,
    ExportJobNotFound,
    ExportNotQueued,
    ExportNotReady,
    LayoutTemplateNotApplicable,
    TailoringRunNotExportable,
    TooManyExportJobs,
)
from tailorcraft.domain.identity.errors import (
    AccessTokenInvalid,
    AccountDisabled,
    AccountMailQueueUnavailable,
    ConfirmationTokenInvalid,
    EmailAlreadyRegistered,
    GuestSessionExpired,
    GuestSessionNotFound,
    InvalidCredentials,
    InvalidEmailAddress,
    InvalidEmailSearch,
    InvalidUserDirectoryCursor,
    LoginNotFound,
    PasswordHashingFailed,
    RefreshInProgress,
    RefreshTokenReused,
    ResetTokenInvalid,
    UserNotFound,
    WeakPassword,
)
from tailorcraft.domain.identity.value_objects import WeakPasswordReason
from tailorcraft.domain.intake.errors import (
    BaseCvNotFound,
    InvalidFilename,
    InvalidLabel,
    TooManyBaseCvs,
    TooManySavedBaseCvs,
)
from tailorcraft.domain.posting.errors import (
    EmptyJobPostingText,
    InvalidCompanyName,
    InvalidSourceUrl,
    JobPostingFetchFailed,
    JobPostingNotFound,
    JobPostingTextTooLong,
    JobPostingTextTooShort,
    TooManyJobPostings,
)
from tailorcraft.domain.posting.value_objects import FetchFailureReason
from tailorcraft.domain.retention.errors import (
    AccountNotFound,
    HistoryEntryInProgress,
    InvalidGuestSessionCursor,
)
from tailorcraft.domain.scoring.errors import (
    BaseCvNotReadyForScoring,
    ComparisonUnavailable,
    FitScoreSpendCapReached,
    FitScoringFailed,
    InvalidFingerprint,
    InvalidFitAssessment,
    InvalidFitGap,
    InvalidMicroUsd,
    InvalidModelName,
    InvalidPromptVersion,
    InvalidScorePercent,
    InvalidScoringPrices,
    InvalidScoringText,
    InvalidScoringUsage,
    TooManyFitScores,
)
from tailorcraft.domain.scoring.value_objects import FitScoreFailureReason
from tailorcraft.domain.shared.counters import InvalidCounterRange
from tailorcraft.domain.shared.errors import DomainError
from tailorcraft.domain.shared.files import FileStoreUnavailable, StoredFileMissing
from tailorcraft.domain.tailoring.errors import (
    AccountRequired,
    BaseCvNotReadyForTailoring,
    EmptyTailoredDocument,
    InvalidHistoryCursor,
    InvalidTailoredDocument,
    TailoredDocumentTooLong,
    TailoredDocumentTooShort,
    TailoredDocumentVersionConflict,
    TailoringAlreadyRunning,
    TailoringNotQueued,
    TailoringRunConcurrentlyModified,
    TailoringRunNotEditable,
    TailoringRunNotFound,
    TailoringRunNotSucceeded,
    TooManyTailoringRuns,
)
from tailorcraft.domain.tracking.errors import (
    ApplicationAlreadyTracked,
    InvalidApplicationTitle,
    TailoringRunNotTrackable,
    TooManyTrackedApplications,
    TrackedApplicationConcurrentlyModified,
    TrackedApplicationNotFound,
    TrackedApplicationVersionConflict,
)

_log = structlog.get_logger(__name__)

# Shared by `deps.py::require_guest_session` (which never reaches a use case at all — it raises
# straight from a missing/unknown cookie) and this module's own mapping for a `GuestSessionExpired`/
# `GuestSessionNotFound` raised *inside* a use case (F-19's defense-in-depth path) — both must read
# identically to a client, so there is exactly one place either can drift from the other: nowhere.
GUEST_SESSION_EXPIRED_DETAIL = {
    "code": "guest_session_expired",
    "message": "Your session has expired or could not be found. Please try again.",
}

# -- identity (slice 2.1) ------------------------------------------------------------------------
# Shared details, for `GUEST_SESSION_EXPIRED_DETAIL`'s reason: a dependency (`require_user`,
# `require_trusted_origin`) and a route that raises the same refusal from its own body (a refresh with
# no cookie, I-19) must read identically, and one constant is the only way that stays true.

NOT_SIGNED_IN_DETAIL = {
    "code": "not_signed_in",
    "message": "You are not signed in.",
}
"""401 for every "this refresh cookie names no live login" (I-19, I-20, I-21, I-27) and for a valid
access token whose user is gone (I-39). One code: after a revocation, "revoked" and "never existed"
are indistinguishable by design (ADR-0020)."""

ACCOUNT_DISABLED_DETAIL = {
    "code": "account_disabled",
    "message": "This account has been disabled.",
}
"""403 for a disabled account (slice 4.2, ADR-0033): a correct password at login, and a valid
bearer whose account an administrator disabled. A 403, not a 401: the credential is fine and a
refresh would not help, so the client must not answer it by signing in again."""

LINK_INVALID_DETAIL = {
    "code": "link_invalid",
    "message": "This link has expired or has already been used.",
}
"""400 for every refused confirmation or reset link (slice 2.5, V-32 … V-34, V-45): malformed,
unknown, used, superseded or expired all read the same — the reason is the log line's alone. The
client renders its own fuller copy (technical plan §4)."""

INVALID_ACCESS_TOKEN_DETAIL = {
    "code": "invalid_access_token",
    "message": "Your session needs to be refreshed.",
}
"""401 for every refused bearer token (I-32 … I-38, I-40). **Never says why** (AC-34): a forger learns
nothing about which check caught them; the reason goes to the log line only."""

WWW_AUTHENTICATE_INVALID_TOKEN = {"WWW-Authenticate": 'Bearer error="invalid_token"'}
"""RFC 6750 §3's challenge, on every `invalid_access_token` (AC-34)."""

BASE_CV_NOT_EXTRACTED_DETAIL = {
    "code": "base_cv_not_extracted",
    "message": "We couldn't read that CV, so there's nothing to tailor. Upload a different file.",
}
"""409 for a CV whose text was never extracted: 1.3's `BaseCvNotReadyForTailoring` (G-8). Slice 2.2's
`SavedBaseCvNotCopyable` (S-28) shared it until 2.4 retired the copy route (ADR-0022 amendment (d))."""

BASE_CV_NOT_SCOREABLE_DETAIL = {
    "code": "base_cv_not_extracted",
    "message": "We couldn't read that CV, so there's nothing to score. Upload a different file.",
}
"""409 for scoring's `BaseCvNotReadyForScoring` (S-24): tailoring's code, because the client's branch
is the same, and a sentence of its own, because tailoring's says "nothing to tailor"."""

SCORING_FAILED_DETAIL = {
    "code": "scoring_failed",
    "message": "We couldn't get a score. Please try again.",
}
"""503 for a failed call, and for anything in `scoring` that should never have reached a route."""

# ADR-0014, amendment of 2026-10-09: a fixed cooldown after `llm_rate_limited`. A constant, not a
# setting: no operator has a reason to tune it. Here because scoring's 429 is built in this module.
PROVIDER_BUSY_COOLDOWN: Final = timedelta(seconds=60)

ORIGIN_NOT_ALLOWED_DETAIL = {
    "code": "origin_not_allowed",
    "message": "This request did not come from FixCV.",
}
"""403 from `require_trusted_origin` (AC-25, I-28). Not a `DomainError`: an `Origin` header is an HTTP
fact the domain has no word for."""


def invalid_access_token_exception() -> HTTPException:
    """The 401 `invalid_access_token` with its `WWW-Authenticate` challenge — one builder, used by
    `deps.require_user` and by this module's `AccessTokenInvalid` branch, so the two cannot drift."""
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        detail=INVALID_ACCESS_TOKEN_DETAIL,
        headers=WWW_AUTHENTICATE_INVALID_TOKEN,
    )


def account_disabled_exception() -> HTTPException:
    """403 `account_disabled` with `Cache-Control: no-store` and **no** `WWW-Authenticate` (a 403 is
    not a credential challenge) — one builder for `deps.require_user`, the login route and this
    module's `AccountDisabled` branch, so the three cannot drift (slice 4.2, ADR-0033)."""
    return HTTPException(
        status.HTTP_403_FORBIDDEN,
        detail=ACCOUNT_DISABLED_DETAIL,
        headers={"Cache-Control": "no-store"},
    )


def account_required_exception() -> HTTPException:
    """403 `account_required` (slice 5.2, plan §0.7): the guest tailoring `POST` and every guest export
    route. One builder, so the three places that answer it cannot drift."""
    return HTTPException(
        status.HTTP_403_FORBIDDEN,
        detail={
            "code": "account_required",
            "message": "Create a free account to tailor your CV.",
        },
        headers={"Cache-Control": "no-store"},
    )


def domain_error_to_http_exception(exc: DomainError) -> HTTPException:
    """Map one `DomainError` to the `HTTPException` the API returns for it.

    Every branch here is a row of `docs/specs/intake-base-cv-upload/feature-spec.md`'s failure
    contract. An exception type that reaches the final `raise exc` is a bug — a use case raising
    something this slice never planned a status code for — so it is re-raised unchanged rather than
    smoothed over into a fake, misleading 4xx; the app's own unhandled-exception path (a real 500)
    is the honest response to a failure this mapping does not know about.
    """
    if isinstance(exc, GuestSessionExpired | GuestSessionNotFound):
        return HTTPException(status.HTTP_401_UNAUTHORIZED, detail=GUEST_SESSION_EXPIRED_DETAIL)

    # -- identity: registration, login, refresh, access tokens (slice 2.1) ----------------------
    # The same function once more, for the module docstring's reason. The union is the specification
    # of what 2.1's use cases and adapters can raise across HTTP. Two identity errors are absent on
    # purpose: `LoginExpired` and `LoginConcurrentlyRotated` are translated inside `RefreshLogin`
    # (into `LoginNotFound` and `RefreshInProgress`) and never reach a route — reaching the floor
    # with either is a bug, and a real 500 is the honest answer to it.
    # Slice 4.1: `NotAnAdministrator` is absent on purpose too, and is not a bug: only
    # `deps.require_admin` translates it, into Starlette's plain 404 rather than this envelope, so a
    # non-admin cannot tell `/api/admin` from a path that does not exist (technical plan §0.4). A
    # mapping here would invite a route to raise it as a 403 that confirms the surface is there.
    if isinstance(
        exc,
        InvalidEmailAddress
        | WeakPassword
        | EmailAlreadyRegistered
        | InvalidCredentials
        | LoginNotFound
        | UserNotFound
        | RefreshInProgress
        | RefreshTokenReused
        | AccessTokenInvalid
        | PasswordHashingFailed
        # Slice 2.5: the two link refusals and a broker that would not take a mail's id.
        | ConfirmationTokenInvalid
        | ResetTokenInvalid
        | AccountMailQueueUnavailable,
    ):
        return _identity_error_to_http(exc)

    # -- the admin users area (slice 4.2, ADR-0033) ---------------------------------------------
    if isinstance(exc, AccountDisabled):
        return account_disabled_exception()
    if isinstance(exc, InvalidEmailSearch):
        # A fixed sentence: the search is something a person typed, never echoed (AC-18).
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "invalid_search",
                "message": "That search is not valid. Use up to 254 characters of an email.",
            },
        )
    if isinstance(exc, InvalidUserDirectoryCursor | InvalidGuestSessionCursor):
        # History's code and sentence (H-26): one meaning for a refused page link everywhere.
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "invalid_cursor",
                "message": "That page link is not valid. Start again from the first page.",
            },
        )

    if isinstance(exc, BaseCvNotFound):
        return HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail={
                "code": "base_cv_not_found",
                "message": "No base CV was found with that id.",
            },
        )

    if isinstance(exc, TooManyBaseCvs):
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "too_many_base_cvs",
                "message": "You have reached the maximum number of base CVs for this session.",
            },
        )

    if isinstance(exc, InvalidFilename):
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "invalid_filename",
                "message": "The uploaded file's name is not valid.",
            },
        )

    # -- saved base CVs and account erasure (slice 2.2) -----------------------------------------
    # The same function once more, for the module docstring's reason. Three things that are
    # deliberately *not* here:
    # - `BaseCvNotOwnedByUser` never reaches a route: the use cases raise `BaseCvNotFound` from it
    #   (AC-8's `__cause__`), so "not yours" and "not there" are one 404, byte-identical (AC-22).
    #   Reaching the floor with it is a bug, and a 500 is the honest answer.
    # - `InvalidCredentials` on `POST /api/auth/delete-account` is **403 `password_incorrect`**,
    #   translated in that handler, not here: login keeps its 401 `invalid_credentials`, and one
    #   error type must not get two global meanings (technical plan §3 `errors.py`).
    # - `UserNotFound` is already 2.1's 401 `not_signed_in`, above.
    if isinstance(exc, TooManySavedBaseCvs | InvalidLabel):
        return _saved_base_cv_error_to_http(exc)

    if isinstance(exc, AccountNotFound):
        # S-46: the second of two concurrent account deletions finds no account — the first already
        # erased it. From the loser's side that is exactly "your account is gone", 2.1's answer to a
        # valid token whose user row went (I-39), so it is the same 401 and not a 404.
        return HTTPException(status.HTTP_401_UNAUTHORIZED, detail=NOT_SIGNED_IN_DETAIL)

    # -- posting (slice 1.2) -------------------------------------------------------------------
    # A branch in the SAME function rather than a second translation module, for the reason this
    # module's docstring already gives: `deps.py` and both routers share one mapping, and one
    # mapping is what keeps two 401s from drifting into two messages.

    if isinstance(exc, JobPostingNotFound):
        return HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail={
                "code": "job_posting_not_found",
                "message": "No job posting was found with that id.",
            },
        )

    if isinstance(exc, TooManyJobPostings):
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "too_many_job_postings",
                "message": (
                    "You have reached the maximum number of job postings for this session. "
                    "Delete one, or start a new session."
                ),
            },
        )

    if isinstance(exc, InvalidCompanyName):
        # ADR-0045 (F-1). Never echoes the value: it is user text.
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "invalid_company_name",
                "message": (
                    "A company name can be up to 120 characters, with no line breaks or tabs."
                ),
            },
        )
    if isinstance(exc, InvalidSourceUrl):
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "invalid_source_url",
                "message": (
                    "That does not look like a job posting link. Paste an http:// or https:// "
                    "address, or paste the description text instead."
                ),
            },
        )

    if isinstance(exc, EmptyJobPostingText | JobPostingTextTooShort):
        # One code for two domain errors on purpose: "you pasted nothing" and "you pasted three
        # words" are the same problem to the person reading the message, and splitting them would
        # make the client branch on a distinction it cannot act on differently.
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "posting_text_too_short",
                "message": (
                    "That job description is too short to work with. Paste the full posting — "
                    "at least 100 characters."
                ),
            },
        )

    if isinstance(exc, JobPostingTextTooLong):
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "posting_text_too_long",
                "message": (
                    "That job description is longer than 30,000 characters. Paste the part that "
                    "matters — the responsibilities and requirements."
                ),
            },
        )

    if isinstance(exc, JobPostingFetchFailed):
        # The one branch that maps a whole family. `_fetch_failure_to_http` is exhaustive over
        # `FetchFailureReason` and `assert_never` proves it, so a reason added later is a type error
        # here rather than an unmapped 500 discovered by a user.
        return _fetch_failure_to_http(exc.reason)

    # -- tailoring (slice 1.3) -----------------------------------------------------------------
    # Again a branch in the SAME function, for the same reason: `deps.py` and all three routers
    # share one mapping, and one mapping is what keeps three 401s from becoming three messages.
    #
    # Note which tailoring errors are NOT here, and that the absences are structural rather than
    # forgotten. Every `TailoringFailed` subclass (`LlmUnavailable`, `LlmRefused`, `LlmTimedOut`, …)
    # is caught by `ExecuteTailoringRun` inside the worker and recorded on the aggregate as
    # `failed` + a `failure_reason`; it never reaches an HTTP boundary, and the client learns about
    # it from a **200** on the next poll (AC-12). The same goes for the aggregate's transition
    # guards (`TailoringAlreadyStarted`, `TailoringNotRunning`, `TailoringAlreadyDecided`) — they
    # live entirely inside the task. Reaching the `raise exc` floor below with one of those is a
    # genuine bug, and a real 500 is the honest answer to it, exactly as this function's docstring
    # says. (The document value objects' errors used to be on this list; since 1.4 the `PUT`
    # router constructs those value objects from the client's text, so they are mapped below.)

    if isinstance(
        exc,
        FitScoringFailed
        | TooManyFitScores
        | BaseCvNotReadyForScoring
        | FitScoreSpendCapReached
        | InvalidScoringText
        | InvalidFingerprint
        | InvalidScorePercent
        | InvalidFitGap
        | InvalidFitAssessment
        | InvalidMicroUsd
        | InvalidModelName
        | InvalidPromptVersion
        | InvalidScoringUsage
        | InvalidScoringPrices,
    ):
        return _scoring_error_to_http(exc)

    # -- billing, the comparison and the demand counters (slice 5.2, technical plan §4) ----------
    if isinstance(
        exc,
        NoCreditsLeft
        | CreditAccountNotFound
        | AccountRequired
        | TailoringRunNotSucceeded
        | ComparisonUnavailable
        | InvalidCounterRange,
    ):
        return _credits_error_to_http(exc)

    if isinstance(exc, TailoringRunNotFound):
        # G-29: also what `GetTailoringRun` raises (`from TailoringRunNotOwnedBySession`)
        # for a run that exists but belongs to someone else. The two are indistinguishable on the
        # wire on purpose — a 403 would confirm that a guessed id is real.
        return HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail={
                "code": "tailoring_run_not_found",
                "message": "We couldn't find that tailoring run.",
            },
        )

    if isinstance(exc, BaseCvNotReadyForTailoring):
        # G-8. 409 rather than 422: the request was well-formed and named a CV the caller really
        # owns — it is the *state* of that CV that conflicts with what was asked for, and the fix is
        # to upload a different file rather than to correct the request.
        return HTTPException(status.HTTP_409_CONFLICT, detail=BASE_CV_NOT_EXTRACTED_DETAIL)

    if isinstance(exc, TailoringAlreadyRunning):
        # G-9, and the one error in this module whose body carries a THIRD field beyond the
        # envelope's `code`/`message`. No new mechanism was needed for that: `main.py`'s
        # `HTTPException` handler renders `{"error": exc.detail}` whenever the detail dict carries a
        # `code` and a `message`, so any extra key rides along untouched. `ErrorResponse` in
        # `schemas/intake.py` documents the two guaranteed fields and does not forbid others.
        #
        # The id is the point rather than a nicety: without it the browser can only tell the user
        # "something is already running" and offer them nothing to look at, and the obvious next
        # click is another POST. With it, the client attaches its poller to the run that is already
        # paying for itself. It is stringified here because this dict is JSON-serialized directly by
        # `JSONResponse`, which has no encoder for a `UUID`.
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "tailoring_already_running",
                "message": "You already have a tailoring run in progress.",
                "active_tailoring_run_id": str(exc.active_run_id.value),
            },
        )

    if isinstance(exc, TooManyTailoringRuns):
        # G-10. The message names the limit it hit, from the error's own payload, so the number
        # lives in one place (the settings object the use case read) rather than being repeated as a
        # literal in a sentence that would then age separately from the rule.
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "too_many_tailoring_runs",
                "message": (
                    f"You've reached the limit of {exc.limit} tailoring runs for this session."
                ),
            },
        )

    if isinstance(exc, TailoringNotQueued):
        # G-14. 503 and not 500: nothing about the request was wrong, the broker was unreachable,
        # and trying again later is the right advice. By the time this is raised the run row has
        # been committed and re-recorded as `failed`/`not_queued` (the router's second transaction),
        # so the user is not left polling a run that can never run.
        return HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "queue_unavailable",
                "message": "We couldn't start your tailoring run. Please try again.",
            },
        )

    # **NARROW FIRST, and this ordering is the whole branch.** `StoredFileMissing` is a *subclass*
    # of `FileStoreUnavailable` (`domain/shared/files.py` says why it is a subclass rather than a
    # sibling), so the generic 503 below would swallow it and X-47's 410 would never be reachable —
    # the identical trap `LocalFileStore.get` hit at I8, where `FileNotFoundError` is an `OSError`
    # and the existing floor caught it first. Two `isinstance` checks in the wrong order is all it
    # takes, which is why the narrow one is pinned above the wide one with this note between them.
    #
    # Mapped here rather than in `routers/export.py::download_export_file`'s own `except` (I16's
    # open decision #1) because **this slice is the codebase's first caller of `FileStorePort.get`
    # at all**: no existing response can change, there is exactly one route that can produce either
    # error today, and putting the pair one line apart in one function is what keeps the ordering
    # visible to the next reader. A second route that reads the store inherits both answers for
    # free; a handler-local `except` would have had to remember them.
    #
    # 410, not 404: the job resource is right there and answers a poll — it is the *file* that is
    # gone, and the honest next action is *Export again* rather than "that id does not exist".
    if isinstance(exc, StoredFileMissing):
        return HTTPException(
            status.HTTP_410_GONE,
            detail={
                "code": "export_file_gone",
                "message": "That file is no longer available. Export it again.",
            },
        )

    # X-48 / AC-26 **decided: the code is `storage_unavailable`, not `service_unavailable`.** The
    # spec named the generic one and this branch — already shipped, already asserted green by
    # `tailoring`'s tests — names the specific one. One condition gets one code, and the specific
    # code beats the generic: a client that sees `storage_unavailable` knows the store is the part
    # that is down, where `service_unavailable` (which this API also returns for a dead Postgres)
    # would say only "something". The spec has been corrected rather than this branch.
    if isinstance(exc, FileStoreUnavailable):
        return HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "storage_unavailable",
                "message": "File storage is temporarily unavailable. Please try again shortly.",
            },
        )

    # -- tailoring, the editor's write path (slice 1.4, ADR-0015) --------------------------------
    # The four document value-object errors cross the HTTP boundary here for the FIRST time. In 1.3
    # they were raised only inside `parse_tailoring_response` on the model's output and recorded on
    # the run; in 1.4 the router constructs `TailoredCv`/`CoverLetter` from the *client's* text and
    # lets them reach this mapping (E-10 … E-12). One code, `document_invalid`, and a fixed
    # `problem` label per type: the client branches on the label (its copy names the floor or the
    # ceiling per kind, which it already knows), never on a sentence.
    #
    # **The `message` is a fixed sentence and never `str(exc)`.** Today those four messages carry
    # only counts and limits — checked, not assumed — but the rule is about what a message *could*
    # carry: this dict is the response body, and the text the value object refused is the user's
    # own CV. A fixed sentence cannot leak it whatever a future message includes (AC-16, AC-19).

    if isinstance(exc, EmptyTailoredDocument):
        return _document_invalid("empty", "The document is empty.")

    if isinstance(exc, TailoredDocumentTooShort):
        return _document_invalid("too_short", "The document is too short to save.")

    if isinstance(exc, TailoredDocumentTooLong):
        return _document_invalid("too_long", "The document is too long to save.")

    if isinstance(exc, InvalidTailoredDocument):
        return _document_invalid(
            "invalid_characters", "The document contains characters that cannot be stored."
        )

    if isinstance(exc, TailoringRunNotEditable):
        # E-7. 409, not 422: the request was well-formed and named a run the caller owns — it is
        # the run's *state* that conflicts with what was asked for, exactly `base_cv_not_extracted`'s
        # reasoning one aggregate over. The body carries `status` the way `tailoring_already_running`
        # carries `active_tailoring_run_id`: the client tells "still working, keep polling" apart
        # from "there is nothing to edit" without a second read.
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "tailoring_run_not_editable",
                "message": "This run can't be edited.",
                "status": exc.status.value,
            },
        )

    if isinstance(exc, TailoredDocumentVersionConflict):
        # E-8 — the aggregate's own compare: the editor was shown an older `version`. The body
        # carries the number the run is actually at, so the client can refetch and compare rather
        # than merely being told "no".
        return _document_version_conflict(current_version=exc.current_version)

    if isinstance(exc, TailoringRunConcurrentlyModified):
        # E-9 — the repository's translation of `StaleDataError`: two writers passed the aggregate's
        # compare and the second `UPDATE … WHERE version = :seen` matched no row. Same code as E-8,
        # because it is the same thing to the person holding the tab ("your copy is stale, refetch
        # and compare"), but `current_version` is **`null`**: the aggregate this request holds IS
        # the stale copy, and the true number lives in a row it has just been told it does not
        # have. Inventing one would be a lie the client would send straight back as
        # `expected_version`.
        return _document_version_conflict(current_version=None)

    # -- history (slice 2.3, technical plan §3 `errors.py`) ---------------------------------------
    if isinstance(exc, HistoryEntryInProgress):
        # H-42. 409, the `tailoring_run_not_editable` reasoning: a well-formed request for a run the
        # caller owns, refused because of the run's *state*. Nothing was deleted. The body carries
        # `status` so the client can say "still being prepared" rather than "something went wrong".
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "tailoring_run_in_progress",
                "message": "This run is still being prepared. Delete it once it has finished.",
                "status": exc.status,
            },
        )

    if isinstance(exc, InvalidHistoryCursor):
        # H-26. One code for every refused cursor — bad base64, bad shape, naive or fractional time,
        # bad UUID all reach the domain value object or the codec as this. A fixed sentence: the
        # cursor itself is never echoed and never logged.
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "invalid_cursor",
                "message": "That page link is not valid. Start again from the first page.",
            },
        )

    # -- tracking: the application board (slice 3.1, technical plan §4) --------------------------
    # The union is the specification of what the board's use cases and repository can raise across
    # HTTP. Two tracking-adjacent errors are absent on purpose:
    # - `TrackedApplicationNotOwnedByUser` is only ever a `__cause__`: the use cases raise
    #   `TrackedApplicationNotFound` from it, so "not yours" and "not there" are one 404,
    #   byte-identical (AC-23). Reaching the floor with it is a bug, and a 500 is the honest answer.
    # - A run that is not the user's is `TailoringRunNotFound`, raised by tailoring's own
    #   `GetTailoringRun` and already mapped above (T-13) — the tracking context adds no second 404.
    if isinstance(
        exc,
        TrackedApplicationNotFound
        | ApplicationAlreadyTracked
        | TailoringRunNotTrackable
        | TooManyTrackedApplications
        | TrackedApplicationVersionConflict
        | TrackedApplicationConcurrentlyModified
        | InvalidApplicationTitle,
    ):
        return _tracking_error_to_http(exc)

    # -- export (slice 1.5, ADR-0016 / ADR-0017) ------------------------------------------------
    # Again a branch in the SAME function, for the reason this module's docstring gives: `deps.py`
    # and all four routers share one mapping, and one mapping is what keeps four 401s from becoming
    # four messages.
    #
    # The `isinstance` union below IS the specification of what this slice's use cases can raise
    # across an HTTP boundary, which is why it is written whole at the skeleton stage while the
    # statuses and codes behind it are not: the tuple is a signature, `_export_error_to_http`'s body
    # is behaviour. I18 fills it in against the failure contract:
    #
    #   TailoringRunNotExportable -> 409 `tailoring_run_not_exportable` (+ `status`)   X-4, X-14
    #   TooManyExportJobs         -> 409 `too_many_export_jobs` (no number in the body) X-18
    #   ExportFormatNotQueued     -> 422 `validation_error`                            X-15
    #   ExportFormatNotInline     -> 422 `validation_error`                            X-1
    #   LayoutTemplateNotApplicable -> 422 `layout_template_not_applicable` (3.2). Its sibling
    #                                `LayoutTemplateRequired` is deliberately absent: the use case
    #                                always supplies a default, so it cannot cross HTTP.
    #   ExportJobNotFound         -> 404 `export_job_not_found`                        X-43
    #   ExportNotReady            -> 409 `export_not_ready` (+ `status`, + `failure_reason`)
    #                                                                                  X-44, X-45
    #   ExportNotQueued           -> 503 `queue_unavailable`                           X-22
    #   DocumentRenderTimedOut    -> 503 `render_timed_out`                            X-6
    #   DocumentRenderFailed      -> 500 `render_failed` — the floor, and the ONE deliberate 500
    #                                in this codebase. Order matters: the timeout is a subclass.
    #                                                                                  X-5
    #
    # **Note which two export errors are NOT in this union, and that both absences are structural.**
    # `StoredFileMissing` (X-47 -> 410) and `FileStoreUnavailable` (X-48 -> 503 `storage_unavailable`)
    # are mapped *above*, beside the `tailoring` branch that already owned the wider of the two, and
    # both of I16's open decisions are resolved there with the reasons written at the branches
    # themselves: the narrow type is pinned above the wide one, and `storage_unavailable` won over
    # `service_unavailable`.
    if isinstance(
        exc,
        TailoringRunNotExportable
        | TooManyExportJobs
        | ExportFormatNotQueued
        | ExportFormatNotInline
        | ExportJobNotFound
        | ExportNotReady
        | ExportNotQueued
        | DocumentRenderFailed
        | LayoutTemplateNotApplicable,
    ):
        return _export_error_to_http(exc)

    raise exc


def account_error_to_http_exception(
    exc: DomainError, *, max_job_postings_per_user: int
) -> HTTPException:
    """The `/api/me/` routes' translation (slice 2.3): the shared mapping, except that the three
    caps speak to a signed-in user rather than to a 24-hour session.

    **Same codes, different sentences** — a client branches on `code`, and the guest sentences ("…
    for this session. Start a new session.") would be wrong advice to someone whose data is kept
    until they delete it. The account's fix is always the same: delete older history.

    - H-10: `too_many_job_postings` names the cap. `TooManyJobPostings` carries no number, so the
      caller passes the setting it was checked against.
    - H-17: `too_many_tailoring_runs` names the cap (the error carries it) and points at history.
    - H-37: `too_many_export_jobs`, a per-run cap: still no number (X-18's reason), and the two ways
      out — re-tailor, or the inline formats that make no job.
    """
    if isinstance(exc, TooManyJobPostings):
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "too_many_job_postings",
                "message": (
                    f"You have reached the limit of {max_job_postings_per_user} saved job "
                    "postings. Delete older entries in your history to make room."
                ),
            },
        )
    if isinstance(exc, TooManyTailoringRuns):
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "too_many_tailoring_runs",
                "message": (
                    f"You have reached the limit of {exc.limit} tailoring runs. "
                    "Delete older entries in your history to make room."
                ),
            },
        )
    if isinstance(exc, TooManyExportJobs):
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "too_many_export_jobs",
                "message": (
                    "This entry has been exported many times. Delete it and tailor again, or "
                    "download it as Markdown or plain text."
                ),
            },
        )
    return domain_error_to_http_exception(exc)


def _credits_error_to_http(exc: DomainError) -> HTTPException:
    """Slice 5.2's refusals. Fixed sentences; a client branches on `code`.

    `account_required` is deliberately **not** `not_signed_in`: the auth machine answers that code with
    a refresh, and a guest has nothing to refresh (plan §4). `no_credits` holds nothing (ADR-0031).
    """
    if isinstance(exc, NoCreditsLeft):
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={"code": "no_credits", "message": "You have no credits left."},
        )
    if isinstance(exc, CreditAccountNotFound):
        # Eager opening means this should never happen (AC-2): a named 500, so a missing row is
        # findable rather than a bare one. The user id only.
        _log.error("credits.account_missing", user_id=str(exc.user_id.value))
        return HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "credit_account_missing",
                "message": "Your credits could not be found. Please contact support.",
            },
        )
    if isinstance(exc, AccountRequired):
        return account_required_exception()
    if isinstance(exc, TailoringRunNotSucceeded):
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "tailoring_run_not_succeeded",
                "message": "This tailoring run has no tailored CV to compare.",
            },
        )
    if isinstance(exc, ComparisonUnavailable):
        # One reason reaches here: `NOT_SUCCEEDED` is the read's `unavailable`, never raised.
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "base_cv_deleted",
                "message": "The CV this run was tailored from has been deleted.",
            },
        )
    if isinstance(exc, InvalidCounterRange):
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "invalid_counter_range",
                "message": "Pick a range that runs forwards and spans at most 92 days.",
            },
        )
    raise exc


def _scoring_error_to_http(exc: DomainError) -> HTTPException:
    """Map one `scoring` `DomainError` to its status and `code` (slice 5.1, technical plan §4).

    Fixed sentences only: nothing here quotes a CV, a posting or a provider. Both credentials share
    this, and a limit's `retry_not_before` (`None` only for a guest) picks the sentence.
    """
    if isinstance(exc, FitScoringFailed):
        return _fit_scoring_failure_to_http(exc.reason)
    if isinstance(exc, TooManyFitScores):
        message = (
            f"You've used your {exc.limit} free checks. Sign up to check more."
            if exc.retry_not_before is None
            else f"You've reached the limit of {exc.limit} checks in 24 hours."
        )
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "too_many_fit_scores",
                "message": message,
                "limit": exc.limit,
                # A string: this dict goes straight to `JSONResponse`, which has no datetime encoder.
                "retry_not_before": (
                    None if exc.retry_not_before is None else exc.retry_not_before.isoformat()
                ),
            },
        )
    if isinstance(exc, BaseCvNotReadyForScoring):
        return HTTPException(status.HTTP_409_CONFLICT, detail=BASE_CV_NOT_SCOREABLE_DETAIL)
    if isinstance(exc, FitScoreSpendCapReached):
        # S-10. A 503 holds nothing on the client (ADR-0031 §6). "Busy", never "out of money".
        return HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "scoring_busy", "message": "Scoring is busy right now."},
        )
    # A value object refusing. `InvalidScoringText` is believed unreachable (plan's corrections), and
    # the rest would mean a bad row or a bad setting: nothing the caller can fix, and never a bare 500.
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=SCORING_FAILED_DETAIL)


def _fit_scoring_failure_to_http(reason: FitScoreFailureReason) -> HTTPException:
    """S-1 to S-9. Closed by `assert_never`, so a new reason is a `mypy` error naming it here."""
    match reason:
        case FitScoreFailureReason.LLM_RATE_LIMITED:
            # S-2. The 429 contract, so the client's existing hold applies (ADR-0031).
            seconds = int(PROVIDER_BUSY_COOLDOWN.total_seconds())
            return HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "code": "rate_limited",
                    "message": f"Scoring is busy. Try again in {seconds} seconds.",
                },
                headers={"Retry-After": str(seconds)},
            )
        case FitScoreFailureReason.LLM_REFUSED:
            return HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "scoring_refused",
                    "message": "We couldn't score this CV against this job.",
                },
            )
        case FitScoreFailureReason.INPUTS_TOO_LARGE:
            return HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={"code": "inputs_too_large", "message": "This CV is too long to score."},
            )
        case (
            FitScoreFailureReason.LLM_UNAVAILABLE
            | FitScoreFailureReason.LLM_TIMED_OUT
            | FitScoreFailureReason.LLM_OUTPUT_INVALID
            | FitScoreFailureReason.LLM_ERROR
        ):
            return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=SCORING_FAILED_DETAIL)
        case _:
            assert_never(reason)


def _identity_error_to_http(exc: DomainError) -> HTTPException:
    """Map one `identity` `DomainError` to its status and `code` (the API contract, technical plan §4).

    **Every `message` is a fixed sentence and never `str(exc)`.** Identity is the context where an
    error is raised *about* an email or a password; the domain's messages carry reasons only (its
    module docstring), and a fixed sentence here keeps that true whatever a future message includes.
    """
    if isinstance(exc, InvalidEmailAddress):
        # I-1, I-12. One code for every `InvalidEmailReason`: which rule failed helps nobody type an
        # address, and on login it would be a statement about input shaped like an account.
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "invalid_email", "message": "That doesn't look like an email address."},
        )

    if isinstance(exc, WeakPassword):
        return _weak_password_to_http(exc)

    if isinstance(exc, EmailAlreadyRegistered):
        # I-5, I-6. Conceded enumeration at registration (OQ-1): the alternative is an account-
        # creation flow that cannot tell a person their address is already in use.
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "email_already_registered",
                "message": "An account with that email already exists. Log in instead.",
            },
        )

    if isinstance(exc, InvalidCredentials):
        # I-9, I-10 — **byte-identical for an unknown email and a wrong password** (AC-28). This
        # branch reads nothing off `exc` (it carries nothing, AC-9), so it cannot vary.
        return HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "invalid_credentials",
                "message": "That email and password don't match an account.",
            },
        )

    if isinstance(exc, LoginNotFound | UserNotFound):
        # I-20, I-21, I-27 (refresh) and I-39 (`/me`, the user row gone). Clearing the cookie on the
        # refresh path is the route's job — this mapping has no response to set it on.
        return HTTPException(status.HTTP_401_UNAUTHORIZED, detail=NOT_SIGNED_IN_DETAIL)

    if isinstance(exc, RefreshInProgress):
        # I-23, I-25. 409 and not 429: a conflict with concurrent state, not a limit. The cookie is
        # left alone — by the time the client retries, it holds the winner's.
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "refresh_in_progress",
                "message": "Another tab is refreshing your session. Try again in a moment.",
            },
        )

    if isinstance(exc, RefreshTokenReused):
        # I-24. The login is already deleted; the route must answer this *inside* the request so the
        # deletion commits, and must clear the cookie.
        return HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "refresh_token_reused",
                "message": "For your security you've been logged out. Please log in again.",
            },
        )

    if isinstance(exc, AccessTokenInvalid):
        # I-33 … I-38. `exc.reason` is for the log line (`deps.require_user` writes it) and is never
        # read here: every refusal is the same 401, and the body never says why (AC-34).
        return invalid_access_token_exception()

    if isinstance(exc, ConfirmationTokenInvalid | ResetTokenInvalid):
        # V-32 … V-34, V-45. **One code for every reason** (malformed, unknown, expired): which check
        # caught a link tells a guesser something and helps the holder of a real one not at all.
        # `exc.reason` is never read here; the route writes it to the log line.
        return HTTPException(status.HTTP_400_BAD_REQUEST, detail=LINK_INVALID_DETAIL)

    if isinstance(exc, PasswordHashingFailed | AccountMailQueueUnavailable):
        # I-45, V-17. The same code and message as a dead Postgres (`main.py`'s handler): to the
        # client, "the server cannot check passwords (or queue a mail) right now" and "the server is
        # down" ask for one action. A broker refusal leaves the row committed; the retry supersedes it.
        return HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "service_unavailable",
                "message": "The service is temporarily unavailable. Please try again.",
            },
        )

    raise exc


def _saved_base_cv_error_to_http(exc: DomainError) -> HTTPException:
    """Map one slice-2.2 `intake` error to its status and `code` (technical plan §3 `errors.py`,
    §4). **Every `message` is a fixed sentence and never `str(exc)`**: a label refusal is raised
    about text the user typed, and the rule is about what a message *could* carry."""
    if isinstance(exc, TooManySavedBaseCvs):
        # S-4. Distinct from the guest cap's `too_many_base_cvs`: the fix differs (delete a saved CV
        # versus wait out the session). The error carries no limit, so this sentence cannot name the
        # cap; the account-upload handler, which holds `Settings`, answers S-4 with the number.
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "too_many_saved_base_cvs",
                "message": "You've reached the limit of saved CVs. Delete one to upload another.",
            },
        )

    if isinstance(exc, InvalidLabel):
        # S-15, AC-26. One code for every `BaseCvLabel` refusal; the sentence states the rule.
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "invalid_label",
                "message": (
                    "A label must be 1 to 80 characters, with no line breaks or control characters."
                ),
            },
        )

    raise exc


def _weak_password_to_http(exc: WeakPassword) -> HTTPException:
    """I-2 … I-4. **Each reason is its own wire code** (`WeakPasswordReason`'s values are the codes),
    because the user can act on the difference. The bound travels in the envelope from the object
    that applied it — `min_length` for too-short, `max_length` for too-long — so the client never
    hard-codes 12 as a rule, only as copy (technical plan §1: the policy is data)."""
    reason = exc.reason
    if reason is WeakPasswordReason.TOO_SHORT:
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": reason.value,
                "message": f"Use at least {exc.min_length} characters.",
                "min_length": exc.min_length,
            },
        )
    if reason is WeakPasswordReason.TOO_LONG:
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": reason.value,
                "message": f"Use at most {exc.max_length} characters.",
                "max_length": exc.max_length,
            },
        )
    if reason is WeakPasswordReason.MATCHES_EMAIL:
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": reason.value,
                "message": "Your password can't be your email address.",
            },
        )
    assert_never(reason)


def _export_error_to_http(exc: DomainError) -> HTTPException:
    """Map one `export` `DomainError` to its status and `code` (X-4 … X-22, X-43 … X-45).

    Split out of `domain_error_to_http_exception` for length alone — the union that reaches it is
    declared at the call site and is the specification of what this slice's use cases can raise
    across an HTTP boundary. Two orderings inside are load-bearing and neither is arbitrary:

    * `DocumentRenderTimedOut` is tested **before** its `DocumentRenderFailed` base. The subclass
      ordering is the whole difference between a 503 that invites a retry that can work (X-6) and
      the 500 that admits a bug (X-5).
    * The floor is `DocumentRenderFailed` -> **500 `render_failed`**, and it is the one deliberate
      500 in this codebase. Only the *inline* path can reach it: `RenderExportJob` catches the same
      family and records it on a committed row, so by the time a render failure crosses HTTP there
      is no row, nothing was spent, and nothing about the request was wrong. Not a 4xx (the client
      sent a valid document), not a 503 (a retry renders the same string through the same parser
      and fails the same way — the code would be a lie the UI would act on). Sentry sees it, with
      no locals. **Do not "fix" this row into a 503.**
    """
    if isinstance(exc, LayoutTemplateNotApplicable):
        # Slice 3.2. A layout on a DOCX: the request is malformed for its format, not in conflict.
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "layout_template_not_applicable",
                "message": "Only PDFs have a layout.",
            },
        )
    if isinstance(exc, TailoringRunNotExportable):
        # X-4 / X-14. 409, not 422: the request was well-formed and named a run the caller owns —
        # it is the run's *state* that conflicts, exactly `tailoring_run_not_editable`'s reasoning
        # one aggregate over. `status` rides in the body so the client tells "still working, keep
        # polling" apart from "there is nothing to download" without a second read.
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "tailoring_run_not_exportable",
                "message": "This run has no documents to export yet.",
                "status": exc.status.value,
            },
        )

    if isinstance(exc, TooManyExportJobs):
        # X-18. **No number in the body**, unlike `too_many_tailoring_runs`: the cap is an operational
        # bound on a runaway loop, not a budget the visitor is meant to plan against, and a number on
        # the wire is a number the UI will eventually render as a quota.
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "too_many_export_jobs",
                "message": "You have reached the maximum number of exports for this session.",
            },
        )

    if isinstance(exc, ExportFormatNotQueued | ExportFormatNotInline):
        # X-15 / X-1 — the use cases' own second lock behind each endpoint's literal query/body type.
        # Reaching this branch means a caller got past the boundary's type, which today is possible
        # only from a non-HTTP caller; the answer is the **same** generic `validation_error` FastAPI
        # itself produces for the first lock, so the two locks are indistinguishable on the wire and
        # neither the code nor a message names the format the caller sent (AC-10's "the honest client
        # never sends one" — the sentence naming the exports endpoint was struck on 2026-09-17).
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "validation_error",
                "message": "The request could not be validated.",
            },
        )

    if isinstance(exc, ExportJobNotFound):
        # X-43. The same 404 for "no such id" and "not yours" — the use case collapses the two into
        # one type for exactly this, because an export job id is both the polling handle and the
        # download handle, so it is the id worth enumerating and a 403 would say when a guess landed.
        return HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail={
                "code": "export_job_not_found",
                "message": "No export was found with that id.",
            },
        )

    if isinstance(exc, ExportNotReady):
        # X-44 / X-45. `status` always, `failure_reason` only when it failed — and the key is absent
        # rather than `null` on a `queued`/`rendering` job, because `ExportNotReady` carries `None`
        # for every status but `failed` and a present-but-null key would invite the client to read it.
        detail: dict[str, str] = {
            "code": "export_not_ready",
            "message": "That export is not ready to download.",
            "status": exc.status.value,
        }
        if exc.failure_reason is not None:
            detail["failure_reason"] = exc.failure_reason.value
        return HTTPException(status.HTTP_409_CONFLICT, detail=detail)

    if isinstance(exc, ExportNotQueued):
        # X-22, and the twin of `TailoringNotQueued` above with the money removed. 503 and not 500:
        # nothing about the request was wrong and trying again later is the right advice. By the time
        # this is raised the job row is committed and re-recorded `failed`/`not_queued` by the
        # router's second transaction, so the client is not left polling a job that can never run.
        return HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "queue_unavailable",
                "message": "We couldn't start your export. Please try again.",
            },
        )

    if isinstance(exc, DocumentRenderTimedOut):
        # X-6 — **above** the `DocumentRenderFailed` floor, because it IS one. "It is taking too
        # long" and "it will not render" are different facts with different next actions, and this
        # is the one of the two where a retry can genuinely work.
        return HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "render_timed_out",
                "message": "Preparing that document took too long. Please try again.",
            },
        )

    if isinstance(exc, DocumentRenderFailed):
        # X-5 — see this function's docstring. The one deliberate 500.
        return HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "render_failed",
                "message": "We couldn't prepare that document in that format.",
            },
        )

    # Unreachable through the union at the call site, and re-raised rather than smoothed into a
    # plausible 4xx for the reason `domain_error_to_http_exception`'s own floor gives: a type this
    # mapping does not know about is a bug, and a real 500 is the honest answer to it.
    raise exc


def _tracking_error_to_http(exc: DomainError) -> HTTPException:
    """The board's failure contract (feature spec T-12 … T-23), one branch per row.

    **No message is `str(exc)`** — every one is a fixed sentence, so a title (user text) can never
    reach a response body whatever a future domain message includes (T-16)."""
    if isinstance(exc, TrackedApplicationNotFound):
        # T-22 / T-23: one body for "does not exist" and "is another user's" (AC-23).
        return HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail={
                "code": "tracked_application_not_found",
                "message": "We couldn't find that application on your board.",
            },
        )

    if isinstance(exc, ApplicationAlreadyTracked):
        # T-14 / T-19. The existing card's id is the point, `tailoring_already_running`'s reason:
        # the client treats a repeat as success and shows the card it already has (AC-38).
        # Stringified because `JSONResponse` has no `UUID` encoder.
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "application_already_tracked",
                "message": "This application is already on your board.",
                "tracked_application_id": str(exc.existing_id.value),
            },
        )

    if isinstance(exc, TailoringRunNotTrackable):
        # T-12. 409, `tailoring_run_not_editable`'s reasoning: a well-formed request for a run the
        # caller owns, refused because of the run's state. §4 gives the body no `status` field.
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "tailoring_run_not_trackable",
                "message": "Only a finished tailored application can go on your board.",
            },
        )

    if isinstance(exc, TooManyTrackedApplications):
        # T-15. The number comes from the error's payload (the setting the use case read), so it
        # lives in one place rather than as a literal that ages separately from the rule.
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "too_many_tracked_applications",
                "message": (
                    f"Your board holds {exc.cap} applications — remove some you no longer need."
                ),
            },
        )

    if isinstance(exc, TrackedApplicationVersionConflict):
        # T-20 — the aggregate's own compare; the body carries the number the card is at.
        return _tracked_application_version_conflict(current_version=exc.current_version)

    if isinstance(exc, TrackedApplicationConcurrentlyModified):
        # T-21 — the repository's translation of `StaleDataError`. Same code as T-20, but
        # `current_version` is `null`: the aggregate this request holds is the stale copy, and the
        # true number (if the row still exists at all) is one it has just been told it does not
        # have — `TailoringRunConcurrentlyModified`'s reasoning (E-9).
        return _tracked_application_version_conflict(current_version=None)

    if isinstance(exc, InvalidApplicationTitle):
        # T-16. The boundary's own 422 shape (`main.py`'s `validation_error`), with a fixed
        # sentence: the refused title is never echoed (AC-25).
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "validation_error",
                "message": (
                    "A title must be 1 to 120 characters, with no line breaks or control "
                    "characters."
                ),
            },
        )

    # Every member of the union at the call site is handled above; anything else here is a bug.
    raise exc


def _tracked_application_version_conflict(*, current_version: int | None) -> HTTPException:
    """409 `tracked_application_version_conflict` from either of its two sources (T-20 with the
    number, T-21 with `null`) — one builder, one code, one message, so the client has one branch."""
    return HTTPException(
        status.HTTP_409_CONFLICT,
        detail={
            "code": "tracked_application_version_conflict",
            "message": "This application was changed elsewhere. Reload your board.",
            "current_version": current_version,
        },
    )


def _document_invalid(problem: str, message: str) -> HTTPException:
    """422 `document_invalid` with a fixed `problem` label (E-10 … E-12) — one builder so the four
    branches above cannot drift into four envelope shapes."""
    return HTTPException(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        detail={"code": "document_invalid", "message": message, "problem": problem},
    )


def _document_version_conflict(*, current_version: int | None) -> HTTPException:
    """409 `document_version_conflict` from either of its two sources (E-8 with the number, E-9 with
    `null`) — one builder, one code, one message, so the client has one branch to write."""
    return HTTPException(
        status.HTTP_409_CONFLICT,
        detail={
            "code": "document_version_conflict",
            "message": "This document was changed elsewhere. Reload the latest version.",
            "current_version": current_version,
        },
    )


def _fetch_failure_to_http(reason: FetchFailureReason) -> HTTPException:
    """Map a fetch failure to its status and `code`.

    **Every message names the paste fallback, and that is FR-2 rather than politeness** (AC-13). The
    product's answer to a link we cannot read is a message *and a path forward*; the React surface
    turns each of these into a button that switches the input to paste mode with the URL still
    visible. A message that said "try again" would be advice to repeat something that will fail the
    same way — Cloudflare will refuse us the second time too.

    The statuses split on whose fault it is. `fetch_blocked` and `invalid_source_url` are 422,
    because the request named a target we will not fetch. Everything else is 502 or 504: we tried, and
    the far end failed us — the client's request was well-formed and re-sending it unchanged is not
    the fix, which is exactly what a 4xx would imply.
    """
    if reason is FetchFailureReason.BLOCKED_TARGET:
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "fetch_blocked",
                "message": (
                    "We cannot fetch that address. Open the posting in your browser and paste the "
                    "description instead."
                ),
            },
        )
    if reason is FetchFailureReason.UNREACHABLE:
        return HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            detail={
                "code": "source_unreachable",
                "message": (
                    "We could not reach that site. Check the link, or paste the description "
                    "instead."
                ),
            },
        )
    if reason is FetchFailureReason.TIMED_OUT:
        return HTTPException(
            status.HTTP_504_GATEWAY_TIMEOUT,
            detail={
                "code": "source_timed_out",
                "message": (
                    "That site took too long to respond. Paste the description instead and you "
                    "will not have to wait for it."
                ),
            },
        )
    if reason is FetchFailureReason.REJECTED:
        return HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            detail={
                "code": "source_rejected",
                "message": (
                    "That site refused our request — many job boards block automated readers. "
                    "Paste the description instead."
                ),
            },
        )
    if reason is FetchFailureReason.TOO_MANY_REDIRECTS:
        return HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            detail={
                "code": "source_too_many_redirects",
                "message": (
                    "That link redirected too many times. Open it in your browser and paste the "
                    "description instead."
                ),
            },
        )
    if reason is FetchFailureReason.RESPONSE_TOO_LARGE:
        return HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            detail={
                "code": "source_response_too_large",
                "message": (
                    "That page is too large for us to read. Paste the description instead."
                ),
            },
        )
    if reason is FetchFailureReason.NOT_HTML:
        return HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            detail={
                "code": "source_not_html",
                "message": (
                    "That link is not a web page we can read — a PDF or an image, perhaps. Paste "
                    "the description instead."
                ),
            },
        )
    if reason is FetchFailureReason.NO_READABLE_TEXT:
        return HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            detail={
                "code": "source_no_readable_text",
                "message": (
                    "We reached that page but found no readable description — it may need "
                    "JavaScript to load. Paste the description instead."
                ),
            },
        )
    if reason is FetchFailureReason.TEXT_TOO_LONG:
        return HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            detail={
                "code": "source_text_too_long",
                "message": (
                    "That page holds more than 30,000 characters of text. Paste the part that "
                    "matters — the responsibilities and requirements."
                ),
            },
        )
    if reason is FetchFailureReason.FETCHER_ERROR:
        return HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            detail={
                "code": "fetcher_error",
                "message": (
                    "Something went wrong reading that link. Paste the description instead."
                ),
            },
        )
    # Exhaustive over `FetchFailureReason`; mypy narrows to `Never` here only if every member above
    # is handled. Add a reason without a branch and this becomes a type error naming it, rather than
    # an `HTTPException` that never gets built and a 500 a user finds for us.
    assert_never(reason)
