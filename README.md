# Apache Jira Scraper — LLM Data Pipeline

### **Project Overview**
This project implements an **end-to-end data scraping and transformation pipeline** that extracts **public issue data from Apache’s Jira instance** and converts it into a **structured JSONL dataset** suitable for **Large Language Model (LLM) training**.

The system is:
- Fault-tolerant (recovers after failure)
- Scalable (supports parallel scraping)
- Configurable (via YAML)
- Extensible (add new projects easily)
- Reproducible (checkpoint-based resumption)

---
## Objectives
| Goal | Description |
|------|--------------|
| **Data Scraping** | Extract issues, comments, and metadata (status, priority, reporter, etc.) |
| **Error Handling** | Handle pagination, rate limits, retries, malformed data |
| **Data Transformation** | Convert to clean JSONL corpus for LLM training |
| **Optimization** | Enable optional parallel scraping with rate limiting |
| **Reliability** | Resume from last successful checkpoint if interrupted |

---
## Tech Stack
| Component | Technology |
|------------|-------------|
| Language | Python 3.10+ |
| API Source | Apache Jira REST API |
| Concurrency | ThreadPoolExecutor |
| Config | YAML |
| Retry Handling | requests.adapters.HTTPAdapter |
| Data Format | NDJSON → JSONL |
| Environment | Linux / macOS / Windows / Docker |

---
## Installation and Setup
### Clone the repository
```bash
git clone https://github.com/<your_username>/apache_jira_scraper.git
cd apache_jira_scraper
```
### Create and activate a virtual environment
```bash
python3 -m venv venv
source venv/bin/activate  # Mac/Linux
venv\Scripts\activate     # Windows
```
### Install dependencies
```bash
pip install -r requirements.txt
```
### Configure your scraping parameters
Edit `config.yaml`:
```yaml
jira_base_url: "https://issues.apache.org/jira/rest/api/2/search"
projects:
  - HADOOP
  - SPARK
  - KAFKA
max_results_per_page: 50
retry_attempts: 3
timeout_seconds: 10
min_request_interval_seconds: 1.0
workers: 4
output_dir: "outputs"
```
### Docker Setup
```bash
docker build -t apache-jira-scraper .
docker run -v $(pwd)/outputs:/app/outputs apache-jira-scraper
```

---
## Usage Examples
### Sequential Mode
```bash
python scripts/scraper.py --config config.yaml
```
### Parallel Mode
```bash
python scripts/scraper_parallel.py --config config.yaml --workers 4
```
### Transform Data
```bash
python scripts/transform.py outputs/HADOOP_raw.ndjson outputs/HADOOP_clean.jsonl
```
### Example Output
```json
{
  "id": "HADOOP-12345",
  "project": "HADOOP",
  "title": "Improve HDFS stability",
  "status": "Open",
  "priority": "Major",
  "description": "HDFS nodes fail intermittently under load...",
  "comments": [
    "Please share logs for debugging.",
    "Reproduced on version 3.1.2."
  ],
  "tasks": {
    "summarization": "Summarize the issue and resolution.",
    "classification": "Classify the issue by component.",
    "qna": "What causes node failures in HDFS?"
  }
}
```

---
## Edge Cases Handled
| Scenario | Handling |
|-----------|-----------|
| HTTP 429 / Rate limit | Waits and retries with backoff |
| HTTP 5xx | Retries 3x with incremental delay |
| Network failure | Retries + session re-establishment |
| Malformed JSON | Skipped with warning |
| Empty page | Logged and ignored |
| Crash / Ctrl+C | Checkpoints allow resume |
| Duplicate issues | Deduplicated during transform |
| Parallel writes | File-locking for atomic writes |

---
## Data Ethics & Compliance
This project strictly adheres to data access and ethical guidelines:

| Aspect | Implementation |
|--------|----------------|
| **Public Data Only** | Accesses *only* Apache’s official public JIRA REST API (no authentication required). |
| **Respect for Rate Limits** | Implements built-in rate limiter (configurable) and honors `Retry-After` headers on HTTP 429. |
| **No HTML Scraping** | Uses structured JSON API endpoints, avoiding brittle or intrusive scraping. |
| **Transparency** | Each request, retry, and checkpoint is logged for traceability. |
| **Data Use** | Intended solely for educational and research purposes (LLM corpus preparation). |
| **Reproducibility** | Fully deterministic — same input yields same corpus. |

Example REST endpoint used:
```bash
https://issues.apache.org/jira/rest/api/2/search?jql=project=SPARK&startAt=0&maxResults=50
```

This ensures the pipeline is *compliant, ethical, and respectful* to Apache’s public infrastructure.

---
## Optimization and Reliability
- Rate-limited ThreadPoolExecutor concurrency
- Checkpoint recovery with JSON state
- Fault tolerance via failed page logging
- Efficient connection pooling
- Incremental JSONL streaming to minimize memory use

---
## Future Enhancements
1. Incremental updates (`updated >= lastRunDate`)
2. Async I/O with aiohttp
3. Schema validation with pydantic
4. Multi-source integration (GitHub, Bugzilla)
5. Auto-generation of LLM prompt-response pairs
6. Monitoring with Prometheus metrics
