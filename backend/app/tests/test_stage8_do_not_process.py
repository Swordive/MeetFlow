from types import SimpleNamespace

import pytest

from app.services.errors import ServiceError
from app.services.processing_guard import ensure_processing_allowed


def test_allowed_meetings_pass_silently():
    ensure_processing_allowed(SimpleNamespace(do_not_process=False, do_not_process_reason=None), "processing")
    ensure_processing_allowed(SimpleNamespace(), "processing")  # an object without the field is treated as allowed


def test_blocked_meeting_is_a_409_that_names_the_action_the_fix_and_the_reason():
    meeting = SimpleNamespace(do_not_process=True, do_not_process_reason="Board discussion, confidential")
    with pytest.raises(ServiceError) as exc:
        ensure_processing_allowed(meeting, "uploading audio")
    assert exc.value.status_code == 409
    text = exc.value.detail
    assert "uploading audio is not allowed" in text and "PUT /meetings/{id}/do-not-process" in text and "Board discussion" in text


def test_reason_is_optional():
    with pytest.raises(ServiceError) as exc:
        ensure_processing_allowed(SimpleNamespace(do_not_process=True, do_not_process_reason=None), "recording")
    assert "Reason:" not in exc.value.detail
