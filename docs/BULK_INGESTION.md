# Bulk data import

## Current upload path

Open **Operations → Ingestion** as a State HQ or National supervisor/admin. The **Queue FIR or CDR JSON** control accepts a JSON array. The filename must identify the dataset as `fir`, `cdr`, `financial` or `surveillance`. The default request limit is 100 MiB (`MAX_REQUEST_BYTES`). The API stores the original file in MinIO, records its SHA-256 and upload in the evidence ledger, and queues a Redis job. The worker writes the supported records to Elasticsearch, Neo4j and the geographic Postgres mirror as applicable. Check the returned job ID in **Check a queued job**; a queued response is not proof that indexing completed.

The JSON worker expects a top-level array. Examples of supported FIR and CDR shapes are in `ARGUS-Pipeline/data/samples/sample_firs.json` and `sample_cdrs.json`. Use unique, stable record IDs (`fir_id`, `call_id`, and the equivalent keys for other datasets). A byte-identical file is detected as a duplicate. JSON batches currently lack a full preflight row validator and cross-store transaction, so validate the source and test a small batch before a large import. A worker failure can leave partial writes to one or more stores; reconcile record counts and IDs after every job.

For case-attached **CDR or bank CSV**, provide a case ID in the same page. This route validates all rows before queuing; one bad row rejects the file with row numbers. Its limits are 10 MiB and 10,000 rows per file. Sensitive cases also need an access reason. The supervisor/admin must have State HQ or National scope. The case attachment and justification are passed with both JSON and CSV uploads.

District investigators can review an OCR scan attached to an accessible case, but the shared-index JSON and text-ingestion routes currently require State HQ or National supervisor/admin scope. Analysts can inspect job status but cannot upload.

## Connecting an external database

Connecting credentials to ARGUS does **not** import data automatically. The source database needs a dedicated read-only connector that:

1. Maps source tables and codes to versioned ARGUS FIR/CDR/financial/surveillance records, with stable IDs and jurisdiction.
2. Validates required fields and sensitive-data handling before writing anything.
3. Extracts an initial snapshot in bounded batches, then reads changes using a reliable cursor or CDC with checkpointing.
4. Sends each batch through the ingest service, records the source cursor, job ID and checksum, and reconciles indexed counts and failed rows.
5. Handles corrections and deletes explicitly. Direct writes to ARGUS Postgres, Elasticsearch or Neo4j bypass the ledger and leave the other stores out of sync.

Before building a connector, identify the source database engine, read access method, table schema, record volume, jurisdiction rules, update frequency and deletion policy. Avoid putting database passwords in the frontend or in a browser upload.
