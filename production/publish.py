"""Publish a verified main commit for Polyboard. Never import deployment code from the checkout."""
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

REPO = os.environ.get("POLYBOARD_REPO", "AsteroidusTv/polyboard")
BRANCH = os.environ.get("POLYBOARD_BRANCH", "main")
WORKFLOW = os.environ.get("POLYBOARD_WORKFLOW", "checks.yml")
REQUIRED_JOB = os.environ.get("POLYBOARD_REQUIRED_JOB", "checks")
REMOTE = "https://github.com/" + REPO + ".git"
API = "https://api.github.com/repos/" + REPO + "/actions"

APP_ROOT = Path(os.environ.get("POLYBOARD_APP_ROOT", "/home/achille/apps/polyboard"))
LIVE = Path(os.environ.get("POLYBOARD_LIVE_DIR", str(APP_ROOT / "app")))
RELEASES = Path(os.environ.get("POLYBOARD_RELEASES_DIR", str(APP_ROOT / "releases")))
LOCK_FILE = Path(os.environ.get("POLYBOARD_LOCK_FILE", str(RELEASES / "publish.lock")))

DASHBOARD_SERVICE = os.environ.get("POLYBOARD_DASHBOARD_SERVICE", "polymarket-dashboard.service")
REVIEW_SERVICE = os.environ.get("POLYBOARD_REVIEW_SERVICE", "")
DASHBOARD_URL = os.environ.get("POLYBOARD_DASHBOARD_URL", "http://127.0.0.1:4312").rstrip("/")
REVIEW_URL = os.environ.get("POLYBOARD_REVIEW_URL", "http://127.0.0.1:4313").rstrip("/")
PUBLIC_URL = os.environ.get("POLYBOARD_PUBLIC_URL", "").rstrip("/")
RETAIN_RELEASES = int(os.environ.get("POLYBOARD_RETAIN_RELEASES", "4"))

SHA_RE = re.compile(r"[a-f0-9]{40}")
BODY_OPEN_RE = re.compile(rb"<body\b([^>]*)>")
RUNTIME_DIRS = ("web", "schemas", "trading")


def services():
    return [name for name in (DASHBOARD_SERVICE, REVIEW_SERVICE) if name]


def fetch(url):
    return subprocess.check_output(["/usr/bin/curl", "-fsS", "--max-time", "12", url])


def fetch_status(url):
    result = subprocess.run(
        ["/usr/bin/curl", "-sS", "--max-time", "12", "-w", "\n%{http_code}", url],
        capture_output=True,
        check=True,
    )
    body, _, code = result.stdout.rpartition(b"\n")
    return int(code.decode()), body


def head():
    ref_name = "refs/heads/" + BRANCH
    result = subprocess.check_output(
        ["/usr/bin/git", "ls-remote", "--exit-code", REMOTE, ref_name],
        text=True,
        timeout=30,
    )
    sha, ref = result.split()
    if ref != ref_name or not SHA_RE.fullmatch(sha):
        raise ValueError("Unexpected branch reference")
    return sha


def approved(sha):
    query = f"/workflows/{WORKFLOW}/runs?branch={BRANCH}&event=push&head_sha={sha}&per_page=1"
    runs = json.loads(fetch(API + query))["workflow_runs"]
    if not runs:
        return False
    run = runs[0]
    expected_path = ".github/workflows/" + WORKFLOW
    if not (
        run["head_sha"] == sha
        and run["head_branch"] == BRANCH
        and run["event"] == "push"
        and run["path"] == expected_path
        and run["conclusion"] == "success"
    ):
        return False
    jobs = json.loads(fetch(API + "/runs/" + str(int(run["id"])) + "/jobs"))["jobs"]
    return any(j["name"] == REQUIRED_JOB and j["conclusion"] == "success" for j in jobs)


def current_release(live=None):
    target = LIVE if live is None else Path(live)
    if not target.is_symlink():
        raise RuntimeError(f"Expected {target} to be a symlink to a release directory")
    resolved = target.resolve(strict=True)
    if not resolved.is_dir():
        raise RuntimeError(f"Active release target is not a directory: {resolved}")
    sha_file = resolved / ".release"
    sha = sha_file.read_text(encoding="utf-8").strip() if sha_file.is_file() else resolved.name
    return (sha if SHA_RE.fullmatch(sha) else ""), resolved


def review_enabled_pages(live_dir):
    live = Path(live_dir)
    web_dir = live / "web"
    search_dir = web_dir if web_dir.is_dir() else live
    enabled = set()
    if not search_dir.is_dir():
        return enabled
    for page in search_dir.glob("*.html"):
        if b"data-review-enabled" in page.read_bytes():
            enabled.add(page.name)
    return enabled


def apply_review_attr(release_dir, page_names):
    web_dir = Path(release_dir) / "web"
    for name in sorted(page_names):
        page = web_dir / name
        if not page.is_file():
            continue
        content = page.read_bytes()
        if b"data-review-enabled" in content:
            continue

        def inject(match):
            return b"<body data-review-enabled" + match.group(1) + b">"

        updated, count = BODY_OPEN_RE.subn(inject, content, count=1)
        if count != 1:
            raise RuntimeError(f"Could not find <body> tag in {page}")
        page.write_bytes(updated)


def export_runtime(checkout_dir, target_dir):
    checkout = Path(checkout_dir)
    target = Path(target_dir)
    target.mkdir(parents=True, exist_ok=True)
    py_files = sorted(checkout.glob("*.py"))
    if not py_files or not (checkout / "server.py").is_file():
        raise RuntimeError("Checkout is missing expected runtime Python files")
    for src in py_files:
        shutil.copy2(src, target / src.name)
    for dirname in RUNTIME_DIRS:
        src_dir = checkout / dirname
        if not src_dir.is_dir():
            raise RuntimeError(f"Checkout is missing required directory: {dirname}")
        shutil.copytree(
            src_dir,
            target / dirname,
            ignore=shutil.ignore_patterns("node_modules", "__pycache__", "*.pyc"),
        )


