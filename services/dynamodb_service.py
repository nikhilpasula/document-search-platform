"""Amazon DynamoDB operations for document metadata, extracted text, and audit logs."""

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


def _get_table():
    """Return a Boto3 DynamoDB Table resource."""
    if not Config.DYNAMODB_TABLE:
        raise DynamoDBServiceError("DYNAMODB_TABLE environment variable is not configured.")
    dynamodb = boto3.resource("dynamodb", region_name=Config.AWS_REGION)
    return dynamodb.Table(Config.DYNAMODB_TABLE)


def create_document(metadata: Dict[str, Any]) -> Dict[str, Any]:
    """Insert a new document record into DynamoDB."""
    table = _get_table()
    item = {"record_type": "DOCUMENT", **metadata}
    try:
        table.put_item(Item=item)
        return item
    except (ClientError, BotoCoreError) as exc:
        raise DynamoDBServiceError(f"Failed to create document record: {exc}") from exc


def update_document(document_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """Update attributes of an existing document record safely."""
    if not data:
        return {}
    table = _get_table()

    expr_names: Dict[str, str] = {}
    expr_values: Dict[str, Any] = {}
    set_clauses: List[str] = []

    for idx, (key, value) in enumerate(data.items()):
        name_placeholder = f"#attr_{idx}"
        val_placeholder = f":val_{idx}"
        expr_names[name_placeholder] = key
        expr_values[val_placeholder] = value
        set_clauses.append(f"{name_placeholder} = {val_placeholder}")

    try:
        response = table.update_item(
            Key={"document_id": document_id},
            UpdateExpression="SET " + ", ".join(set_clauses),
            ExpressionAttributeNames=expr_names,
            ExpressionAttributeValues=expr_values,
            ReturnValues="ALL_NEW",
        )
        return response.get("Attributes", {})
    except (ClientError, BotoCoreError) as exc:
        raise DynamoDBServiceError(f"Failed to update document '{document_id}': {exc}") from exc


def get_document(document_id: str) -> Optional[Dict[str, Any]]:
    """Retrieve a single document record by document_id."""
    table = _get_table()
    try:
        response = table.get_item(Key={"document_id": document_id})
        item = response.get("Item")
        if item and item.get("record_type") == "AUDIT":
            return None
        return item
    except (ClientError, BotoCoreError) as exc:
        raise DynamoDBServiceError(f"Failed to fetch document '{document_id}': {exc}") from exc


def list_documents(
    status_filter: Optional[str] = None,
    include_text: bool = True,
) -> List[Dict[str, Any]]:
    """List all document records (excluding audit events) using a paginated Scan."""
    table = _get_table()
    scan_kwargs: Dict[str, Any] = {}
    filter_expr = Attr("record_type").ne("AUDIT")
    if status_filter:
        filter_expr = filter_expr & Attr("status").eq(status_filter)
    scan_kwargs["FilterExpression"] = filter_expr

    if not include_text:
        scan_kwargs["ProjectionExpression"] = (
            "document_id, filename, title, s3_key, file_type, file_size, "
            "uploaded_at, #st, #dm, department, version, lifecycle, "
            "reference_id, review_date, access_scope, error_message"
        )
        scan_kwargs["ExpressionAttributeNames"] = {
            "#st": "status",
            "#dm": "domain",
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
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    audit_id = f"AUDIT#{timestamp}#{uuid.uuid4().hex[:8]}"
    item = {
        "document_id": audit_id,
        "record_type": "AUDIT",
        "event_type": event_type,
        "actor_role": (actor_role or "admin").lower(),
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
