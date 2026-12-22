"""Amazon S3 storage operations for original documents."""

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError

from config import Config


class S3ServiceError(Exception):
    """Raised when an S3 operation fails."""


def _get_s3_client():
    """Create a Boto3 S3 client using the configured region and IAM credentials."""
    if not Config.S3_BUCKET:
        raise S3ServiceError("S3_BUCKET environment variable is not configured.")
    return boto3.client(
        "s3",
        region_name=Config.AWS_REGION,
        config=BotoConfig(signature_version="s3v4"),
    )


def build_s3_key(document_id: str, filename: str) -> str:
    """Construct the object key under the uploads/ prefix."""
    return f"uploads/{document_id}/{filename}"


def upload_document(file_bytes: bytes, s3_key: str, content_type: str = "application/octet-stream") -> str:
    """Upload raw document bytes to private S3 storage with SSE-S3 encryption."""
    client = _get_s3_client()
    try:
        client.put_object(
            Bucket=Config.S3_BUCKET,
            Key=s3_key,
            Body=file_bytes,
            ContentType=content_type,
            ServerSideEncryption="AES256",
        )
        return s3_key
    except (ClientError, BotoCoreError) as exc:
        raise S3ServiceError(f"Failed to upload file to S3: {exc}") from exc


def delete_document(s3_key: str) -> None:
    """Delete an object from S3 (used for cleanup on failed processing)."""
    client = _get_s3_client()
    try:
        client.delete_object(Bucket=Config.S3_BUCKET, Key=s3_key)
    except (ClientError, BotoCoreError) as exc:
        raise S3ServiceError(f"Failed to delete S3 object '{s3_key}': {exc}") from exc


def generate_download_url(
    s3_key: str,
    filename: str = "",
    expires_in: int = Config.PRESIGNED_URL_EXPIRY_SECONDS,
) -> str:
    """Generate a short-lived presigned URL to download a private S3 object."""
    client = _get_s3_client()
    params = {
        "Bucket": Config.S3_BUCKET,
        "Key": s3_key,
    }
    if filename:
        safe_name = filename.replace('"', "").replace("\r", "").replace("\n", "")
        params["ResponseContentDisposition"] = f'attachment; filename="{safe_name}"'
    try:
        return client.generate_presigned_url(
            "get_object",
            Params=params,
            ExpiresIn=expires_in,
        )
    except (ClientError, BotoCoreError) as exc:
        raise S3ServiceError(f"Failed to generate download URL: {exc}") from exc
