import json
import os
import re
import sys
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

SEEN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seen_jobs.json")
HEADERS = {"User-Agent": "Mozilla/5.0"}

# A job title must contain one of these words to trigger an alert
KEYWORDS = re.compile(
    r"working student|werkstudent|werkstudier|\bintern\b|internship|praktik", re.I
)

ZALANDO_URL = (
    "https://jobs.zalando.com/en/jobs?location=Germany&level=Early+Careers"
    "&level=Internships+%26+Working+Students"
)

# {page} is replaced by 1, 2, 3 ... The search is "werkstudent" within 50 km of Berlin.
AUTOBAHN_URL = (
    "https://jobs.autobahn.de/jobportal?tx_kesearch_pi1%5Bsword%5D=werkstudent"
    "&tx_kesearch_pi1%5Bpage%5D={page}"
    "&tx_kesearch_pi1%5BsortByField%5D=score&tx_kesearch_pi1%5BsortByDir%5D=desc"
    "&tx_kesearch_pi1%5BresetFilters%5D=0&tx_kesearch_pi1%5BshowMap%5D="
    "&tx_kesearch_pi1%5Bfilter_20%5D=&tx_kesearch_pi1%5Bfilter_21%5D="
    "&tx_kesearch_pi1%5Bfilter%5D%5Bdistancesearch-zip%5D=10115"
    "&tx_kesearch_pi1%5Bfilter%5D%5Bdistancesearch-place%5D=Berlin"
    "&tx_kesearch_pi1%5Bfilter%5D%5Bdistancesearch-radius%5D=50"
)


def get_html(url):
    response = requests.get(url, headers=HEADERS, timeout=30)
    response.raise_for_status()
    return response.text


# ---------- One function per company. Each returns {job_id: {title, location, link}} ----------

def fetch_zalando():
    soup = BeautifulSoup(get_html(ZALANDO_URL), "html.parser")
    jobs = {}
    for a in soup.find_all("a", href=re.compile(r"/en/jobs/\d+-")):
        job_id = re.search(r"/jobs/(\d+)-", a["href"]).group(1)
        # Card text: "<title> <category> View job <city> View job View job"
        parts = a.get_text(" ", strip=True).split("View job")
        jobs[job_id] = {
            "title": parts[0].strip(),
            "location": parts[1].strip() if len(parts) > 1 else "",
            "link": urljoin(ZALANDO_URL, a["href"]),
        }
    return jobs


def fetch_autobahn():
    jobs = {}
    for page in range(1, 16):  # safety limit: at most 15 pages
        url = AUTOBAHN_URL.format(page=page)
        soup = BeautifulSoup(get_html(url), "html.parser")
        found = {}
        for a in soup.find_all("a", href=re.compile(r"/job/\d+-")):
            job_id = re.search(r"/job/(\d+)-", a["href"]).group(1)
            # Some links show the path as text, so prefer the title attribute
            title = (a.get("title") or a.get_text(" ", strip=True)).strip()
            if title.startswith("/job/"):
                title = ""
            entry = found.setdefault(
                job_id, {"title": "", "location": "", "link": urljoin(url, a["href"])}
            )
            if title and not entry["title"]:
                entry["title"] = title
        for job_id, entry in found.items():
            if not entry["title"]:  # fall back to the readable part of the link
                slug = re.search(r"/job/\d+-([^/?#]+)", entry["link"]).group(1)
                entry["title"] = slug.replace("-", " ")
        if not set(found) - set(jobs):  # nothing new on this page: we are done
            break
        jobs.update(found)
    return jobs


# need_berlin: Zalando's list covers all of Germany, so we check the city.
# Autobahn's search is already limited to 50 km around Berlin.
COMPANIES = [
    {"key": "zalando", "name": "Zalando", "fetch": fetch_zalando, "need_berlin": True},
    {"key": "autobahn", "name": "Autobahn", "fetch": fetch_autobahn, "need_berlin": False},
]


# ---------- Shared parts ----------

def is_match(job, need_berlin):
    if not KEYWORDS.search(job["title"]):
        return False
    if need_berlin:
        return "berlin" in (job["location"] + " " + job["title"]).lower()
    return True


def notify(message):
    """Send a Telegram message. If no token is set, just print it."""
    token = os.environ.get("TELEGRAM_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print("ALERT:\n" + message + "\n")
        return
    response = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data={"chat_id": chat_id, "text": message},
        timeout=30,
    )
    response.raise_for_status()


def load_seen():
    if not os.path.exists(SEEN_FILE):
        return set()
    with open(SEEN_FILE) as f:
        ids = json.load(f)
    # Old format (plain numbers) belonged to Zalando: convert to "zalando:123"
    return {i if ":" in i else "zalando:" + i for i in ids}


def save_seen(seen):
    with open(SEEN_FILE, "w") as f:
        json.dump(sorted(seen), f)


def main():
    seen = load_seen()
    any_failed = False

    for company in COMPANIES:
        key, name = company["key"], company["name"]
        try:
            jobs = company["fetch"]()
        except Exception as error:  # one broken site must not stop the others
            print(f"{name}: FAILED - {error}")
            any_failed = True
            continue

        print(f"{name}: found {len(jobs)} jobs")
        # A company we have never seen before is recorded silently (no alert flood)
        first_run = not any(s.startswith(key + ":") for s in seen)

        for job_id, job in jobs.items():
            seen_id = f"{key}:{job_id}"
            if seen_id in seen:
                continue
            if not first_run and is_match(job, company["need_berlin"]):
                lines = [f"New {name} job: {job['title']}", job["location"], job["link"]]
                notify("\n".join(line for line in lines if line))
            seen.add(seen_id)

    save_seen(seen)
    if any_failed:
        sys.exit(1)  # makes the GitHub run show red, so GitHub emails you


if __name__ == "__main__":
    main()
