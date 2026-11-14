import uuid

from app.models.enums import ProcessingStatus as S
from app.services.analysis_stages import task_key
from app.services.pipeline_service import AUDIO_STAGES, PROGRESS, STAGE_ORDER


def test_stage_order_runs_extraction_before_minutes():
    assert STAGE_ORDER == [S.TRANSCRIBING, S.DIARIZING, S.ANALYZING, S.EXTRACTING_TASKS, S.GENERATING_MOM]
    assert AUDIO_STAGES == {S.TRANSCRIBING, S.DIARIZING}


def test_progress_increases_along_the_pipeline():
    values = [PROGRESS[s] for s in STAGE_ORDER]
    assert values == sorted(values) and len(set(values)) == len(values) and PROGRESS[S.COMPLETED] == 100


def test_task_key_is_stable_and_ignores_wording_noise():
    m = uuid.uuid4()
    assert task_key(m, "Confirm hardware delivery!", "rahul") == task_key(m, "  confirm   hardware delivery ", "rahul")
    assert task_key(m, "Confirm hardware delivery", "rahul") != task_key(m, "Confirm hardware delivery", "priya")
    assert task_key(m, "Confirm hardware delivery", "rahul") != task_key(uuid.uuid4(), "Confirm hardware delivery", "rahul")
