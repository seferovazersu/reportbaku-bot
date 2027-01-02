"""Shared editorial policy for manual and collected news."""
import re
import unicodedata
from urllib.parse import urlsplit

_NAMES = ("AZƏRTAC", "AZERTAC", "APA", "Trend", "Report", "Oxu", "Publika",
          "Qafqazinfo", "Xəzər Xəbər", "Baku TV", "AzTV", "İctimai TV",
          "Musavat", "Interfax", "BBC", "Reuters", "Sputnik", "Xinhua",
          "Lent", "Qafqaz info", "Haber Global", "CNN Türk", "NTV", "Anadolu Ajansı")
_DOMAIN = r"(?:[\w-]+\.)+(?:az|com|net|org|tv|info|news|ru|tr|uk)"
_NAME = r"(?:" + _DOMAIN + "|" + "|".join(map(re.escape, sorted(_NAMES,key=len,reverse=True))) + r")"
_PREFIX = re.compile(r"(^|(?<=[.!?])\s+|\n+)(\s*)(" + _NAME + r")\s+(?:xəbər verir ki|xəbər verib ki|məlumat verir ki|yazır ki|bildirir ki|bildirib ki|məlumatına görə|xəbərinə görə|xəbərinə istinadən|məlumatına istinadən|xəbər verir|xəbər verib|yazır|bildirir|bildirib)\s*[,;:]?\s+", re.I)
_CREDIT = re.compile(r"(?im)^\s*(?:[📎🔗]\s*)?mənbə\s*[:\-–—]\s*([^\n]+)\s*$")
# A standalone attribution sentence, not a statement of fact or direct quotation.
_STANDALONE_CREDIT = re.compile(
    r'(?im)^[ \t]*Bu barədə[ \t]+["“«](?P<name>[^"”»\n]{1,100})["”»]'
    r'(?:ya|yə|a|ə)?[ \t]+istinadən[ \t]+(?:xəbər veririk|məlumat veririk)'
    r'[.!]?[ \t]*$')
_QUOTE = re.compile(r'«[^»]*»|“[^”]*”|"[^"\n]*"')

def normalized(text):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC",text or "").replace("İ","i").lower()))

# Explicit references and common possessive/dative spellings. Never infer
# a publisher from a person's name or an arbitrary mention in the article.
_SUFFIX = r"['’\-]?(?:nın|nin|nun|nün|ın|in|un|ün|ya|yə|a|ə)"
_DOMAIN_CREDIT = re.compile(
    r"(?im)(^|(?<=[.!?])\s+)(?:Bu barədə[ \t]+)?"
    r"(?P<name>"+_NAME+r")(?:"+_SUFFIX+r")?[ \t]+"
    r"(?:xəbərinə istinadən|məlumatına istinadən|məlumatına görə|məlumatına əsasən|xəbərinə görə|xəbərinə əsasən|istinadən|xəbər verir ki|xəbər verib ki|məlumat yayıb ki|məlumat verir ki|bildirir ki|yazır ki|xəbər verir|xəbər verib|məlumat yayıb|bildirib|yazıb|yazır|bildirir|məlumat verir)"
    r"(?:[ \t]+(?:xəbər veririk|məlumat veririk|xəbər verir|bildirilir))?[ \t]*[,.:;]?[ \t]*")
_NAMED_CREDIT = re.compile(
    r'(?im)^[ \t]*(?:Bu barədə[ \t]+)?["“«]?(?P<name>'+_NAME+r'|Haber Global|CNN Türk|NTV|Anadolu Ajansı)["”»]?'
    r'(?:'+_SUFFIX+r')?[ \t]+(?:xəbərinə |məlumatına )?istinadən'
    r'(?:[ \t]+(?:xəbər veririk|məlumat veririk))?[.!]?[ \t]*$')
_TRAILING_DOMAIN = re.compile(r"(?im)^[ \t]*(?:🔗[ \t]*)?(?P<name>(?:https?://)?"+_DOMAIN+r"(?:/[^\s]*)?)[ \t]*[.]?[ \t]*$")
_TRAILING_NAME = re.compile(r"(?im)(?:^[ \t]*|(?<=[.!?])[ \t]+)[–—-][ \t]*(?P<name>"+_NAME+r")[ \t]*[.]?[ \t]*$")

