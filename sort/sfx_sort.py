#!/usr/bin/env python3
"""
sfx_sort.py - weekly sorter for an SFX library.

First grabs the latest downloads into _Inbox by running fetch_script (file_download.sh),
then empties the configured inbox folders into the library's category folders:
  * UCS files      -> by CatID prefix in the filename (e.g. AMBForst_..., WHSH_...)
  * BWF metadata   -> by CatID in the file's iXML chunk, if the name has none
  * Soundly style  -> "Explosions, Designed, ..." (first field is the UCS category)
  * everything else-> keyword scoring on the filename + BWF description
  * archives (.zip/.tar*/.7z/.rar) in _Inbox are unpacked into a folder first;
    the archive is deleted once that folder exists
  * folders (packs) dropped into an inbox are moved whole, never split up
  * byte-identical copies go to _Duplicates, peak files travel with their audio
  * anything uncertain goes to _Review and is listed in logs/review-latest.txt

Already-organized parts of the library are never touched.
No third-party packages needed (Python 3.11+, or 3.8+ with `tomli`).
.7z needs 7-Zip on the PATH; .rar needs a 7-Zip with the RAR codec, or unrar, unar or bsdtar
(Debian/Ubuntu's `7zip` package can't decompress RAR: `apt install unrar` or `7zip-rar`).

Usage:
  sfx_sort.py --library PATH          sort now (or set the library once, see below)
  sfx_sort.py --dry-run               show what would happen, move nothing (skips the fetch)
  sfx_sort.py --no-fetch              sort what's already there, don't run fetch_script first
  sfx_sort.py --undo FILE             reverse a previous run using its journal (logs/moves-*.tsv)
  sfx_sort.py --init [--library PATH] write a default sfx_sort.toml (add --force to replace one)
  sfx_sort.py --set-library PATH      save the library path in the config
  sfx_sort.py --config PATH           use another config file (or set SFX_SORT_CONFIG)

Library path, highest priority first: --library, $SFX_LIBRARY, `library` in the config.
Runs on Linux, macOS and Windows; no config file is needed if --library is given.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import os
import re
import shutil
import struct
import subprocess
import tarfile
import zipfile
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover
    try:
        import tomli as tomllib  # type: ignore
    except ModuleNotFoundError:
        sys.exit("sfx_sort: needs Python 3.11+, or `pip install tomli` on older Pythons (setup.sh handles this).")

HERE = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = HERE / "sfx_sort.toml"

DEFAULT_CONFIG = r'''# sfx_sort configuration
# Relative paths are resolved against the folder this file lives in.

# Path to the SFX library. Can be overridden per run with --library or the
# SFX_LIBRARY environment variable. Set it with:  sfx_sort.py --set-library PATH
library = ""

# Folders (relative to the library) that the sorter empties out each run.
# Everything else in the library is treated as already organized and is never touched.
inboxes = ["_Inbox", "SoundlyAudio"]

review_dir     = "_Review"      # anything the sorter can't place confidently
duplicates_dir = "_Duplicates"  # byte-identical copies (never deleted, only moved here)
log_dir        = "logs"         # relative to sound_utils/

# Optional: path to the official UCS spreadsheet exported as CSV
# (needs columns named "CatID" and "Category", optionally "SubCategory").
# Leave empty to use the built-in category prefix table.
ucs_csv = ""

# Subfolder inside the destination category folder. Placeholders:
#   {ucs_category} {ucs_subcategory} {inbox}
# "" drops loose files straight into the category folder (matches the current layout).
dest_subfolder = ""

min_age_minutes   = 30     # skip files modified recently (they may still be copying)
dedupe            = true   # detect byte-identical copies
dedupe_library    = true   # ...also against files already in the library (size check first, then hash)
pack_min_agreement = 0.6   # share of a pack's files that must agree before the whole pack is moved
orphan_sidecars   = "leave"  # "leave" or "review": peak files whose audio file is gone
extract_archives  = ["_Inbox"] # inboxes whose archives are unpacked before sorting (archive deleted afterwards)

# Run before sorting to grab the latest downloads. Called as: fetch_script <library>/<fetch_inbox>
# Relative to this file's folder; "" turns it off. A failed fetch is logged and the sort still runs.
fetch_script      = "file_download.sh"
fetch_inbox       = "_Inbox"

audio_ext   = [".wav", ".aif", ".aiff", ".flac", ".mp3", ".ogg", ".m4a", ".bwf", ".w64", ".caf"]
sidecar_ext = [".pkf", ".reapeaks", ".asd", ".sfk", ".peak", ".ovw", ".pk"]
ignore_names = ["_wfCache", "_temp", ".DS_Store", "Thumbs.db", "desktop.ini"]

# UCS category (full name, upper case) -> library folder.
# Folders that don't exist yet are created on first use.
[ucs_category_to_folder]
"AIR" = "Industry"
"AIRCRAFT" = "Transportation"
"ALARMS" = "Emergency Effects"
"AMBIENCE" = "Ambience"
"ANIMALS" = "Animals"
"ARCHIVED" = "_Review"
"BEEPS" = "UI"
"BELLS" = "Foley"
"BIRDS" = "Animals"
"BOATS" = "Transportation"
"BULLETS" = "Weapons"
"CARTOON" = "Cartoon"
"CERAMICS" = "Foley"
"CHAINS" = "Foley"
"CHEMICALS" = "Foley"
"CLOCKS" = "Household"
"CLOTH" = "Foley"
"COMMUNICATIONS" = "Technology"
"COMPUTERS" = "Technology"
"CRASHES" = "Crashes"
"CREATURES" = "Creature"
"CROWDS" = "Human Elements"
"DESIGNED" = "Production Elements"
"DESTRUCTION" = "Destruction"
"DIRT & SAND" = "Foley"
"DOORS" = "Household"
"DRAWERS" = "Household"
"ELECTRICITY" = "Technology"
"EQUIPMENT" = "Foley"
"EXPLOSIONS" = "Destruction"
"FARTS" = "Cartoon"
"FIGHT" = "Impacts"
"FIRE" = "Physics"
"FIREWORKS" = "Destruction"
"FOLEY" = "Foley"
"FOOD & DRINK" = "Household"
"FOOTSTEPS" = "Footsteps"
"FURNITURE" = "Household"
"GAMES" = "Multimedia"
"GEOTHERMAL" = "Physics"
"GLASS" = "Foley"
"GORE" = "Horror"
"GUNS" = "Weapons"
"HORNS" = "Transportation"
"HUMAN" = "Human Elements"
"ICE" = "Weather"
"LASERS" = "Sci-Fi"
"LEATHER" = "Foley"
"LIQUID & MUD" = "Liquid-Water"
"MACHINES" = "Industry"
"MAGIC" = "Magic"
"MECHANICAL" = "Industry"
"METAL" = "Foley"
"MOTORS" = "Industry"
"MOVEMENT" = "Foley"
"MUSICAL" = "Music"
"NATURAL DISASTER" = "Weather"
"OBJECTS" = "Foley"
"PAPER" = "Foley"
"PLASTIC" = "Foley"
"RAIN" = "Weather"
"ROBOTS" = "Sci-Fi"
"ROCKS" = "Foley"
"ROPE" = "Foley"
"RUBBER" = "Foley"
"SCIFI" = "Sci-Fi"
"SNOW" = "Weather"
"SPORTS" = "Sports"
"SWITCHES" = "Household"
"SWOOSHES" = "Production Elements"
"TOOLS" = "Foley"
"TOYS" = "Foley"
"TRAINS" = "Transportation"
"USER INTERFACE" = "UI"
"VEGETATION" = "Foley"
"VEHICLES" = "Vehicles"
"VOICES" = "Human Elements"
"WATER" = "Liquid-Water"
"WEAPONS" = "Weapons"
"WEATHER" = "Weather"
"WHOOSHES" = "Production Elements"
"WIND" = "Weather"
"WINDOWS" = "Household"
"WINGS" = "Animals"
"WOOD" = "Foley"

# Exact CatIDs that should go somewhere other than their category's folder.
[catid_overrides]
"WATRUndwtr" = "Underwater"
"AMBUndwtr"  = "Underwater"

# Non-UCS files: keywords per folder (whole words, case-insensitive).
# A match on the FIRST word(s) of the filename counts 3, anywhere else 1.
# The top folder must score >= 2 and beat the runner-up by >= 1, otherwise -> review.
[keywords]
"Ambience" = ["ambience", "ambiences", "ambient", "amb", "atmos", "atmosphere", "roomtone", "room tone", "background"]
"Animals" = ["animal", "animals", "bird", "birds", "dog", "dogs", "cat", "cats", "horse", "horses", "insect", "insects", "cow", "pig", "sheep", "wolf", "lion", "frog", "owl", "chicken"]
"Cartoon" = ["cartoon", "cartoons", "toon", "toons", "boing", "slide whistle"]
"Crashes" = ["crash", "crashes"]
"Creature" = ["creature", "creatures", "monster", "monsters", "dinosaur"]
"Destruction" = ["destruction", "explosion", "explosions", "debris", "collapse", "demolition"]
"Drones" = ["drone", "drones"]
"DTMF" = ["dtmf"]
"Emergency Effects" = ["emergency", "siren", "sirens", "police", "ambulance", "dispatch", "alarm", "alarms"]
"Foley" = ["foley", "cloth", "rustle", "zipper", "objects", "object", "handling"]
"Footsteps" = ["footstep", "footsteps", "steps", "walking", "running"]
"Horror" = ["horror", "scary", "creepy", "haunted"]
"Household" = ["household", "kitchen", "door", "doors", "drawer", "appliance", "appliances"]
"Human Elements" = ["human", "voice", "voices", "vox", "breath", "breathing", "laugh", "scream", "crowd", "crowds", "walla", "cough"]
"Impacts" = ["impact", "impacts", "hit", "hits", "punch", "punches"]
"Industry" = ["industry", "industrial", "factory", "machine", "machinery"]
"Liquid-Water" = ["water", "liquid", "splash", "pour", "drip", "drips", "bubbles"]
"Magic" = ["magic", "spell", "spells", "fantasy"]
"Music" = ["music", "musical", "instrument"]
"Noise" = ["noise", "white noise", "pink noise"]
"Production Elements" = ["whoosh", "whooshes", "swoosh", "riser", "risers", "transition", "stinger"]
"Sci-Fi" = ["sci-fi", "scifi", "science fiction", "spaceship", "laser", "futuristic", "robot"]
"Sports" = ["sport", "sports", "stadium", "basketball", "football", "baseball"]
"Technology" = ["technology", "computer", "electric", "electricity", "electronic", "phone"]
"Tones" = ["tone", "tones", "sine", "beep", "beeps"]
"Transportation" = ["transportation", "train", "trains", "plane", "aircraft", "airplane", "boat", "ship", "subway"]
"UI" = ["ui", "interface", "click", "button", "menu"]
"Underwater" = ["underwater"]
"Vehicles" = ["vehicle", "vehicles", "car", "cars", "truck", "motorcycle", "engine"]
"Weapons" = ["weapon", "weapons", "gun", "guns", "rifle", "pistol", "bullet", "bullets", "sword", "cannon", "shotgun"]
"Weather" = ["weather", "rain", "wind", "thunder", "storm", "snow", "hail"]
'''

# Built-in UCS category prefixes -> full category names. Used when no ucs_csv is configured.
UCS_PREFIXES = {
    "AIR": "AIR", "AERO": "AIRCRAFT", "ALRM": "ALARMS", "AMB": "AMBIENCE", "ANML": "ANIMALS",
    "ARCHV": "ARCHIVED", "BEEP": "BEEPS", "BELL": "BELLS", "BIRD": "BIRDS", "BOAT": "BOATS",
    "BLLT": "BULLETS", "TOON": "CARTOON", "CERM": "CERAMICS", "CHAIN": "CHAINS", "CHEM": "CHEMICALS",
    "CLOCK": "CLOCKS", "CLOTH": "CLOTH", "COMM": "COMMUNICATIONS", "COMP": "COMPUTERS",
    "CRSH": "CRASHES", "CREA": "CREATURES", "CROWD": "CROWDS", "DSGN": "DESIGNED",
    "DEST": "DESTRUCTION", "DIRT": "DIRT & SAND", "DOOR": "DOORS", "DRWR": "DRAWERS",
    "ELEC": "ELECTRICITY", "EQUIP": "EQUIPMENT", "EXPL": "EXPLOSIONS", "FART": "FARTS",
    "FGHT": "FIGHT", "FIRE": "FIRE", "FIREWRK": "FIREWORKS", "FOLY": "FOLEY", "FOOD": "FOOD & DRINK",
    "FEET": "FOOTSTEPS", "FURN": "FURNITURE", "GAME": "GAMES", "GEO": "GEOTHERMAL", "GLAS": "GLASS",
    "GORE": "GORE", "GUN": "GUNS", "HORN": "HORNS", "HUMN": "HUMAN", "ICE": "ICE", "LASR": "LASERS",
    "LETHR": "LEATHER", "LIQ": "LIQUID & MUD", "MACH": "MACHINES", "MAG": "MAGIC",
    "MECH": "MECHANICAL", "METL": "METAL", "MOTR": "MOTORS", "MOVE": "MOVEMENT", "MUSC": "MUSICAL",
    "NATDIS": "NATURAL DISASTER", "OBJ": "OBJECTS", "PAPR": "PAPER", "PLAS": "PLASTIC",
    "RAIN": "RAIN", "ROBO": "ROBOTS", "ROCK": "ROCKS", "ROPE": "ROPE", "RUBR": "RUBBER",
    "SCI": "SCIFI", "SNOW": "SNOW", "SPRT": "SPORTS", "SWSH": "SWOOSHES", "SWCH": "SWITCHES",
    "TOOL": "TOOLS", "TOY": "TOYS", "TRN": "TRAINS", "UI": "USER INTERFACE", "VEG": "VEGETATION",
    "VEH": "VEHICLES", "VOX": "VOICES", "WATR": "WATER", "WEAP": "WEAPONS", "WTHR": "WEATHER",
    "WHSH": "WHOOSHES", "WIND": "WIND", "WNDW": "WINDOWS", "WING": "WINGS", "WOOD": "WOOD",
}

CATID_RE = re.compile(r"^([A-Z][A-Za-z0-9]*?)_")
DUP_SUFFIX_RE = re.compile(r" \d+$")


# --------------------------------------------------------------------------- progress output
def vlog(level: int, msg: str):
    """Print a progress line, indented by detail level (1 = step, 2 = per file, 3 = classification detail)."""
    print(("  " * (level - 1)) + msg, flush=True)


# --------------------------------------------------------------------------- config
class Config:
    def __init__(self, path: Path, library_override: str | None = None, require_library: bool = True):
        if path.is_file():
            with open(path, "rb") as f:
                c = tomllib.load(f)
            self.source = str(path)
        else:  # no config file: run on the built-in defaults
            c = tomllib.loads(DEFAULT_CONFIG)
            self.source = f"built-in defaults ({path} not found)"
        base = path.resolve().parent
        rel = lambda p: Path(os.path.expanduser(p)) if os.path.isabs(os.path.expanduser(p)) else (base / p).resolve()
        if library_override:
            lib = Path(os.path.expanduser(library_override)).resolve()
        elif c.get("library"):
            lib = rel(c["library"])
        elif not require_library:
            lib = Path(".")
        else:
            sys.exit("sfx_sort: no library folder given. Use --library PATH, set SFX_LIBRARY, "
                     "or save it with: sfx_sort.py --set-library PATH")
        self.library = lib
        if require_library and not lib.is_dir():
            sys.exit(f"sfx_sort: library folder not found: {lib}")
        self.inboxes = list(c.get("inboxes", ["_Inbox"]))
        self.review_dir = c.get("review_dir", "_Review")
        self.duplicates_dir = c.get("duplicates_dir", "_Duplicates")
        self.log_dir = rel(c.get("log_dir", "logs"))
        self.lock_path = self.log_dir / ".sfx_sort.lock"
        self.dest_subfolder = c.get("dest_subfolder", "")
        self.min_age = float(c.get("min_age_minutes", 30)) * 60
        self.dedupe = bool(c.get("dedupe", True))
        self.dedupe_library = bool(c.get("dedupe_library", True))
        self.pack_min = float(c.get("pack_min_agreement", 0.6))
        self.orphan_sidecars = c.get("orphan_sidecars", "leave")
        self.extract_inboxes = {n.lower() for n in c.get("extract_archives", ["_Inbox"])}
        self.fetch_script = rel(c["fetch_script"]) if c.get("fetch_script") else None
        self.fetch_inbox = c.get("fetch_inbox", "_Inbox")
        self.audio_ext = {e.lower() for e in c.get("audio_ext", [".wav"])}
        self.sidecar_ext = {e.lower() for e in c.get("sidecar_ext", [".pkf", ".reapeaks"])}
        self.ignore = {n.lower() for n in c.get("ignore_names", [])}
        self.cat_to_folder = {k.upper(): v for k, v in c.get("ucs_category_to_folder", {}).items()}
        self.catid_overrides = dict(c.get("catid_overrides", {}))
        self.keywords = {folder: [w.lower() for w in words] for folder, words in c.get("keywords", {}).items()}

        # UCS lookup tables
        self.ucs_exact: dict[str, tuple[str, str]] = {}  # CatID -> (Category, SubCategory)
        ucs_csv = c.get("ucs_csv", "")
        if ucs_csv:
            self._load_ucs_csv(rel(ucs_csv))
        self.ucs_prefixes = UCS_PREFIXES
        self.ucs_fullnames = set(UCS_PREFIXES.values()) | {c for c, _ in self.ucs_exact.values()}

        # keyword regexes, longest phrases first
        self.kw_res = {
            folder: [re.compile(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])") for w in sorted(words, key=len, reverse=True)]
            for folder, words in self.keywords.items()
        }

    def _load_ucs_csv(self, path: Path):
        with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
            for row in csv.DictReader(f):
                row = {(k or "").strip().lower().replace(" ", ""): (v or "").strip() for k, v in row.items()}
                cid = row.get("catid")
                if cid:
                    self.ucs_exact[cid] = (row.get("category", "").upper(), row.get("subcategory", ""))
        vlog(1, f"loaded {len(self.ucs_exact)} UCS CatIDs from {path}")

    def describe(self):
        vlog(1, f"config: {self.source}")
        vlog(1, f"library: {self.library}")
        vlog(1, f"inboxes: {', '.join(self.inboxes)} (archives unpacked in: {', '.join(sorted(self.extract_inboxes)) or 'none'})")
        vlog(1, f"fetch: {f'{self.fetch_script} -> {self.fetch_inbox}/' if self.fetch_script else 'off'}")
        vlog(1, f"review -> {self.review_dir}/, duplicates -> {self.duplicates_dir}/, logs -> {self.log_dir}")
        vlog(1, f"min age {self.min_age / 60:g} min, dedupe={self.dedupe} (library={self.dedupe_library}), "
                f"pack agreement >= {self.pack_min:.0%}, orphan peak files: {self.orphan_sidecars}")
        vlog(2, f"audio ext: {' '.join(sorted(self.audio_ext))}")
        vlog(2, f"sidecar ext: {' '.join(sorted(self.sidecar_ext))}")
        vlog(2, f"keyword folders: {len(self.keywords)}, UCS category mappings: {len(self.cat_to_folder)}, "
                f"CatID overrides: {len(self.catid_overrides)}")


# --------------------------------------------------------------------------- metadata
def read_bwf(path: Path) -> tuple[str, str]:
    """Return (bext description, iXML CatID) from a WAV/BWF/RF64 file, or ('', '')."""
    desc, catid = "", ""
    try:
        with open(path, "rb") as f:
            head = f.read(12)
            if len(head) < 12 or head[:4] not in (b"RIFF", b"RF64", b"BW64") or head[8:12] != b"WAVE":
                return desc, catid
            for _ in range(64):  # chunk limit
                hdr = f.read(8)
                if len(hdr) < 8:
                    break
                cid, size = hdr[:4], struct.unpack("<I", hdr[4:])[0]
                if cid == b"bext":
                    desc = f.read(min(size, 256)).split(b"\x00", 1)[0].decode("latin-1", "replace").strip()
                    f.seek(size - min(size, 256) + (size & 1), 1)
                elif cid == b"iXML" and size < 4_000_000:
                    xml = f.read(size).decode("utf-8", "replace")
                    m = re.search(r"<(?:CATID|catId|CatID)>\s*([^<\s]+)\s*<", xml)
                    if m:
                        catid = m.group(1)
                    if size & 1:
                        f.seek(1, 1)
                elif size == 0xFFFFFFFF:
                    break  # RF64 placeholder size; give up on later chunks
                else:
                    f.seek(size + (size & 1), 1)
    except OSError:
        pass
    return desc, catid


# --------------------------------------------------------------------------- classification
class Decision:
    __slots__ = ("folder", "reason", "ucs_cat", "ucs_sub")

    def __init__(self, folder=None, reason="", ucs_cat="", ucs_sub=""):
        self.folder, self.reason, self.ucs_cat, self.ucs_sub = folder, reason, ucs_cat, ucs_sub


def resolve_catid(cfg: Config, catid: str) -> tuple[str, str] | None:
    """CatID -> (Category, SubCategory) or None if it isn't a plausible UCS CatID."""
    if cfg.ucs_exact:
        return cfg.ucs_exact.get(catid)
    # Longest built-in prefix whose remainder is empty or a Capitalized subcategory
    for n in range(min(len(catid), 7), 1, -1):
        pre, rest = catid[:n], catid[n:]
        if pre in cfg.ucs_prefixes and (rest == "" or rest[0].isupper()):
            return cfg.ucs_prefixes[pre], rest
    return None


