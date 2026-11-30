"""Unit tests for security utilities."""

import os
import pytest
from datetime import timedelta
from unittest.mock import patch

from app.core.security import hash_password, verify_password, generate_csrf_token, generate_session_token, refresh_session_token


class TestPasswordHashing:
    def test_hash_and_verify(self):
        password = "MySecurePass123!"
        hashed = hash_password(password)
        assert len(hashed) > 50
        assert verify_password(password, hashed)
        assert not verify_password("wrong_password", hashed)

    def test_different_hashes_for_same_password(self):
        password = "SamePassword123!"
        hash1 = hash_password(password)
        hash2 = hash_password(password)
        assert hash1 != hash2
        assert verify_password(password, hash1)
        assert verify_password(password, hash2)


class TestCSRFTokenGeneration:
    def test_generate_csrf_token(self):
        token = generate_csrf_token()
        assert isinstance(token, str)
        assert len(token) > 32

    def test_unique_tokens(self):
        t1 = generate_csrf_token()
        t2 = generate_csrf_token()
        assert t1 != t2


class TestSessionTokenGeneration:
    def test_generate_session_token(self):
        token = generate_session_token()
        assert isinstance(token, str)
        assert len(token) == 128

    def test_refresh_session_tokens(self):
        st, ct = refresh_session_token()
        assert len(st) == 128
        assert len(ct) > 32


class TestJWT:
    @pytest.fixture(autouse=True)
    def _setup_env(self):
        os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://x:x@localhost/x")
        os.environ.setdefault("SECRET_KEY", "test-secret-key-at-least-32-characters-long-for-testing-purposes")

    def test_create_and_decode_access_token(self):
        from functools import lru_cache as _lc
        from app.core.config import get_settings
        get_settings.cache_clear()
        from app.core.security import create_access_token, decode_access_token
        data = {"sub": "user-id-123", "role": "patient"}
        token = create_access_token(data)
        decoded = decode_access_token(token)
        assert decoded is not None
        assert decoded["sub"] == "user-id-123"
        assert decoded["role"] == "patient"

    def test_decode_invalid_token(self):
        from app.core.config import get_settings
        get_settings.cache_clear()
        from app.core.security import decode_access_token
        result = decode_access_token("invalid.token.here")
        assert result is None

    def test_expired_token(self):
        from app.core.config import get_settings
        get_settings.cache_clear()
        from app.core.security import create_access_token, decode_access_token
        data = {"sub": "user-123"}
        token = create_access_token(data, expires_delta=timedelta(seconds=-1))
        result = decode_access_token(token)
        assert result is None
