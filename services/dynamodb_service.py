"""Amazon DynamoDB operations for document metadata and extracted text."""

from typing import Any, Dict, List, Optional

import boto3
from boto3.dynamodb.conditions import Attr
from botocore.exceptions import BotoCoreError, ClientError

from config import Config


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
    try:
        table.put_item(Item=metadata)
        return metadata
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
        return response.get("Item")
    except (ClientError, BotoCoreError) as exc:
        raise DynamoDBServiceError(f"Failed to fetch document '{document_id}': {exc}") from exc


def list_documents(status_filter: Optional[str] = None) -> List[Dict[str, Any]]:
    """List all document records using a paginated DynamoDB Scan."""
    table = _get_table()
    scan_kwargs: Dict[str, Any] = {}
    if status_filter:
        scan_kwargs["FilterExpression"] = Attr("status").eq(status_filter)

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

    # Sort newest uploads first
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
