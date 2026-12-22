# DocSearch Healthcare — Unified Document Upload, Text Extraction & Keyword Search

An industry-grade Flask web application deployed on Amazon EC2 that ingests PDF and TXT healthcare documents (SOPs, synthetic patient/lab records, biomedical manuals, billing/claims, and compliance evidence), extracts per-page text using `pypdf`, stores original files privately in Amazon S3, indexes text, metadata, and audit events in Amazon DynamoDB, and enforces role-based access control (Admin, Clinician, Staff User).

> **Prototype Boundary Notice:** Use strictly fictional or non-sensitive sample documents (e.g. `DEMO-P001`). This application is a document retrieval prototype, not a clinical EHR, diagnostic, or treatment system.

---

## Architecture Overview

```text
User Browser (Landing Overview -> Sign In -> Search | Upload | Page Preview | Download | Audit Log)
        │
        ▼
Amazon EC2 (Ubuntu 24.04 LTS | Nginx -> Gunicorn -> Flask + Boto3 + IAM Role)
        ├──► Amazon S3 (Private bucket, SSE-S3, uploads/<document_id>/<filename>)
        └──► Amazon DynamoDB (Table: Documents, PK: document_id — stores documents + AUDIT# events)
```

### Mandatory AWS Services
- **Amazon EC2:** Hosts Flask + Gunicorn behind Nginx (`systemd` managed)
- **Amazon S3:** Private object storage with SSE-S3 encryption and 5-minute presigned download URLs
- **Amazon DynamoDB:** On-demand `Documents` table storing document metadata, normalized text, per-page text, and audit trail events
- **AWS IAM:** Least-privilege `DocumentSearchEC2Role` attached to EC2 (no hardcoded AWS keys)

---

## Role-Based Access Control (RBAC)

| Role | Demo Login | Visible Scopes | Upload | Delete | Audit Log |
| :--- | :--- | :--- | :---: | :---: | :---: |
| **Admin** | `admin` / `Admin@123` | All scopes | Yes | Yes | Yes |
| **Clinician** | `clinician` / `Clinic@123` | Public, Internal Staff, Clinical Restricted | Yes | No | No |
| **Staff User** | `user` / `User@123` | Public, Internal Staff (Read-only) | No | No | No |

*Override demo passwords and `SECRET_KEY` via environment variables (`ADMIN_PASSWORD`, `CLINICIAN_PASSWORD`, `USER_PASSWORD`, `SECRET_KEY`) in `/etc/systemd/system/docsearch.service`.*

---

## API Endpoints

| Method | Endpoint | Purpose | Auth |
| --- | --- | --- | --- |
| `GET` | `/` | Product overview & portal SPA | Public |
| `POST` | `/api/auth/login` | Sign in (rate-limited: 5 attempts / 60s) | Public |
| `POST` | `/api/auth/logout` | Sign out & clear session | Public |
| `GET` | `/api/auth/me` | Current session user & role | Public |
| `POST` | `/api/upload` | Validate file + metadata, upload to S3, index pages | Admin, Clinician |
| `GET` | `/api/documents` | List authorized documents (`ProjectionExpression`) | Authenticated |
| `GET` | `/api/documents/<id>` | Details + per-page extracted text | Authenticated + Scope |
| `GET` | `/api/search?q=...` | Case-insensitive AND search with domain/lifecycle filters & `Page X` citations | Authenticated |
| `GET` | `/api/documents/<id>/download` | Redirect to short-lived S3 presigned URL | Authenticated + Scope |
| `DELETE` | `/api/documents/<id>` | Delete from DynamoDB and S3 | Admin |
| `GET` | `/api/audit` | Recent DynamoDB audit trail events | Admin |
| `GET` | `/health` | Uptime check (`?deep=1` verifies DynamoDB connectivity) | Public |

---

## Local Setup & Automated Tests

```powershell
cd document-search-platform
.\.venv\Scripts\Activate.ps1
python -m pytest -v
```

GitHub Actions CI (`.github/workflows/ci.yml`) automatically runs `pytest -v` on every push and pull request to `main`.

---

## AWS Setup & EC2 Deployment Summary

1. **S3 Bucket (`ap-south-1`):** Private general-purpose bucket (`nikhil-docsearch-20261221`), Block All Public Access enabled, SSE-S3 encryption.
2. **DynamoDB Table (`ap-south-1`):** Table `Documents`, Partition key `document_id` (`String`), On-demand capacity.
3. **IAM Policy (`DocumentSearchAppPolicy`) & Role (`DocumentSearchEC2Role`):**
   - S3: `s3:PutObject`, `s3:GetObject`, `s3:DeleteObject` on `arn:aws:s3:::YOUR_BUCKET_NAME/uploads/*`
   - DynamoDB: `dynamodb:PutItem`, `dynamodb:GetItem`, `dynamodb:UpdateItem`, `dynamodb:DeleteItem`, `dynamodb:Scan` on `arn:aws:dynamodb:ap-south-1:YOUR_ACCOUNT_ID:table/Documents`
4. **EC2 (`Ubuntu 24.04 LTS`, `t3.micro`):**
   - Install `python3`, `python3-venv`, `git`, `nginx`
   - Configure `systemd` (`/etc/systemd/system/docsearch.service`) with `AWS_REGION`, `S3_BUCKET`, `DYNAMODB_TABLE`, and a random `SECRET_KEY` (`openssl rand -hex 32`)
   - Configure Nginx reverse proxy (`client_max_body_size 6M;`) to `127.0.0.1:8000`
   - Security Group: restrict SSH (`22`) and HTTP (`80`) to your IP.

---

## Cleanup Reminder
When finished testing or demonstrating, stop or terminate your EC2 instance to avoid ongoing AWS charges.