def folder_for_ucs(cfg: Config, catid: str, cat: str) -> str | None:
    return cfg.catid_overrides.get(catid) or cfg.cat_to_folder.get(cat.upper())


def classify_file(cfg: Config, path: Path) -> Decision:
    stem = path.stem
    # 1. UCS CatID in filename
    m = CATID_RE.match(stem)
    if m:
        catid = m.group(1)
        hit = resolve_catid(cfg, catid)
        if hit:
            folder = folder_for_ucs(cfg, catid, hit[0])
            if folder:
                return Decision(folder, f"UCS {catid}", hit[0], hit[1])
            vlog(3, f"{path.name}: CatID {catid} -> {hit[0]}, but no folder is mapped to it")
        else:
            vlog(3, f"{path.name}: '{catid}' looks like a CatID but isn't a known UCS one")
    # 2. iXML CatID / bext description
    desc, xml_catid = ("", "")
    if path.suffix.lower() in (".wav", ".bwf", ".w64"):
        desc, xml_catid = read_bwf(path)
        if desc or xml_catid:
            vlog(3, f"{path.name}: BWF description={desc!r} iXML CatID={xml_catid!r}")
    if xml_catid:
        hit = resolve_catid(cfg, xml_catid)
        if hit and (folder := folder_for_ucs(cfg, xml_catid, hit[0])):
            return Decision(folder, f"iXML {xml_catid}", hit[0], hit[1])
        vlog(3, f"{path.name}: iXML CatID {xml_catid} not usable")
    # 3. Soundly comma style: "Explosions, Designed, ..."
    if "," in stem:
        first = stem.split(",", 1)[0].strip().upper()
        for cand in (first, first.rstrip("S"), first + "S"):
            if cand in cfg.ucs_fullnames and (folder := cfg.cat_to_folder.get(cand)):
                sub = stem.split(",")[1].strip()
                return Decision(folder, f"UCS name '{cand.title()}'", cand, sub)
    # 4. keywords
    scores = keyword_scores(cfg, stem, desc)
    if scores:
        if top := pick(scores, 2):
            return Decision(top, "keywords " + ", ".join(f"{f}={s}" for f, s in scores.most_common(2)))
        return Decision(None, "ambiguous: " + ", ".join(f"{f}={s}" for f, s in scores.most_common(3)))
    return Decision(None, "no match")


