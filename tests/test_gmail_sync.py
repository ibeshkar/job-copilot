# What: tests for the mailbox sync engine against the synthetic mailbox: preview, import,
#       incremental sync, the cursor (pagination, duplicate delivery, expiry, restart), the
#       one-transaction rule, protection of manual corrections, the review queue, job alerts,
#       data minimisation, deletion and per-user isolation.
# Why: mail arrives late, twice and out of order, and servers restart mid-sync. These tests
#      pin that none of that creates a second card, repeats a move, overrides the user, or
#      keeps more of the mailbox than the evidence the board shows.
#      Offline and deterministic: the fixture mailbox, a fake clock, no network.

from datetime import timedelta

import pytest
from sqlmodel import select

from app.db import repo
from app.db.models import ApplicationEvent, Job, Run
from app.gmail import review, service, sync
from app.gmail.errors import (
    GmailApiError,
    GmailNotConnectedError,
    ImportRequiredError,
    ReviewResolvedError,
    SyncInProgressError,
)
from app.gmail.fixture_client import FixtureGmailClient
from app.gmail.models import (
    OUTCOME_LINKED,
    OUTCOME_MOVED,
    OUTCOME_REVIEW,
    PHASE_IDLE,
    PHASE_LISTING,
    GmailAccount,
    GmailEvidence,
    GmailReviewItem,
)
from app.gmail.queries import epoch
from app.identity import UserContext, use_user
from app.services import board, runs
from app.utils.errors import InvalidInputError, NotFoundError
from tests.gmail_fakes import START, install_clock

ALICE = UserContext(id=21, namespace="ualice")
BOB = UserContext(id=22, namespace="ubob")

# The past applications in the synthetic mailbox (title, employer), one card each.
PAST_APPLICATIONS = {
    ("Machine Learning Engineer", "Nordlicht Robotics"),
    ("Senior Data Engineer", "Aurelia Health"),
    ("Data Scientist", "Kupferwerk Analytics"),
    ("Backend Engineer", "Falkenberg Systems"),
    ("Platform Engineer", "Falkenberg Systems"),
    ("Data Analyst", "Tidewater Labs"),
}


@pytest.fixture
def mailbox(app_db, monkeypatch):
    """Offline mode with the synthetic mailbox connected for the local user. Returns a
    helper with the fake clock and the fixture clients the sync used."""
    from tests.conftest import clear_app_caches

    monkeypatch.setenv("JOBCOPILOT_OFFLINE", "true")
    monkeypatch.setenv("RUNS_INLINE", "true")
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", "")  # offline mode needs no key
    clear_app_caches()
    clock = install_clock(monkeypatch)
    clients: list[FixtureGmailClient] = []
    real_make_client = service.make_client

    def recording_make_client(account):
        client = real_make_client(account)
        clients.append(client)
        return client

    monkeypatch.setattr(service, "make_client", recording_make_client)

    class Mailbox:
        def __init__(self) -> None:
            self.clock, self.clients = clock, clients

        def calls(self, method: str) -> list[str]:
            return [detail for client in clients for name, detail in client.calls if name == method]

        def reset_calls(self) -> None:
            clients.clear()

    service.connect_fixture(None, None, True)
    return Mailbox()


# ---------------------------------------------------------------- helpers


def jobs() -> dict[tuple[str, str], Job]:
    with repo.session_scope() as session:
        return {(job.title, job.company): job for job in repo.list_jobs(session)}


def job(title: str) -> Job:
    return next(row for (name, _company), row in jobs().items() if name == title)


def evidence() -> dict[str, GmailEvidence]:
    with repo.session_scope() as session:
        return {row.message_id: row for row in session.exec(select(GmailEvidence)).all()}


def events() -> list[ApplicationEvent]:
    with repo.session_scope() as session:
        return list(session.exec(select(ApplicationEvent).order_by(ApplicationEvent.id)).all())


def account() -> GmailAccount:
    with repo.session_scope() as session:
        return session.exec(select(GmailAccount)).one()


def new_mail() -> None:
    """Let the next batch of synthetic mail arrive."""
    service.advance_fixture()


def import_then_new_mail() -> None:
    service.import_mailbox()
    new_mail()


# ---------------------------------------------------------------- preview and import


def test_the_preview_lists_what_would_happen_and_writes_nothing(mailbox) -> None:
    preview = service.preview()

    assert preview.data_origin == "fixture" and preview.complete
    assert preview.counts_by_action == {"create_card": 6, "move_card": 2}
    assert preview.counts_by_kind["application_sent"] == 4
    by_id = {row.message_id: row for row in preview.rows}
    sent = by_id["m001"]
    assert (sent.proposed_action, sent.proposed_status) == ("create_card", "applied")
    assert sent.card_label == "Machine Learning Engineer — Nordlicht Robotics"
    assert sent.sender_domain == "nordlicht-robotics.example" and sent.direction == "sent"
    # The receipt would be linked to the card the application creates, not get its own.
    assert by_id["m002"].proposed_action == "move_card"
    # Recruiter outreach and unrelated mail are not listed: nothing would be kept about them.
    assert not {"m009", "m010", "m014", "m015", "m016", "m017"} & set(by_id)

    assert jobs() == {} and evidence() == {} and events() == []
    assert account().history_id is None and account().imported_at is None


