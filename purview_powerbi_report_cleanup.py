#!/usr/bin/env python3
import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from typing import Dict, Generator, List, Optional, Tuple

import requests
from dotenv import load_dotenv
from azure.identity import (
    DefaultAzureCredential,
    ClientSecretCredential,
    get_bearer_token_provider,
)

# -----------------------------
# Small logging helpers
# -----------------------------
def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def info(msg: str) -> None:
    print(f"[{_stamp()}] [INFO] {msg}")

def step(msg: str) -> None:
    print(f"[{_stamp()}] [STEP] {msg}")

def warn(msg: str) -> None:
    print(f"[{_stamp()}] [WARN] {msg}")

def error(msg: str) -> None:
    print(f"[{_stamp()}] [ERROR] {msg}")

# -----------------------------
# Environment & Auth
# -----------------------------
load_dotenv()

AZURE_TENANT_ID = os.getenv("AZURE_TENANT_ID")
AZURE_CLIENT_ID = os.getenv("AZURE_CLIENT_ID")
AZURE_CLIENT_SECRET = os.getenv("AZURE_CLIENT_SECRET")
PURVIEW_ACCOUNT_NAME = os.getenv("PURVIEW_ACCOUNT_NAME")

PURVIEW_SCOPE = "https://purview.azure.net/.default"
FABRIC_SCOPE = "https://api.fabric.microsoft.com/.default"

def _build_credential():
    """
    Prefer DefaultAzureCredential (supports az login, managed identity, env, etc).
    Fallback to ClientSecretCredential if env vars are present.
    """
    return (
        DefaultAzureCredential(exclude_shared_token_cache_credential=True),
        ClientSecretCredential(
            tenant_id=AZURE_TENANT_ID,
            client_id=AZURE_CLIENT_ID,
            client_secret=AZURE_CLIENT_SECRET,
        )
        if AZURE_TENANT_ID and AZURE_CLIENT_ID and AZURE_CLIENT_SECRET
        else None,
    )

def _get_token(scope: str, primary, fallback) -> str:
    try:
        provider = get_bearer_token_provider(primary, scope)
        return provider()
    except Exception:
        if fallback:
            try:
                provider = get_bearer_token_provider(fallback, scope)
                return provider()
            except Exception:
                pass
    # last resort - direct AAD call if we have secrets
    if AZURE_TENANT_ID and AZURE_CLIENT_ID and AZURE_CLIENT_SECRET:
        return _client_credentials_token(AZURE_TENANT_ID, AZURE_CLIENT_ID, AZURE_CLIENT_SECRET, scope)
    raise RuntimeError("Unable to acquire access token for scope: " + scope)

def _client_credentials_token(tenant_id: str, client_id: str, client_secret: str, scope: str) -> str:
    url = f"https://login.microsoftonline.com/{tenant_id}/oauth2/token"
    payload = {
        "client_id": client_id,
        "client_secret": client_secret,
        "scope": scope,
        "grant_type": "client_credentials",
        "resource": scope.split("/.default")[0] if scope.endswith("/.default") else scope,
    }
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    resp = requests.post(url, data=payload, headers=headers, timeout=30)
    resp.raise_for_status()
    tok = resp.json().get("access_token")
    if not tok:
        raise RuntimeError("Token response missing access_token")
    return tok

# -----------------------------
# Purview & Fabric helpers
# -----------------------------
SEARCH_API = "https://{acct}.purview.azure.com/datamap/api/search/query?api-version=2023-09-01"
DELETE_BY_QN_API = (
    "https://{acct}.purview.azure.com/datamap/api/atlas/v2/entity/uniqueAttribute/type/"
    "powerbi_report?attr:qualifiedName={qualified_name}"
)

_QN_RE = re.compile(r"/groups/([^/]+)/reports/([^/?#]+)", re.IGNORECASE)

def iter_purview_powerbi_reports(purview_account: str, token: str, limit: int = 100) -> Generator[Dict, None, None]:
    """
    Iterate all powerbi_report assets using Purview search pagination via offset.
    """
    offset = 0
    session = requests.Session()
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    while True:
        body = {
            "keywords": None,
            "limit": limit,
            "offset": offset,
            "filter": {"and": [{"entityType": "powerbi_report", "includeSubTypes": False}]},
        }
        url = SEARCH_API.format(acct=purview_account)
        resp = session.post(url, headers=headers, json=body, timeout=60)
        if resp.status_code != 200:
            raise RuntimeError(
                f"Purview search failed (status={resp.status_code}): {resp.text}"
            )

        payload = resp.json()
        items = payload.get("value", []) or payload.get("searchResults", [])
        if not items:
            break

        for item in items:
            yield {
                "id": item.get("id") or item.get("idProperties", {}).get("qualifiedName") or "",
                "name": item.get("name") or item.get("displayText") or "",
                "qualifiedName": item.get("qualifiedName") or item.get("idProperties", {}).get("qualifiedName") or "",
                "typeName": item.get("entityType") or item.get("typeName") or "powerbi_report",
            }

        if len(items) < limit:
            break
        offset += limit

def parse_workspace_and_report_ids(qualified_name: str) -> Optional[Tuple[str, str]]:
    m = _QN_RE.search(qualified_name or "")
    if not m:
        return None
    return m.group(1), m.group(2)

