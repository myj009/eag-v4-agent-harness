from pathlib import Path

import pytest
from google.genai import types

from agent_app.agent import Agent
from agent_app.store import Message
from agent_app.tools import ToolError, ToolRegistry
from agent_app.workspace import MAX_FILE_BYTES, Workspace


def test_find_returns_relative_paths_and_empty_results(tmp_path):
    plan = tmp_path / "trips" / "chicago.md"
    plan.parent.mkdir()
    plan.write_text("Three adults.", encoding="utf-8")
    workspace = Workspace(tmp_path)
    assert workspace.find(pattern="*chicago*") == {"paths": ["trips/chicago.md"], "truncated": False}
    assert workspace.find(pattern="trips/*.md")["paths"] == ["trips/chicago.md"]
    assert workspace.find(pattern="missing*")["paths"] == []
    assert workspace.read(path="trips/chicago.md")["content"] == "Three adults."


def test_excludes_credentials_and_symlinks(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "travel.md").write_text("outside", encoding="utf-8")
    (root / "api-keys.json").write_text("secret", encoding="utf-8")
    (root / ".env").write_text("secret", encoding="utf-8")
    (root / "linked.md").symlink_to(outside / "travel.md")
    (root / "linked-dir").symlink_to(outside, target_is_directory=True)
    workspace = Workspace(root)
    assert workspace.find(pattern="*")["paths"] == []
    for name, code in [
        ("../outside/travel.md", "invalid_path"),
        (str(outside / "travel.md"), "invalid_path"),
        ("linked.md", "file_unavailable"),
        ("linked-dir/travel.md", "file_unavailable"),
        ("api-keys.json", "file_excluded"),
        (".env", "file_excluded"),
    ]:
        with pytest.raises(ToolError) as error:
            workspace.read(path=name)
        assert error.value.code == code


def test_unsupported_and_oversized_files(tmp_path):
    (tmp_path / "large.txt").write_bytes(b"x" * (MAX_FILE_BYTES + 1))
    (tmp_path / "binary.txt").write_bytes(b"\xff")
    (tmp_path / "photo.png").touch()
    workspace = Workspace(tmp_path)
    for name, code in [
        ("large.txt", "file_too_large"),
        ("binary.txt", "unsupported_file"),
        ("photo.png", "unsupported_file"),
    ]:
        with pytest.raises(ToolError) as error:
            workspace.read(path=name)
        assert error.value.code == code


class WorkspaceFixture:
    def generate(self, contents, declarations):
        if len(contents) == 1:
            assert {tool.name for tool in declarations} >= {"find_files", "read_file"}
            return self._call("find_files", {"pattern": "*chicago*"})
        result = contents[-1].parts[0].function_response.response
        if "paths" in result:
            return self._call("read_file", {"path": result["paths"][0]})
        assert result["content"] == "Three adults."
        return types.Content(role="model", parts=[types.Part.from_text(text="Three adults are traveling.")])

    def _call(self, name, args):
        call = types.FunctionCall(name=name, args=args)
        return types.Content(role="model", parts=[types.Part(function_call=call)])


def test_agent_passes_the_found_path_to_read(tmp_path):
    Path(tmp_path, "chicago.md").write_text("Three adults.", encoding="utf-8")
    events = []
    agent = Agent(WorkspaceFixture(), ToolRegistry(Workspace(tmp_path).tools()))
    assert agent.run([Message("user", "Find the Chicago trip and tell me how many travelers.")], events.append) == (
        "Three adults are traveling."
    )
    assert [event.details["name"] for event in events if event.kind == "tool_result"] == ["find_files", "read_file"]
