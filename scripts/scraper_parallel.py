"""
scraper_parallel.py - Parallelized, rate-limited scraper for Apache Jira.

Features:
- Optional parallel page fetching via ThreadPoolExecutor (per-project concurrency).
- Global or per-project rate limiting enforced by sleeping between requests using a shared timestamp.
- Checkpointing and atomic writes for recoverability.
- Fault-tolerant: failed pages logged to failed_pages and checkpointed progress saved frequently.
Usage:
    python scripts/scraper_parallel.py --config config.yaml --workers 4
"""
import argparse, os, time, json, math
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import threading
import requests
import yaml
from utils import retry_request, safe_json, read_checkpoint, atomic_write, ensure_dir_for_file, now_iso

DEFAULT_CONFIG = "config.yaml"

def load_config(path):
    return yaml.safe_load(open(path, "r", encoding="utf-8"))

def jql_search_url(base_url):
    return base_url.rstrip("/") + "/rest/api/2/search"

def make_start_offsets(total, page_size):
    return list(range(0, total, page_size))

def fetch_page(session, cfg, project, start_at, page_size, rate_lock, last_request_time, file_lock, out_path, checkpoint_path):
    """
    Fetch single page and append results to file. Returns (start_at, count, error)
    Enforces min interval by checking last_request_time (shared mutable dict with key 'ts')
    """
    min_interval = cfg.get("min_request_interval_seconds", 0.0)
    timeout = cfg.get("timeout_seconds", 15)
    max_retries = cfg.get("max_retries", 6)

    # Enforce rate limit: wait until min_interval has passed since last_request_time['ts']
    with rate_lock:
        now = time.time()
        last = last_request_time.get('ts', 0)
        wait = min_interval - (now - last)
        if wait > 0:
            time.sleep(wait)
        # mark request time pre-call to space out concurrent threads
        last_request_time['ts'] = time.time()

    params = {
        "jql": f"project = {project} ORDER BY created ASC",
        "startAt": start_at,
        "maxResults": page_size,
        "fields": "summary,description,comment,issuetype,priority,status,labels,created,updated,reporter,assignee,components",
        "expand": "renderedFields"
    }
    url = jql_search_url(cfg["jira_base_url"])
    try:
        resp = retry_request(session, "GET", url, params=params, timeout=timeout, max_retries=max_retries)
    except Exception as e:
        # on error, write a failed page file
        failed_dir = os.path.join(cfg.get("output_dir","outputs"), "failed_pages")
        os.makedirs(failed_dir, exist_ok=True)
        with open(os.path.join(failed_dir, f"{project}_{start_at}.err"), "w", encoding="utf-8") as ff:
            ff.write(str(e))
        return (start_at, 0, str(e))

    data = safe_json(resp)
    if not data or 'issues' not in data:
        failed_dir = os.path.join(cfg.get("output_dir","outputs"), "failed_pages")
        os.makedirs(failed_dir, exist_ok=True)
        content = resp.content if resp is not None else b''
        with open(os.path.join(failed_dir, f"{project}_{start_at}.bin"), "wb") as ff:
            ff.write(content)
        return (start_at, 0, "malformed_json")

    issues = data.get("issues", [])
    count = len(issues)
    # write to file with file_lock
    try:
        with file_lock:
            with open(out_path, "a", encoding="utf-8") as f_out:
                for issue in issues:
                    f_out.write(json.dumps(issue, ensure_ascii=False) + "\n")
    except Exception as e:
        return (start_at, 0, f"write_error: {e}")

    # update checkpoint: increment startAt by count if count>0; use atomic write
    try:
        cp = read_checkpoint(checkpoint_path)
        cp.setdefault(project, {})["startAt"] = max(cp.get(project, {}).get("startAt", 0), start_at + count)
        cp.setdefault(project, {})["lastUpdated"] = now_iso()
        atomic_write(checkpoint_path, cp)
    except Exception as e:
        # non-fatal checkpoint error
        pass

    return (start_at, count, None)

def process_project(cfg, project, workers):
    page_size = cfg.get("page_size", 50)
    out_dir = cfg.get("output_dir", "outputs")
    checkpoint_path = cfg.get("checkpoint_file", "checkpoints/checkpoints.json")
    ensure_dir_for_file(out_dir + "/" + project + "_raw.ndjson")
    out_path = os.path.join(out_dir, f"{project}_raw.ndjson")

    checkpoint = read_checkpoint(checkpoint_path)
    start_at = checkpoint.get(project, {}).get("startAt", 0)

    # First request to get total
    session = requests.Session()
    session.headers.update({"User-Agent": cfg.get("user_agent", "Apache-Jira-Scraper/1.0")})
    params = {
        "jql": f"project = {project} ORDER BY created ASC",
        "startAt": start_at,
        "maxResults": 1,
        "fields": "id",
    }
    url = jql_search_url(cfg["jira_base_url"])
    try:
        resp = retry_request(session, "GET", url, params=params, timeout=cfg.get("timeout_seconds",15), max_retries=cfg.get("max_retries",6))
    except Exception as e:
        print(f"[{project}] initial total fetch failed: {e}")
        return
    data = safe_json(resp)
    if not data or "total" not in data:
        print(f"[{project}] Unable to determine total; aborting project.")
        return
    total = data.get("total", 0)
    if start_at >= total:
        print(f"[{project}] nothing to do; startAt {start_at} >= total {total}")
        return

    offsets = list(range(start_at, total, page_size))

    # Rate limit coordination primitives
    rate_lock = threading.Lock()
    last_request_time = {'ts': 0.0}
    file_lock = threading.Lock()

    # Create a session per thread via requests.Session() used inside worker
    results = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futures = []
        for s in offsets:
            futures.append(ex.submit(fetch_page, requests.Session(), cfg, project, s, page_size, rate_lock, last_request_time, file_lock, out_path, checkpoint_path))
        for fut in as_completed(futures):
            try:
                start_at_fetched, count, err = fut.result()
                if err:
                    print(f"[{project}] page {start_at_fetched} error: {err}")
                else:
                    print(f"[{project}] page {start_at_fetched} fetched ({count} issues)")
            except Exception as e:
                print(f"[{project}] worker exception: {e}")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default=DEFAULT_CONFIG)
    parser.add_argument("--workers", type=int, default=None, help="Override number of workers per project")
    args = parser.parse_args()
    cfg = load_config(args.config)
    cfg_workers = cfg.get("workers", 1)
    checkpoint_file = cfg.get("checkpoint_file", "checkpoints/checkpoints.json")
    os.makedirs(os.path.dirname(checkpoint_file), exist_ok=True)
    # iterate projects
    for project in cfg.get("projects", []):
        workers = args.workers or cfg_workers or 1
        print(f"Processing project {project} with {workers} workers")
        process_project(cfg, project, workers)
    print("All done.")

if __name__ == '__main__':
    main()
