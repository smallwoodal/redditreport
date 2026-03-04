from core.report import build_report_html


def test_build_report_html_strips_script_tags() -> None:
    html = build_report_html("# Test\n\n<script>alert('x')</script>\n\nsafe")
    assert "<script" not in html.lower()


def test_build_report_html_strips_javascript_links() -> None:
    html = build_report_html("[x](javascript:alert(1))")
    assert "javascript:alert" not in html.lower()
