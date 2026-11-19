from app.config import Settings


def test_stage6_chunk_settings_have_safe_defaults_and_are_configurable():
    defaults = Settings(_env_file=None)
    assert defaults.llm_analysis_chunk_chars == 18000
    assert defaults.llm_analysis_chunk_overlap_segments == 2

    configured = Settings(
        _env_file=None,
        llm_analysis_chunk_chars=9000,
        llm_analysis_chunk_overlap_segments=3,
    )
    assert configured.llm_analysis_chunk_chars == 9000
    assert configured.llm_analysis_chunk_overlap_segments == 3