def keyword_scores(cfg: Config, name: str, extra: str = "") -> Counter:
    """Score folders by keyword hits. First word = 3, second word = 2 (packs often prefix a
    code like 'NEON' or 'SFDS'), first word of the BWF description = 2, anywhere else = 1."""
    text = re.sub(r"_+", " ", name).lower()
    words = [w for w in re.split(r"[\s,]+", text) if w]
    lead1 = " ".join(words[:3])
    lead2 = " ".join(words[1:4])
    extra = extra.lower().strip()
    scores: Counter = Counter()
    for folder, res in cfg.kw_res.items():
        best = 0
        for rx in res:
            if rx.match(lead1):
                best = 3
                break
            if lead2 and rx.match(lead2):
                best = max(best, 2)
            elif extra and rx.match(extra):
                best = max(best, 2)
            elif rx.search(text) or (extra and rx.search(extra)):
                best = max(best, 1)
        if best:
            scores[folder] = best
    return scores


def pick(scores: Counter, minimum: int) -> str | None:
    if not scores:
        return None
    ranked = scores.most_common()
    top, s = ranked[0]
    runner = ranked[1][1] if len(ranked) > 1 else 0
    return top if s >= minimum and s - runner >= 1 else None


# --------------------------------------------------------------------------- helpers
def sha1(path: Path, _cache: dict = {}) -> str:
    key = str(path)
    if key not in _cache:
        h = hashlib.sha1()
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        _cache[key] = h.hexdigest()
    return _cache[key]


