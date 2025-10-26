"""
transform.py - Convert raw ndjson (Jira issue JSON) to structured JSONL for LLM training.
Produces per-issue objects with metadata, plain-text description/comments, and derived tasks (summary, classification, qna skeleton).
"""
import sys, json, argparse, re
from utils import strip_html_to_text

def truncate(text, max_len=256):
    if not text:
        return ""
    if len(text) <= max_len:
        return text
    # try to cut at nearest sentence or space
    cut = text[:max_len]
    last_dot = cut.rfind('.')
    if last_dot > max_len//2:
        return cut[:last_dot+1]
    last_space = cut.rfind(' ')
    if last_space > max_len//2:
        return cut[:last_space] + " ..."
    return cut + " ..."

def is_bug(issue):
    # heuristic: issue type or labels
    fields = issue.get("fields", {})
    issuetype = fields.get("issuetype", {}).get("name", "") or ""
    labels = [l.lower() for l in fields.get("labels") or []]
    if "bug" in issuetype.lower() or "bug" in labels:
        return True
    return False

def extract_comments(issue):
    fields = issue.get("fields", {})
    comments = []
    # Jira may include comments under fields.comment.comments
    comment_block = fields.get("comment", {})
    entries = comment_block.get("comments") if isinstance(comment_block, dict) else []
    for c in entries or []:
        body = c.get("body") or ""
        author = c.get("author", {}).get("displayName") or c.get("author", {}).get("name") or c.get("author", {}).get("key")
        comments.append({
            "author": author,
            "created": c.get("created"),
            "body": strip_html_to_text(body)
        })
    return comments

def build_qna(description_text, comments):
    qna = []
    # Q: What is the issue? A: first sentence of description
    first_para = ""
    if description_text:
        first_para = description_text.split("\n\n")[0]
    qna.append({"q":"What is the reported issue?", "a": truncate(first_para, max_len=400)})
    # Q: Steps to reproduce? try to find 'Steps to reproduce' or 'Reproducible' in text
    repro = ""
    m = re.search(r"(steps to reproduce:|steps to reproduce|reproducible:|how to reproduce:)(.*?)(\n\n|\Z)", description_text, re.I|re.S)
    if m:
        repro = m.group(2).strip()
    else:
        # try to find lines starting with 1. or - that mention reproduce
        repro = ""
    qna.append({"q":"How to reproduce the issue (if provided)?", "a": truncate(repro or "Not provided", max_len=400)})
    # include one comment-based QA: last comment summary
    if comments:
        last = comments[-1]
        qna.append({"q":"Latest comment summary", "a": truncate(last.get("body",""), max_len=300)})
    return qna

def transform_line(line):
    try:
        issue = json.loads(line)
    except Exception:
        return None
    key = issue.get("key")
    fields = issue.get("fields", {}) or {}
    desc_raw = fields.get("description") or ""
    desc = strip_html_to_text(desc_raw)
    comments = extract_comments(issue)
    obj = {
        "id": key,
        "project": (key.split('-')[0] if key else None),
        "title": fields.get("summary"),
        "status": fields.get("status", {}).get("name"),
        "priority": fields.get("priority", {}).get("name") if fields.get("priority") else None,
        "reporter": {
            "displayName": fields.get("reporter", {}).get("displayName"),
            "accountId": fields.get("reporter", {}).get("accountId") or fields.get("reporter", {}).get("name")
        } if fields.get("reporter") else None,
        "assignee": {
            "displayName": fields.get("assignee", {}).get("displayName"),
            "accountId": fields.get("assignee", {}).get("accountId") or fields.get("assignee", {}).get("name")
        } if fields.get("assignee") else None,
        "labels": fields.get("labels") or [],
        "components": [c.get("name") for c in (fields.get("components") or [])],
        "created_at": fields.get("created"),
        "updated_at": fields.get("updated"),
        "description": desc,
        "comments": comments,
        "derived": {
            "summary": truncate(desc.split('\n\n')[0] if desc else "", max_len=256),
            "classification": {
                "is_bug": is_bug(issue)
            },
            "qna_pairs": build_qna(desc, comments)
        }
    }
    return obj

def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("input", help="Raw ndjson file path")
    parser.add_argument("output", help="Output jsonl path")
    args = parser.parse_args()
    with open(args.input, "r", encoding="utf-8") as fin, open(args.output, "w", encoding="utf-8") as fout:
        for line in fin:
            out = transform_line(line)
            if out:
                fout.write(json.dumps(out, ensure_ascii=False) + "\n")

if __name__ == '__main__':
    main()
