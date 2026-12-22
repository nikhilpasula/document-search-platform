"""Amazon DynamoDB repository for CampusSearch documents, moderation, and audit logs."""

from datetime import datetime, timezone
import logging
from typing import Any, Dict, List, Optional
import uuid

import boto3
from boto3.dynamodb.conditions import Attr
from botocore.exceptions import BotoCoreError, ClientError

from config import Config

logger = logging.getLogger(__name__)


class DynamoDBServiceError(Exception):
    """Raised when a DynamoDB operation fails."""


class ConflictError(Exception):
    """Raised on optimistic concurrency or invalid lifecycle state transitions."""


def _get_table():
    if not Config.DYNAMODB_TABLE:
        raise DynamoDBServiceError("DYNAMODB_TABLE environment variable is not configured.")
    dynamodb = boto3.resource("dynamodb", region_name=Config.AWS_REGION)
    return dynamodb.Table(Config.DYNAMODB_TABLE)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def create_document(metadata: Dict[str, Any]) -> Dict[str, Any]:
    """Insert a new document record into DynamoDB with conditional PutItem."""
    table = _get_table()
    item = {"record_type": "DOCUMENT", **metadata}
    try:
        table.put_item(
            Item=item,
            ConditionExpression="attribute_not_exists(document_id)",
        )
        return item
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            raise ConflictError("Document ID already exists.") from exc
        raise DynamoDBServiceError(f"Failed to create document record: {exc}") from exc
    except BotoCoreError as exc:
        raise DynamoDBServiceError(f"Failed to create document record: {exc}") from exc


def update_document(
    document_id: str,
    data: Dict[str, Any],
    expected_revision: Optional[int] = None,
) -> Dict[str, Any]:
    """Update attributes of an existing document record with optional revision check."""
    if not data:
        return {}
    table = _get_table()

    expr_names: Dict[str, str] = {}
    expr_values: Dict[str, Any] = {}
    set_clauses: List[str] = []

    for idx, (key, value) in enumerate(data.items()):
        name_ph = f"#attr_{idx}"
        val_ph = f":val_{idx}"
        expr_names[name_ph] = key
        expr_values[val_ph] = value
        set_clauses.append(f"{name_ph} = {val_ph}")

    update_kwargs: Dict[str, Any] = {
        "Key": {"document_id": document_id},
        "UpdateExpression": "SET " + ", ".join(set_clauses),
        "ExpressionAttributeNames": expr_names,
        "ExpressionAttributeValues": expr_values,
        "ReturnValues": "ALL_NEW",
    }

    if expected_revision is not None:
        expr_names["#rev"] = "revision"
        expr_values[":exp_rev"] = expected_revision
        expr_values[":inc"] = 1
        update_kwargs["UpdateExpression"] += ", #rev = #rev + :inc"
        update_kwargs["ConditionExpression"] = "#rev = :exp_rev"

    try:
        response = table.update_item(**update_kwargs)
        return response.get("Attributes", {})
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            raise ConflictError(
                "Document was modified by another request. Refresh and try again."
            ) from exc
        raise DynamoDBServiceError(f"Failed to update document '{document_id}': {exc}") from exc
    except BotoCoreError as exc:
        raise DynamoDBServiceError(f"Failed to update document '{document_id}': {exc}") from exc


def get_document(document_id: str) -> Optional[Dict[str, Any]]:
    """Retrieve a single document record by document_id."""
    table = _get_table()
    try:
        response = table.get_item(Key={"document_id": document_id})
        item = response.get("Item")
        if item and item.get("record_type") in {"AUDIT", "USER"}:
            return None
        return item
    except (ClientError, BotoCoreError) as exc:
        raise DynamoDBServiceError(f"Failed to fetch document '{document_id}': {exc}") from exc


def list_documents(include_pages: bool = True) -> List[Dict[str, Any]]:
    """List all document records (excluding audit and user records) using a paginated Scan."""
    table = _get_table()
    scan_kwargs: Dict[str, Any] = {
        "FilterExpression": Attr("record_type").ne("AUDIT") & Attr("record_type").ne("USER"),
    }

    if not include_pages:
        scan_kwargs["ProjectionExpression"] = (
            "document_id, title, filename, s3_key, file_type, file_size, sha256, "
            "branch, semester, subject_code, subject_name, document_category, "
            "academic_year, #un, tags, page_count, blank_pages, extraction_status, "
            "publication_status, uploaded_by, uploaded_at, updated_at, "
            "reviewed_by, reviewed_at, review_reason, error_code, error_message, revision"
        )
        scan_kwargs["ExpressionAttributeNames"] = {"#un": "unit"}

    items: List[Dict[str, Any]] = []
    try:
        while True:
            response = table.scan(**scan_kwargs)
            items.extend(response.get("Items", []))
            last_key = response.get("LastEvaluatedKey")
            if not last_key:
                break
            scan_kwargs["ExclusiveStartKey"] = last_key
    except (ClientError, BotoCoreError) as exc:
        raise DynamoDBServiceError(f"Failed to list documents: {exc}") from exc

    items.sort(key=lambda item: item.get("uploaded_at", ""), reverse=True)
    return items