def find_dir_ci(parent: Path, name: str) -> Path:
    """Case-insensitive lookup of an existing folder; falls back to the given name."""
    p = parent / name
    if p.exists():
        return p
    try:
        for e in parent.iterdir():
            if e.is_dir() and e.name.lower() == name.lower():
                return e
    except FileNotFoundError:
        pass
    return p


def unique_path(p: Path) -> Path:
    if not p.exists():
        return p
    i = 2
    while True:
        cand = p.with_name(f"{p.stem} ({i}){p.suffix}") if p.suffix and not p.is_dir() else p.with_name(f"{p.name} ({i})")
        if not cand.exists():
            return cand
        i += 1


def sidecars_for(audio: Path, siblings: dict[str, Path], cfg: Config) -> list[Path]:
    out = []
    for ext in cfg.sidecar_ext:
        for cand in (audio.stem + ext, audio.name + ext):
            p = siblings.get(cand.lower())
            if p:
                out.append(p)
    return out


def preference(p: Path) -> tuple:
    """Lower is better: keep the UCS-named, un-suffixed, shortest copy."""
    return (0 if CATID_RE.match(p.stem) else 1, 1 if DUP_SUFFIX_RE.search(p.stem) else 0, len(p.name), p.name)


# --------------------------------------------------------------------------- the run
ARCHIVE_EXTS = (".tar.gz", ".tar.bz2", ".tar.xz", ".tgz", ".tbz2", ".txz", ".tar", ".zip", ".7z", ".rar")
ARCHIVE_JUNK = {"__macosx"}


