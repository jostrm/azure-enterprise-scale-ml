"""An explicitly approved, isolated Azure CLI context for subscription RBAC reads."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
from urllib.parse import urlsplit
from uuid import UUID

from .azure import ARM, AzureSession


class SubscriptionAuditSession(AzureSession):
    """Never signs in, changes the active account, or supplies tokens for project operations."""

    def __init__(self, subscription_id: str, tenant_id: str, azure_config_dir: Path, principal_id: str):
        super().__init__(str(UUID(subscription_id)), str(UUID(tenant_id)))
        self.principal_id = str(UUID(principal_id))
        self.azure_config_dir = Path(azure_config_dir).resolve()
        if not self.azure_config_dir.is_dir():
            raise ValueError("The approved subscription-audit Azure CLI cache directory must already exist.")
        normal_cache = Path(os.environ.get("AZURE_CONFIG_DIR") or Path.home() / ".azure").resolve()
        if self.azure_config_dir == normal_cache:
            raise ValueError("Subscription audit requires a separate Azure CLI cache, not the deployment context.")

    @classmethod
    def from_config(cls, path: Path, target) -> "SubscriptionAuditSession":
        path = Path(path).resolve()
        config = json.loads(path.read_text(encoding="utf-8-sig"))
        keys = {"subscription_id", "tenant_id", "principal_id", "azure_config_dir"}
        if not isinstance(config, dict) or set(config) != keys:
            raise ValueError("Audit config requires only subscription_id, tenant_id, principal_id and azure_config_dir.")
        session = cls(config["subscription_id"], config["tenant_id"],
                      path.parent / config["azure_config_dir"], config["principal_id"])
        if (session.subscription_id != str(target.subscription_id).lower()
                or session.tenant_id != str(target.tenant_id).lower()):
            raise ValueError("Approved subscription-audit context belongs to another subscription or tenant.")
        return session

    def token(self, audience: str) -> str:
        if audience != ARM:
            raise ValueError("The subscription auditor can authenticate only to ARM.")
        cached = self._tokens.get(audience)
        if cached and cached[0] > time.time() + 120:
            return cached[1]
        executable = shutil.which("az")
        if not executable:
            raise RuntimeError("Azure CLI is required for the approved subscription-audit context.")
        result = subprocess.run(
            [executable, "account", "get-access-token", "--subscription", self.subscription_id,
             "--resource", ARM, "--output", "json", "--only-show-errors"],
            env={**os.environ, "AZURE_CONFIG_DIR": str(self.azure_config_dir)},
            capture_output=True, text=True, check=False, timeout=90,
        )
        if result.returncode:
            raise RuntimeError("Subscription-audit authentication failed. Sign in as the approved auditor "
                               "in its isolated Azure CLI cache; deployment credentials will not be used.")
        try:
            document = json.loads(result.stdout)
            token = document["accessToken"]
            payload = token.split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
            expires = min(float(document["expires_on"]), float(claims["exp"]))
            valid = (
                str(document["tenant"]).lower() == self.tenant_id
                and str(document["subscription"]).lower() == self.subscription_id
                and str(claims["tid"]).lower() == self.tenant_id
                and str(claims["oid"]).lower() == self.principal_id
                and claims["aud"] in {ARM, ARM + "/", "https://management.core.windows.net/"}
                and expires > time.time() + 120
            )
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            raise RuntimeError("Cannot verify the subscription-audit token identity.") from exc
        # These claims bind the locally acquired credential to approval; ARM validates the token signature.
        if not valid:
            raise RuntimeError("Subscription-audit token has the wrong tenant, subscription, auditor or audience, or is expired.")
        self._tokens[audience] = (expires, token)
        return token

    def request(self, method: str, url: str, body: dict | None = None, *, audience: str = ARM,
                headers: dict[str, str] | None = None) -> dict:
        parsed = urlsplit(url)
        path = f"/subscriptions/{self.subscription_id}/providers/Microsoft.Authorization/roleAssignments"
        if (method != "GET" or body is not None or headers or audience != ARM
                or parsed.scheme != "https" or parsed.netloc != "management.azure.com"
                or parsed.path.casefold() != path.casefold() or parsed.fragment or "\\" in url):
            raise ValueError("The approved auditor is restricted to this subscription's role-assignment collection reads.")
        return super().request(method, url, audience=audience)