def test_syncing_needs_the_explicit_import_first(mailbox) -> None:
    with pytest.raises(ImportRequiredError):
        service.sync_now()
    assert jobs() == {}


def test_the_import_creates_exactly_one_card_per_past_application(mailbox) -> None:
    result = service.import_mailbox()

    assert result.mode == "full" and result.complete and result.data_origin == "fixture"
    assert result.cards_created == 6 and result.review_added == 0
    assert set(jobs()) == PAST_APPLICATIONS
    assert {card.status for card in jobs().values()} == {"applied"}

    card = job("Machine Learning Engineer")
    kept = evidence()
    # The application and its receipt belong to the same card: no second card for the receipt.
    assert kept["m001"].job_id == kept["m002"].job_id == card.id
    assert kept["m001"].created_card and kept["m001"].outcome == OUTCOME_MOVED
    assert kept["m002"].outcome == OUTCOME_LINKED and not kept["m002"].created_card
    assert kept["m001"].req_id == "NR-2041"
    assert card.status_source == "gmail" and card.applied_at is not None
    first = next(e for e in events() if e.job_id == card.id)
    assert (first.from_status, first.to_status, first.source) == ("saved", "applied", "gmail")
    assert first.source_ref == "gmail:m001" and first.evidence_at is not None

    state = account()
    assert state.sync_phase == PHASE_IDLE and state.history_id is not None
    assert state.imported_at is not None and state.last_success_at is not None


def test_a_portal_receipt_alone_makes_the_application_discoverable(mailbox) -> None:
    service.import_mailbox()
    kept = evidence()
    assert kept["m004"].sender_domain == "linkedin.com"
    assert kept["m004"].job_id == job("Data Scientist").id
    assert kept["m003"].sender_domain == "greenhouse-mail.io"
    assert kept["m003"].employer == "Aurelia Health" and kept["m003"].req_id == "AH-7731"
    assert kept["m003"].job_id == job("Senior Data Engineer").id


def test_recruiter_interest_and_unrelated_mail_leave_no_trace(mailbox) -> None:
    service.import_mailbox()

    assert not {"m009", "m010", "m014", "m015", "m016", "m017"} & set(evidence())
    assert not any("Talentbruecke" in company or "Hartwell" in company for _t, company in jobs())
    # The invoice is never even listed; the podcast is listed by a generic search, but its
    # headers settle it, so its text is never read.
    assert "m015" not in mailbox.calls("get_metadata")
    assert "m014" in mailbox.calls("get_metadata") and "m014" not in mailbox.calls("get_full")


def test_importing_without_card_creation_asks_instead(mailbox) -> None:
    result = service.import_mailbox(create_cards=False)

    assert result.cards_created == 0 and jobs() == {}
    items = review.list_review().items
    assert len(items) == 8 and all(item.can_create_card for item in items)

    first = next(item for item in items if item.message.message_id == "m001")
    done = review.accept(first.id, create_card=True)
    assert done.card_created and done.moved and done.to_status == "applied"
    assert set(jobs()) == {("Machine Learning Engineer", "Nordlicht Robotics")}


# ---------------------------------------------------------------- incremental sync


def test_new_mail_moves_the_matched_card_and_keeps_why(mailbox) -> None:
    import_then_new_mail()
    mailbox.reset_calls()

    result = service.sync_now()

    assert result.mode == "incremental" and result.cards_moved == 3 and result.review_added == 1
    assert mailbox.calls("list") == []  # history only: the mailbox is not searched again
    card = job("Machine Learning Engineer")
    assert card.status == "interview" and card.status_source == "gmail"
    move = next(e for e in events() if e.source_ref == "gmail:m020")
    assert (move.job_id, move.from_status, move.to_status) == (card.id, "applied", "interview")
    assert move.evidence_at.replace(tzinfo=None) == (START - timedelta(days=12)).replace(
        hour=10, minute=30, tzinfo=None
    )
    assert move.reason.startswith("Interview invitation from Nordlicht Robotics, 2026-05-20")
    kept = evidence()["m020"]
    assert kept.event_id == move.id and kept.thread_id == evidence()["m001"].thread_id
    assert "same email thread" in kept.outcome_reason

    assert job("Senior Data Engineer").status == "interview"  # matched by requisition id
    assert job("Data Analyst").status == "rejected"  # an explicit rejection


def test_an_ambiguous_same_company_reply_waits_in_the_review_queue(mailbox) -> None:
    import_then_new_mail()
    service.sync_now()

    assert job("Backend Engineer").status == job("Platform Engineer").status == "applied"
    assert evidence()["m021"].outcome == OUTCOME_REVIEW and evidence()["m021"].job_id is None
    queue = review.list_review()
    assert queue.open_count == 1
    item = queue.items[0]
    assert item.message.message_id == "m021" and item.proposed_status == "interview"
    assert item.message.sender_domain == "falkenberg-systems.example"
    assert {c.title for c in item.candidates} == {"Backend Engineer", "Platform Engineer"}
    assert "2 cards at this employer" in item.reason


def test_a_message_delivered_twice_is_processed_once(mailbox) -> None:
    import_then_new_mail()

    result = service.sync_now()  # the history lists m020 twice

    assert result.duplicates >= 1
    assert len([e for e in events() if e.source_ref == "gmail:m020"]) == 1
    with repo.session_scope() as session:
        rows = session.exec(select(GmailEvidence).where(GmailEvidence.message_id == "m020")).all()
    assert len(rows) == 1