def archive_stem(path: Path) -> str | None:
    """Folder name an archive unpacks into, or None if it isn't an archive."""
    low = path.name.lower()
    for ext in ARCHIVE_EXTS:
        if low.endswith(ext) and len(low) > len(ext):
            return path.name[: -len(ext)].rstrip(" .")
    return None


def extract_archive(archive: Path, dest: Path):
    low = archive.name.lower()
    if low.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:  # zipfile strips absolute paths and '..'
            z.extractall(dest)
    elif low.endswith(".7z") or low.endswith(".rar"):
        # Try each available tool in turn: some 7-Zip builds (e.g. Debian/Ubuntu "+dfsg")
        # list RARs fine but can't decompress them ("Unsupported Method").
        commands = []
        if seven := shutil.which("7z") or shutil.which("7zz") or shutil.which("7za"):
            commands.append(("7z", [seven, "x", "-y", "-bd", f"-o{dest}", str(archive)]))
        if low.endswith(".rar"):
            if exe := shutil.which("unrar"):
                commands.append(("unrar", [exe, "x", "-y", "-o+", "-idq", str(archive), str(dest) + os.sep]))
            if exe := shutil.which("unar"):
                commands.append(("unar", [exe, "-q", "-f", "-D", "-o", str(dest), str(archive)]))
            if exe := shutil.which("bsdtar"):
                commands.append(("bsdtar", [exe, "-xf", str(archive), "-C", str(dest)]))
        if not commands:
            raise RuntimeError("needs 7-Zip (7z)" + (", unrar, unar or bsdtar" if low.endswith(".rar") else "") + " on the PATH")
        errors = []
        for name, cmd in commands:
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode == 0:
                return
            out = (r.stderr or r.stdout).strip()
            errors.append(f"{name}: {out.splitlines()[-1] if out else f'exit {r.returncode}'}")
            for e in list(dest.iterdir()):  # clear partial output before the next tool
                if e.is_dir() and not e.is_symlink():
                    shutil.rmtree(e)
                else:
                    e.unlink()
        raise RuntimeError("; ".join(errors))
    else:
        with tarfile.open(archive) as t:
            if hasattr(tarfile, "data_filter"):
                t.extractall(dest, filter="data")  # blocks path traversal / links outside dest
            else:  # pragma: no cover - old Pythons
                for m in t.getmembers():
                    if m.name.startswith(("/", "\\")) or ".." in Path(m.name).parts or m.issym() or m.islnk():
                        raise RuntimeError(f"unsafe path in archive: {m.name}")
                t.extractall(dest)


