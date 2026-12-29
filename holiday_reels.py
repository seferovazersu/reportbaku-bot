"""Reels-only, offline holiday graphics. No API, new dependency or publishing action."""
import json
import math
import os
import random
import re
from datetime import date, datetime, timedelta, timezone

from PIL import Image, ImageDraw

# Fixed Azerbaijan occasions. The New Year display interval is editorial, not
# the statutory holiday. 31 December combines its snow with the solidarity flag.
EVENTS = {
    "new_year": ("new_year", None),
    "jan20": ("mourning", (1, 20)),
    "khojaly": ("mourning", (2, 26)),
    "women": ("women", (3, 8)),
    "novruz": ("novruz", None),
    "march31": ("mourning", (3, 31)),
    "may9": ("flag", (5, 9)),
    "independence": ("flag", (5, 28)),
    "salvation": ("flag", (6, 15)),
    "armed_forces": ("flag", (6, 26)),
    "sovereignty": ("flag", (9, 20)),
    "remembrance": ("mourning", (9, 27)),
    "restoration": ("flag", (10, 18)),
    "victory": ("flag", (11, 8)),
    "flag": ("flag", (11, 9)),
    "constitution": ("flag", (11, 12)),
    "revival": ("flag", (11, 17)),
    "solidarity": ("solidarity", (12, 31)),
    "ramadan": ("ramadan", None),
    "qurban": ("qurban", None),
    "mourning": ("mourning", None),
}
# Official 2027 production calendar (Cabinet decision 418, 16 Dec 2026).
# Never reuse lunar holiday dates in another year; future dates are configurable.
LUNAR = {
    "ramadan": (date(2027, 3, 9), date(2027, 3, 10)),
    "qurban": (date(2027, 5, 16), date(2027, 5, 17)),
}
# Azerbaijani stems; conservative text screening, not image/audio analysis.
SENSITIVE = re.compile(
    r"\b(?:ölüm|ölüb|ölən|öldür|öldü|ölməsi|vəfat|mərhum|mərhumə|mərhumu|"
    r"həlak|meyit|cəsəd|şəhid|qəza|toqquşma|faciə|yas|matəm|soyqırım|"
    r"yaral|xəsarət|intihar|qətl|cinayət|zorakılıq|partlayış|yanğın|"
    r"təbii fəlakət|zəlzələ|təcavüz|terror|müharibə|hücum|silahlı|"
    r"infarkt|xəstəlik|itkin|dəfn|məhkəmə|həbs|qanlı|uçqun|döyüş|atəş|işgəncə|istismar|üzgün|narahat)\w*", re.IGNORECASE)


def baku_date():
    return datetime.now(timezone(timedelta(hours=4))).date()


def sensitive_text(*texts):
    return bool(SENSITIVE.search(" ".join(str(x or "") for x in texts).replace("İ", "i").replace("I", "ı").lower()))


def lunar_range(name, today, env):
    try:
        overrides = json.loads(env.get("HOLIDAY_DATES", "") or "{}")
        value = overrides.get(name)
        if value is not None:
            if not isinstance(value, list) or len(value) != 2:
                return False
            start, end = (date.fromisoformat(x) for x in value)
            return start.year == end.year == today.year and start <= today <= end and (end-start).days <= 10
    except (ValueError, TypeError, AttributeError):
        # Invalid configuration cannot accidentally enable an event.
        return False
    start, end = LUNAR[name]
    return start <= today <= end


def active_event(name, day, env):
    if name == "new_year":
        return day.month == 12 or (day.month == 1 and day.day <= 15)
    if name == "novruz":
        return day.month == 3 and 20 <= day.day <= 24
    if name in LUNAR:
        return lunar_range(name, day, env)
    return EVENTS[name][1] == (day.month, day.day)


def select_theme(day=None, *, sensitive=False, text="", env=None):
    """Returns visual theme or None. Explicit off and disallowed themes fail closed."""
    env = os.environ if env is None else env
    day = day or baku_date()
    mode = (env.get("HOLIDAY_MODE") or "off").strip().lower()
    if mode not in ("auto", *EVENTS):
        return None
    disabled = {x.strip().lower() for x in (env.get("HOLIDAY_DISABLED") or "").split(",")}
    def enabled(name):
        return name not in disabled and EVENTS[name][0] not in disabled
    memorial = next((n for n in EVENTS if EVENTS[n][0] == "mourning" and active_event(n, day, env)), None)
    if memorial:
        # Do not show festive graphics on memorial days even in manual mode.
        return "mourning" if enabled(memorial) else None
    if mode == "auto":
        # Specific events win over the broader New Year interval.
        matches = [n for n in EVENTS if n != "new_year" and active_event(n, day, env)]
        name = next(iter(matches), None)
        if name is None and active_event("new_year", day, env):
            name = "new_year"
    else:
        name = mode
    if not name or not enabled(name):
        return None
    theme = EVENTS[name][0]
    if theme != "mourning" and (sensitive or sensitive_text(text)):
        return None
    # If snow is disabled, solidarity can still display the flag.
    if theme == "solidarity":
        if "flag" in disabled and "new_year" in disabled:
            return None
        if "flag" in disabled:
            return "new_year"
        if "new_year" in disabled:
            return "flag"
    return theme