def fabric_report_exists(workspace_id: str, report_id: str, fabric_token: str) -> bool:
    url = f"https://api.fabric.microsoft.com/v1/workspaces/{workspace_id}/items/{report_id}?type=Report"
    headers = {"Authorization": f"Bearer {fabric_token}", "Content-Type": "application/json"}
    resp = requests.get(url, headers=headers, timeout=30)
    return resp.status_code == 200

def delete_purview_powerbi_report(purview_account: str, qualified_name: str, token: str) -> Tuple[bool, str]:
    url = DELETE_BY_QN_API.format(acct=purview_account, qualified_name=requests.utils.quote(qualified_name, safe=""))
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    resp = requests.delete(url, headers=headers, timeout=60)
    if resp.status_code == 204:
        return True, "Deleted"
    return False, f"Failed ({resp.status_code}): {resp.text}"

# -----------------------------
# Main workflow
# -----------------------------
def scan_and_optionally_delete(mode: str, outfile: str, assume_yes: bool) -> None:
    if not PURVIEW_ACCOUNT_NAME:
        raise RuntimeError("PURVIEW_ACCOUNT_NAME environment variable is required.")

    # Announce action
    if mode == "scanonly":
        step("Action: Scan-only — will scan and write results to file; no deletions will occur.")
    else:
        step("Action: Scan + Delete — will scan, write results to file, then delete missing assets (with confirmation).")

    step("Authenticating with Azure (Purview & Fabric tokens)…")
    cred, fallback = _build_credential()
    purview_token = _get_token(PURVIEW_SCOPE, cred, fallback)
    fabric_token = _get_token(FABRIC_SCOPE, cred, fallback)
    info("Authentication successful.")

    step(f"Scanning Purview account '{PURVIEW_ACCOUNT_NAME}' for powerbi_report assets…")
    total_scanned = 0
    missing: List[Dict] = []

    for asset in iter_purview_powerbi_reports(PURVIEW_ACCOUNT_NAME, purview_token, limit=100):
        total_scanned += 1
        qn = asset.get("qualifiedName") or ""
        parsed = parse_workspace_and_report_ids(qn)
        if not parsed:
            warn(f"Unparsable qualifiedName; will include in output but not delete: {qn}")
            missing.append(
                {
                    "reason": "unparsable-qualifiedName",
                    "name": asset.get("name"),
                    "id": asset.get("id"),
                    "powerbi_qualified_name": qn,
                }
            )
            continue

        workspace_id, report_id = parsed
        exists = fabric_report_exists(workspace_id, report_id, fabric_token)
        action_msg = "present in Fabric" if exists else "missing in Fabric"
        info(f"Checked report: workspace={workspace_id} report={report_id} -> {action_msg}")
        if not exists:
            missing.append(
                {
                    "reason": "not-found-in-fabric",
                    "name": asset.get("name"),
                    "id": asset.get("id"),
                    "powerbi_workspace_id": workspace_id,
                    "powerbi_report_id": report_id,
                    "powerbi_qualified_name": qn,
                }
            )

    step("Writing scan results to file…")
    os.makedirs(os.path.dirname(outfile) or ".", exist_ok=True)
    with open(outfile, "w", encoding="utf-8") as f:
        for row in missing:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    info(f"Scanned: {total_scanned} assets.")
    info(f"Missing in Fabric (or unparsable): {len(missing)}")
    info(f"Wrote JSONL to: {outfile}")

    if mode == "delete":
        if not missing:
            step("No missing/unparsable assets found; nothing to delete.")
            return

        # Confirmation
        step(f"Ready to delete {len(missing)} assets from Purview account '{PURVIEW_ACCOUNT_NAME}'.")
        if not assume_yes:
            prompt = f"Proceed with deletion? Type 'yes' to continue (anything else aborts): "
            try:
                answer = input(prompt).strip().lower()
            except (EOFError, KeyboardInterrupt):
                answer = ""
            if answer not in ("y", "yes"):
                warn("Deletion aborted by user. No assets were deleted.")
                return
        else:
            info("Confirmation skipped due to --yes flag.")

        step("Deleting assets from Purview…")
        purview_token_for_delete = purview_token
        deleted, failed = 0, 0
        for row in missing:
            qn = row.get("powerbi_qualified_name")
            if not qn:
                failed += 1
                warn(f"Skip: no qualifiedName for {row.get('name')}")
                continue
            ok, msg = delete_purview_powerbi_report(PURVIEW_ACCOUNT_NAME, qn, purview_token_for_delete)
            if ok:
                deleted += 1
                info(f"Deleted: {qn}")
            else:
                failed += 1
                error(f"Delete failed for {qn}: {msg}")
        step(f"Delete complete. Success: {deleted}, Failed: {failed}")

def build_default_outfile(mode: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"assets_to_delete_{mode}_{stamp}.jsonl"

def main():
    parser = argparse.ArgumentParser(
        description="Scan Purview for Power BI report assets that are missing in Fabric; optionally delete them."
    )
    parser.add_argument("mode", choices=["scanonly", "delete"], help="Operation mode.")
    parser.add_argument(
        "--out",
        default=None,
        help="Path to output JSONL file (default: ./assets_to_delete_<mode>_<utcstamp>.jsonl)",
    )
    parser.add_argument(
        "-y", "--yes",
        action="store_true",
        help="Assume 'yes' to prompts and run non-interactively for deletion.",
    )
    args = parser.parse_args()

    outfile = args.out or build_default_outfile(args.mode)
    try:
        scan_and_optionally_delete(args.mode, outfile, assume_yes=args.yes)
    except Exception as e:
        error(str(e))
        sys.exit(1)

if __name__ == "__main__":
    main()