class Sorter:
    def __init__(self, cfg: Config, dry: bool):
        self.cfg, self.dry = cfg, dry
        self.lib = cfg.library
        self.moves: list[tuple[Path, Path, str]] = []
        self.review: list[tuple[str, str]] = []
        self.skipped: list[tuple[str, str]] = []
        self.now = time.time()
        self.lib_sizes: dict[int, list[Path]] | None = None
        self.unpacked: list[tuple[Path, Path, str]] = []  # (archive, folder, note)
        self.fresh_packs: set[Path] = set()  # folders unpacked this run: complete, so skip the age check
        self.fetched: set[Path] = set()  # inbox entries the fetch step just finished writing: also complete

    # ---- library size index for dedupe against existing files
    def library_index(self) -> dict[int, list[Path]]:
        if self.lib_sizes is None:
            self.lib_sizes = defaultdict(list)
            skip = {i.lower() for i in self.cfg.inboxes} | {self.cfg.review_dir.lower(), self.cfg.duplicates_dir.lower()}
            vlog(1, "indexing library audio files for duplicate checks...")
            t0 = time.time()
            for top in self.lib.iterdir():
                if not top.is_dir() or top.name.lower() in skip:
                    continue
                for root, dirs, files in os.walk(top):
                    dirs[:] = [d for d in dirs if d.lower() not in self.cfg.ignore]
                    for fn in files:
                        if os.path.splitext(fn)[1].lower() in self.cfg.audio_ext:
                            p = Path(root, fn)
                            try:
                                self.lib_sizes[p.stat().st_size].append(p)
                            except OSError:
                                pass
            n = sum(len(v) for v in self.lib_sizes.values())
            vlog(1, f"indexed {n} library audio files in {time.time() - t0:.1f}s")
        return self.lib_sizes

    def existing_copy(self, f: Path) -> Path | None:
        size = f.stat().st_size
        for other in self.library_index().get(size, []):
            if other != f and sha1(other) == sha1(f):
                vlog(2, f"{f.name}: identical to {other.relative_to(self.lib)}")
                return other
        return None

    # ---- moving
    def move(self, src: Path, dst: Path, reason: str):
        wanted, dst = dst, unique_path(dst)
        if dst != wanted:
            vlog(2, f"{wanted.name} already exists at destination, using {dst.name}")
        self.moves.append((src, dst, reason))
        vlog(2, f"{'would move' if self.dry else 'move'} {src.relative_to(self.lib)} -> {dst.relative_to(self.lib)}  [{reason}]")
        if self.dry:
            return dst
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        return dst

    def dest_dir(self, folder: str, d: Decision, inbox: str) -> Path:
        base = find_dir_ci(self.lib, folder)
        if self.cfg.dest_subfolder:
            sub = self.cfg.dest_subfolder.format(
                ucs_category=(d.ucs_cat or "Other").title(), ucs_subcategory=d.ucs_sub or "Misc", inbox=inbox)
            base = base / sub
        return base

    def recent(self, p: Path) -> bool:
        if p in self.fetched:
            return False
        try:
            return self.now - p.stat().st_mtime < self.cfg.min_age
        except OSError:
            return True

    # ---- archives in an inbox
    def unpack_archives(self, inbox: Path):
        for f in sorted(inbox.iterdir()):
            if not f.is_file() or f.name.startswith(".") or not (stem := archive_stem(f)):
                continue
            rel = str(f.relative_to(self.lib))
            vlog(1, f"archive {rel}")
            if self.recent(f):
                vlog(2, "modified recently, leaving it for next run")
                self.skipped.append((rel, "archive modified recently"))
                continue
            target = inbox / stem
            if target.is_dir():  # already unpacked (e.g. an earlier run): the archive is redundant
                vlog(2, f"folder {stem}/ already exists, archive is redundant")
                self.unpacked.append((f, target, "folder already exists, " + ("would delete archive" if self.dry else "archive deleted")))
                if not self.dry:
                    f.unlink()
                continue
            if target.exists():
                self.skipped.append((rel, f"can't unpack: a file named {stem} is in the way"))
                continue
            if self.dry:
                self.unpacked.append((f, target, "would unpack and delete archive"))
                continue
            tmp = inbox / f".unpacking-{stem}"
            shutil.rmtree(tmp, ignore_errors=True)
            t0 = time.time()
            vlog(2, f"unpacking {f.stat().st_size / 1e6:.1f} MB into {tmp.name}/")
            try:
                tmp.mkdir()
                extract_archive(f, tmp)
                for junk in [e for e in tmp.iterdir() if e.name.lower() in ARCHIVE_JUNK]:
                    shutil.rmtree(junk, ignore_errors=True)
                top = list(tmp.iterdir())
                if not top:
                    raise RuntimeError("archive is empty")
                if len(top) == 1 and top[0].is_dir():  # Pack.zip -> Pack/...: don't nest Pack/Pack
                    vlog(2, f"single top-level folder {top[0].name}/, flattening into {stem}/")
                    top[0].rename(target)
                else:
                    vlog(2, f"{len(top)} top-level entries, keeping them under {stem}/")
                    tmp.rename(target)
            except Exception as e:  # noqa: BLE001 - a bad archive must not stop the run
                vlog(1, f"  failed: {e}")
                self.skipped.append((rel, f"can't unpack: {e}"))
                continue
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            if target.is_dir():
                vlog(2, f"unpacked in {time.time() - t0:.1f}s, deleting archive")
                f.unlink()
                self.fresh_packs.add(target)
                self.unpacked.append((f, target, "unpacked, archive deleted"))

    # ---- loose files in an inbox
    def sort_files(self, inbox: Path, files: list[Path]):
        cfg = self.cfg
        siblings = {f.name.lower(): f for f in files}
        audio = [f for f in files if f.suffix.lower() in cfg.audio_ext]
        claimed: set[Path] = set()
        vlog(1, f"{len(files)} loose files ({len(audio)} audio)")
        groups = {a: sidecars_for(a, siblings, cfg) for a in audio}
        for s in groups.values():
            claimed.update(s)

        dup_of: dict[Path, Path] = {}
        if cfg.dedupe:
            vlog(2, "checking for duplicates within the inbox...")
            by_size = defaultdict(list)
            for a in audio:
                by_size[a.stat().st_size].append(a)
            for same in by_size.values():
                if len(same) < 2:
                    continue
                by_hash = defaultdict(list)
                for a in same:
                    by_hash[sha1(a)].append(a)
                for copies in by_hash.values():
                    copies.sort(key=preference)
                    for extra in copies[1:]:
                        dup_of[extra] = copies[0]
            vlog(2, f"{len(dup_of)} duplicate(s) found within the inbox")

        for i, a in enumerate(sorted(audio), 1):
            vlog(2, f"[{i}/{len(audio)}] {a.name}" + (f" (+{len(groups[a])} peak file(s))" if groups[a] else ""))
            if self.recent(a):
                vlog(2, "modified recently, skipping")
                self.skipped.append((str(a.relative_to(self.lib)), "modified recently"))
                continue
            group = [a] + groups[a]
            if a in dup_of:
                dest = self.lib / cfg.duplicates_dir / inbox.name
                for f in group:
                    self.move(f, dest / f.name, f"duplicate of {dup_of[a].name}")
                continue
            if cfg.dedupe and cfg.dedupe_library and (orig := self.existing_copy(a)):
                dest = self.lib / cfg.duplicates_dir / inbox.name
                for f in group:
                    self.move(f, dest / f.name, f"already in library: {orig.relative_to(self.lib)}")
                continue
            d = classify_file(cfg, a)
            vlog(2, f"classified: {d.folder or cfg.review_dir} ({d.reason or 'review'})")
            if d.folder and d.folder != cfg.review_dir:
                dest = self.dest_dir(d.folder, d, inbox.name)
                for f in group:
                    self.move(f, dest / f.name, d.reason)
            else:
                dest = self.lib / cfg.review_dir / inbox.name
                for f in group:
                    self.move(f, dest / f.name, d.reason or "review")
                self.review.append((a.name, d.reason))

        for f in files:
            if f in claimed or f.suffix.lower() in cfg.audio_ext:
                continue
            if f.suffix.lower() in cfg.sidecar_ext:
                if cfg.orphan_sidecars == "review" and not self.recent(f):
                    self.move(f, self.lib / cfg.review_dir / inbox.name / f.name, "orphan peak file")
                else:
                    self.skipped.append((str(f.relative_to(self.lib)), "orphan peak file"))
            else:
                self.skipped.append((str(f.relative_to(self.lib)), "not audio"))

    # ---- whole packs (subfolders) in an inbox
    def sort_pack(self, inbox: Path, pack: Path):
        cfg = self.cfg
        audio, newest = [], 0.0
        for root, dirs, fnames in os.walk(pack):
            dirs[:] = [d for d in dirs if d.lower() not in cfg.ignore]
            for fn in fnames:
                p = Path(root, fn)
                try:
                    newest = max(newest, p.stat().st_mtime)
                except OSError:
                    pass
                if p.suffix.lower() in cfg.audio_ext:
                    audio.append(p)
        vlog(1, f"pack {pack.name}/ ({len(audio)} audio files)")
        if pack not in self.fresh_packs and pack not in self.fetched and self.now - newest < cfg.min_age:
            vlog(2, "contains recently modified files, skipping")
            self.skipped.append((str(pack.relative_to(self.lib)) + "/", "pack modified recently"))
            return
        # 1) a pack's own name is usually the best label ("Gun Handling", "NEON - SCI-FI Elements")
        name_scores = keyword_scores(cfg, pack.name)
        vlog(2, "pack name keywords: " + (", ".join(f"{f}={s}" for f, s in name_scores.most_common(3)) or "none"))
        winner, reason = pick(name_scores, 1), ""
        if winner:
            why = f"pack name -> {winner}"
        else:
            # 2) otherwise let the files vote
            votes: Counter = Counter(classify_file(cfg, a).folder for a in audio)
            votes.pop(None, None)
            vlog(2, "file votes: " + (", ".join(f"{f}={n}" for f, n in votes.most_common(5)) or "none"))
            if votes:
                top, n = votes.most_common(1)[0]
                share = n / max(1, len(audio))
                if share >= cfg.pack_min:
                    winner, why = top, f"pack: {share:.0%} of files agree on {top}"
                else:
                    reason = f"pack: only {share:.0%} of files agree on {top}"
            else:
                reason = "pack: nothing recognizable"
        if winner and winner != cfg.review_dir:
            target = find_dir_ci(self.lib, winner) / pack.name
            if not target.exists():
                self.move(pack, target, why)
                return
            reason = f"pack: {winner}/{pack.name} already exists"
        vlog(2, f"sending to {cfg.review_dir}: {reason}")
        self.move(pack, self.lib / cfg.review_dir / pack.name, reason)
        self.review.append((pack.name + "/", reason))

    # ---- entry point
    # ---- grab the latest downloads before sorting
    def fetch(self):
        cfg = self.cfg
        script = cfg.fetch_script
        if not script:
            return
        if self.dry:
            vlog(1, f"dry run: not running fetch script {script}")
            return
        if not script.is_file():
            vlog(1, f"fetch script not found: {script}, sorting what's already there")
            self.skipped.append((str(script), "fetch script not found"))
            return
        inbox = find_dir_ci(self.lib, cfg.fetch_inbox)
        inbox.mkdir(parents=True, exist_ok=True)

        def snapshot() -> dict[Path, tuple[float, int]]:
            out = {}
            for e in inbox.iterdir():
                try:
                    st = e.stat()
                    out[e] = (st.st_mtime, st.st_size)
                except OSError:
                    pass
            return out

        before = snapshot()
        cmd = [str(script), str(inbox)]
        if os.name == "nt" or not os.access(script, os.X_OK):
            cmd.insert(0, shutil.which("bash") or "bash")
        vlog(1, f"== fetching latest into {inbox.name}/ with {script.name}")
        t0 = time.time()
        try:
            r = subprocess.run(cmd, cwd=script.parent)
            code = r.returncode
        except OSError as e:
            code = None
            vlog(1, f"  can't run fetch script: {e}")
        # Anything new or changed in the inbox was written by the fetch, which has now exited,
        # so it is complete: exempt it from the "modified recently" check.
        after = snapshot()
        self.fetched = {e for e, sig in after.items() if before.get(e) != sig}
        self.now = time.time()
        vlog(1, f"fetch finished in {time.time() - t0:.1f}s, {len(self.fetched)} new item(s) in {inbox.name}/")
        if code != 0:
            why = f"fetch script exited with {code}" if code is not None else "fetch script could not run"
            vlog(1, f"  warning: {why}; sorting what did arrive")
            self.skipped.append((str(script.name), why))

    def run(self):
        cfg = self.cfg
        if not self.lib.is_dir():
            sys.exit(f"sfx_sort: library not found: {self.lib}")
        t0 = time.time()
        vlog(1, f"starting {'dry run' if self.dry else 'run'}")
        self.fetch()
        for name in cfg.inboxes:
            inbox = find_dir_ci(self.lib, name)
            if not inbox.is_dir():
                vlog(1, f"inbox {name}/ not found, skipping")
                continue
            vlog(1, f"== inbox {inbox.name}/")
            unpack = inbox.name.lower() in cfg.extract_inboxes
            if unpack:
                self.unpack_archives(inbox)
            entries = [e for e in inbox.iterdir() if e.name.lower() not in cfg.ignore and not e.name.startswith(".")
                       and not (unpack and e.is_file() and archive_stem(e))]  # leftover archives are already reported
            self.sort_files(inbox, [e for e in entries if e.is_file()])
            for pack in sorted(e for e in entries if e.is_dir()):
                self.sort_pack(inbox, pack)
        vlog(1, f"done in {time.time() - t0:.1f}s")
        self.report()

    def report(self):
        cfg = self.cfg
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        rel = lambda p: os.path.relpath(p, self.lib)
        summary = Counter()
        for _, dst, _ in self.moves:
            summary[Path(rel(dst)).parts[0]] += 1
        tag = "DRY RUN - nothing moved" if self.dry else "moved"
        print(f"sfx_sort {stamp}: {len(self.moves)} items {tag}, {len(self.review)} for review, {len(self.skipped)} skipped")
        for arc, folder, note in self.unpacked:
            print(f"  archive {rel(arc)} -> {rel(folder)}/  [{note}]")
        for folder, n in summary.most_common():
            print(f"  {n:5d}  -> {folder}")
        if self.dry:
            for src, dst, why in self.moves:
                print(f"  {rel(src)}\n      -> {rel(dst)}   [{why}]")
        for item, why in self.skipped:
            print(f"  skip {item}  [{why}]")
        if self.dry or not self.moves:
            return
        cfg.log_dir.mkdir(parents=True, exist_ok=True)
        journal = cfg.log_dir / f"moves-{stamp}.tsv"
        with open(journal, "w", encoding="utf-8") as f:
            f.write(f"# library\t{self.lib}\n")
            for src, dst, why in self.moves:
                f.write(f"{rel(src)}\t{rel(dst)}\t{why}\n")
        with open(cfg.log_dir / "review-latest.txt", "w", encoding="utf-8") as f:
            f.write(f"# {len(self.review)} items moved to {cfg.review_dir}/ on {stamp}\n")
            f.write("# Paste this list into Claude and ask which library folder each belongs in.\n")
            for item, why in self.review:
                f.write(f"{item}\t# {why}\n")
        print(f"  journal: {journal}")


