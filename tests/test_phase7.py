from sqlmodel import select

from app.client_config import load_client
from app.db import get_session
from app.models import Check, Reference
from app.samples import sample_reply
from app.workflow import handle_candidate_message, handle_inbound_sms, import_workbook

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