def test_syncing_again_changes_nothing(mailbox) -> None:
    import_then_new_mail()
    service.sync_now()
    before = (set(jobs()), len(events()), len(evidence()), review.list_review().open_count)
    mailbox.reset_calls()

    again = service.sync_now()
    once_more = service.sync_now()
    reimport = service.import_mailbox()  # even a full re-import of the window

    assert again.scanned == once_more.scanned == 0 and again.message == "No new application mail."
    assert reimport.cards_created == reimport.cards_moved == reimport.review_added == 0
    assert (set(jobs()), len(events()), len(evidence()), review.list_review().open_count) == before
    assert len(jobs()) == 6


def test_recruiter_interest_arriving_as_new_mail_creates_nothing(mailbox) -> None:
    import_then_new_mail()
    service.sync_now()
    new_mail()  # includes m032, a headhunter's message
    mailbox.reset_calls()

    result = service.sync_now()

    assert "m032" in mailbox.calls("get_metadata")  # it was looked at …
    assert "m032" not in evidence() and len(jobs()) == 6  # … and nothing was kept or created
    assert result.cards_created == 0 and result.review_added == 0
    assert not any("Hartwell" in company for _title, company in jobs())


def test_silence_is_never_turned_into_a_rejection(mailbox) -> None:
    service.import_mailbox()

    for _ in range(3):
        mailbox.clock.advance(days=120)
        service.sync_now()

    assert {card.status for card in jobs().values()} == {"applied"}
    assert all(e.to_status != "rejected" for e in events())


# ---------------------------------------------------------------- cursor: pages, expiry, restart


def test_the_window_is_listed_page_by_page(mailbox, monkeypatch) -> None:
    monkeypatch.setattr(sync, "PAGE_SIZE", 2)

    result = service.import_mailbox()

    assert result.cards_created == 6 and set(jobs()) == PAST_APPLICATIONS
    listed = mailbox.calls("list")
    assert len(listed) > len(set(listed))  # some searches needed more than one page


def test_history_is_followed_page_by_page(mailbox, monkeypatch) -> None:
    import_then_new_mail()
    monkeypatch.setattr(sync, "HISTORY_PAGE_SIZE", 2)
    mailbox.reset_calls()

    result = service.sync_now()

    assert len(mailbox.calls("history")) == 3  # five history records, two per page
    assert result.cards_moved == 3 and account().history_page_token is None


class FailingClient:
    """The fixture mailbox, but one call fails like an unreachable Gmail."""

    def __init__(self, inner: FixtureGmailClient, method: str, on_call: int) -> None:
        self._inner, self._method, self._left = inner, method, on_call
        self.data_origin = inner.data_origin

    def __getattr__(self, name: str):
        target = getattr(self._inner, name)
        if name != self._method:
            return target

        def call(*args, **kwargs):
            self._left -= 1
            if self._left == 0:
                raise GmailApiError("Gmail unreachable")
            return target(*args, **kwargs)

        return call


def test_an_interrupted_import_resumes_from_the_saved_page(mailbox, monkeypatch) -> None:
    monkeypatch.setattr(sync, "PAGE_SIZE", 2)
    real = service.make_client
    # The sent-mail search needs three pages; the fourth list call (the next search) fails.
    monkeypatch.setattr(
        service, "make_client", lambda a: FailingClient(real(a), "list_messages", 4)
    )

    with pytest.raises(GmailApiError):
        service.import_mailbox()

    stopped = account()
    assert stopped.sync_phase == PHASE_LISTING
    assert (stopped.listing_query_index, stopped.listing_page_token) == (1, None)
    assert stopped.last_error_code == "gmail_unavailable" and stopped.history_id is None
    assert jobs() == {}  # nothing is applied before the whole window was listed
    stored_before = set(evidence())
    assert stored_before  # the pages that were read are kept as pending evidence

    # "The server restarts": a new client, the same database.
    monkeypatch.setattr(service, "make_client", real)
    mailbox.reset_calls()
    resumed = service.sync_now()

    assert resumed.mode == "full" and resumed.complete
    assert set(jobs()) == PAST_APPLICATIONS and len(events()) == 6
    listed = mailbox.calls("list")
    assert not any(query.startswith("in:sent") for query in listed)  # first search not repeated
    assert not stored_before & set(mailbox.calls("get_metadata"))  # nor its messages re-read
    assert account().last_error_code is None and account().sync_phase == PHASE_IDLE


def test_an_expired_cursor_falls_back_to_a_bounded_full_sync(mailbox) -> None:
    import_then_new_mail()
    last_success = START - timedelta(days=14)
    with repo.session_scope() as session:
        stale = session.exec(select(GmailAccount)).one()
        stale.history_id = "5"  # older than anything Gmail still has (history lasts ~a week)
        stale.last_success_at = last_success  # the server was off for two weeks
        session.add(stale)
    mailbox.reset_calls()

    result = service.sync_now()

    assert result.mode == "fallback_full" and result.complete
    assert mailbox.calls("history") == ["5"]  # Gmail answered 404 for this cursor
    # Bounded: from the day before the last successful sync, not the whole 90-day window.
    bound = f"after:{epoch((last_success - timedelta(days=1)).date())}"
    assert mailbox.calls("list") and all(bound in query for query in mailbox.calls("list"))
    assert not {"m001", "m003", "m005"} & set(mailbox.calls("get_metadata"))
    # The mail that arrived meanwhile was found and applied; nothing was duplicated.
    assert result.cards_moved == 3 and result.review_added == 1 and result.cards_created == 0
    assert job("Machine Learning Engineer").status == "interview" and len(jobs()) == 6
    fresh = account()
    assert int(fresh.history_id) > 1000 and fresh.sync_phase == PHASE_IDLE
    assert service.sync_now().mode == "incremental"  # the new cursor works again