def star(cx, cy, outer, inner, points=8):
    return [(cx + (outer if i % 2 == 0 else inner)*math.cos(i*math.pi/points-math.pi/2),
             cy + (outer if i % 2 == 0 else inner)*math.sin(i*math.pi/points-math.pi/2))
            for i in range(2*points)]


def sprite(size, painter):
    scale = 3
    layer = Image.new("RGBA", (size[0]*scale, size[1]*scale))
    painter(layer, ImageDraw.Draw(layer), scale)
    return layer.resize(size, Image.Resampling.LANCZOS)


def hat():
    def draw(im, d, s):
        def pts(p): return [(int(x*s), int(y*s)) for x,y in p]
        def rect(p): return tuple(int(x*s) for x in p)
        d.polygon(pts([(14,45),(22,20),(37,7),(52,4),(68,11),(79,25),(85,43),(70,47),(26,48)]), fill="#b82032")
        d.polygon(pts([(16,40),(25,17),(39,8),(54,7),(36,24),(46,42)]), fill="#eb4650")
        d.polygon(pts([(23,19),(12,27),(7,43),(23,39),(34,18)]), fill="#ca2937")
        d.rounded_rectangle(rect((18,38,87,53)),radius=7*s,fill="#e3e9f1")
        d.rounded_rectangle(rect((19,37,85,49)),radius=6*s,fill="#fffdf8")
        d.ellipse(rect((1,37,19,55)),fill="#edf2f9"); d.ellipse(rect((2,36,16,49)),fill="#ffffff")
    return sprite((90,56), draw).rotate(10, Image.Resampling.BICUBIC, expand=True)


def ribbon():
    def draw(im,d,s):
        def p(seq): return [(x*s,y*s) for x,y in seq]
        d.polygon(p([(15,4),(26,4),(36,14),(35,23),(13,54),(4,49),(25,19),(25,13),(17,13),(14,19),(35,48),(27,54),(5,23),(5,14)]),fill="#111318",outline="#a4aab5",width=s)
        d.line(p([(16,5),(26,5),(33,15)]), fill="#595e68",width=2*s)
    return sprite((40,58), draw)


def flag_art():
    # 2:1 tricolour with crescent and eight-pointed star.
    def draw(im,d,s):
        for i,c in enumerate(("#00a3df","#ef3340","#509e2f")):
            d.rectangle((0, i*18*s, 108*s-1,(i+1)*18*s-1),fill=c)
        d.ellipse((42*s,18*s,60*s,36*s),fill="white")
        d.ellipse((47*s,19*s,62*s,35*s),fill="#ef3340")
        d.polygon(star(64*s,27*s,7*s,3*s),fill="white")
    return sprite((108,54), draw)


def wave_flag(base, t):
    out = Image.new("RGBA",(base.width,base.height+14))
    for x in range(0,base.width,2):
        dy = round(7+5*math.sin(x/17-t*3.2)*x/base.width)
        out.paste(base.crop((x,0,min(x+2,base.width),base.height)),(x,dy))
    return out


def flowers():
    def draw(im,d,s):
        for x,y,c in ((24,21,"#ed6e95"),(48,13,"#ffe6d4"),(72,24,"#d35078")):
            d.line((48*s,57*s,x*s,y*s),fill="#80bf72",width=3*s)
            for i in range(5):
                a=i*math.tau/5
                cx=(x+9*math.cos(a))*s; cy=(y+9*math.sin(a))*s
                d.ellipse((cx-8*s,cy-8*s,cx+8*s,cy+8*s),fill=c)
            d.ellipse(((x-4)*s,(y-4)*s,(x+4)*s,(y+4)*s),fill="#f9ce6d")
        d.polygon([(38*s,47*s),(19*s,38*s),(28*s,52*s),(48*s,57*s)],fill="#347c45")
        d.polygon([(50*s,49*s),(72*s,38*s),(66*s,53*s),(48*s,57*s)],fill="#4a9e58")
    return sprite((96,60),draw)


