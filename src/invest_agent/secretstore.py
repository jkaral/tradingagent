"""The only place secrets are read: the operating system keychain.

Windows Credential Manager, macOS Keychain or the Secret Service on Linux, through ``keyring``.
Secrets never go in config files, the repository, logs, reports or prompts. Values are never
printed: ``describe()`` reports only whether a name is set.

Names in use:
    webull.sandbox.app_key, webull.sandbox.app_secret   (Webull OpenAPI test environment)

Set one with:  invest-agent-paper secrets set webull.sandbox.app_key   (you are prompted; input hidden)
"""

from __future__ import annotations

SERVICE = "invest-agent"
KNOWN = ("webull.sandbox.app_key", "webull.sandbox.app_secret")


class SecretMissing(LookupError):
    pass


def _kr():
    try:
        import keyring
    except ImportError as e:  # pragma: no cover - depends on the install
        raise SecretMissing("the OS keychain library is not installed: pip install -e '.[secrets]'") from e
    return keyring


def get(name: str) -> str:
    v = _kr().get_password(SERVICE, name)
    if not v:
        raise SecretMissing(f"secret {name!r} is not set. Run: invest-agent-paper secrets set {name}")
    return v


def set_secret(name: str, value: str) -> None:
    if name not in KNOWN:
        raise ValueError(f"unknown secret name {name!r}; expected one of {KNOWN}")
    if not value or value != value.strip():
        raise ValueError("empty value, or leading/trailing spaces (check the paste)")
    _kr().set_password(SERVICE, name, value)


def delete(name: str) -> None:
    _kr().delete_password(SERVICE, name)


def describe() -> dict[str, bool]:
    """Which known secrets are set. Never returns values."""
    out = {}
    for n in KNOWN:
        try:
            out[n] = bool(_kr().get_password(SERVICE, n))
        except Exception:
            out[n] = False
    return out


class Redactor:
    """Replaces any known secret value in text (for logs and saved raw responses)."""

    def __init__(self, values: list[str]):
        self.values = [v for v in values if v and len(v) >= 6]

    def __call__(self, text: str) -> str:
        for v in self.values:
            text = text.replace(v, "***REDACTED***")
        return text
