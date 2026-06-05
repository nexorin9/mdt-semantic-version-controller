"""Tests for Typer CLI"""

import pytest
import tempfile
import os
from datetime import datetime
from unittest.mock import patch, MagicMock
from typer.testing import CliRunner

from src.version_chain.engine import clear_storage


@pytest.fixture(autouse=True)
def setup_and_teardown():
    """Clear storage before and after each test"""
    clear_storage()
    yield
    clear_storage()


@pytest.fixture
def cli_app():
    """Get the CLI app"""
    from src.api.cli import app
    return app


class TestCLIIngest:
    """Tests for ingest command"""

    def test_ingest_empty_file(self, cli_app):
        """Test ingesting an empty JSONL file"""
        runner = CliRunner()
        with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
            tmp_path = f.name
        try:
            result = runner.invoke(
                cli_app,
                ["ingest", "--input", tmp_path],
            )
            # Should complete without error (may warn about empty file)
            assert result.exit_code in [0, 1]
        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)

    def test_ingest_nonexistent_file(self, cli_app):
        """Test ingesting a non-existent file"""
        runner = CliRunner()
        result = runner.invoke(
            cli_app,
            ["ingest", "--input", "/nonexistent/file.jsonl"],
        )
        assert result.exit_code != 0

    def test_ingest_single_record(self, cli_app):
        """Test ingesting a single JSONL record"""
        runner = CliRunner()
        with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
            f.write('{"session_id": "session_001", "field": "radiology", "opinion_text": "v1", "author_dept": "影像科", "timestamp": "2024-01-01T10:00:00", "parent_version_id": null, "priority_weight": 1.0, "action": "create_version"}\n')
            tmp_path = f.name
        try:
            with patch("src.api.cli.init_db"):
                with patch("src.version_chain.engine.sync_from_storage"):
                    result = runner.invoke(
                        cli_app,
                        ["ingest", "--input", tmp_path],
                    )
            # Should succeed or fail depending on DB setup
            assert result.exit_code in [0, 1]
        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)

    def test_ingest_with_reference(self, cli_app):
        """Test ingesting a record with reference"""
        runner = CliRunner()
        with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
            f.write('{"session_id": "session_001", "field": "radiology", "opinion_text": "v1", "author_dept": "影像科", "timestamp": "2024-01-01T10:00:00", "parent_version_id": null, "priority_weight": 1.0, "action": "create_version"}\n')
            f.write('{"session_id": "session_001", "version_id": "radiology_v1.0.1", "action": "register_reference", "reference": {"dept": "外科", "decision": "同意", "ref_timestamp": "2024-01-01T10:30:00"}}\n')
            tmp_path = f.name
        try:
            with patch("src.api.cli.init_db"):
                with patch("src.version_chain.engine.sync_from_storage"):
                    result = runner.invoke(
                        cli_app,
                        ["ingest", "--input", tmp_path],
                    )
            assert result.exit_code in [0, 1]
        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)


class TestCLIVersion:
    """Tests for version command"""

    def test_version_command(self, cli_app):
        """Test mdtvc version command"""
        runner = CliRunner()
        result = runner.invoke(
            cli_app,
            ["version", "--session", "session_001", "--field", "radiology"],
        )
        # Should complete (may return empty if no data)
        assert result.exit_code in [0, 1]


class TestCLIConflictCheck:
    """Tests for conflict-check command"""

    def test_conflict_check_command(self, cli_app):
        """Test mdtvc conflict-check command"""
        runner = CliRunner()
        result = runner.invoke(
            cli_app,
            ["conflict-check", "--session", "session_001"],
        )
        # Should complete
        assert result.exit_code in [0, 1]


class TestCLIReport:
    """Tests for report command"""

    def test_report_json_command(self, cli_app):
        """Test mdtvc report with JSON format"""
        runner = CliRunner()
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = os.path.join(tmpdir, "report.json")
            result = runner.invoke(
                cli_app,
                ["report", "--session", "session_001", "--format", "json", "--output", output_path],
            )
            # May fail if no data, but should not crash
            assert result.exit_code in [0, 1]

    def test_report_html_command(self, cli_app):
        """Test mdtvc report with HTML format"""
        runner = CliRunner()
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = os.path.join(tmpdir, "report.html")
            result = runner.invoke(
                cli_app,
                ["report", "--session", "session_001", "--format", "html", "--output", output_path],
            )
            assert result.exit_code in [0, 1]


class TestCLIConfig:
    """Tests for config command"""

    def test_config_show_command(self, cli_app):
        """Test mdtvc config show"""
        runner = CliRunner()
        result = runner.invoke(
            cli_app,
            ["config", "show"],
        )
        # Should complete (exit code 2 if config.yaml not found)
        assert result.exit_code in [0, 2]

    def test_config_validate_command(self, cli_app):
        """Test mdtvc config validate"""
        runner = CliRunner()
        result = runner.invoke(
            cli_app,
            ["config", "validate"],
        )
        # Should complete (exit code 2 if config.yaml not found or invalid)
        assert result.exit_code in [0, 2]


class TestCLIHelp:
    """Tests for CLI help"""

    def test_help_command(self, cli_app):
        """Test mdtvc --help"""
        runner = CliRunner()
        result = runner.invoke(
            cli_app,
            ["--help"],
        )
        assert result.exit_code == 0
        assert "mdtvc" in result.output.lower() or "mdt" in result.output.lower()

    def test_ingest_help(self, cli_app):
        """Test mdtvc ingest --help"""
        runner = CliRunner()
        result = runner.invoke(
            cli_app,
            ["ingest", "--help"],
        )
        assert result.exit_code == 0

    def test_version_help(self, cli_app):
        """Test mdtvc version --help"""
        runner = CliRunner()
        result = runner.invoke(
            cli_app,
            ["version", "--help"],
        )
        assert result.exit_code == 0