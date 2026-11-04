"""The only place secrets are read: the operating system keychain.

Windows Credential Manager, macOS Keychain or the Secret Service on Linux, through ``keyring``.
Secrets never go in config files, the repository, logs, reports or prompts. Values are never
printed: ``describe()`` reports only whether a name is set.

Names in use:
    alpaca.paper.key_id, alpaca.paper.secret_key        (Alpaca paper trading; used by the cloud run)
    webull.sandbox.app_key, webull.sandbox.app_secret   (Webull OpenAPI test environment; US accounts only)

Set one locally with:  invest-agent-paper secrets set alpaca.paper.key_id   (you are prompted; input hidden)

In the cloud (GitHub Actions) there is no OS keychain. There, and only there, a secret may come from an
environment variable that the workflow fills from GitHub's encrypted secrets: IA_ + the name in upper
case with dots as underscores, e.g. IA_ALPACA_PAPER_KEY_ID. It is used only when GITHUB_ACTIONS=true.
"""

from __future__ import annotations

import os

SERVICE = "invest-agent"
KNOWN = ("alpaca.paper.key_id", "alpaca.paper.secret_key", "webull.sandbox.app_key", "webull.sandbox.app_secret")


def env_name(name: str) -> str:
    return "IA_" + name.upper().replace(".", "_")


def _from_ci_env(name: str) -> str | None:
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return None
    return os.environ.get(env_name(name)) or None


class SecretMissing(LookupError):
    pass


def _kr():
    try:
        import keyring
    except ImportError as e:  # pragma: no cover - depends on the install
        raise SecretMissing("the OS keychain library is not installed: pip install -e '.[secrets]'") from e
    return keyring


def get(name: str) -> str:
    v = _from_ci_env(name)
    if v:
        return v
    if os.environ.get("GITHUB_ACTIONS") == "true":
        raise SecretMissing(f"GitHub secret {env_name(name)} is not set (repository Settings → Secrets → Actions)")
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
        if _from_ci_env(n):
            out[n] = True
            continue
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
