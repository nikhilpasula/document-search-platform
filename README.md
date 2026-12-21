# DocSearch — Document Upload, Text Extraction & Keyword-Based Search

A Flask web application deployed on Amazon EC2 that accepts PDF and TXT documents, extracts and normalizes plain text using `pypdf`, stores original files privately in Amazon S3, indexes extracted text and metadata in Amazon DynamoDB, and supports case-insensitive AND keyword search with snippet previews and short-lived presigned download URLs.

---

## Architecture Overview

```text
User Browser (Upload | Search | Preview | Download)
        │
        ▼
Amazon EC2 (Ubuntu 24.04 LTS | Nginx -> Gunicorn -> Flask + Boto3 + IAM Role)
        ├──► Amazon S3 (Private bucket, SSE-S3, uploads/<document_id>/<filename>)
        └──► Amazon DynamoDB (Table: Documents, PK: document_id)
```

### Default Configuration (`config.py`)
All defaults can be overridden with environment variables:
- `AWS_REGION`: `ap-south-2` (Asia Pacific Hyderabad)
- `S3_BUCKET`: Your unique private S3 bucket name
- `DYNAMODB_TABLE`: `Documents`
- `MAX_FILE_SIZE_BYTES`: `5242880` (5 MB)
- `MAX_EXTRACTED_TEXT_BYTES`: `131072` (128 KiB per text field; DynamoDB item limit 400 KB)
- `PRESIGNED_URL_EXPIRY_SECONDS`: `300` (5 minutes)

---

## Local Setup & Testing

```powershell
cd document-search-platform
.\.venv\Scripts\Activate.ps1
python -m pytest -v
```

To run the Flask development server locally (requires valid AWS credentials via an authorized CLI profile or environment variables):

```powershell
$env:AWS_REGION="ap-south-2"
$env:S3_BUCKET="nikhil-docsearch-<unique-suffix>"
$env:DYNAMODB_TABLE="Documents"
python app.py
```

---

## API Endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/` | Web dashboard (upload, search, recent files) |
| `GET` | `/documents` | Full list of uploaded documents |
| `GET` | `/documents/<id>` | Document metadata & extracted text preview |
| `POST` | `/api/upload` | Validate, upload to S3, extract text, and index in DynamoDB |
| `GET` | `/api/documents` | List all records and summary counts |
| `GET` | `/api/documents/<id>` | Fetch single document metadata and `extracted_text` |
| `GET` | `/api/search?q=keyword` | Case-insensitive AND keyword search |
| `GET` | `/api/documents/<id>/download` | Redirect to short-lived S3 presigned URL (use `?format=json` for JSON) |
| `GET` | `/health` | Health check (`{"status": "ok"}`) |

---

## DynamoDB Schema (`Documents`)

- **Partition key:** `document_id` (`String`)
- **Capacity mode:** On-demand
- **Attributes:** `filename`, `s3_key`, `file_type`, `file_size`, `extracted_text`, `searchable_text`, `uploaded_at` (UTC ISO-8601), `status` (`PROCESSING` | `COMPLETED` | `FAILED`), `error_message` (optional)

---

## AWS Infrastructure & EC2 Deployment Guide (Beginners)

### 1. Create Private S3 Bucket (`ap-south-2`)
- **AWS Console → S3 → Create bucket**
- **Bucket name:** `nikhil-docsearch-<unique-suffix>` (must be globally unique)
- **Region:** `ap-south-2` (Hyderabad)
- **Object Ownership:** Bucket owner enforced
- **Block Public Access:** Keep **Block all public access** enabled
- **Default encryption:** SSE-S3

### 2. Create DynamoDB Table (`ap-south-2`)
- **AWS Console → DynamoDB → Tables → Create table**
- **Table name:** `Documents`
- **Partition key:** `document_id` (`String`)
- **Table settings:** Customize settings → **On-demand** capacity mode

### 3. Create Least-Privilege IAM Policy & EC2 Role
1. **IAM → Policies → Create policy → JSON** (replace `<YOUR_BUCKET_NAME>` and `<YOUR_ACCOUNT_ID>`):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "S3DocumentAccess",
      "Effect": "Allow",
      "Action": [
        "s3:PutObject",
        "s3:GetObject",
        "s3:DeleteObject"
      ],
      "Resource": "arn:aws:s3:::<YOUR_BUCKET_NAME>/uploads/*"
    },
    {
      "Sid": "DynamoDBDocumentAccess",
      "Effect": "Allow",
      "Action": [
        "dynamodb:PutItem",
        "dynamodb:GetItem",
        "dynamodb:UpdateItem",
        "dynamodb:Scan"
      ],
      "Resource": "arn:aws:dynamodb:ap-south-2:<YOUR_ACCOUNT_ID>:table/Documents"
    }
  ]
}
```

2. **IAM → Roles → Create role**
   - Trusted entity: **AWS service** → Use case: **EC2**
   - Attach the custom policy above
   - Role name: `DocumentSearchEC2Role`

### 4. Launch & Configure EC2 (`ap-south-2`)
- **Name:** `DocumentSearchServer`
- **OS:** Ubuntu 24.04 LTS
- **Instance type:** `t3.micro`
- **Storage:** 8–10 GiB `gp3`
- **IAM instance profile:** `DocumentSearchEC2Role`
- **Metadata:** Require IMDSv2
- **Security Group:**
  - SSH (`22`) → **My IP** only
  - HTTP (`80`) → **My IP** (or authorized users)

Connect via SSH and install dependencies:

```bash
ssh -i your-key.pem ubuntu@YOUR_EC2_PUBLIC_IP
sudo apt update && sudo apt install python3 python3-venv git nginx -y
git clone YOUR_REPOSITORY_URL
cd document-search-platform
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip install gunicorn
```

### 5. Configure systemd Service (`/etc/systemd/system/docsearch.service`)

```ini
[Unit]
Description=DocSearch Gunicorn Service
After=network.target

[Service]
User=ubuntu
Group=www-data
WorkingDirectory=/home/ubuntu/document-search-platform
Environment="AWS_REGION=ap-south-2"
Environment="S3_BUCKET=nikhil-docsearch-<unique-suffix>"
Environment="DYNAMODB_TABLE=Documents"
ExecStart=/home/ubuntu/document-search-platform/.venv/bin/gunicorn --workers 2 --bind 127.0.0.1:8000 app:app
Restart=always

[Install]
WantedBy=multi-user.target
```

Enable and start the service:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now docsearch
```

### 6. Configure Nginx Reverse Proxy (`/etc/nginx/sites-available/docsearch`)

```nginx
server {
    listen 80;
    server_name _;

    client_max_body_size 6M;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

Enable the site and restart Nginx:

```bash
sudo ln -s /etc/nginx/sites-available/docsearch /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl restart nginx
```

---

## Cleanup Reminder
When you finish testing, stop or terminate your EC2 instance and remove unused S3 objects/tables to avoid unexpected AWS charges.