def test_a_running_sync_is_not_started_twice(mailbox) -> None:
    service.import_mailbox()
    with repo.session_scope() as session:
        held = session.exec(select(GmailAccount)).one()
        held.lease_owner, held.lease_until = "another-worker", START + timedelta(minutes=5)
        session.add(held)

    busy = service.sync_now()
    assert busy.mode == "busy" and not busy.complete
    with pytest.raises(SyncInProgressError):
        service.delete_imported_data()

    mailbox.clock.advance(minutes=11)  # a crashed worker's lease runs out
    assert service.sync_now().mode == "incremental"


# ---------------------------------------------------------------- one transaction


def test_a_failure_after_the_move_rolls_back_move_evidence_and_checkpoint(
    mailbox, monkeypatch
) -> None:
    import_then_new_mail()
    cursor_before, events_before = account().history_id, len(events())
    real_checkpoint = sync.save_checkpoint

    def crash(session, _account) -> None:
        # The card moves were written in this session already; now the "process dies".
        assert session.exec(select(ApplicationEvent)).all()[events_before:]
        raise RuntimeError("crash before the checkpoint is written")

    monkeypatch.setattr(sync, "save_checkpoint", crash)
    with pytest.raises(RuntimeError):
        service.sync_now()

    assert job("Machine Learning Engineer").status == "applied"  # the move is gone
    assert len(events()) == events_before and "m020" not in evidence()
    assert account().history_id == cursor_before  # and so is the checkpoint
    assert review.list_review().open_count == 0

    monkeypatch.setattr(sync, "save_checkpoint", real_checkpoint)
    retried = service.sync_now()

    assert retried.cards_moved == 3 and job("Machine Learning Engineer").status == "interview"
    assert len([e for e in events() if e.source_ref == "gmail:m020"]) == 1
    assert int(account().history_id) > int(cursor_before)


# ---------------------------------------------------------------- the user's decisions win


def test_a_manual_correction_is_not_overridden_by_a_late_message(mailbox) -> None:
    import_then_new_mail()
    service.sync_now()
    aurelia = job("Senior Data Engineer")
    assert aurelia.status == "interview"

    board.transition(aurelia.id, "rejected", source="manual", reason="They called me.")
    new_mail()  # the offer email, dated three days before the manual move
    result = service.sync_now()

    assert job("Senior Data Engineer").status == "rejected"
    late = evidence()["m030"]
    assert late.kind == "offer" and late.outcome == OUTCOME_LINKED and late.event_id is None
    assert late.job_id == aurelia.id and "your change is kept" in late.outcome_reason
    assert result.cards_moved == 0 and result.linked == 1
    assert not any(e.source_ref == "gmail:m030" for e in events())


def test_a_manual_correction_survives_a_duplicate_of_the_message_it_corrected(mailbox) -> None:
    import_then_new_mail()
    service.sync_now()
    card = job("Machine Learning Engineer")
    board.transition(card.id, "applied", source="manual", reason="Not an interview yet.")
    with repo.session_scope() as session:
        stale = session.exec(select(GmailAccount)).one()
        stale.history_id = "5"  # forces every message of the window to be listed again
        stale.last_success_at = None
        session.add(stale)

    service.sync_now()
    service.import_mailbox()

    assert job("Machine Learning Engineer").status == "applied"
    assert len([e for e in events() if e.source_ref == "gmail:m020"]) == 1


def test_an_undone_move_is_not_applied_again_by_a_later_sync(mailbox) -> None:
    import_then_new_mail()
    service.sync_now()
    card = job("Machine Learning Engineer")
    move = review.job_evidence(card.id).items[0].move
    assert move.can_undo and move.source_ref == "gmail:m020"

    undone = review.undo_move(move.event_id)

    assert (undone.from_status, undone.to_status) == ("interview", "applied")
    assert job("Machine Learning Engineer").status == "applied"
    service.sync_now()
    service.import_mailbox()
    assert job("Machine Learning Engineer").status == "applied"
    after = review.job_evidence(card.id).items[0].move
    assert after.undone and not after.can_undo
    with pytest.raises(InvalidInputError):
        review.undo_move(move.event_id)  # already undone


def test_only_moves_made_by_mail_can_be_undone_here(mailbox) -> None:
    service.import_mailbox()
    card = job("Data Scientist")
    manual = board.transition(card.id, "interview", source="manual")
    with pytest.raises(NotFoundError):
        review.undo_move(manual.event_id)
    with pytest.raises(NotFoundError):
        review.undo_move(987654)


# ---------------------------------------------------------------- review queue


def open_item() -> int:
    import_then_new_mail()
    service.sync_now()
    return review.list_review().items[0].id


