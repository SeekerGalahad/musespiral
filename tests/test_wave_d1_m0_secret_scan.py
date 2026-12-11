"""D1-M0：密钥与敏感路径阻断。命中预览不得含明文。"""

from musespiral.core.backup.secret_scan import (
    is_forbidden_path,
    render_backup_gitignore,
    scan_text_for_secrets,
)


def test_forbidden_paths_block_secrets_and_media():
    assert is_forbidden_path("ai.json")
    assert is_forbidden_path("notes/credentials-prod.json")
    assert is_forbidden_path(".env")
    assert is_forbidden_path(".env.local")
    assert is_forbidden_path(".env.example") is None
    assert is_forbidden_path("keys/id_ed25519")
    assert is_forbidden_path("Cookies/session.txt")
    assert is_forbidden_path("chapters/01.mp3")
    assert is_forbidden_path("../ai.json")
    assert is_forbidden_path("notes/chapter.md") is None


def test_scan_masks_keys_cookies_and_private_key_blocks():
    text = "\n".join([
        "token = sk-abcdefghijklmnopqrstuvwxyz",
        "Cookie: sessionid=abcdefghijklmnopqrstuvwxyz",
        "-----BEGIN PRIVATE KEY-----",
        "Authorization: Bearer abcdefghijklmnop",
    ])
    hits = scan_text_for_secrets("draft.md", text)
    rules = {hit["rule"] for hit in hits}
    assert {"openai_key", "cookie", "private_key_block", "bearer"} <= rules
    blob = " ".join(str(hit["masked_preview"]) for hit in hits)
    assert "abcdefghijklmnopqrstuvwxyz" not in blob
    assert all(str(hit["masked_preview"]).endswith("***") for hit in hits)
    assert "sk-abcdefghijklmnopqrstuvwxyz" not in render_backup_gitignore()


def test_json_credentials_and_extra_forbidden_paths():
    assert is_forbidden_path("imagehost.json")
    assert is_forbidden_path("home/token.json")
    assert is_forbidden_path("a/cookies")
    gitignore = render_backup_gitignore()
    assert "imagehost.json" in gitignore
    assert "token.json" in gitignore
    payload = '{"api_key": "my_super_secret_token_123456", "client_secret": "another_secret_value_987654"}'
    hits = scan_text_for_secrets("home/sources.json", payload)
    assert len(hits) == 2
    assert all(hit["rule"] == "credential_assignment" for hit in hits)
    assert "my_super_secret_token_123456" not in str(hits)
