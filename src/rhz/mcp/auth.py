"""OAuth credential storage for Robinhood MCP."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from rhz.config import credentials_path


@dataclass
class OAuthCredentials:
    access_token: str
    refresh_token: str | None = None
    token_type: str = "Bearer"
    expires_at: str | None = None
    scope: str | None = None

    @property
    def is_expired(self) -> bool:
        if not self.expires_at:
            return False
        try:
            expiry = datetime.fromisoformat(self.expires_at.replace("Z", "+00:00"))
            return datetime.now(UTC) >= expiry
        except ValueError:
            return False

    def auth_header(self) -> dict[str, str]:
        return {"Authorization": f"{self.token_type} {self.access_token}"}


def save_credentials(creds: OAuthCredentials, path: Path | None = None) -> Path:
    target = path or credentials_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(asdict(creds), indent=2))
    os.chmod(target, 0o600)
    return target


def load_credentials(path: Path | None = None) -> OAuthCredentials | None:
    target = path or credentials_path()
    if not target.exists():
        return None
    data = json.loads(target.read_text())
    return OAuthCredentials(**data)


def credentials_exist() -> bool:
    creds = load_credentials()
    return creds is not None and bool(creds.access_token) and not creds.is_expired