def test_accepting_a_review_item_links_it_and_moves_the_chosen_card(mailbox) -> None:
    item_id = open_item()
    platform = job("Platform Engineer")

    done = review.accept(item_id, job_id=platform.id)

    assert done.moved and (done.from_status, done.to_status) == ("applied", "interview")
    assert job("Platform Engineer").status == "interview"
    assert job("Backend Engineer").status == "applied"
    move = next(e for e in events() if e.id == done.event_id)
    assert move.source == "gmail" and move.source_ref == "gmail:m021"
    assert evidence()["m021"].job_id == platform.id
    assert done.item.status == "confirmed" and review.list_review().open_count == 0
    with pytest.raises(ReviewResolvedError):
        review.accept(item_id, job_id=platform.id)
    assert review.undo_move(done.event_id).to_status == "applied"  # and it can be undone


def test_accepting_respects_a_newer_manual_correction(mailbox) -> None:
    item_id = open_item()
    backend = job("Backend Engineer")
    board.transition(backend.id, "rejected", source="manual")

    done = review.accept(item_id, job_id=backend.id)

    assert not done.moved and done.event_id is None
    assert "your change is kept" in done.message
    assert job("Backend Engineer").status == "rejected"
    assert evidence()["m021"].job_id == backend.id  # linked for reference all the same


def test_rejecting_a_review_item_links_nothing_and_does_not_ask_again(mailbox) -> None:
    item_id = open_item()

    rejected = review.reject(item_id)

    assert rejected.status == "dismissed" and evidence()["m021"].job_id is None
    assert job("Backend Engineer").status == job("Platform Engineer").status == "applied"
    service.sync_now()
    service.import_mailbox()
    assert review.list_review().open_count == 0
    assert len(review.list_review(None).items) == 1


def test_accept_needs_a_card_of_the_user(mailbox) -> None:
    item_id = open_item()
    with pytest.raises(InvalidInputError):
        review.accept(item_id)
    with pytest.raises(NotFoundError):
        review.accept(item_id, job_id=987654)
    with pytest.raises(NotFoundError):
        review.accept(987654, job_id=job("Backend Engineer").id)
    assert review.list_review().open_count == 1


# ---------------------------------------------------------------- job alerts → discovery


def alert_imports() -> list[str]:
    from app.discovery.models import AlertImport

    with repo.session_scope() as session:
        return sorted(row.message_id for row in session.exec(select(AlertImport)).all())


def test_job_alerts_are_ignored_without_the_users_opt_in(mailbox) -> None:
    service.import_mailbox()
    new_mail()
    service.sync_now()

    assert alert_imports() == []
    assert not {"m011", "m012", "m013"} & set(mailbox.calls("get_full"))  # bodies never read
    assert not {"m011", "m012", "m013"} & set(evidence())


def test_an_alert_goes_to_discovery_with_opt_in_and_never_to_the_board(mailbox) -> None:
    from app.discovery import service as discovery
    from app.discovery.models import JobListing

    discovery.set_alert_opt_in("linkedin", True)

    result = service.import_mailbox()

    assert result.alerts_imported == 1 and alert_imports() == ["m011"]  # LinkedIn only
    assert not {"m012", "m013"} & set(mailbox.calls("get_full"))  # Stepstone, XING: no opt-in
    with repo.session_scope() as session:
        listings = session.exec(select(JobListing)).all()
    assert len(listings) == 3
    assert {row.source_kind for row in listings} == {"imported_alert"}
    assert {row.data_origin for row in listings} == {"fixture"}
    # No card and no evidence came from the alert.
    assert set(jobs()) == PAST_APPLICATIONS and "m011" not in evidence()
    assert not any(row.kind == "job_alert" for row in evidence().values())

    again = service.import_mailbox()  # the same alert is not imported twice
    assert again.alerts_imported == 0 and alert_imports() == ["m011"]


def with_extra_mail(monkeypatch, *messages: dict) -> None:
    """Serve the synthetic mailbox plus some extra messages (the committed file is unchanged)."""
    import copy

    from app.gmail.fixture_client import load_mailbox

    mailbox_data = copy.deepcopy(load_mailbox())
    mailbox_data["messages"] += list(messages)
    wrapped = service.make_client
    monkeypatch.setattr(
        service,
        "make_client",
        lambda account: FixtureGmailClient(
            step=wrapped(account)._step, anchor=START, mailbox=mailbox_data
        ),
    )


def _linkedin_alert(message_id: str, step: int, days_ago: int, job: str, company: str) -> dict:
    """One extra LinkedIn alert with one Data Engineer job in Berlin (days_ago < 0: after the
    import started)."""
    return {
        "id": message_id,
        "threadId": f"t{message_id}",
        "step": step,
        "days_ago": days_ago,
        "time": "07:00",
        "labelIds": ["INBOX"],
        "from": "LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>",
        "to": "mira.sandhof@example.com",
        "subject": "1 new job for “Data Engineer” in Berlin",
        "body": f"Data Engineer\n{company} · Berlin",
        "html": f'<table><tr><td><a href="https://www.linkedin.com/comm/jobs/view/{job}">'
        f"Data Engineer</a><br>{company} · Berlin</td></tr></table>",
    }