def undo(journal: Path, dry: bool):
    lines = journal.read_text(encoding="utf-8").splitlines()
    lib = Path(lines[0].split("\t", 1)[1]) if lines and lines[0].startswith("# library") else None
    if not lib:
        sys.exit("sfx_sort: journal has no library header")
    vlog(1, f"undoing {len(lines) - 1} moves from {journal} (library {lib})")
    done = 0
    for line in reversed(lines[1:]):
        src, dst, *_ = line.split("\t")
        s, d = lib / src, lib / dst
        if d.exists() and not s.exists():
            print(f"  {dst} -> {src}")
            if not dry:
                s.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(d), str(s))
            done += 1
        else:
            print(f"  skip {dst} (missing, or original path is taken)")
    print(f"undo: {done} restored{' (dry run)' if dry else ''}")


# --------------------------------------------------------------------------- lock (cross-platform)
def acquire_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(path, "a+")
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("sfx_sort: another run is in progress")
    return fh  # keep open for the life of the process


# --------------------------------------------------------------------------- config file helpers
def library_line(path: str) -> str:
    # TOML literal string: no escaping needed for backslashes (Windows paths)
    if "'" in path:
        return 'library = "' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return f"library = '{path}'"


def init_config(cfg_path: Path, library: str | None, force: bool):
    old_lib = None
    if cfg_path.exists():
        if not force:
            sys.exit(f"sfx_sort: {cfg_path} already exists (use --force to replace it; a backup is kept)")
        try:
            old_lib = tomllib.loads(cfg_path.read_text(encoding="utf-8")).get("library") or None
        except Exception:
            pass
        backup = cfg_path.with_name(cfg_path.name + ".bak." + dt.datetime.now().strftime("%Y%m%d-%H%M%S"))
        shutil.copy2(cfg_path, backup)
        print(f"backed up old config to {backup}")
    text = DEFAULT_CONFIG
    lib = library or old_lib
    if lib:
        text = re.sub(r'(?m)^library = .*$', lambda _: library_line(str(resolve_library_arg(lib))), text, count=1)
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(text, encoding="utf-8")
    print(f"wrote {cfg_path}")


