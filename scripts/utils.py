"""
utils.py - robust HTTP helpers, checkpointing, HTML stripper, logging helper.
"""
import time, json, os, random
from typing import Optional
import requests
from datetime import datetime

def now_iso():
    return datetime.utcnow().isoformat() + "Z" if hasattr(datetime, 'utcnow') else datetime.utcnow().isoformat() + "Z"

def atomic_write(path: str, data: dict):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)

def read_checkpoint(path: str) -> dict:
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            # corrupted checkpoint - move aside and return empty
            bak = path + ".bak"
            try:
                os.replace(path, bak)
            except Exception:
                pass
            return {}
    return {}

def strip_html_to_text(html_text: Optional[str]) -> str:
    if not html_text:
        return ""
    text = __import__("html").unescape(html_text)
    import re
    text = re.sub(r'(?is)<(script|style).*?>.*?(</\1>)', '', text)
    text = re.sub(r'(?i)<br\s*/?>', '\n', text)
    text = re.sub(r'(?i)</p\s*>', '\n', text)
    text = re.sub(r'<[^>]+>', '', text)
    text = re.sub(r'\s+\n', '\n', text)
    text = re.sub(r'\n\s+', '\n', text)
    text = re.sub(r'[ \t]{2,}', ' ', text)
    return text.strip()

class RateLimitException(Exception):
    pass

def retry_request(session: requests.Session, method: str, url: str, *, params=None, headers=None, timeout: int = 15, max_retries: int = 6, min_request_interval: float = 0.0):
    """
    Robust request with handling for 429, 5xx, network timeouts.
    Honors 'Retry-After' header when present.
    """
    backoff_base = 1.0
    attempt = 0
    last_exc = None
    while attempt < max_retries:
        attempt += 1
        try:
            resp = session.request(method, url, params=params, headers=headers, timeout=timeout)
        except requests.RequestException as e:
            last_exc = e
            sleep = backoff_base * (2 ** (attempt - 1)) + random.random() * 0.5
            time.sleep(sleep)
            continue

        # Respect minimal interval (simple politeness) - caller can still wait as needed
        if resp.status_code == 200:
            return resp
        if resp.status_code == 429:
            retry_after = resp.headers.get("Retry-After")
            if retry_after:
                try:
                    wait = int(retry_after)
                except Exception:
                    try:
                        from email.utils import parsedate_to_datetime
                        dt = parsedate_to_datetime(retry_after)
                        wait = max(1, int((dt - datetime.utcnow()).total_seconds()))
                    except Exception:
                        wait = backoff_base * (2 ** (attempt - 1))
            else:
                wait = backoff_base * (2 ** (attempt - 1)) + random.random()
            time.sleep(wait)
            last_exc = RateLimitException(f"429 received, waited {wait}s")
            continue
        if 500 <= resp.status_code < 600:
            wait = backoff_base * (2 ** (attempt - 1)) + random.random()
            time.sleep(wait)
            last_exc = Exception(f"Server error: {resp.status_code}")
            continue
        return resp

    raise last_exc or Exception("Max retries exceeded")

def safe_json(resp):
    try:
        return resp.json()
    except Exception:
        return None

def ensure_dir_for_file(path: str):
    d = os.path.dirname(path)
    if d and not os.path.exists(d):
        os.makedirs(d, exist_ok=True)