def test_alerts_from_the_first_import_are_never_new_only_later_ones_are(
    mailbox, monkeypatch
) -> None:
    """The first import reads 30 days of alert emails (the backlog). Their jobs must not flood
    a saved search with "New": only alerts that arrive after the import count. An alert that
    is delivered later but was sent before the import is backlog too."""
    from app.discovery import clock as discovery_clock
    from app.discovery import daily
    from app.discovery import service as discovery
    from app.discovery.matching import SearchCriteria
    from app.discovery.models import JobListing

    later = _linkedin_alert("m040", 1, -1, "900000041", "Kiefernweg Analytics")
    late_but_old = _linkedin_alert("m041", 1, 5, "900000042", "Lerchenfeld Energie")
    with_extra_mail(monkeypatch, later, late_but_old)
    now = {"at": START - timedelta(days=60)}  # the search was saved and opened long before
    monkeypatch.setattr(discovery_clock, "_now", lambda: now["at"])
    discovery.set_alert_opt_in("linkedin", True)
    discovery.set_source_enabled("arbeitnow", False)  # only the imported alerts are results
    search_id = discovery.run_search(SearchCriteria(role="Data Engineer")).search_id
    discovery.update_search(search_id, pinned=True, name="Data Engineer")
    daily.mark_viewed(search_id)

    service.import_mailbox()  # the first import: m011 (30 days old) with three jobs
    now["at"] = START + timedelta(hours=1)
    first = daily.run_saved_search(search_id, trigger="run_now")
    after_import = discovery.search_page(search_id)

    new_mail()  # m040 arrives after the import; m041 arrives late but is 5 days old
    service.sync_now()
    now["at"] = START + timedelta(days=2)
    second = daily.run_saved_search(search_id, trigger="run_now")
    after_sync = discovery.search_page(search_id)

    assert after_import.total >= 2 and first.new_count == 0 and after_import.new_count == 0
    assert not any(r.is_new for r in after_import.results)
    assert second.new_count == 1 and after_sync.new_count == 1
    assert [r.listing.company for r in after_sync.results if r.is_new] == ["Kiefernweg Analytics"]
    with repo.session_scope() as session:
        flags = {
            row.company: row.alert_backfill
            for row in session.exec(select(JobListing).where(JobListing.provider == "linkedin"))
        }
    assert flags["Kiefernweg Analytics"] is False
    assert flags["Lerchenfeld Energie"] is True
    assert flags["Morgenrot Logistics"] is True and flags["Brunnen Mobility"] is True


PORTAL_APPLICATION_NOTICE = {
    "id": "m018",
    "threadId": "t018",
    "step": 0,
    "days_ago": 20,
    "time": "09:00",
    "labelIds": ["INBOX"],
    "from": "LinkedIn <jobs-noreply@linkedin.com>",
    "to": "mira.sandhof@example.com",
    "subject": "Your application was viewed by Kupferwerk Analytics",
    "body": "Kupferwerk Analytics viewed your application.\n\nNew jobs similar to Data Scientist",
    "html": "<p>Kupferwerk Analytics viewed your application.</p>"
    '<a href="https://www.linkedin.com/comm/jobs/view/900000009">Data Scientist</a>',
}


def test_portal_mail_that_discovery_declines_is_not_counted_as_an_imported_alert(
    mailbox, monkeypatch
) -> None:
    """LinkedIn sends "your application was viewed" from its alert address. Discovery answers
    reason="not_an_alert" for it; the sync must not report it as an imported alert."""
    from app.discovery import alerts
    from app.discovery import service as discovery
    from app.discovery.models import JobListing

    discovery.set_alert_opt_in("linkedin", True)
    with_extra_mail(monkeypatch, PORTAL_APPLICATION_NOTICE)
    answers: list[str] = []
    real_import = alerts.import_alert

    def recording_import(portal, email, **kwargs):
        result = real_import(portal, email, **kwargs)
        answers.append(f"{email.message_id}:{result.reason}")
        return result

    monkeypatch.setattr(alerts, "import_alert", recording_import)

    result = service.import_mailbox()

    assert result.alerts_imported == 1 and alert_imports() == ["m011"]  # the real alert only
    assert answers == ["m011:"]  # the notice was never handed to discovery
    with repo.session_scope() as session:
        assert len(session.exec(select(JobListing)).all()) == 3  # m011's three jobs
    assert "m018" not in evidence() and len(jobs()) == 6


PORTAL_REJECTION = {
    "id": "m019",
    "threadId": "t019",
    "step": 0,
    "days_ago": 18,
    "time": "09:00",
    "labelIds": ["INBOX"],
    "from": "LinkedIn <jobs-noreply@linkedin.com>",
    "to": "mira.sandhof@example.com",
    "subject": "Your application to Kupferwerk Analytics",
    "body": "Unfortunately, Kupferwerk Analytics has decided not to move forward with your "
    "application for Data Scientist.\n\nNew jobs similar to Data Scientist",
    "html": '<a href="https://www.linkedin.com/comm/jobs/view/900000010">Data Scientist</a>',
}


@pytest.mark.parametrize("alerts_on", [True, False], ids=["alerts-on", "alerts-off"])
def test_a_portals_application_mail_goes_to_the_board_not_to_discovery(
    mailbox, monkeypatch, alerts_on: bool
) -> None:
    """LinkedIn's rejection for an application made on LinkedIn is evidence for that card.
    It must reach the board's rules whether or not alert import is switched on."""
    from app.discovery import service as discovery
    from app.discovery.models import JobListing

    discovery.set_alert_opt_in("linkedin", alerts_on)
    with_extra_mail(monkeypatch, PORTAL_REJECTION)

    result = service.import_mailbox()

    card = job("Data Scientist")
    assert card.status == "rejected" and len(jobs()) == 6
    kept = evidence()["m019"]
    assert kept.kind == "rejection" and kept.job_id == card.id and kept.outcome == OUTCOME_MOVED
    assert kept.sender_domain == "linkedin.com"
    move = next(e for e in events() if e.source_ref == "gmail:m019")
    assert (move.from_status, move.to_status) == ("applied", "rejected")
    # Discovery got the real alert only (when switched on), never the rejection.
    assert alert_imports() == (["m011"] if alerts_on else [])
    assert result.alerts_imported == (1 if alerts_on else 0)
    with repo.session_scope() as session:
        titles = [row.title for row in session.exec(select(JobListing)).all()]
    assert len(titles) == (3 if alerts_on else 0)