def resolve_library_arg(p: str) -> Path:
    path = Path(os.path.expanduser(p)).resolve()
    if not path.is_dir():
        sys.exit(f"sfx_sort: library folder not found: {path}")
    return path


def set_library(cfg_path: Path, library: str):
    lib = resolve_library_arg(library)
    if not cfg_path.exists():
        return init_config(cfg_path, str(lib), False)
    text = cfg_path.read_text(encoding="utf-8")
    line = library_line(str(lib))
    text, n = re.subn(r'(?m)^library\s*=.*$', lambda _: line, text, count=1)
    if not n:
        text = line + "\n" + text
    tomllib.loads(text)  # make sure we didn't break it
    cfg_path.write_text(text, encoding="utf-8")
    print(f"library set to {lib} in {cfg_path}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--library", "-l", metavar="PATH", help="SFX library folder (overrides config and $SFX_LIBRARY)")
    ap.add_argument("--config", type=Path, default=Path(os.environ.get("SFX_SORT_CONFIG", DEFAULT_CONFIG_PATH)))
    ap.add_argument("--dry-run", "-n", action="store_true")
    ap.add_argument("--no-fetch", action="store_true", help="don't run fetch_script before sorting")
    ap.add_argument("--undo", type=Path, metavar="JOURNAL")
    ap.add_argument("--init", action="store_true", help="write a default config file")
    ap.add_argument("--force", action="store_true", help="with --init: replace an existing config")
    ap.add_argument("--set-library", metavar="PATH", help="save the library path in the config")
    args = ap.parse_args()

    if args.init:
        return init_config(args.config, args.library, args.force)
    if args.set_library:
        return set_library(args.config, args.set_library)

    library = args.library or os.environ.get("SFX_LIBRARY") or None
    cfg = Config(args.config, library, require_library=not args.undo)
    if args.no_fetch:
        cfg.fetch_script = None
    cfg.describe()
    lock = acquire_lock(cfg.lock_path)  # noqa: F841
    if args.undo:
        return undo(args.undo, args.dry_run)
    Sorter(cfg, args.dry_run).run()


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:  # output piped into `head` etc.
        sys.stderr.close()
    except KeyboardInterrupt:
        sys.exit(130)
