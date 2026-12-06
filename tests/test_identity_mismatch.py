"""Identity mismatch: a confirmed spelling that is not the candidate's listing costs 40 points and sends the check to Review."""

from fastapi.testclient import TestClient
from sqlmodel import select

from app.client_config import load_client
from app.db import get_session
from app.main import app
from app.models import Check, Reference, ReferenceAssessment
from app.samples import sample_reply
from app.voice.prompt import SPELL_ORGANIZATION, SPELL_REFERENCE_NAME
from app.voice.spelling import verify_identity
from app.workflow import handle_candidate_message, handle_reference_message, import_workbook, record_simulated_outcome

SUNRISE = load_client("sunrise_staffing")


def _line(t, speaker, text):
    return {"t_seconds": float(t), "speaker": speaker, "text": text}


def _spelled_call(name_letters, org_letters, confirm=True):
    lines = [_line(0, "agent", SPELL_REFERENCE_NAME), _line(2, "reference", name_letters)]
    if confirm:
        lines += [_line(4, "agent", "So that's it, correct?"), _line(6, "reference", "Yes, correct.")]
    lines += [_line(8, "agent", SPELL_ORGANIZATION), _line(10, "reference", org_letters)]
    if confirm:
        lines += [_line(12, "agent", "So that's it, correct?"), _line(14, "reference", "That's right.")]
    return lines


def _identity(name_letters, org_letters, confirm=True, organization="Mercy General"):
    return verify_identity(_spelled_call(name_letters, org_letters, confirm), reference_name="Dana Cole", organization=organization)


# ---- Matching rule ----


def test_exact_spelling_matches():
    identity = _identity("D A N A C O L E", "M E R C Y G E N E R A L")
    assert (identity["reference_name"]["status"], identity["reference_name"]["value"]) == ("confirmed", "Dana Cole")
    assert (identity["organization"]["status"], identity["organization"]["value"]) == ("confirmed", "Mercy General")


def test_small_typo_still_matches_and_keeps_the_listing():
    identity = _identity("D A N A, C O L L E", "M E R C Y, G E N R A L")
    name, org = identity["reference_name"], identity["organization"]
    assert (name["status"], name["value"], name["spelled"], name["source"]) == ("confirmed", "Dana Cole", "D-A-N-A C-O-L-L-E", "spelled_close_to_records")
    assert (org["status"], org["value"]) == ("confirmed", "Mercy General")


def test_spelling_the_longer_organization_name_still_matches():
    identity = _identity("D A N A C O L E", "M E R C Y G E N E R A L H O S P I T A L")
    assert identity["organization"]["status"] == "confirmed"


def test_a_different_confirmed_name_and_organization_are_a_mismatch():
    identity = _identity("J O R D A N, P R I C E", "S A I N T, L U K E S")
    name, org = identity["reference_name"], identity["organization"]
    assert (name["status"], name["value"], name["spelled"]) == ("mismatch", "Jordan Price", "J-O-R-D-A-N P-R-I-C-E")
    assert (org["status"], org["value"]) == ("mismatch", "Saint Lukes")


def test_a_different_spelling_never_read_back_stays_unconfirmed():
    identity = _identity("J O R D A N, P R I C E", "S A I N T, L U K E S", confirm=False)
    assert identity["reference_name"]["status"] == "unconfirmed"
    assert identity["organization"]["status"] == "unconfirmed"


def test_commas_split_words_only_between_runs_of_letters():
    from app.voice.spelling import letters_to_name

    assert letters_to_name("J O R D A N, P R I C E") == "Jordan Price"
    assert letters_to_name("D, A, N, A") == "Dana"


# ---- Score ----


def test_mismatch_costs_forty_points_and_shows_in_the_breakdown():
    from app.scoring import score_breakdown, score_source

    values = dict(
        relationship_confirmed=True, claimed_from="Feb 2024", claimed_to="Nov 2025", recalled_from="March 2024", recalled_to="October 2025",
        claimed_title=None, recalled_title=None, supervisor_confirmed=True, email_domain_matches_org=True, concrete_examples=2,
        equals_candidate_contact=False, reference_ring=False,
    )
    clean, mismatched = score_source(**values), score_source(**values, identity_mismatch=True)
    assert clean.score - mismatched.score == 40
    assert "-40 identity does not match the candidate's listing" in mismatched.reasons
    row = next(rule for rule in score_breakdown(mismatched.reasons) if rule["id"] == "identity")
    assert (row["label"], row["earned"], row["status"]) == ("Identity does not match the candidate's listing", -40, "penalty")
    assert not any(rule["id"] == "identity" for rule in score_breakdown(clean.reasons))


# ---- Workflow and both dashboards ----


def _run(scenarios):
    with get_session() as session:
        import_workbook(session, "sunrise_staffing", only={"CAN-1001"})
        check = session.exec(select(Check).where(Check.candidate_id == "CAN-1001")).one()
        handle_candidate_message(session, check.check_id, sample_reply(SUNRISE, "CAN-1001"))
        refs = session.exec(select(Reference).where(Reference.check_id == check.check_id).order_by(Reference.name)).all()
        for ref in refs:
            handle_reference_message(session, ref.ref_id, "I'm free now")
        for ref, scenario in zip(refs, scenarios):
            record_simulated_outcome(session, ref.ref_id, scenario)
        session.refresh(check)
        dana = next(ref for ref in refs if ref.name == "Dana Cole")
        assessment = session.exec(select(ReferenceAssessment).where(ReferenceAssessment.ref_id == dana.ref_id)).one()
        return check.check_id, check.overall_recommendation, list(check.flags), check.report, assessment.source_reasons


