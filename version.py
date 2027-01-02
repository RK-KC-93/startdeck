import re

APP_NAME = "StartDeck"
VERSION = "0.1.1+12"
CHANNEL = "prerelease"
GITHUB_REPO = "RK-KC-93/startdeck"


def parse_version(tag):
    """Parse version string like 'v0.0.1+1' or '0.1.0' into a comparable 4-tuple."""
    s = str(tag or "").strip()
    if s.lower().startswith("v"):
        s = s[1:]
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)(?:[\.+](\d+))?", s)
    if not m:
        return (0, 0, 0, 0)
    return (
        int(m.group(1)),
        int(m.group(2)),
        int(m.group(3)),
        int(m.group(4) or 0),
    )


def apk_version_code(tag=None):
    maj, mn, pat, bld = parse_version(tag or VERSION)
    return maj * 1000000 + mn * 10000 + pat * 100 + bld
