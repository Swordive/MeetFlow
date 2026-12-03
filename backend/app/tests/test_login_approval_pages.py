from app.services.login_approval_logic import confirm_page, result_page


def test_approval_page_uses_meetflow_visual_language_and_keeps_explicit_post():
    page = confirm_page("/api/v1/auth/login/approve", "safe-token", "http://localhost:3000")

    assert "MeetFlow" in page
    assert "color-scheme: dark" in page
    assert "#ffd000" in page
    assert 'method="post"' in page
    assert 'name="token" value="safe-token"' in page
    assert "Return to MeetFlow" in page


def test_approval_page_escapes_tokens_and_action_urls():
    page = confirm_page("/approve?x='bad", "<script>alert(1)</script>", "http://localhost:3000")

    assert "<script>" not in page
    assert "&lt;script&gt;" in page
    assert "x=&#x27;bad" in page


def test_result_page_matches_dark_brand_and_escapes_messages():
    page = result_page(True, "Approved <script>nope</script>", "http://localhost:3000")

    assert "Login approved" in page
    assert "color-scheme: dark" in page
    assert "Approved &lt;script&gt;nope&lt;/script&gt;" in page
    assert "http://localhost:3000/login" in page


def test_backend_approval_orb_uses_the_same_fixed_pivot_svg_as_frontend():
    from pathlib import Path
    from xml.etree import ElementTree as ET

    from app.services.login_approval_logic import _orb_svg

    svg = _orb_svg()
    root = ET.fromstring(svg)
    assert root.attrib["viewBox"] == "-110 -110 220 220"

    ring = root.find("./g[@class='orb__ring']")
    assert ring is not None
    rotation = ring.find("./animateTransform[@class='orb__ring-rotation']")
    assert rotation is not None
    assert rotation.attrib["attributeName"] == "transform"
    assert rotation.attrib["type"] == "rotate"
    assert rotation.attrib["from"] == "0 0 0"
    assert rotation.attrib["to"] == "360 0 0"
    assert rotation.attrib["dur"] == "90s"
    assert sum(child.tag == "g" for child in ring) == 56
    bars = [bar for group in ring.findall("g") for bar in group.findall("rect")]
    assert len(bars) == 56
    assert all(bar.find("./animate[@class='orb__bar-pulse-y']") is not None for bar in bars)
    assert all(bar.find("./animate[@class='orb__bar-pulse-height']") is not None for bar in bars)
    assert all(bar.find("./animate[@class='orb__bar-pulse-y']").attrib["attributeName"] == "y" for bar in bars)
    assert all(bar.find("./animate[@class='orb__bar-pulse-height']").attrib["attributeName"] == "height" for bar in bars)
    extensions = []
    for bar in bars:
        y_values = [float(part.strip()) for part in bar.find("./animate[@class='orb__bar-pulse-y']").attrib["values"].split(";")]
        height_values = [float(part.strip()) for part in bar.find("./animate[@class='orb__bar-pulse-height']").attrib["values"].split(";")]
        assert all(abs(y + height) < 1e-3 for y, height in zip(y_values, height_values))
        extensions.append(height_values[1] - height_values[0])
    assert min(extensions) >= 1.24
    assert max(extensions) > 4.0

    orbit = root.find("./g[@class='orb__orbit']")
    assert orbit is not None
    orbit_rotation = orbit.find("./animateTransform[@class='orb__orbit-rotation']")
    assert orbit_rotation is not None
    assert orbit_rotation.attrib["from"] == "0 0 0"
    assert orbit_rotation.attrib["to"] == "-360 0 0"
    assert orbit_rotation.attrib["dur"] == "42s"
    assert orbit_rotation.attrib["begin"] == "0s"
    assert orbit_rotation.attrib["restart"] == "always"
    assert rotation.attrib["begin"] == "0s"
    assert rotation.attrib["restart"] == "always"

    project_root = Path(__file__).resolve().parents[3]
    frontend_orb = (project_root / "frontend/src/components/visual/Orb.jsx").read_text()
    frontend_motion = (project_root / "frontend/src/styles/animations.css").read_text()
    assert 'viewBox="-110 -110 220 220"' in frontend_orb
    assert "const COUNT = 56;" in frontend_orb
    assert 'from="0 0 0"' in frontend_orb
    assert 'to="-360 0 0"' in frontend_orb
    assert 'dur="90s"' in frontend_orb
    assert 'dur="42s"' in frontend_orb
    assert "Math.max(1.25, h * 0.13)" in frontend_orb
    assert "extension = max(1.25, height * 0.13)" in (project_root / "backend/app/services/login_approval_logic.py").read_text()
    assert 'attributeName="y"' in frontend_orb
    assert 'attributeName="height"' in frontend_orb
    assert 'restart="always"' in frontend_orb
    assert 'values="1 1; 1 1.055; 1 1"' not in frontend_orb
    assert 'className="orb__bar-pulse-y"' in frontend_orb
    assert 'className="orb__bar-pulse-height"' in frontend_orb
    assert "transform-box: view-box" not in frontend_motion
    assert "orb__ring-rotation { display: none; }" not in frontend_motion
    assert ".orb__orbit { transform:" not in frontend_motion


def test_approval_orb_css_does_not_apply_a_second_rotation_or_pivot():
    page = confirm_page("/approve", "safe-token", "http://localhost:3000")
    assert "transform-box:view-box" not in page
    assert "transform-origin:50% 50%" not in page
    assert ".orb__ring-rotation { display:none; }" not in page
    assert "orb__orbit-rotation" in page
    assert "orb__bar-pulse-y" in page
    assert "orb__bar-pulse-height" in page
    assert "width:100%; max-width:none" in page


def test_meeting_list_read_exposes_recording_availability():
    from app.schemas.meeting import MeetingListRead

    fields = MeetingListRead.model_fields
    assert "has_audio" in fields
    assert fields["has_audio"].default is False


def test_room_auto_processing_marks_enqueue_failure_as_failed():
    from pathlib import Path

    project_root = Path(__file__).resolve().parents[3]
    source = (project_root / "backend/app/services/room_service.py").read_text()
    assert "could not enqueue auto-processing for room meeting" in source
    assert "The room recording was saved, but the AI processing queue did not accept the job." in source
    assert "status=ProcessingStatus.FAILED" in source