def test_identity_mismatch_flags_the_check_and_sends_it_to_review():
    check_id, recommendation, flags, report, reasons = _run(("strong", "identity"))
    assert recommendation == "review"
    assert "identity_mismatch" in flags
    assert "-40 identity does not match the candidate's listing" in reasons
    row = next(row for row in report["references"] if row["name"] == "Dana Cole")
    assert (row["name_status"], row["organization_status"]) == ("mismatch", "mismatch")
    assert any(reason.startswith("Dana Cole's identity does not match the candidate's listing") for reason in report["reasons"])


def test_matching_identity_adds_no_flag_or_penalty():
    _, recommendation, flags, _, reasons = _run(("strong", "strong"))
    assert recommendation == "clear"
    assert "identity_mismatch" not in flags
    assert not any("identity does not match" in reason for reason in reasons)


def test_desk_shows_the_mismatch_flag_and_spelling():
    check_id, *_ = _run(("strong", "identity"))
    html = TestClient(app).get(f"/checks/{check_id}").text
    assert "identity mismatch" in html
    assert "name mismatch" in html and "organization mismatch" in html
    assert "Dana Cole&#39;s identity does not match the candidate&#39;s listing" in html or "Dana Cole's identity does not match the candidate's listing" in html
    assert "-40 identity does not match the candidate&#39;s listing" in html or "-40 identity does not match the candidate's listing" in html


def test_api_carries_the_mismatch_for_the_dashboard():
    check_id, *_ = _run(("strong", "identity"))
    body = TestClient(app).get(f"/api/checks/{check_id}").json()
    assert "identity_mismatch" in body["check"]["flags"]
    assert body["check"]["overall_recommendation"] == "review"
    dana = next(ref for ref in body["references"] if ref["name"] == "Dana Cole")
    assert dana["identity"]["reference_name"]["status"] == "mismatch"
    assert dana["identity"]["reference_name"]["value"] == "Jordan Price"
    assert dana["identity"]["organization"]["status"] == "mismatch"
    penalty = next(rule for rule in dana["assessment"]["breakdown"] if rule["id"] == "identity")
    assert (penalty["status"], penalty["earned"]) == ("penalty", -40)
    names = {(item["ref_id"], item["field"]): item for item in body["unconfirmed_names"]}
    assert names[(dana["ref_id"], "reference_name")]["status"] == "mismatch"
    assert names[(dana["ref_id"], "organization")]["status"] == "mismatch"
    verify = {reason for finding in body["findings"] if finding["ref_id"] == dana["ref_id"] for reason in finding["verify"]}
    assert "the reference's spelled name does not match the candidate's listing" in verify
    assert "the reference's name was not confirmed by spelling" not in verify
    scenarios = TestClient(app).get("/api/meta").json()["scenarios"]
    assert {"value": "identity", "label": "Strong answers, but name and organization do not match"} in scenarios


# ---- Regression: the spellings heard on CHK-DAAF64AD ----


def _heard(pairs):
    return [{"t_seconds": float(i * 3), "speaker": speaker, "text": text} for i, (speaker, text) in enumerate(pairs)]


def test_chk_daaf64ad_dana_number_spelled_another_name_but_the_organization_with_a_dropped_letter():
    from app.voice.spelling import verify_identity

    transcript = _heard([
        ("agent", "Thank you. Could you please spell your first and last name?"),
        ("reference", "It's c h r I s. H a n"),
        ("agent", "So that's c h r I s h a n. Correct?"),
        ("reference", "e n e."),
        ("agent", "So that's c h r I s pause h a n e n e. Correct?"),
        ("reference", "Yeah."),
        ("agent", "Thank you. Could you spell the name of the organization where you work together?"),
        ("reference", "It's Mercy General, m e r c y. Space g e n e r a"),
        ("agent", "So that's m e r c y pause g e n e r a. Correct? When did you work together?"),
        ("reference", "Yes."),
    ])
    identity = verify_identity(transcript, reference_name="Dana Cole", organization="Mercy General")
    assert identity["reference_name"]["status"] == "mismatch"
    assert identity["organization"]["status"] == "confirmed"
    assert identity["organization"]["value"] == "Mercy General"


def test_chk_daaf64ad_chris_number_spelled_a_transposed_organization_that_still_matches():
    from app.voice.spelling import verify_identity

    transcript = _heard([
        ("agent", "Could you spell the name of the organization where you work together?"),
        ("reference", "It's m e r e y g e n e r e e"),
        ("agent", "So that's m e r e y g e n e r e e. Correct?"),
        ("reference", "No. I'll repeat myself. It's m e r c y space g e n r a l."),
        ("agent", "So that's m e r c y space g e n r a l. Correct?"),
        ("reference", "Correct."),
    ])
    identity = verify_identity(transcript, reference_name="Chris Hale", organization="Mercy General")
    assert identity["organization"]["status"] == "confirmed"
    assert identity["organization"]["source"] == "spelled_close_to_records"