STEPSTONE_AT_ALERT = {
    "id": "m024",
    "threadId": "t024",
    "step": 0,
    "days_ago": 15,
    "time": "06:30",
    "labelIds": ["INBOX"],
    "from": "StepStone JobAgent <jobagent@stepstone.at>",
    "to": "mira.sandhof@example.com",
    "subject": "Ihr JobAgent: 1 neuer Job für Data Engineer",
    "body": "Ihr JobAgent hat neue Jobs gefunden:\n\nData Engineer (m/w/d)\n"
    "Donauwelle Software GmbH · Wien",
    "html": '<div><a href="https://www.stepstone.at/stellenangebote--Data-Engineer-Wien--'
    '9000007-inline.html">Data Engineer (m/w/d)</a><br>Donauwelle Software GmbH · Wien</div>',
}


def test_discoverys_portal_list_decides_which_senders_are_searched(mailbox) -> None:
    from app.discovery.links import PORTAL_DOMAINS
    from app.gmail.queries import alert_sender_domains, build_queries

    today = START.date()
    assert len(build_queries(today, None)) == 5  # no opt-in: no alert sender is searched
    assert alert_sender_domains(("stepstone",)) == PORTAL_DOMAINS["stepstone"]
    assert alert_sender_domains(("no-such-portal",)) == ()

    query = build_queries(today, None, ("stepstone", "xing"))[-1]
    for domain in (*PORTAL_DOMAINS["stepstone"], *PORTAL_DOMAINS["xing"]):
        assert f"from:{domain}" in query
    assert "from:stepstone.at" in query and "linkedin" not in query


def test_an_alert_from_a_portals_country_domain_reaches_discovery(mailbox, monkeypatch) -> None:
    """Stepstone Austria writes from stepstone.at. `detect_portal` accepts it, so the sync
    must search for it and hand it over like one from stepstone.de."""
    from app.discovery import alerts
    from app.discovery import service as discovery
    from app.discovery.models import JobListing

    assert alerts.detect_portal(STEPSTONE_AT_ALERT["from"], "") == "stepstone"
    with_extra_mail(monkeypatch, STEPSTONE_AT_ALERT)

    without_opt_in = service.import_mailbox()
    assert without_opt_in.alerts_imported == 0 and alert_imports() == []

    discovery.set_alert_opt_in("stepstone", True)
    result = service.import_mailbox()

    assert result.alerts_imported == 2 and alert_imports() == ["m012", "m024"]
    with repo.session_scope() as session:
        listings = session.exec(select(JobListing)).all()
    assert "Donauwelle Software GmbH" in {row.company for row in listings}
    assert {row.source_kind for row in listings} == {"imported_alert"}
    assert "m024" not in evidence() and len(jobs()) == 6  # never a card, never evidence


@pytest.mark.parametrize("reason", ["not_an_alert", "sender_mismatch"])
def test_an_alert_discovery_declines_with_a_reason_is_not_counted(
    mailbox, monkeypatch, reason: str
) -> None:
    from app.discovery import alerts
    from app.discovery import service as discovery

    discovery.set_alert_opt_in("linkedin", True)
    discovery.set_alert_opt_in("xing", True)
    declined: list[str] = []
    real_import = alerts.import_alert

    def import_alert(portal, email, **kwargs):
        if portal == "xing":
            declined.append(email.message_id)
            return alerts.AlertImportResult(reason=reason)
        return real_import(portal, email, **kwargs)

    monkeypatch.setattr(alerts, "import_alert", import_alert)
    monkeypatch.setattr(alerts, "is_application_mail", lambda _subject: False)

    result = service.import_mailbox()

    assert declined == ["m013"]  # XING's email reached discovery, which declined it
    assert result.alerts_imported == 1 and "1 job alert(s)" in result.message
    assert alert_imports() == ["m011"]


# ---------------------------------------------------------------- limits and minimisation


def test_a_label_limits_what_is_processed(mailbox) -> None:
    labels = {label.name: label.id for label in service.list_labels()}
    status = service.set_window(None, None, labels["Jobsuche"])
    assert status.label_name == "Jobsuche"

    service.import_mailbox()

    assert set(jobs()) == {
        ("Machine Learning Engineer", "Nordlicht Robotics"),
        ("Senior Data Engineer", "Aurelia Health"),
        ("Backend Engineer", "Falkenberg Systems"),
        ("Platform Engineer", "Falkenberg Systems"),
    }
    with pytest.raises(InvalidInputError):
        service.set_window(None, None, "Label_does_not_exist")


