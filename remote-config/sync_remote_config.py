#!/usr/bin/env python3
"""Replace a local JSON template with the current Firebase Remote Config."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

from google.oauth2 import service_account

import google.auth.transport.requests

import publish_remote_config as publisher
from _remote_config_environment import choose_environment


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from helper._interactive_input import confirm_input


def confirm_update(config_path: Path):
    if not sys.stdin.isatty():
        raise publisher.ConfigError("Updating requires an interactive terminal confirmation (Enter or Esc).")
    return confirm_input(f"Update {config_path.name}?")



def main() -> int:
    try:
        environment, config_path, service_account_path = choose_environment()
        print(f"Selected {environment}.")
        try:
            document = publisher.load_json_template(config_path)
        except publisher.ConfigError:
            document = None
        credentials = service_account.Credentials.from_service_account_file(
            service_account_path, scopes=publisher.SCOPES
        )
        project_id = credentials.project_id
        if not project_id:
            raise publisher.ConfigError("Service account does not contain a project ID.")
        session = google.auth.transport.requests.AuthorizedSession(credentials)
        template, _ = publisher.get_template(session, project_id)
        print("Fetched the current Firebase Remote Config template.")
        if document is None:
            print("Local JSON is invalid; it will be replaced by the Firebase template.")
        else:
            publisher.display_template_changes(document, template)

        if not confirm_update(config_path):
            print("No local file was changed.")
            return 0
        content = json.dumps(template, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=config_path.parent, delete=False) as output:
            temporary_path = Path(output.name)
            try:
                output.write(content)
            except Exception:
                temporary_path.unlink(missing_ok=True)
                raise
        try:
            os.replace(temporary_path, config_path)
        except OSError:
            temporary_path.unlink(missing_ok=True)
            raise
        print(f"Updated {config_path}.")
        return 0
    except (publisher.ConfigError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