def stage(folder, sha, enabled_pages):
    with tempfile.TemporaryDirectory(dir=folder.parent) as checkout_tmp:
        checkout = Path(checkout_tmp)

        def run(*args):
            subprocess.run(args, cwd=checkout, check=True, timeout=150)

        run("/usr/bin/git", "init", "-q")
        run("/usr/bin/git", "fetch", "-q", "--depth=1", "--no-tags", REMOTE, "refs/heads/" + BRANCH)
        actual = subprocess.check_output(
            ["/usr/bin/git", "rev-parse", "FETCH_HEAD"], cwd=checkout, text=True, timeout=30
        ).strip()
        if actual != sha:
            raise RuntimeError("Remote branch changed during fetch")
        run("/usr/bin/git", "checkout", "-q", "--detach", sha)
        export_runtime(checkout, folder)

    apply_review_attr(folder, enabled_pages)
    (folder / ".release").write_text(sha + "\n", encoding="utf-8")
    py_files = [str(p) for p in sorted(folder.glob("*.py"))]
    subprocess.run(["/usr/bin/python3", "-m", "py_compile", *py_files], check=True, timeout=60)


def restart_command(service):
    return ["/usr/bin/sudo", "-n", "/usr/bin/systemctl", "restart", service]


def check_sudo_permissions():
    for service in services():
        cmd = restart_command(service)
        subprocess.run([*cmd[:2], "-l", *cmd[2:]], check=True, stdout=subprocess.DEVNULL, timeout=15)


def swap_symlink(target_dir):
    tmp_link = LIVE.parent / f".{LIVE.name}.tmp.{os.getpid()}"
    try:
        tmp_link.unlink(missing_ok=True)
        os.symlink(str(target_dir), str(tmp_link))
        os.replace(str(tmp_link), str(LIVE))
    except BaseException:
        tmp_link.unlink(missing_ok=True)
        raise


def restart_services():
    for service in services():
        subprocess.run(restart_command(service), check=True, timeout=60)


def service_active(service):
    result = subprocess.run(
        ["/usr/bin/systemctl", "is-active", "--quiet", service],
        timeout=15,
    )
    return result.returncode == 0


def healthy(expect_review_attr=False):
    for service in services():
        if not service_active(service):
            return False

    index_html = fetch(DASHBOARD_URL + "/")
    if b"portfolio-page" not in index_html:
        return False
    if expect_review_attr and b"data-review-enabled" not in index_html:
        return False

    markets_html = fetch(DASHBOARD_URL + "/markets")
    if b"catalog-suggestion-list" not in markets_html:
        return False

    if REVIEW_SERVICE and REVIEW_URL:
        status, body = fetch_status(REVIEW_URL + "/api/reviews")
        if status != 401 or b"access key" not in body:
            return False

    if PUBLIC_URL:
        public_html = fetch(PUBLIC_URL + "/")
        if b"portfolio-page" not in public_html:
            return False

    return True


def wait_for(expect_review_attr=False, attempts=15):
    for _ in range(attempts):
        try:
            if healthy(expect_review_attr=expect_review_attr):
                return
        except (ValueError, KeyError, subprocess.CalledProcessError):
            pass
        time.sleep(1)
    raise RuntimeError("Health check failed")


def activate(folder, previous_dir, expect_review_attr=False):
    (folder / "previous-release").write_text(str(previous_dir) + "\n", encoding="utf-8")
    try:
        swap_symlink(folder)
        restart_services()
        wait_for(expect_review_attr=expect_review_attr)
    except BaseException:
        (folder / "FAILED").touch()
        swap_symlink(previous_dir)
        restart_services()
        wait_for(expect_review_attr=expect_review_attr)
        raise


def prune_releases(keep_names):
    retained = sorted(
        (
            p
            for p in RELEASES.iterdir()
            if SHA_RE.fullmatch(p.name) and p.is_dir() and not p.is_symlink()
        ),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for old_dir in retained[RETAIN_RELEASES:]:
        if old_dir.name not in keep_names:
            shutil.rmtree(old_dir)


def main():
    os.umask(0o077)
    if os.getuid() == 0:
        raise RuntimeError("Do not run publish.py as root")
    os.environ.update(PATH="/usr/bin:/bin", GIT_TERMINAL_PROMPT="0")
    RELEASES.mkdir(mode=0o750, parents=True, exist_ok=True)

    old_sha, previous_dir = current_release()
    sha = head()
    folder = RELEASES / sha
    if old_sha == sha or (folder / "FAILED").exists() or not approved(sha):
        return

    enabled_pages = review_enabled_pages(previous_dir)
    expect_index_review = "index.html" in enabled_pages
    if not healthy(expect_review_attr=expect_index_review):
        raise RuntimeError("Existing live deployment is not healthy")

    with tempfile.TemporaryDirectory(dir=RELEASES) as tmp:
        staged = Path(tmp) / "candidate"
        stage(staged, sha, enabled_pages)
        LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
        with LOCK_FILE.open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            current_sha, current_dir = current_release()
            if current_dir != previous_dir or current_sha != old_sha or head() != sha or not approved(sha):
                return
            check_sudo_permissions()
            if folder.exists():
                shutil.rmtree(folder)
            staged.rename(folder)
            activate(folder, previous_dir, expect_review_attr=expect_index_review)

    print("Published", sha, flush=True)
    prune_releases({sha, old_sha, previous_dir.name})


if __name__ == "__main__":
    main()