def test_the_date_range_limits_what_is_processed(mailbox) -> None:
    today = START.date()
    service.set_window(today - timedelta(days=62), today - timedelta(days=55), None)

    service.import_mailbox()

    assert set(jobs()) == {
        ("Backend Engineer", "Falkenberg Systems"),
        ("Platform Engineer", "Falkenberg Systems"),
    }
    for bad in (
        (today + timedelta(days=1), None),
        (today - timedelta(days=5), today - timedelta(days=5)),
        (today - timedelta(days=5000), None),
    ):
        with pytest.raises(InvalidInputError):
            service.set_window(*bad, None)


def test_only_minimal_evidence_is_kept(mailbox, app_db) -> None:
    import_then_new_mail()
    service.sync_now()
    new_mail()
    service.sync_now()

    assert not any(
        name.startswith("attachment") for client in mailbox.clients for name, _ in client.calls
    )
    for row in evidence().values():
        assert len(row.subject) <= 200
        kept = " ".join(
            str(value)
            for value in (row.sender_domain, row.sender_name, row.employer, row.role, row.req_id)
        )
        assert "@" not in kept  # a domain, never an address
    content = b"".join(path.read_bytes() for path in app_db.glob("*.db*"))
    for never_stored in (
        "Lebenslauf_Mira_Sandhof.pdf",  # an attachment's name
        "Offer_Letter.pdf",
        "Bitte nennen Sie uns zwei Termine",  # body text beyond the matched words
        "Please pick a slot in the scheduling link",
        "katrin.albers@nordlicht-robotics.example",  # a sender's address
        "Ihre Rechnung für Oktober",  # unrelated mail
        "marine biologist",
    ):
        assert never_stored.encode() not in content, never_stored


# ---------------------------------------------------------------- delete, disconnect


def test_deleting_imported_data_keeps_the_cards_by_default(mailbox) -> None:
    import_then_new_mail()
    service.sync_now()
    runs.start(service.RUN_PREVIEW, service.account_subject(), lambda _p: service.preview())

    deleted = service.delete_imported_data()

    assert deleted.evidence_deleted == 12 and deleted.review_items_deleted == 1
    assert deleted.cards_deleted == 0 and len(jobs()) == 6
    assert evidence() == {} and review.list_review(None).items == []
    with repo.session_scope() as session:
        assert session.exec(select(Run)).all() == []  # the stored preview is gone too
    status = deleted.status
    assert status.connected and not status.imported and not status.has_imported_data
    assert status.next_sync_at is None and account().history_id is None


def test_deleting_imported_data_can_also_remove_the_cards_the_import_created(mailbox) -> None:
    with repo.session_scope() as session:
        own = repo.create_job(session, title="Research Engineer", company="Lindenhof AI").id
    service.import_mailbox()

    deleted = service.delete_imported_data(delete_created_cards=True)

    assert deleted.cards_deleted == 6
    assert {card.id for card in jobs().values()} == {own}  # the user's own card stays


def test_disconnecting_the_demo_mailbox_stops_everything_and_can_delete_the_data(mailbox) -> None:
    service.import_mailbox()

    result = service.disconnect()

    assert result.revoked is None and result.tokens_deleted  # nothing to revoke: no Google
    assert result.status.state == "disconnected" and result.status.has_imported_data
    assert result.status.next_sync_at is None
    with pytest.raises(GmailNotConnectedError):
        service.sync_now()

    gone = service.delete_imported_data()
    assert gone.status.state == "not_connected" and len(jobs()) == 6
    with repo.session_scope() as session:
        assert session.exec(select(GmailAccount)).first() is None


def test_delete_all_my_data_includes_the_mailbox(mailbox) -> None:
    import app.gmail as gmail_package
    from app.services.my_data import DELETE_HOOKS

    import_then_new_mail()
    service.sync_now()
    assert gmail_package._delete_my_gmail_data in DELETE_HOOKS

    gmail_package._delete_my_gmail_data()

    with repo.session_scope() as session:
        for model in (GmailAccount, GmailEvidence, GmailReviewItem):
            assert session.exec(select(model)).all() == []
    assert service.status().state == "not_connected"


# ---------------------------------------------------------------- per-user isolation


def test_each_user_sees_only_their_own_mailbox_data(mailbox) -> None:
    with use_user(ALICE):
        service.connect_fixture(None, None, True)
        import_then_new_mail()
        service.sync_now()
        alice_item = review.list_review().items[0].id
        alice_job = job("Machine Learning Engineer")
        alice_move = review.job_evidence(alice_job.id).items[0].move.event_id

    with use_user(BOB):
        assert service.status().state == "not_connected"
        assert review.list_review(None).items == [] and review.list_evidence().total == 0
        with pytest.raises(GmailNotConnectedError):
            service.sync_now()
        for forbidden in (
            lambda: review.job_evidence(alice_job.id),
            lambda: review.accept(alice_item, job_id=alice_job.id),
            lambda: review.reject(alice_item),
            lambda: review.undo_move(alice_move),
        ):
            with pytest.raises(NotFoundError):
                forbidden()

        service.connect_fixture(None, None, True)
        service.import_mailbox()
        assert len(jobs()) == 6 and review.list_evidence().total == 8
        service.delete_imported_data(delete_created_cards=True)
        service.disconnect()

    with use_user(ALICE):
        assert service.status().connected and review.list_evidence().total == 12
        assert len(jobs()) == 6 and review.list_review().open_count == 1
        assert job("Machine Learning Engineer").status == "interview"
