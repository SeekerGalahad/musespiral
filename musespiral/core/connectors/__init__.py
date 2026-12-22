"""musespiral Source Connector SPI v1 纯领域契约包（L1，零 I/O）。"""
from .spec import (
    FORBIDDEN_SECRET_KEYS,
    Capability,
    ConnectorContext,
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
    "FORBIDDEN_SECRET_KEYS",
    "Capability",
    "ConnectorContext",
    "ConnectorSpec",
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
