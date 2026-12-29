"""Validate the YAML structure shared by detector and routing profiles."""

from collections.abc import Callable
from functools import wraps
from typing import Any, ParamSpec, TypeVar

import yaml
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

from allonym.models import ConfigurationError

_STRING_TAG = "tag:yaml.org,2002:str"
_MERGE_TAG = "tag:yaml.org,2002:merge"


_P = ParamSpec("_P")
_T = TypeVar("_T")


class ConfigLoadError(ConfigurationError):
    """Internal loader failure with an independently safe public message."""

    def __init__(self, original: ConfigurationError) -> None:
        super().__init__(str(original))
        self.public_message = "Invalid configuration."
        cause = original.__cause__
        if isinstance(cause, yaml.MarkedYAMLError) and cause.problem_mark is not None:
            mark = cause.problem_mark
            self.public_message += f" Line {mark.line + 1}, column {mark.column + 1}."


def config_load_errors(func: Callable[_P, _T]) -> Callable[_P, _T]:
    """Tag only failures from the two settings loaders for public rendering."""
    @wraps(func)
    def wrapped(*args: _P.args, **kwargs: _P.kwargs) -> _T:
        try:
            return func(*args, **kwargs)
        except ConfigurationError as exc:
            raise ConfigLoadError(exc) from exc

    return wrapped


def load_config_yaml(raw: str) -> Any:
    """Validate keys and aliases before safe loading can flatten mappings."""
    root = yaml.compose(raw, Loader=yaml.SafeLoader)
    if root is not None:
        _validate_node(root, visiting=set(), visited=set())
    return yaml.safe_load(raw)


def _validate_node(node: Node, visiting: set[Node], visited: set[Node]) -> None:
    if node in visiting:
        raise yaml.YAMLError("Recursive YAML references are not supported.")
    if node in visited:
        return

    visiting.add(node)
    if isinstance(node, MappingNode):
        keys: set[str] = set()
        for key, value in node.value:
            if key.tag == _MERGE_TAG:
                raise yaml.YAMLError("YAML merge keys are not supported.")
            if not isinstance(key, ScalarNode) or key.tag != _STRING_TAG:
                raise yaml.YAMLError("YAML mapping keys must be strings.")
            if key.value in keys:
                raise yaml.YAMLError("YAML mapping keys must be unique.")
            keys.add(key.value)
            _validate_node(value, visiting, visited)
    elif isinstance(node, SequenceNode):
        for item in node.value:
            _validate_node(item, visiting, visited)

    visiting.remove(node)
    visited.add(node)
