"""Validate the YAML structure shared by detector and routing profiles."""

from typing import Any

import yaml
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

_STRING_TAG = "tag:yaml.org,2002:str"
_MERGE_TAG = "tag:yaml.org,2002:merge"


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
