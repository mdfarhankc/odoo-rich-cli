"""The .orc.toml schema. Import it lazily: Pydantic adds about 120 ms, which --help can skip."""

from pathlib import Path
from typing import Annotated, Any

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    ValidationInfo,
)

DEFAULT_DOCKER_COMMAND = ("/entrypoint.sh", "odoo")


def _from_settings_file(value: Any, info: ValidationInfo) -> Any:
    """Paths are relative to the .orc.toml that contains them."""
    if isinstance(value, str) and value.strip() and info.context:
        return (info.context["base"] / value).resolve()
    if isinstance(value, Path):
        return value
    raise ValueError("must be a non-empty path")


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
FilePath = Annotated[Path, BeforeValidator(_from_settings_file)]
CommandName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_][A-Za-z0-9_-]*$")]


class _Table(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DockerSettings(_Table):
    service: Text
    compose_files: tuple[FilePath, ...] = ()
    # The official image's entrypoint adds the DB connection arguments; exec bypasses it.
    command: Annotated[tuple[Text, ...], Field(min_length=1)] = DEFAULT_DOCKER_COMMAND
    config: Text | None = None


class Settings(_Table):
    config: FilePath | None = None
    database: Text | None = None
    odoo_bin: FilePath | None = None
    python: FilePath | None = None
    custom_addons: tuple[FilePath, ...] = ()
    docker: DockerSettings | None = None
    commands: dict[CommandName, Text] = Field(default_factory=dict)


_MESSAGES = {
    "missing": "is required",
    "string_type": "must be text in quotes",
    "string_too_short": "must not be empty",
    "string_pattern_mismatch": "may only use letters, digits, '-' and '_'",
    "tuple_type": "must be a list",
    "too_short": "must not be empty",
    "dict_type": "must be a table",
    "model_type": "must be a table",
}


def describe_errors(error: ValidationError) -> str:
    """Every problem in the file, one per line, in TOML terms."""
    lines = []
    for item in error.errors():
        name = ".".join(str(part) for part in item["loc"] if part != "[key]")
        if item["type"] == "extra_forbidden":
            model = DockerSettings if len(item["loc"]) > 1 else Settings
            text = f"unknown key (allowed: {', '.join(model.model_fields)})"
        elif item["type"] == "value_error":
            text = str(item["ctx"]["error"])
        else:
            text = _MESSAGES.get(item["type"], item["msg"])
        lines.append(f"  {name}: {text}")
    return "\n".join(lines)