def delete_document_record(document_id: str) -> None:
    """Delete a document record from DynamoDB by document_id."""
    table = _get_table()
    try:
        table.delete_item(Key={"document_id": document_id})
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        if code == "AccessDeniedException":
            raise DynamoDBServiceError(
                "Permission denied: add dynamodb:DeleteItem to DocumentSearchAppPolicy to delete records."
            ) from exc
        raise DynamoDBServiceError(f"Failed to delete document '{document_id}': {exc}") from exc
    except BotoCoreError as exc:
        raise DynamoDBServiceError(f"Failed to delete document '{document_id}': {exc}") from exc


def log_audit_event(
    event_type: str,
    actor_role: str,
    target_id: str = "",
    target_name: str = "",
    details: str = "",
) -> None:
    """Record an audit trail event in DynamoDB (best-effort)."""
    timestamp = _utc_now()
    audit_id = f"AUDIT#{timestamp}#{uuid.uuid4().hex[:8]}"
    item = {
        "document_id": audit_id,
        "record_type": "AUDIT",
        "event_type": event_type,
        "actor_role": (actor_role or "STUDENT").upper(),
        "target_id": target_id,
        "target_name": target_name,
        "details": details[:300],
        "timestamp": timestamp,
    }
    try:
        table = _get_table()
        table.put_item(Item=item)
    except (ClientError, BotoCoreError, DynamoDBServiceError) as exc:
        logger.warning("Audit log write skipped: %s", exc)


def list_audit_logs(limit: int = 50) -> List[Dict[str, Any]]:
    """Retrieve recent audit trail events from DynamoDB."""
    table = _get_table()
    scan_kwargs: Dict[str, Any] = {
        "FilterExpression": Attr("record_type").eq("AUDIT"),
        "ProjectionExpression": "document_id, event_type, actor_role, target_id, target_name, details, #ts",
        "ExpressionAttributeNames": {"#ts": "timestamp"},
    }
    items: List[Dict[str, Any]] = []
    try:
        while True:
            response = table.scan(**scan_kwargs)
            items.extend(response.get("Items", []))
            last_key = response.get("LastEvaluatedKey")
            if not last_key:
                break
            scan_kwargs["ExclusiveStartKey"] = last_key
    except (ClientError, BotoCoreError) as exc:
        raise DynamoDBServiceError(f"Failed to list audit logs: {exc}") from exc

    items.sort(key=lambda item: item.get("timestamp", ""), reverse=True)
    return items[:limit]


def create_user_record(user_data: Dict[str, Any]) -> Dict[str, Any]:
    """Insert a new user account into DynamoDB with conditional PutItem."""
    table = _get_table()
    username = user_data["username"].strip().lower()
    item = {
        "document_id": f"USER#{username}",
        "record_type": "USER",
        "username": username,
        "display_name": user_data["display_name"],
        "role": user_data["role"],
        "password_hash": user_data["password_hash"],
        "active": bool(user_data.get("active", True)),
        "created_at": _utc_now(),
    }
    try:
        table.put_item(
            Item=item,
            ConditionExpression="attribute_not_exists(document_id)",
        )
        return item
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            raise ConflictError("Username is already taken.") from exc
        raise DynamoDBServiceError(f"Failed to create user '{username}': {exc}") from exc
    except BotoCoreError as exc:
        raise DynamoDBServiceError(f"Failed to create user '{username}': {exc}") from exc


def get_user_record(username: str) -> Optional[Dict[str, Any]]:
    """Fetch a single user account from DynamoDB by normalized username."""
    table = _get_table()
    key = f"USER#{(username or '').strip().lower()}"
    try:
        response = table.get_item(Key={"document_id": key})
        item = response.get("Item")
        if item and item.get("record_type") == "USER":
            return item
        return None
    except (ClientError, BotoCoreError) as exc:
        raise DynamoDBServiceError(f"Failed to fetch user '{username}': {exc}") from exc


def list_user_records() -> List[Dict[str, Any]]:
    """List all registered user accounts from DynamoDB."""
    table = _get_table()
    scan_kwargs: Dict[str, Any] = {
        "FilterExpression": Attr("record_type").eq("USER"),
        "ProjectionExpression": "username, display_name, #rl, active, created_at",
        "ExpressionAttributeNames": {"#rl": "role"},
    }
    items: List[Dict[str, Any]] = []
    try:
        while True:
            response = table.scan(**scan_kwargs)
            items.extend(response.get("Items", []))
            last_key = response.get("LastEvaluatedKey")
            if not last_key:
                break
            scan_kwargs["ExclusiveStartKey"] = last_key
    except (ClientError, BotoCoreError) as exc:
        raise DynamoDBServiceError(f"Failed to list users: {exc}") from exc
    items.sort(key=lambda u: u.get("created_at", ""), reverse=True)
    return items


def update_user_record(username: str, updates: Dict[str, Any]) -> Dict[str, Any]:
    """Update a user account's active flag or role in DynamoDB."""
    key = f"USER#{(username or '').strip().lower()}"
    return update_document(key, updates)
