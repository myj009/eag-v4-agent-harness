from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from google.genai import types
from pydantic import BaseModel, ConfigDict, ValidationError


class ToolArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ToolError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code

    def as_result(self) -> dict:
        return {"error": {"code": self.code, "message": str(self)}}


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    arguments: type[ToolArguments]
    handler: Callable[..., dict[str, Any]]

    def declaration(self) -> types.FunctionDeclaration:
        schema = self.arguments.model_json_schema()
        schema.pop("title", None)
        return types.FunctionDeclaration(
            name=self.name,
            description=self.description,
            parameters_json_schema=schema,
        )


class ToolRegistry:
    def __init__(self, tools: Iterable[Tool]):
        self.tools = {tool.name: tool for tool in tools}

    def declarations(self) -> list[types.FunctionDeclaration]:
        return [tool.declaration() for tool in self.tools.values()]

    def validate(self, name: str, arguments: dict) -> tuple[Tool, dict]:
        tool = self.tools.get(name)
        if tool is None:
            raise ToolError("unknown_tool", "Choose one of the registered tools.")
        try:
            validated = tool.arguments.model_validate(arguments, strict=True)
        except ValidationError as exc:
            problems = [
                f"{'.'.join(map(str, error['loc'])) or 'arguments'}: {error['msg']}"
                for error in exc.errors(include_input=False, include_context=False, include_url=False)
            ]
            raise ToolError("invalid_arguments", "; ".join(problems)) from None
        return tool, validated.model_dump()
