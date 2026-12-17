from base64 import urlsafe_b64encode
from os import urandom
from uuid import uuid4

import pytest
from mcp.shared.auth import OAuthToken
from pydantic import SecretStr

from app.connectors.store import TokenCipher


def test_connector_token_cipher_binds_ciphertext_to_editor_and_connection():
    key = SecretStr(urlsafe_b64encode(urandom(32)).decode())
    cipher = TokenCipher(key)
    editor, connection = uuid4(), uuid4()
    tokens = OAuthToken(access_token="fixture-access", refresh_token="fixture-refresh")

    encrypted = cipher.seal(tokens, editor_id=editor, connection_id=connection)
    assert b"fixture-access" not in encrypted
    assert b"fixture-refresh" not in encrypted
    assert encrypted != cipher.seal(tokens, editor_id=editor, connection_id=connection)
    assert TokenCipher(key).open(encrypted, editor_id=editor, connection_id=connection) == tokens

    for other_editor, other_connection in [
        (uuid4(), connection),
        (editor, uuid4()),
        (None, connection),
    ]:
        with pytest.raises(ValueError, match="could not be decrypted"):
            cipher.open(encrypted, editor_id=other_editor, connection_id=other_connection)
    tampered = encrypted[:-1] + bytes([encrypted[-1] ^ 1])
    with pytest.raises(ValueError, match="could not be decrypted"):
        cipher.open(tampered, editor_id=editor, connection_id=connection)


def test_invalid_connector_token_key_does_not_appear_in_error():
    invalid = "fixture-invalid-key!"
    with pytest.raises(ValueError, match="32-byte key") as error:
        TokenCipher(SecretStr(invalid))
    assert invalid not in str(error.value)