def semeni():
    def draw(im,d,s):
        rnd=random.Random(21)
        for _ in range(30):
            x=rnd.randint(24,74); y=rnd.randint(2,28); bend=rnd.randint(-14,14)
            d.line((x*s,48*s,(x+bend//2)*s,23*s,(x+bend)*s,y*s),fill=rnd.choice(("#36934f","#61bd64","#8ed781","#b7e27f")),width=2*s)
        d.rounded_rectangle((19*s,39*s,79*s,58*s),radius=6*s,fill="#865239")
        d.rectangle((19*s,43*s,79*s,49*s),fill="#e13c42")
        d.polygon([(47*s,46*s),(35*s,38*s),(35*s,54*s)],fill="#d42c36")
        d.polygon([(51*s,46*s),(65*s,38*s),(65*s,54*s)],fill="#e64e56")
        d.ellipse((45*s,42*s,54*s,51*s),fill="#ff6c6c")
        for x,y,c in ((9,53,"#e8ab46"),(86,53,"#d96f86")):
            d.ellipse(((x-7)*s,(y-11)*s,(x+7)*s,(y+3)*s),fill=c)
    return sprite((98,62),draw)


def religious(qurban=False):
    def draw(im,d,s):
        d.ellipse((5*s,4*s,55*s,54*s),fill="#e5c278")
        # Transparent inner crescent cutout, not a coloured disk.
        d.ellipse((22*s,1*s,65*s,45*s),fill=(0,0,0,0))
        d.polygon(star(58*s,15*s,9*s,4*s,5),fill="#ffe4a2")
        if qurban:
            # Distinct geometric ornament in gold and emerald (no animal imagery).
            d.polygon(star(77*s,38*s,19*s,10*s),fill="#357c63",outline="#f6dc96",width=s)
            d.polygon(star(77*s,38*s,10*s,5*s),fill="#e8cb7d")
        else:
            d.line((76*s,1*s,76*s,14*s),fill="#bfa365",width=2*s)
            d.polygon([(76*s,10*s),(88*s,22*s),(88*s,48*s),(76*s,57*s),(64*s,48*s),(64*s,22*s)],fill="#d0a54e",outline="#f6dc96",width=s)
            d.rounded_rectangle((69*s,24*s,83*s,44*s),radius=3*s,fill="#ffeabc")
    return sprite((94,60),draw)


class HolidayOverlay:
    """Tiny animated sprite layers only; no full-frame second encode."""
    def __init__(self, theme, brand_end, width=1080):
        self.theme=theme
        self.x=int(brand_end)+18
        self.width=width
        self.hat=hat() if theme in ("new_year","solidarity") else None
        self.flag=flag_art() if theme in ("flag","solidarity") else None
        self.icon={"mourning":ribbon,"women":flowers,"novruz":semeni,
                   "ramadan":religious,"qurban":lambda:religious(True)}.get(theme,lambda:None)()
        rnd=random.Random(1201)
        self.snow=[(rnd.uniform(30,650),rnd.uniform(0,208),rnd.uniform(14,38),
                    rnd.choice((1,1,2,2,3)),rnd.randint(35,125)) for _ in range(45)]

    def background(self,frame,t):
        if not self.hat:
            return
        layer=Image.new("RGBA",(680,208)); d=ImageDraw.Draw(layer)
        for x,y,v,r,a in self.snow:
            yy=(y+t*v)%208; xx=x+7*math.sin(t*.7+y)
            # Avoid date and main media; snow lies behind brand/header.
            d.ellipse((xx-r,yy-r,xx+r,yy+r),fill=(241,247,255,a))
        frame.paste(layer,(0,112),layer)

    def foreground(self,frame,t):
        if self.hat:
            frame.paste(self.hat,(48,129),self.hat)
            # Under the end of the wordmark, below its baseline.
            layer=Image.new("RGBA",(145,55)); d=ImageDraw.Draw(layer)
            for i,(color,shine) in enumerate((("#c12e41","#ffadac"),("#d4a64a","#fff0ab"),("#2874c4","#b5deff"))):
                x=26+i*45; length=15+i*5
                dx=math.sin(t*2.0+i)*5
                d.line((x,1,x+dx,length),fill="#d4dcea",width=1)
                y=length+7; x+=dx
                d.rounded_rectangle((x-3,y-10,x+3,y-5),radius=1,fill="#caad72")
                d.ellipse((x-8,y-6,x+8,y+10),fill=color)
                d.ellipse((x-5,y-4,x-1,y+1),fill=shine)
            for i in range(3):
                a=int(70+95*(1+math.sin(t*2.1+i*2))/2)
                x=9+47*i; y=5
                d.line((x-3,y,x+3,y),fill=(255,240,190,a))
                d.line((x,y-3,x,y+3),fill=(255,240,190,a))
            frame.paste(layer,(max(170,self.x-153),248),layer)
        if self.flag:
            f=wave_flag(self.flag,t)
            frame.paste(f,(self.x,191),f)
        if self.icon:
            dy=0 if self.theme=="mourning" else round(2*math.sin(t*1.6))
            frame.paste(self.icon,(self.x,193+dy),self.icon)
