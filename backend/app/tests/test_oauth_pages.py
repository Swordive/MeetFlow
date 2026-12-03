from app.integrations.oauth_logic import error_page


def test_error_page_escapes_the_message():
    page = error_page("<script>alert(1)</script> bad")
    assert "<script>" not in page
    assert "&lt;script&gt;" in page


def test_error_page_tells_the_admin_what_to_do():
    assert "start again" in error_page("The link expired").lower()
