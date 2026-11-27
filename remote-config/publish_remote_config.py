#!/usr/bin/env python3
"""Publish a Firebase Remote Config JSON template.

The script previews and validates the merged template, then asks before publishing it.
"""

from __future__ import annotations

import json
import difflib
from copy import deepcopy
import sys
from pathlib import Path
from typing import Any

import google.auth.transport.requests
import requests
from google.oauth2 import service_account


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from helper._interactive_input import confirm_input
from _remote_config_environment import ConfigError, choose_environment


API_URL = "https://firebaseremoteconfig.googleapis.com/v1/projects/{project_id}/remoteConfig"
SCOPES = ["https://www.googleapis.com/auth/firebase.remoteconfig"]
TIMEOUT_SECONDS = 30


def load_json_template(path: Path) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"Config file does not exist: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"Config file is not valid JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise ConfigError("Firebase config JSON must be an object.")
    if not isinstance(document.get("parameters", {}), dict):
        raise ConfigError("Firebase config parameters must be an object.")
    if not isinstance(document.get("conditions", []), list):
        raise ConfigError("Firebase config conditions must be a list.")
    return document


def editable_template(template: dict[str, Any]) -> dict[str, Any]:
    # Version is output-only metadata and must not affect comparisons or PUT requests.
    result = deepcopy(template)
    result.pop("version", None)
    return result


def display_template_changes(current: dict[str, Any], desired: dict[str, Any]) -> bool:
    current = editable_template(current)
    desired = editable_template(desired)
    if current == desired:
        print("No Remote Config changes are needed.")
        return False
    print("\nProposed Firebase Remote Config template changes:")
    for section in sorted(current.keys() | desired.keys()):
        before, after = current.get(section), desired.get(section)
        if before == after:
            continue
        if section in ("parameters", "parameterGroups") and isinstance(before or {}, dict) and isinstance(after or {}, dict):
            before, after = before or {}, after or {}
            for key in sorted(before.keys() | after.keys()):
                if before.get(key) != after.get(key):
                    action = "ADD" if key not in before else "DELETE" if key not in after else "UPDATE"
                    print(f"  {action} {section}.{key}")
        else:
            print(f"  UPDATE {section}")
    before_text = json.dumps(current, ensure_ascii=False, indent=2, sort_keys=True).splitlines()
    after_text = json.dumps(desired, ensure_ascii=False, indent=2, sort_keys=True).splitlines()
    print("\n".join(difflib.unified_diff(before_text, after_text, fromfile="current", tofile="desired", lineterm="")))
    return True


def confirm_publish():
    if not sys.stdin.isatty():
        raise ConfigError("Publishing requires an interactive terminal confirmation (Enter or Esc).")
    return confirm_input("Publish these changes?")



def response_error(response: requests.Response) -> str:
    try:
        payload = response.json()
        return json.dumps(payload, indent=2)
    except ValueError:
        return response.text


def get_template(session: google.auth.transport.requests.AuthorizedSession, project_id: str) -> tuple[dict[str, Any], str]:
    # The ETag ties publishing to the fetched version to prevent overwriting concurrent changes.
    response = session.get(API_URL.format(project_id=project_id), headers={"Accept-Encoding": "gzip"}, timeout=TIMEOUT_SECONDS)
    if not response.ok:
        raise ConfigError(f"Could not fetch Firebase Remote Config ({response.status_code}):\n{response_error(response)}")
    etag = response.headers.get("ETag")
    if not etag:
        raise ConfigError("Firebase did not return an ETag; cannot safely update the template.")
    try:
        template = response.json()
    except ValueError as exc:
        raise ConfigError("Firebase returned a non-JSON Remote Config template.") from exc
    if not isinstance(template, dict):
        raise ConfigError("Firebase returned an invalid Remote Config template.")
    return template, etag


def put_template(
    session: google.auth.transport.requests.AuthorizedSession,
    project_id: str,
    template: dict[str, Any],
    etag: str,
    validate_only: bool,
) -> requests.Response:
    # validate_only checks on the server without publishing; both PUT requests use If-Match.
    return session.put(
        API_URL.format(project_id=project_id),
        params={"validate_only": "true"} if validate_only else None,
        headers={
            "Accept-Encoding": "gzip",
            "Content-Type": "application/json; charset=utf-8",
            "If-Match": etag,
        },
        json=template,
        timeout=TIMEOUT_SECONDS,
    )


def main() -> int:
    try:
        environment, config_path, service_account_path = choose_environment()
        print(f"Selected {environment}.")
        desired_template = load_json_template(config_path)
        credentials = service_account.Credentials.from_service_account_file(
            service_account_path, scopes=SCOPES
        )
        project_id = credentials.project_id
        if not project_id:
            raise ConfigError("Service account does not contain a project ID.")
        session = google.auth.transport.requests.AuthorizedSession(credentials)
        template, etag = get_template(session, project_id)
        print("Fetched the current Firebase Remote Config template.")
        merged_template = editable_template(desired_template)
        display_template_changes(template, merged_template)

        # Validate before asking for publishing confirmation.
        validation = put_template(session, project_id, merged_template, etag, validate_only=True)
        if not validation.ok:
            raise ConfigError(f"Validation failed ({validation.status_code}):\n{response_error(validation)}")
        print("\nFirebase accepted the proposed template during validation.")
        if not confirm_publish():
            print("No changes published.")
            return 0

        response = put_template(session, project_id, merged_template, etag, validate_only=False)
        if response.status_code == 409:
            raise ConfigError("Template changed while publishing. Re-run to review the latest version.")
        if not response.ok:
            raise ConfigError(f"Publish failed ({response.status_code}):\n{response_error(response)}")
        version = response.json().get("version", {}).get("versionNumber", "unknown")
        print(f"Published Remote Config version {version}.")
        return 0
    except (ConfigError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
