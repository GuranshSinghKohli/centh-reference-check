import re

import pytest
from sqlmodel import select

from app.client_config import load_client
from app.db import get_session
from app.models import Check, Reference
from app.samples import sample_reply
from app.states import transition
from app.workflow import cancel_check, handle_candidate_message, handle_inbound_sms, import_workbook

TEST_PHONE = "+15555550199"


def check_for(session, client_id, candidate_id):
    rows = session.exec(
        select(Check).where(Check.client_id == client_id, Check.candidate_id == candidate_id)
    ).all()
    assert len(rows) == 1
    return rows[0]


def refs_for(session, check_id):
    return session.exec(select(Reference).where(Reference.check_id == check_id)).all()


def test_reply_without_a_code_reaches_the_candidate_on_that_phone():
    config = load_client("sunrise_staffing")
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        reply = sample_reply(config, "CAN-1002")
        assert "check:" not in reply
        handle_inbound_sms(session, "+1 202-555-0101", reply)
        assert check_for(session, "sunrise_staffing", "CAN-1002").state == "contacting_references"
        assert check_for(session, "sunrise_staffing", "CAN-1001").state == "awaiting_references"


def test_reply_on_a_shared_phone_goes_to_the_most_recent_open_conversation():
    config = load_client("sunrise_staffing")
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        check = check_for(session, "sunrise_staffing", "CAN-1001")
        handle_candidate_message(session, check.check_id, sample_reply(config, "CAN-1001"))
        first, second = sorted(refs_for(session, check.check_id), key=lambda ref: ref.name != "Dana Cole")
        assert first.status == second.status == "contacted"

        handle_inbound_sms(session, TEST_PHONE, "I'm free now")

        assert session.get(Reference, second.ref_id).status == "scheduled"
        assert session.get(Reference, first.ref_id).status == "contacted"

        handle_inbound_sms(session, TEST_PHONE, "I'm free now")
        assert session.get(Reference, first.ref_id).status == "scheduled"


def test_check_and_ref_codes_still_override_the_most_recent_conversation():
    config = load_client("sunrise_staffing")
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        check = check_for(session, "sunrise_staffing", "CAN-1001")
        handle_candidate_message(session, check.check_id, sample_reply(config, "CAN-1001"))
        dana = next(ref for ref in refs_for(session, check.check_id) if ref.name == "Dana Cole")
        chris = next(ref for ref in refs_for(session, check.check_id) if ref.name == "Chris Hale")

        handle_inbound_sms(session, TEST_PHONE, f"Wednesday at 10:00 ref:{dana.ref_id}")
        assert session.get(Reference, dana.ref_id).status == "scheduled"
        assert session.get(Reference, chris.ref_id).status == "contacted"

        other = check_for(session, "sunrise_staffing", "CAN-1003")
        handle_inbound_sms(session, TEST_PHONE, f"check:{other.check_id}\n" + sample_reply(config, "CAN-1003"))
        assert check_for(session, "sunrise_staffing", "CAN-1003").state == "contacting_references"
        assert session.get(Reference, chris.ref_id).status == "contacted"


def test_checks_get_unique_ids_and_a_second_active_check_is_rejected():
    from app.workflow import DuplicateActiveCheck, start_check

    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        first = check_for(session, "sunrise_staffing", "CAN-1001")
        assert re.fullmatch(r"CHK-[0-9A-F]{8}", first.check_id)
        with pytest.raises(DuplicateActiveCheck):
            start_check(session, "sunrise_staffing", "CAN-1001")
        other_client = start_check(session, "metro_health_vms", "CAN-1001")
        assert other_client.check_id != first.check_id
        import_workbook(session, "sunrise_staffing")
        assert check_for(session, "sunrise_staffing", "CAN-1001").check_id == first.check_id


def test_a_new_check_is_allowed_after_cancelled_or_failed():
    from app.workflow import start_check

    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        cancelled = check_for(session, "sunrise_staffing", "CAN-1001")
        cancel_check(session, cancelled.check_id)

        retry = start_check(session, "sunrise_staffing", "CAN-1001")
        assert retry.check_id != cancelled.check_id
        assert retry.state == "awaiting_references"
        transition(session, retry, "failed", "test")
        session.commit()

        third = start_check(session, "sunrise_staffing", "CAN-1001")
        rows = session.exec(
            select(Check).where(Check.client_id == "sunrise_staffing", Check.candidate_id == "CAN-1001")
        ).all()
        assert {row.check_id for row in rows} == {cancelled.check_id, retry.check_id, third.check_id}
        assert [row.state for row in rows if row.check_id == third.check_id] == ["awaiting_references"]
