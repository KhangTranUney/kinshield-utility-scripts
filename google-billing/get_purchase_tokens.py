#!/usr/bin/env python3
"""Fetch Google Play subscriptions for comma-separated purchase tokens.

Example: python google-billing/get_purchase_tokens.py 'token1, token2'
"""

import argparse
import json
import sys
from urllib.parse import quote

import requests

from get_google_product_list import (
    BASE_URL,
    TIMEOUT_SECONDS,
    CatalogCancelled,
    CatalogError,
    authenticate,
    response_json,
    select_target,
)
from helper._interactive_input import InputCancelled, read_input


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tokens", nargs="?", help="Purchase tokens separated by commas")
    args = parser.parse_args()

    try:
        target = select_target()
        raw_tokens = args.tokens if args.tokens is not None else read_input("Purchase tokens (comma-separated): ")
        tokens = [token.strip() for token in raw_tokens.split(",")]
        if not tokens or any(not token for token in tokens):
            raise CatalogError("Provide one or more non-empty purchase tokens separated by commas.")
        headers, _ = authenticate(target.credential_file)
    except (CatalogCancelled, InputCancelled):
        print("Cancelled.", file=sys.stderr)
        return 0
    except (CatalogError, EOFError) as exc:
        print(f"Failed: {exc}", file=sys.stderr)
        return 1

    results = []
    failed = False
    with requests.Session() as session:
        for index, token in enumerate(tokens, start=1):
            url = (f"{BASE_URL}/applications/{quote(target.package_name, safe='')}"
                   f"/purchases/subscriptionsv2/tokens/{quote(token, safe='')}")
            try:
                response = session.get(url, headers=headers, timeout=TIMEOUT_SECONDS)
                payload = response_json(response)
                results.append({"index": index, "status": response.status_code, "result": payload})
                failed |= not response.ok
            except requests.RequestException:
                # Do not print exception details: requests may include the token in the URL.
                results.append({"index": index, "error": "Request failed."})
                failed = True

    print(json.dumps({"packageName": target.package_name, "results": results}, indent=2, ensure_ascii=False))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
