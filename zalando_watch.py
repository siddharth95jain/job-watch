import json
import os
import re
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

# The filtered Zalando page: Germany + Early Careers
URL = "https://jobs.zalando.com/en/jobs?location=Germany&level=Early+Careers&level=Internships+%26+Working+Students"
SEEN_FILE = "seen_jobs.json"  # remembers job IDs we have already seen

# A job must match one of these words in its title
KEYWORDS = re.compile(r"working student|werkstudent|\bintern\b|internship|praktik", re.I)


def fetch_jobs():
    """Download the page and return {job_id: {title, location, link}}."""
    response = requests.get(URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")

    jobs = {}
    # Every job card is a link like /en/jobs/2726272-Intern-Buying-...
    for a in soup.find_all("a", href=re.compile(r"/en/jobs/\d+-")):
        job_id = re.search(r"/jobs/(\d+)-", a["href"]).group(1)
        # Card text looks like: "<title> <category> View job <city> View job View job"
        parts = a.get_text(" ", strip=True).split("View job")
        title = parts[0].strip()
        location = parts[1].strip() if len(parts) > 1 else ""
        jobs[job_id] = {
            "title": title,
            "location": location,
            "link": urljoin(URL, a["href"]),
        }
    return jobs


def notify(message):
    """Send a Telegram message. If no token is set, just print it."""
    token = os.environ.get("TELEGRAM_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print("ALERT:\n" + message + "\n")
        return
    requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data={"chat_id": chat_id, "text": message},
        timeout=30,
    )


def main():
    first_run = not os.path.exists(SEEN_FILE)
    seen = set()
    if not first_run:
        with open(SEEN_FILE) as f:
            seen = set(json.load(f))

    jobs = fetch_jobs()
    print(f"Found {len(jobs)} jobs on the page")

    for job_id, job in jobs.items():
        if job_id in seen:
            continue  # already known, ignore
        is_match = KEYWORDS.search(job["title"]) and "berlin" in (
            job["location"] + job["title"]
        ).lower()
        # On the very first run we only record jobs, so you don't get spammed
        if is_match and not first_run:
            notify(f"New Zalando job: {job['title']}\n{job['location']}\n{job['link']}")

    # Remember everything we have seen, matching or not
    seen.update(jobs.keys())
    with open(SEEN_FILE, "w") as f:
        json.dump(sorted(seen), f)


if __name__ == "__main__":
    main()
