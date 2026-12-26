"""Only whole, unambiguous desktop commands qualify for local execution."""
import re

_SITES = {
    "youtube": "www.youtube.com", "google": "www.google.com",
    "instagram": "www.instagram.com", "gmail": "mail.google.com",
    "github": "github.com", "facebook": "www.facebook.com",
    "linkedin": "www.linkedin.com", "wikipedia": "www.wikipedia.org",
}
_BROWSERS = r"google chrome|chrome|edge|microsoft edge|firefox|ego lite|eco lite|brave|opera|vivaldi"
_VOL_MAP = {
    "volume up": ("computer_settings", {"action": "volume_up"}),
    "turn up the volume": ("computer_settings", {"action": "volume_up"}),
    "volume down": ("computer_settings", {"action": "volume_down"}),
    "turn down the volume": ("computer_settings", {"action": "volume_down"}),
    "mute volume": ("computer_settings", {"action": "volume_mute"}),
    "mute sound": ("computer_settings", {"action": "volume_mute"}),
    "unmute volume": ("computer_settings", {"action": "volume_unmute"}),
    "unmute sound": ("computer_settings", {"action": "volume_unmute"}),
}


def route(text):
    from core.appidentity import ALIASES
    text = " ".join(text.lower().split()).rstrip(".!")
    if text in _VOL_MAP:
        return _VOL_MAP[text]
    srch = re.fullmatch(r"(?:please )?(skydive|search(?: for)?|look up) (.+?)(?: please)?", text)
    if srch:
        verb, q = srch.groups()
        q = q.strip()
        if q and not q.startswith(("file:", "http://", "https://")):
            return "web_search", {"query": q, "mode": "skydive" if verb == "skydive" else "search"}
    match = re.fullmatch(r"(?:please )?(open|launch|close|go to) (.+?)(?: please)?", text)
    if not match:
        return None
    verb, name = match.groups()
    if verb == "close":
        # Only browser window closure has a guaranteed no-termination path.
        if re.fullmatch(_BROWSERS, name):
            return "computer_control", {"action": "close_app", "app_name": name}
        return None
    site = re.fullmatch(rf"([a-z0-9.-]+)(?: in ({_BROWSERS}))?", name)
    if site:
        host, browser = site.groups()
        host = _SITES.get(host, host)
        if re.fullmatch(r"(?:[a-z0-9][a-z0-9-]*\.)+[a-z]{2,24}", host):
            args = {"action": "go_to", "url": "https://" + host + "/"}
            if browser:
                args["browser"] = browser
            return "browser_control", args
    if name in ALIASES and verb != "go to":
        return "open_app", {"app_name": name}
    return None
