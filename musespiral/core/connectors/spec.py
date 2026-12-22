"""Source Connector SPI v1 领域层薄转发（re-export 自 `infra/connectors/spec.py`）。"""
from __future__ import annotations

from ...infra.connectors.spec import (
    FORBIDDEN_SECRET_KEYS,
    Capability,
    ConnectorContext,
    ConnectorOrigin,
    ConnectorSpec,
    FieldKind,
    FieldSpec,
    PresetSpec,
    SecurityPolicy,
    SourceConnector,
    reject_plaintext_secrets,
    spec_to_schema_dict,
    validate_env_var_name,
    validate_relative_path,
)

__all__ = [
    "Capability",
    "ConnectorContext",
    "ConnectorOrigin",
    "ConnectorSpec",
    "FORBIDDEN_SECRET_KEYS",
    "FieldKind",
    "FieldSpec",
    "PresetSpec",
    "SecurityPolicy",
    "SourceConnector",
    "reject_plaintext_secrets",
    "spec_to_schema_dict",
    "validate_env_var_name",
    "validate_relative_path",
]
