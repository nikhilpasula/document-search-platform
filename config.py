"""Application configuration loaded from environment variables."""

import os


class Config:
    """Central configuration with guide-recommended defaults."""

    AWS_REGION = os.getenv("AWS_REGION", "ap-south-2")
    S3_BUCKET = os.getenv("S3_BUCKET", "")
    DYNAMODB_TABLE = os.getenv("DYNAMODB_TABLE", "Documents")

    # Upload & extraction limits (configurable via env vars)
    MAX_FILE_SIZE_BYTES = int(os.getenv("MAX_FILE_SIZE_BYTES", 5 * 1024 * 1024))  # 5 MiB
    MAX_CONTENT_LENGTH = MAX_FILE_SIZE_BYTES + 1024 * 1024  # +1 MiB multipart overhead
    MAX_EXTRACTED_TEXT_BYTES = int(os.getenv("MAX_EXTRACTED_TEXT_BYTES", 128 * 1024))  # 128 KiB
    MAX_PDF_PAGES = int(os.getenv("MAX_PDF_PAGES", 100))
    MAX_DYNAMODB_ITEM_BYTES = 400 * 1024  # AWS DynamoDB hard limit: 400 KB

    ALLOWED_EXTENSIONS = {"pdf", "txt", "md", "csv", "docx", "pptx"}
    PRESIGNED_URL_EXPIRY_SECONDS = int(os.getenv("PRESIGNED_URL_EXPIRY_SECONDS", 300))

    # Flask settings
    DEBUG = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-docsearch-session-key-change-in-prod")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
