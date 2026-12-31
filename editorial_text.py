"""Shared editorial policy for manual and collected news."""
import re
import unicodedata

_NAMES = ("AZƏRTAC", "AZERTAC", "APA", "Trend", "Report", "Oxu", "Publika",
          "Qafqazinfo", "Xəzər Xəbər", "Baku TV", "AzTV", "İctimai TV",
          "Musavat", "Interfax", "BBC", "Reuters", "Sputnik", "Xinhua")
_DOMAIN = r"(?:[\w-]+\.)+(?:az|com|net|org|tv|info|news|ru|tr|uk)"
_NAME = r"(?:" + _DOMAIN + "|" + "|".join(map(re.escape, sorted(_NAMES,key=len,reverse=True))) + r")"
_PREFIX = re.compile(r"(^|(?<=[.!?])\s+|\n+)(\s*)(" + _NAME + r")\s+(?:xəbər verir ki|xəbər verib ki|məlumat verir ki|yazır ki|bildirir ki|bildirib ki|məlumatına görə|xəbərinə görə|xəbərinə istinadən|məlumatına istinadən|xəbər verir|xəbər verib|yazır|bildirir|bildirib)\s*[,;:]?\s+", re.I)
_CREDIT = re.compile(r"(?im)^\s*(?:📎\s*)?mənbə\s*[:\-]\s*([^\n]+)\s*$")
# A standalone attribution sentence, not a statement of fact or direct quotation.
_STANDALONE_CREDIT = re.compile(
    r'(?im)^[ \t]*Bu barədə[ \t]+["“«](?P<name>[^"”»\n]{1,100})["”»]'
    r'(?:ya|yə|a|ə)?[ \t]+istinadən[ \t]+(?:xəbər veririk|məlumat veririk)'
    r'[.!]?[ \t]*$')
_QUOTE = re.compile(r'«[^»]*»|“[^”]*”|"[^"\n]*"')

def normalized(text):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC",text or "").replace("İ","i").lower()))

def source_name(text):
    m = _CREDIT.search(text or "")
    if m:
        return m.group(1).strip()[:120]
    m = _STANDALONE_CREDIT.search(text or "")
    if m:
        return m.group("name").strip()[:120]
    m = _PREFIX.search(text or "")
    return m.group(3).strip() if m else ""

def strip_news_credit(text):
    """Only remove editorial boilerplate, not entire factual sentences or quotes."""
    text = _STANDALONE_CREDIT.sub("", _CREDIT.sub("", text or ""))
    def substitute(m):
        return m.group(1) + m.group(2) + "Məlumata görə, "
    # Do not alter direct quotations (including site names in them).
    parts = _QUOTE.split(text)
    quotes = _QUOTE.findall(text)
    return "".join(_PREFIX.sub(substitute, p) + (quotes[i] if i < len(quotes) else "") for i,p in enumerate(parts)).strip()

def remove_heading(body, *headings):
    """Remove an exact repeated heading on its own line; never discard a factual paragraph."""
    body = (body or "").strip()
    keys = {normalized(h) for h in headings if h}
    while body:
        first, sep, remaining = body.partition("\n")
        if normalized(first) not in keys:
            break
        if not sep:
            return ""
        body = remaining.strip()
    return body

def source_label(entry):
    """Metadata is independent of the decision to display an attribution."""
    value = entry.get("src_name") or entry.get("source_note") or entry.get("custom_source") or ""
    return re.sub(r"^\s*Mənbə\s*:\s*", "", value, flags=re.I).strip()

def citation_line(entry, selected=None):
    if selected is None:
        selected = entry.get("with_source", entry.get("show_source", False))
    name = source_label(entry)
    if not selected or not name:
        return ""
    brand = "BakuZoom" if entry.get("account") == "bz" else "ReportBaku"
    return f"{brand}, {name} xəbərinə istinadən."

def apply_citation(caption, entry, selected=None):
    """Idempotent final source choice; leave special viewer/trend credits alone."""
    if entry.get("viewer_source") or entry.get("trend_source"):
        return caption
    name = source_label(entry)
    if not name:
        return caption
    lines = {f"{brand}, {name} xəbərinə istinadən." for brand in ("ReportBaku","BakuZoom")}
    lines.add("Mənbə: " + name)
    # Only remove generated citation lines; for protected raw text the original source note stays.
    if entry.get("preserve_text"):
        old = entry.get("generated_source_line") or ""
        if old and caption.endswith("\n\n"+old):
            caption = caption[:-len(old)-2]
    else:
        caption = "\n\n".join(p for p in caption.split("\n\n") if p.strip() not in lines)
    line = citation_line(entry, selected)
    return "\n\n".join(p for p in (caption, line) if p)

def ordinary_body(entry, body):
    if entry.get("preserve_text"):
        return body
    return remove_heading(strip_news_credit(body), entry.get("headline"))
