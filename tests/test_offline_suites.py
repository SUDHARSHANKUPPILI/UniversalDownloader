"""Pytest wrappers for the offline verification suites in tests/."""

from unittest.mock import patch

import pytest

import verify_6_fixes
import verify_audit_fixes
import verify_naming_templates
import verify_notifications
import verify_temp_cleanup


def test_verify_6_fixes():
    assert verify_6_fixes.run_tests() is True


def test_verify_audit_fixes():
    assert verify_audit_fixes.run_tests() is True


def test_verify_naming_templates():
    def fake_analyze(_url):
        return {
            "valid": True,
            "id": "mock123",
            "title": "Mock Video",
            "uploader": "Mock Channel",
            "is_playlist": False,
        }

    with patch("services.download_service.validate_url", return_value={"safe": True}), \
         patch("services.download_service.analyze_url_impl", side_effect=fake_analyze):
        assert verify_naming_templates.run_tests() is True


def test_verify_notifications():
    assert verify_notifications.main() == 0


def test_verify_temp_cleanup():
    with pytest.raises(SystemExit) as exc:
        verify_temp_cleanup.run_tests()
    assert exc.value.code == 0