_BARE_PUBLISHER = re.compile(
    r"(?im)^[ \t]*(?:[📎🔗]\s*)?(?P<name>" + _NAME + r")[ \t]*[.]?[ \t]*$")
# Quoted outlet name followed by an attribution, not a quotation of speech.
_QUOTED_PUBLISHER = re.compile(
    r'(?im)(^|(?<=[.!?])\s+)(?:Bu barədə[ \t]+)?["“«](?P<name>'+_NAME+r')["”»]'
    r'(?:'+_SUFFIX+r')?[ \t]+(?:məlumatına görə|məlumatına əsasən|xəbərinə görə|xəbərinə istinadən|istinadən|xəbər verir ki|bildirir ki|yazır ki)'
    r'(?:[ \t]+(?:xəbər veririk|məlumat veririk))?[ \t]*[,.:;]?[ \t]*')

def clean_source_name(value):
    value = (value or "").strip().strip('“”«»"').strip()
    if re.match(r"https?://", value, re.I):
        try:
            value = urlsplit(value).hostname or ""
        except ValueError:
            return ""
    elif "/" in value and re.match(_DOMAIN+r"/", value, re.I):
        value = value.split("/",1)[0]
    if value.lower().startswith("www."):
        value = value[4:]
    return value.rstrip(".").strip()[:120]

def source_name(text):
    text = text or ""
    for pattern in (_CREDIT, _STANDALONE_CREDIT, _NAMED_CREDIT, _QUOTED_PUBLISHER, _DOMAIN_CREDIT, _PREFIX):
        m = pattern.search(text)
        if m:
            return clean_source_name(m.groupdict().get("name") or m.group(3 if pattern is _PREFIX else 1))
    for pattern in (_TRAILING_DOMAIN, _TRAILING_NAME, _BARE_PUBLISHER):
        matches = list(pattern.finditer(text))
        if matches and not text[matches[-1].end():].strip():
            return clean_source_name(matches[-1].group("name"))
    return ""

def store_source(entry, text, replace=False):
    """Capture provenance before the text goes through OCR/AI/credit removal."""
    if entry.get("viewer_source") or entry.get("trend_source"):
        return
    name = source_name(text)
    if name:
        entry.update(src_name=name, source_note="Mənbə: "+name, custom_source="Mənbə: "+name)
    elif replace:
        for key in ("src_name","source_note","custom_source"):
            entry.pop(key,None)

def strip_news_credit(text):
    """Only remove editorial boilerplate, not factual sentences or quotes."""
    text = _NAMED_CREDIT.sub("", _STANDALONE_CREDIT.sub("", _CREDIT.sub("", text or "")))
    for pattern in (_TRAILING_DOMAIN, _TRAILING_NAME, _BARE_PUBLISHER):
        matches = list(pattern.finditer(text))
        if matches and not text[matches[-1].end():].strip():
            text = text[:matches[-1].start()]
    def substitute(m):
        return m.group(1) + m.group(2) + "Məlumata görə, "
    def domain_sub(m):
        # Preserve the following factual clause and its uncertainty.
        return m.group(1) + ("Məlumata görə, " if text[m.end():].split("\n",1)[0].strip() else "")
    quote_ranges = [(m.start(), m.end()) for m in _QUOTE.finditer(text)]
    text = _QUOTED_PUBLISHER.sub(lambda m: m.group(0) if any(a < m.start() < b for a,b in quote_ranges) else domain_sub(m), text)
    quote_ranges = [(m.start(), m.end()) for m in _QUOTE.finditer(text)]
    text = _DOMAIN_CREDIT.sub(lambda m: m.group(0) if any(a <= m.start() < b for a,b in quote_ranges) else domain_sub(m), text)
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
    return clean_source_name(re.sub(r"^\s*Mənbə\s*:\s*", "", value, flags=re.I))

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
    if not entry.get("preserve_text"):
        caption = strip_news_credit(caption)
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
