"""
Desktop Pet for Windows (version 12)

Pets:     Cat, Dog, Panda, Parrot and Web Hero - each has its own look, gait,
          activities, voice and colours.
Controls: drag = pick the pet up | click = pet it | right-click = Control Center
Settings: every change in the Control Center applies instantly and is saved.
"""
import collections
import colorsys
import ctypes
import json
import math
import os
import queue
import random
import struct
import sys
import tempfile
import threading
import time
import traceback
import tkinter as tk
import tkinter.font as tkfont
import wave
from ctypes import wintypes
from tkinter import messagebox

import psutil
from PIL import ImageTk

import realistic
import sprites
import updater
from build_info import VERSION

try:
    from logos import LOGOS
except ImportError:          # only while make_logos.py is creating them
    LOGOS = {}

# Match real screen pixels on high-DPI displays
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

# =========================================================
#   Settings schema
# =========================================================
PETS = ("Cat", "Dog", "Panda", "Parrot", "Hero", "Fish")
PET_LABEL = {"Cat": "Cat", "Dog": "Dog", "Panda": "Panda", "Parrot": "Parrot",
             "Hero": "Web Hero", "Fish": "Goldfish"}
VARIANTS = {
    "Cat": ("Ginger", "Grey", "Black", "Cream"),
    "Dog": ("Golden", "Chocolate", "Husky", "Snowy"),
    "Panda": ("Classic", "Qinling", "Sakura", "Frosty"),
    "Parrot": ("Scarlet", "Sky", "Emerald", "Sunny"),
    "Hero": ("Red & Blue", "Black & Grey"),
    "Fish": ("Golden", "Koi", "Pearl", "Ruby"),
}
BEHAVIORS = ("Relaxed", "Balanced", "Playful")
FPS_MODES = ("30 FPS", "45 FPS", "60 FPS", "90 FPS", "120 FPS")
FPS = {mode: int(mode.split()[0]) for mode in FPS_MODES}
LEGACY_FPS_MODES = {"Saver": "30 FPS", "Normal": "45 FPS", "Smooth": "60 FPS"}

DEFAULT_NAMES = {"Cat": "Mochi", "Dog": "Biscuit", "Panda": "Bamboo",
                 "Parrot": "Kiwi", "Hero": "Webby", "Fish": "Goldie & Sunny"}

DEFAULTS = {
    "pet": "Cat",
    "variants": {"Cat": "Ginger", "Dog": "Golden", "Panda": "Classic",
                 "Parrot": "Scarlet", "Hero": "Red & Blue", "Fish": "Golden"},
    "names": dict(DEFAULT_NAMES),
    "size": 1.6,
    "speed": 1.0,
    "behavior": "Balanced",
    "chatty": True,
    "sleep_idle": True,
    "startup": False,
    "break_reminders": True,
    "break_every_min": 45,
    "break_idle_min": 5,
    "snooze_min": 10,
    "water_reminders": True,
    "water_every_min": 60,
    "cpu_stress": 85,
    "ram_stress": 90,
    "battery_low": 20,
    "disk_full": 95,
    "auto_ball": True,
    "ball_min_sec": 120,
    "ball_max_sec": 240,
    "fish_scene": "Pond",
    "fish_count_pond": 2,
    "fish_count_ocean": 6,
    "ocean_height": 220,
    "chase_cursor": False,
    "typing_anim": True,
    "key_sound": False,
    "perch": True,
    "sounds": True,
    "volume": 35,
    "fps": "45 FPS",
    "ui_fps": "120 FPS",
    "theme": "Neon",
    "hide_fullscreen": True,
    "panic_alerts": False,
    "low_power": False,
    "auto_update": True,
}

SCHEMA = 12


def low_spec_pc():
    """True for computers where the pet should take it easy."""
    try:
        return ((os.cpu_count() or 4) <= 4
                or psutil.virtual_memory().total <= 6.5 * 1024 ** 3)
    except Exception:
        return False


DEFAULTS["low_power"] = low_spec_pc()


def _num(value, low, high, default, integer=False):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return default
    value = min(high, max(low, value))
    return int(round(value)) if integer else value


def sanitize(raw):
    """Return a complete, valid settings dict from whatever was stored."""
    s = json.loads(json.dumps(DEFAULTS))
    s["schema"] = SCHEMA
    if not isinstance(raw, dict):
        return s
    if raw.get("pet") in PETS:
        s["pet"] = raw["pet"]
    stored = raw.get("variants")
    if isinstance(stored, dict):
        for pet, options in VARIANTS.items():
            variant = stored.get(pet)
            if variant in options:
                s["variants"][pet] = variant
            elif pet == "Hero" and variant in HERO_VARIANT_MIGRATION:
                s["variants"][pet] = HERO_VARIANT_MIGRATION[variant]
    names = raw.get("names")
    if isinstance(names, dict):
        for pet in PETS:
            n = names.get(pet)
            if isinstance(n, str) and n.strip():
                s["names"][pet] = n.strip()[:20]
    legacy = raw.get("name")                      # version 3 had one shared name
    if not isinstance(names, dict) and isinstance(legacy, str) and legacy.strip():
        s["names"][s["pet"]] = legacy.strip()[:20]
    s["size"] = _num(raw.get("size"), 0.7, 2.4, s["size"])
    s["speed"] = _num(raw.get("speed"), 0.5, 2.0, s["speed"])
    scene = raw.get("fish_scene")
    if scene in ("Pond", "Aquarium"):
        s["fish_scene"] = "Pond"
    elif scene == "Ocean":
        s["fish_scene"] = "Ocean"
    s["fish_count_pond"] = _num(raw.get("fish_count_pond"), 1, 6, 2, integer=True)
    s["fish_count_ocean"] = _num(raw.get("fish_count_ocean"), 1, 14, 6, integer=True)
    s["ocean_height"] = _num(raw.get("ocean_height"), 100, 420, s["ocean_height"],
                             integer=True)
    if raw.get("behavior") in BEHAVIORS:
        s["behavior"] = raw["behavior"]
    stored_fps = raw.get("fps")
    if stored_fps in FPS_MODES:
        s["fps"] = stored_fps
    elif stored_fps in LEGACY_FPS_MODES:
        s["fps"] = LEGACY_FPS_MODES[stored_fps]
    if raw.get("ui_fps") in FPS_MODES:
        s["ui_fps"] = raw["ui_fps"]
    # settings saved by an older version move to the new Sweet look once
    if raw.get("schema") == SCHEMA and raw.get("theme") in ("Neon", "Dark", "Light"):
        s["theme"] = raw["theme"]
    for key in ("chatty", "sleep_idle", "startup", "break_reminders", "auto_ball",
                "water_reminders", "chase_cursor", "typing_anim", "key_sound",
                "perch", "sounds", "hide_fullscreen", "panic_alerts", "low_power",
                "auto_update"):
        if isinstance(raw.get(key), bool):
            s[key] = raw[key]
    for key, low, high in (("break_every_min", 15, 180), ("break_idle_min", 1, 30),
                           ("snooze_min", 5, 60), ("cpu_stress", 50, 100),
                           ("ram_stress", 50, 100), ("battery_low", 5, 50),
                           ("disk_full", 70, 100), ("water_every_min", 15, 180),
                           ("volume", 0, 100),
                           ("ball_min_sec", 30, 1800), ("ball_max_sec", 60, 3600)):
        s[key] = _num(raw.get(key), low, high, s[key], integer=True)
    if s["ball_max_sec"] < s["ball_min_sec"]:
        s["ball_max_sec"] = s["ball_min_sec"]
    return s


# =========================================================
#   Colour palettes (the drawing code reads these globals)
# =========================================================
TRANSPARENT = "#010101"

CAT_PALETTES = {
    "Ginger": dict(FUR="#d9a875", FUR_DARK="#8f5b38", FUR_FAR="#bd8558",
                   FUR_HIGHLIGHT="#edc99e", FUR_SHADOW="#c08b5f", FUR_MARK="#a56f46",
                   LIGHT="#fff0d9", OUTLINE="#493326", PINK="#df9293",
                   PINK_LIGHT="#f5c0b5", PUPIL="#211811", EYE_IRIS="#86a85a"),
    "Grey": dict(FUR="#a3a9b3", FUR_DARK="#5c626d", FUR_FAR="#838995",
                 FUR_HIGHLIGHT="#c4cad4", FUR_SHADOW="#8b919d", FUR_MARK="#6c727e",
                 LIGHT="#eef0f4", OUTLINE="#34343f", PINK="#df9aa0",
                 PINK_LIGHT="#f5c6c8", PUPIL="#16161a", EYE_IRIS="#d8bc45"),
    "Black": dict(FUR="#3a3a42", FUR_DARK="#1e1e24", FUR_FAR="#2c2c33",
                  FUR_HIGHLIGHT="#5a5a66", FUR_SHADOW="#2a2a31", FUR_MARK="#26262c",
                  LIGHT="#5a5a64", OUTLINE="#121216", PINK="#c98089",
                  PINK_LIGHT="#e3a9ae", PUPIL="#0d0d10", EYE_IRIS="#d4c436"),
    "Cream": dict(FUR="#f0e4d0", FUR_DARK="#b89e7e", FUR_FAR="#d9c9af",
                  FUR_HIGHLIGHT="#fbf4e8", FUR_SHADOW="#e1d1b8", FUR_MARK="#d3be9f",
                  LIGHT="#fffaf0", OUTLINE="#6a5646", PINK="#e59a9c",
                  PINK_LIGHT="#f7c8c0", PUPIL="#241a14", EYE_IRIS="#6fb2da"),
}
DOG_PALETTES = {
    "Golden": dict(DG_FUR="#e2b06a", DG_FUR_D="#b97d3b", DG_FUR_HI="#f2cc92",
                   DG_LIGHT="#fbe9c6", DG_OUT="#4a3020", DG_NOSE="#2b1f1a",
                   DG_COLLAR="#e2504b", DG_SPOT=None, DG_EYE="#5a3a22",
                   DG_SHADE="#c9944f", DG_PRICK=False, DG_MASK=False),
    "Chocolate": dict(DG_FUR="#8a5a3c", DG_FUR_D="#5c3a25", DG_FUR_HI="#a97a58",
                      DG_LIGHT="#e7c9a5", DG_OUT="#2e1a10", DG_NOSE="#1c1210",
                      DG_COLLAR="#4fa3e0", DG_SPOT=None, DG_EYE="#3a2214",
                      DG_SHADE="#734a31", DG_PRICK=False, DG_MASK=False),
    "Husky": dict(DG_FUR="#9aa5b4", DG_FUR_D="#505968", DG_FUR_HI="#b9c3d0",
                  DG_LIGHT="#f5f7fa", DG_OUT="#2b3340", DG_NOSE="#222a34",
                  DG_COLLAR="#f2b84b", DG_SPOT=None, DG_EYE="#5cb8e8",
                  DG_SHADE="#828d9c", DG_PRICK=True, DG_MASK=True),
    "Snowy": dict(DG_FUR="#f6f3ee", DG_FUR_D="#2c2a30", DG_FUR_HI="#ffffff",
                  DG_LIGHT="#ffffff", DG_OUT="#3a3636", DG_NOSE="#222222",
                  DG_COLLAR="#e0577d", DG_SPOT="#2c2a30", DG_EYE="#5a3a22",
                  DG_SHADE="#e2ddd4", DG_PRICK=False, DG_MASK=False),
}
PANDA_PALETTES = {
    "Classic": dict(PD_WHITE="#f3efe7", PD_SHADE="#d8d2c6", PD_BLACK="#201c1d",
                    PD_BLACK_HI="#433d3e", PD_OUT="#2a2223", PD_EYE="#fffaf0"),
    "Qinling": dict(PD_WHITE="#f1e4cf", PD_SHADE="#d9c8ac", PD_BLACK="#6b4630",
                    PD_BLACK_HI="#8d6246", PD_OUT="#4a3022", PD_EYE="#fffaf0"),
    "Sakura": dict(PD_WHITE="#fcf4f0", PD_SHADE="#efdcd8", PD_BLACK="#e48fae",
                   PD_BLACK_HI="#f3b3c9", PD_OUT="#8a4a62", PD_EYE="#6b2a45"),
    "Frosty": dict(PD_WHITE="#f2f7fb", PD_SHADE="#d5e1ec", PD_BLACK="#5f86b3",
                   PD_BLACK_HI="#86a8cf", PD_OUT="#2e4666", PD_EYE="#f7fbff"),
}
PARROT_BASE = dict(PR_FACE="#f6f1e6", PR_BEAK="#ece2cb", PR_BEAK_D="#3b3430",
                   PR_LEG="#7a6a5c")
PARROT_PALETTES = {
    "Scarlet": dict(PARROT_BASE, PR_BODY="#d8372f", PR_BODY_D="#a82520",
                    PR_HI="#ee6a58", PR_BREAST="#e24a3f", PR_WING_A="#f2c230",
                    PR_WING_B="#2a6fb5", PR_WING_B_FAR="#1f5490", PR_WING_C="#46c0cc",
                    PR_TAIL_A="#d8372f", PR_TAIL_B="#2a6fb5", PR_OUT="#4a1a17"),
    "Sky": dict(PARROT_BASE, PR_BODY="#2e7fd4", PR_BODY_D="#2263ad",
                PR_HI="#69a9ee", PR_BREAST="#f2c230", PR_WING_A="#4fb3ea",
                PR_WING_B="#173f86", PR_WING_B_FAR="#10306a", PR_WING_C="#7fd6f2",
                PR_TAIL_A="#2e7fd4", PR_TAIL_B="#173f86", PR_OUT="#142a52"),
    "Emerald": dict(PARROT_BASE, PR_BODY="#2fae6a", PR_BODY_D="#1f8a50",
                    PR_HI="#66d08f", PR_BREAST="#86d46c", PR_WING_A="#f0d040",
                    PR_WING_B="#1e6fb0", PR_WING_B_FAR="#165286", PR_WING_C="#52c3d6",
                    PR_TAIL_A="#2fae6a", PR_TAIL_B="#d84a3a", PR_OUT="#14442a"),
    "Sunny": dict(PARROT_BASE, PR_BODY="#f4c430", PR_BODY_D="#d9a21b",
                  PR_HI="#ffe27a", PR_BREAST="#ffd95c", PR_WING_A="#ff9f43",
                  PR_WING_B="#2fa8a0", PR_WING_B_FAR="#237f79", PR_WING_C="#7fe0d6",
                  PR_TAIL_A="#ff9f43", PR_TAIL_B="#2fa8a0", PR_OUT="#5a3d0a"),
}
def shade(color, f):
    """Make a '#rrggbb' colour darker (f < 1) or lighter (f > 1)."""
    c = color.lstrip("#")
    r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(v * f))) for v in (r, g, b))


def _hero(suit, acc, out, face, hair, web):
    return dict(HR_SUIT=suit, HR_SUIT_D=shade(suit, 0.78), HR_SUIT_L=shade(suit, 1.28),
                HR_ACC=acc, HR_ACC_D=shade(acc, 0.72), HR_OUT=out, HR_FACE=face,
                HR_HAIR=hair, HR_PANTS=acc, HR_GLOVE=suit, HR_EYE="#ffffff",
                HR_WEB=web)


HERO_PALETTES = {
    "Red & Blue": _hero("#d00020", "#0055cc", "#111111", "#f2c7a0", "#20202a",
                        "#54101b"),
    "Black & Grey": _hero("#252a34", "#aeb8c8", "#11141b", "#f0cdb5", "#3a414d",
                          "#d7e0ee"),
}
HERO_VARIANT_MIGRATION = {
    "Sunset": "Red & Blue", "Mint": "Red & Blue", "Berry": "Red & Blue",
    "Lemon": "Red & Blue", "Forest": "Red & Blue", "Midnight": "Black & Grey",
}
FISH_PALETTES = {
    "Golden": dict(FS_BODY="#ffb02e", FS_BELLY="#ffe38c", FS_FIN="#ff8a1f", FS_SPOT="",
                   FS_OUT="#8a3d0a", FB_BODY="#ff9433", FB_BELLY="#ffd27a", FB_FIN="#ff6f1c",
                   FB_SPOT="", FB_OUT="#8a3d0a"),
    "Koi": dict(FS_BODY="#fff3e8", FS_BELLY="#ffffff", FS_FIN="#ffd2b0", FS_SPOT="#ff7a2a",
                FS_OUT="#7a3a1c", FB_BODY="#ff8f3d", FB_BELLY="#ffd9ae", FB_FIN="#ffb070",
                FB_SPOT="#fff3e8", FB_OUT="#7a3a1c"),
    "Pearl": dict(FS_BODY="#fbe9f4", FS_BELLY="#fff7fb", FS_FIN="#ffb9db", FS_SPOT="",
                  FS_OUT="#8a5a78", FB_BODY="#ffeab8", FB_BELLY="#fff6dc", FB_FIN="#ffc87a",
                  FB_SPOT="", FB_OUT="#8a6a3a"),
    "Ruby": dict(FS_BODY="#ff5b6b", FS_BELLY="#ffb1b8", FS_FIN="#ff3d52", FS_SPOT="",
                 FS_OUT="#7a1a2a", FB_BODY="#ff8a7a", FB_BELLY="#ffd0c4", FB_FIN="#ff6a5a",
                 FB_SPOT="", FB_OUT="#7a1a2a"),
}
PALETTES = {"Cat": CAT_PALETTES, "Dog": DOG_PALETTES, "Panda": PANDA_PALETTES,
            "Parrot": PARROT_PALETTES, "Hero": HERO_PALETTES, "Fish": FISH_PALETTES}
SWATCH_KEY = {"Cat": ("FUR", "LIGHT"), "Dog": ("DG_FUR", "DG_FUR_D"),
              "Panda": ("PD_BLACK", "PD_WHITE"), "Parrot": ("PR_BODY", "PR_WING_B"),
              "Hero": ("HR_SUIT", "HR_ACC"), "Fish": ("FS_BODY", "FS_FIN")}


def swatch(pet, variant):
    """Two colours that describe a variant (used by the settings window)."""
    if pet in realistic.QUADS:
        col = realistic.QUADS[pet][1][variant]
        return col["body"], col["belly"] if pet != "Panda" else col["leg"]
    if pet in realistic.BIRDS:
        col = realistic.BIRDS[pet][variant]
        return col["body"], col["tip"]
    if pet == "Fish":
        col = realistic.FISH[variant]
        return col["body"], col["spot"] or col["belly"]
    pal = PALETTES[pet][variant]
    a, b = SWATCH_KEY[pet]
    return pal[a], pal[b]


def apply_palettes(variants):
    g = globals()
    for pet, palettes in PALETTES.items():
        g.update(palettes[variants[pet]])


apply_palettes(DEFAULTS["variants"])

BREAK_MESSAGES = [
    "You've been working a while. Stretch time!",
    "Look away from the screen for 20 seconds.",
    "Time for water and a short walk!",
    "Rest your eyes and shoulders a bit.",
]
WATER_MESSAGES = [
    "Glug glug! Time to drink some water.",
    "Water break! Your body will thank you.",
    "Have you had water lately? Take a sip!",
]
HERO_WORDS = ["ZIP!", "WHOOSH!", "SWING!", "WHEEE!", "ZOOM!", "WOO-HOO!"]
HERO_COMBAT_ACTIONS = ("left_punch", "right_punch", "kick", "uppercut", "dodge",
                       "combo_attack", "web_shoot", "web_trap")
HERO_TIMED = ("look", "inspect", "crouch", "herolanding", "sit", "pose", "dance", "stretch")

GRAVITY = 1700.0
PET_SCALE = {"Cat": 1.0, "Dog": 1.05, "Panda": 1.15, "Parrot": 0.95, "Hero": 1.0,
             "Fish": 1.0}
HANG = {"Cat": 62, "Dog": 68, "Panda": 80, "Parrot": 62, "Hero": 92, "Fish": 40}   # grab-to-feet
BODY_C = {"Cat": -26, "Dog": -29, "Panda": -36, "Parrot": -32, "Hero": -36, "Fish": -20}
NAPE = {"Cat": (16, 42), "Dog": (22, 54), "Panda": (26, 54), "Parrot": (2, 48),
        "Hero": (4, 90), "Fish": (0, 20)}
MARGIN = {"Cat": 45, "Dog": 52, "Panda": 62, "Parrot": 66, "Hero": 40, "Fish": 60}
REACH = {"Cat": 48, "Dog": 54, "Panda": 60, "Parrot": 48, "Hero": 42, "Fish": 60}
SIT_H = {"Cat": 66, "Dog": 70, "Panda": 80, "Parrot": 66, "Hero": 62, "Fish": 40}
HEIGHT = {"Cat": 62, "Dog": 66, "Panda": 80, "Parrot": 70, "Hero": 100, "Fish": 70}
CALM = ("walk", "sit", "preen", "sing", "flap", "eat", "fly", "bark", "dig",
        "scratch", "pose", "dance", "stretch", "look", "crouch")
TYPE_FROM = ("walk", "sit", "preen", "sing", "flap", "eat", "bark", "dig", "scratch",
             "pose", "roll", "follow", "dance", "stretch", "look", "crouch")
CURSOR_FROM = ("walk", "sit", "preen", "sing", "flap", "eat", "bark", "dig", "scratch",
               "pose", "roll", "dance", "stretch", "look", "crouch")
BALL_FROM = ("walk", "sit", "preen", "sing", "flap", "eat", "bark", "dig", "scratch",
             "pose", "follow", "roll", "dance", "stretch", "look", "crouch")
STATIC_STATES = ("sit", "sleep", "preen", "eat", "alert", "hungry", "bark", "scratch",
                 "pose", "perch")

# speed (pixels/second at size 1.0) and gait settings for every pet
LOCO = {
    "Cat": dict(walk=38, run=120, panic=150, near=70, far=135,
                rate=dict(walk=6, run=11, panic=14, near=7, far=12)),
    "Dog": dict(walk=44, run=135, panic=165, near=80, far=150,
                rate=dict(walk=6.5, run=12, panic=15, near=8, far=13)),
    "Panda": dict(walk=26, run=62, panic=75, near=45, far=80,
                  amp=dict(walk=9, run=12, panic=12, near=9, far=12)),
    "Parrot": dict(walk=26, run=26, panic=95, near=26, far=26,
                   amp=dict(walk=5, run=5, panic=8, near=5, far=5)),
    "Hero": dict(walk=32, run=95, panic=115, near=52, far=100,
                 amp=dict(walk=8, run=11, panic=11, near=8, far=11)),
}

WEIGHTS = {
    "Cat": {
        "Relaxed": {"walk": .25, "run": .05, "sit": .50, "sleep": .20},
        "Balanced": {"walk": .40, "run": .15, "sit": .33, "sleep": .12},
        "Playful": {"walk": .52, "run": .25, "sit": .18, "sleep": .05}},
    "Dog": {
        "Relaxed": {"walk": .20, "run": .03, "sit": .35, "sleep": .22, "bark": .04,
                    "dig": .05, "scratch": .06, "roll": .05},
        "Balanced": {"walk": .30, "run": .12, "sit": .22, "sleep": .10, "bark": .07,
                     "dig": .07, "scratch": .06, "roll": .06},
        "Playful": {"walk": .30, "run": .22, "sit": .08, "sleep": .03, "bark": .12,
                    "dig": .09, "scratch": .05, "roll": .11}},
    "Panda": {
        "Relaxed": {"walk": .18, "run": .02, "sit": .22, "eat": .25, "sleep": .28, "edge": .05},
        "Balanced": {"walk": .28, "run": .06, "sit": .18, "eat": .20, "sleep": .12, "edge": .16},
        "Playful": {"walk": .34, "run": .14, "sit": .10, "eat": .14, "sleep": .04, "edge": .24}},
    "Parrot": {
        "Relaxed": {"walk": .12, "sit": .30, "preen": .18, "sing": .10, "flap": .05,
                    "fly": .10, "sleep": .15},
        "Balanced": {"walk": .20, "sit": .15, "preen": .13, "sing": .12, "flap": .08,
                     "fly": .24, "sleep": .08},
        "Playful": {"walk": .22, "sit": .08, "preen": .08, "sing": .16, "flap": .10,
                    "fly": .34, "sleep": .02}},
    "Hero": {
        "Relaxed": {"walk": .18, "run": .02, "sit": .26, "sleep": .16, "edge": .03,
                    "webzip": .05, "flip": .03, "pose": .06, "eat": .10, "dance": .05,
                    "stretch": .06, "look": .05, "inspect": .03, "crouch": .03,
                    "backflip": .02, "roll": .02, "spinjump": .01},
        "Balanced": {"walk": .20, "run": .06, "sit": .13, "sleep": .06, "edge": .10,
                     "webzip": .10, "flip": .06, "pose": .08, "eat": .08, "dance": .08,
                     "stretch": .05, "look": .05, "inspect": .04, "crouch": .04,
                     "backflip": .05, "roll": .04, "spinjump": .03},
        "Playful": {"walk": .16, "run": .10, "sit": .06, "sleep": .02, "edge": .16,
                    "webzip": .14, "flip": .10, "pose": .07, "eat": .04, "dance": .12,
                    "stretch": .03, "look": .03, "inspect": .04, "crouch": .04,
                    "backflip": .08, "roll": .06, "spinjump": .06}},
}

PET_BLURB = {
    "Fish": "Pick a cosy garden POND with a few fish, or an open OCEAN across your screen. They swim, leap, splash, make waves and love to be fed!",
    "Cat": "Quick and curious. Loves naps, chasing yarn and washing its paws.",
    "Dog": "Loyal and bouncy. Barks, digs holes, fetches the ball and rolls over!",
    "Panda": "Big, soft and sleepy. Munches bamboo and climbs the screen edge.",
    "Parrot": "A colourful chatterbox. Sings, flaps, flies and lands softly.",
    "Hero": "A cheerful kid hero with web gadgets! Climbs the screen edges, swings on webs, dances, snacks and naps like a real person.",
}
BEHAVIOR_BLURB = {
    "Relaxed": "Lazy and calm. Lots of sitting and napping.",
    "Balanced": "A nice mix of walking, resting and playing.",
    "Playful": "Full of energy. Runs, flies, climbs and plays a lot!",
}
VOICE = {"Cat": "meow", "Dog": "bark", "Panda": "squeak", "Parrot": "chirp",
         "Hero": "hup", "Fish": "bubble"}
PICKUP_TEXT = {"Cat": "Meeeow! Put me down!", "Dog": "Woof! Wheee, I'm flying!",
               "Panda": "Careful, please! I want to climb!",
               "Parrot": "Squawk! Let me perch!", "Hero": "Hey! Put me down, buddy!", "Fish": "Blub! Careful with the pond!"}
FOOD_BALL = {"Cat": "wool ball", "Dog": "ball", "Panda": "ball", "Parrot": "seed",
             "Hero": "flying disc", "Fish": "food"}

LOCO["Fish"] = LOCO["Cat"]
WEIGHTS["Fish"] = WEIGHTS["Cat"]

KB_COLS, KB_ROWS = 8, 3
TYPE_KEYS = ([0x08, 0x0D, 0x20] + list(range(0x30, 0x3A)) + list(range(0x41, 0x5B))
             + list(range(0x60, 0x6A)) + [0xBA, 0xBB, 0xBC, 0xBD, 0xBE, 0xBF, 0xC0,
                                          0xDB, 0xDC, 0xDD, 0xDE])


# =========================================================
#   Sound effects (made from scratch, no files needed)
# =========================================================
RATE = 22050


def _tone(f0, f1, dur, vol=1.0, decay=3.0, vib=0.0, harm=0.0, rate=RATE):
    n = max(1, int(rate * dur))
    out, ph = [], 0.0
    for i in range(n):
        u = i / n
        f = (f0 + (f1 - f0) * u) * (1 + vib * math.sin(2 * math.pi * 7 * u * dur))
        ph += 2 * math.pi * f / rate
        env = (1 - math.exp(-u * dur * 400)) * math.exp(-decay * u)
        out.append(vol * env * (math.sin(ph) + harm * math.sin(2 * ph)) / (1 + harm))
    return out


def _noise(dur, vol=1.0, decay=5.0, smooth=0.0, rate=RATE, seed=7):
    rnd = random.Random(seed)
    n = max(1, int(rate * dur))
    out, y = [], 0.0
    for i in range(n):
        x = rnd.uniform(-1, 1)
        y = y * smooth + x * (1 - smooth)
        out.append(vol * y * math.exp(-decay * i / n))
    return out


def _gap(dur, rate=RATE):
    return [0.0] * int(rate * dur)


def _mix(*tracks):
    n = max(len(t) for t in tracks)
    out = [0.0] * n
    for t in tracks:
        for i, v in enumerate(t):
            out[i] += v
    return out


def _cat(*tracks):
    out = []
    for t in tracks:
        out.extend(t)
    return out


def _norm(x, peak=0.9):
    m = max(1e-9, max(abs(v) for v in x))
    return [v * peak / m for v in x]


def _curve(*pts):
    """Piecewise-linear function of u (0..1) through (u, value) points."""
    def f(u):
        if u <= pts[0][0]:
            return pts[0][1]
        for (u0, v0), (u1, v1) in zip(pts, pts[1:]):
            if u <= u1:
                return v0 + (v1 - v0) * (u - u0) / max(1e-9, u1 - u0)
        return pts[-1][1]
    return f


def _env(n, attack, release, hold=None):
    """Amplitude envelope: quick attack, optional shape, smooth release."""
    a = max(1, int(attack * RATE))
    r = max(1, int(release * RATE))
    out = []
    for i in range(n):
        v = min(1.0, i / a) * min(1.0, (n - i) / r)
        out.append(v * (hold(i / n) if hold else 1.0))
    return out


def _source(f0, n, vib=0.0, vibhz=6.0, noise=0.0, jitter=0.004, seed=1, rate=RATE):
    """A voice source: a buzzing vocal-fold wave plus a little breath noise."""
    rnd = random.Random(seed)
    ph, out = 0.0, []
    for i in range(n):
        f = f0(i / n) * (1 + vib * math.sin(2 * math.pi * vibhz * i / rate))
        f *= 1 + jitter * rnd.uniform(-1, 1)
        ph = (ph + f / rate) % 1.0
        saw = 1.0 - 2.0 * ph
        out.append(saw * 0.8 + 0.2 * (saw * saw * saw) + noise * rnd.uniform(-1, 1))
    return out


def _formants(src, tracks, rate=RATE):
    """Shape a source with moving vocal-tract resonances: tracks = [(freq(u), bw(u), gain)]."""
    n, nf = len(src), len(tracks)
    y1, y2 = [0.0] * nf, [0.0] * nf
    coef = []
    out = [0.0] * n
    for i in range(n):
        if i % 24 == 0:
            u = i / n
            coef = []
            for fr, bw, g in tracks:
                f = fr(u) if callable(fr) else fr
                b = bw(u) if callable(bw) else bw
                r = math.exp(-math.pi * b / rate)
                coef.append((g * (1 - r), 2 * r * math.cos(2 * math.pi * f / rate), -r * r))
        s = src[i]
        tot = 0.0
        for k in range(nf):
            a, b1, b2 = coef[k]
            y = a * s + b1 * y1[k] + b2 * y2[k]
            y2[k], y1[k] = y1[k], y
            tot += y
        out[i] = tot
    return out


def _voice(dur, f0, fm, vib=0.0, vibhz=6.0, noise=0.0, attack=0.02, release=0.05,
           hold=None, seed=1, drive=0.0):
    n = int(RATE * dur)
    x = _formants(_source(f0, n, vib, vibhz, noise, seed=seed), fm)
    x = _norm(x)
    e = _env(n, attack, release, hold)
    x = [v * g for v, g in zip(x, e)]
    if drive:
        x = [math.tanh(v * (1 + drive)) for v in x]
    return _norm(x, 0.85)


def _meow(short=False):
    d = 0.42 if short else 0.85
    f0 = _curve((0, 430), (0.16, 640), (0.5, 720), (0.8, 560), (1, 340)) if not short else \
        _curve((0, 600), (0.3, 820), (1, 560))
    f1 = _curve((0, 330), (0.22, 420), (0.55, 900), (1, 560))
    f2 = _curve((0, 2250), (0.22, 2350), (0.55, 1450), (1, 1050))
    return _voice(d, f0, [(f1, 110, 1.0), (f2, 170, 0.55), (2900, 260, 0.25), (650, 300, 0.3)],
                  vib=0.012, vibhz=5.5, noise=0.04, attack=0.05, release=0.18,
                  hold=lambda u: 0.55 + 0.45 * math.sin(math.pi * min(1.0, u * 1.15)), seed=4)


def _purr():
    n = int(RATE * 1.3)
    rnd = random.Random(11)
    imp = [0.0] * n
    period = int(RATE / 25.0)
    for k in range(0, n, period):
        for j in range(min(period // 3, n - k)):
            imp[k + j] = rnd.uniform(-1, 1) * math.exp(-j / (period * 0.12))
    x = _formants(imp, [(150, 90, 1.0), (330, 160, 0.8), (700, 300, 0.35)])
    x = _norm(x)
    e = _env(n, 0.25, 0.4)
    return [v * g * 0.8 for v, g in zip(x, e)]


def _bark1(f_hi, f_lo, seed):
    f0 = _curve((0, f_hi), (0.25, f_hi * 0.93), (1, f_lo))
    f1 = _curve((0, 560), (0.3, 720), (1, 520))
    f2 = _curve((0, 1000), (0.3, 1180), (1, 950))
    return _voice(0.2, f0, [(f1, 130, 1.0), (f2, 170, 0.7), (2450, 300, 0.3), (180, 100, 0.5)],
                  vib=0.0, noise=0.22, attack=0.006, release=0.08,
                  hold=lambda u: math.exp(-2.2 * u), seed=seed, drive=2.0)


def _bark():
    return _cat(_bark1(280, 170, 2), _gap(0.11), _bark1(250, 150, 3))


def _squeak():
    out = []
    for i, (a, b) in enumerate(((820, 1150), (950, 760))):
        f0 = _curve((0, a), (0.5, b), (1, a * 0.9))
        out.append(_voice(0.2, f0, [(950, 140, 1.0), (2350, 220, 0.5), (3300, 300, 0.2)],
                          vib=0.05, vibhz=26, noise=0.03, attack=0.02, release=0.08, seed=7 + i))
        out.append(_gap(0.05))
    return _cat(*out[:-1])


def _whistle(f0, dur, vib=0.0, vibhz=30.0, vol=0.8, harm=0.12):
    n = int(RATE * dur)
    out, ph = [], 0.0
    e = _env(n, 0.012, 0.03)
    for i in range(n):
        u = i / n
        f = f0(u) * (1 + vib * math.sin(2 * math.pi * vibhz * i / RATE))
        ph += 2 * math.pi * f / RATE
        out.append(vol * e[i] * (math.sin(ph) + harm * math.sin(2 * ph)))
    return out


def _chirp():
    return _cat(_whistle(_curve((0, 2300), (1, 3400)), 0.09), _gap(0.03),
                _whistle(_curve((0, 3100), (0.5, 3700), (1, 2500)), 0.13, vib=0.02),
                _gap(0.03),
                _whistle(_curve((0, 2600), (1, 3300)), 0.06),
                _whistle(_curve((0, 3300), (1, 2700)), 0.06),
                _whistle(_curve((0, 2700), (1, 3300)), 0.06))


def _squawk():
    f0 = _curve((0, 780), (0.25, 1050), (0.7, 900), (1, 620))
    return _voice(0.34, f0, [(1500, 220, 1.0), (2700, 300, 0.7), (3800, 400, 0.35)],
                  vib=0.03, vibhz=22, noise=0.18, attack=0.015, release=0.09,
                  hold=lambda u: 1.0 - 0.4 * u, seed=9, drive=1.5)


def _hup():
    f0 = _curve((0, 150), (0.4, 128), (1, 100))
    return _voice(0.2, f0, [(640, 90, 1.0), (1190, 110, 0.7), (2400, 180, 0.25)],
                  vib=0.0, noise=0.1, attack=0.02, release=0.09,
                  hold=lambda u: math.exp(-1.6 * u), seed=5)


def _whoosh(rate=RATE):
    n = int(rate * 0.42)
    rnd = random.Random(3)
    src = [rnd.uniform(-1, 1) for _ in range(n)]
    cen = _curve((0, 450), (0.45, 2800), (1, 650))
    x = _norm(_formants(src, [(cen, lambda u: 700, 1.0), (lambda u: cen(u) * 0.5, 500, 0.4)]))
    return _norm([v * math.sin(math.pi * i / n) ** 1.6 for i, v in enumerate(x)], 0.85)


def _bloop(f0=300, f1=850, dur=0.11, vol=0.6):
    n = int(RATE * dur)
    out, ph = [], 0.0
    for i in range(n):
        u = i / n
        f = f0 * (f1 / f0) ** (u ** 0.8)
        ph += 2 * math.pi * f / RATE
        out.append(vol * math.sin(ph) * math.sin(math.pi * min(1.0, u * 1.1)) * math.exp(-2.4 * u))
    return out


def _munch():
    bits = []
    for k in range(3):
        bits.append(_mix(_noise(0.045, 0.7, 6, 0.5, seed=20 + k),
                         _tone(180, 90, 0.05, 0.3, 6)))
        bits.append(_gap(0.06))
    return _cat(*bits[:-1])


SOUNDS = {
    "click": lambda: _mix(_noise(0.012, 0.7, 4, 0.5), _tone(2400, 1600, 0.025, 0.35, 6)),
    "thud": lambda: _mix(_tone(150, 50, 0.16, 0.9, 5, harm=0.4), _noise(0.05, 0.4, 8, 0.9)),
    "pop": lambda: _tone(750, 260, 0.08, 0.8, 6),
    "meow": _meow,
    "mew": lambda: _meow(True),
    "purr": _purr,
    "bark": _bark,
    "squeak": _squeak,
    "chirp": _chirp,
    "squawk": _squawk,
    "hup": _hup,
    "munch": _munch,
    "whoosh": _whoosh,
    "boing": lambda: _cat(_tone(300, 800, 0.1, 0.7, 1), _tone(800, 300, 0.25, 0.7, 3, vib=0.05)),
    "ding": lambda: _mix(_tone(880, 880, 0.55, 0.6, 5), _tone(1320, 1320, 0.55, 0.3, 6)),
    "splash": lambda: _mix(_noise(0.34, 0.85, 3.2, 0.42), _tone(240, 80, 0.22, 0.45, 5)),
    "plop": lambda: _mix(_tone(560, 190, 0.1, 0.8, 6), _noise(0.05, 0.3, 8, 0.5)),
    "bubble": lambda: _norm(_cat(_bloop(280, 800, 0.11), _gap(0.04), _bloop(380, 1100, 0.07, 0.4)), 0.6),
    "heart": lambda: _cat(_tone(660, 660, 0.08, 0.6, 2), _tone(990, 990, 0.2, 0.6, 4)),
}
VOICE_POOL = {"Cat": ("meow", "meow", "mew"), "Dog": ("bark",), "Panda": ("squeak",),
              "Parrot": ("chirp", "chirp", "squawk"), "Hero": ("hup",), "Fish": ("bubble",)}


class Sfx:
    """Plays short generated sounds through winsound (Windows only)."""

    def __init__(self):
        self.ok = False
        self.last = {}
        try:
            import winsound
            self.winsound = winsound
            self.dir = os.path.join(tempfile.gettempdir(), "DesktopPetSounds2")
            os.makedirs(self.dir, exist_ok=True)
            self.ok = True
        except Exception:
            pass

    def _file(self, name, volume):
        step = int(round(volume / 10.0))
        path = os.path.join(self.dir, f"{name}_{step}.wav")
        if not os.path.exists(path):
            amp = 0.9 * (step / 10.0) ** 1.6 * 32767
            samples = SOUNDS[name]()
            data = struct.pack("<%dh" % len(samples),
                               *[int(max(-1.0, min(1.0, v)) * amp) for v in samples])
            with wave.open(path, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(22050)
                w.writeframes(data)
        return path

    def play(self, name, volume):
        if not self.ok or volume <= 0 or name not in SOUNDS:
            return
        now = time.time()
        if now - self.last.get(name, 0.0) < 0.04:
            return
        self.last[name] = now
        try:
            self.winsound.PlaySound(self._file(name, volume),
                                    self.winsound.SND_FILENAME | self.winsound.SND_ASYNC
                                    | self.winsound.SND_NODEFAULT)
        except Exception:
            pass


# =========================================================
#   Windows helpers
# =========================================================
# new animals behave like one of the originals
KIN = {"Fox": "Dog", "Tiger": "Cat", "Rabbit": "Cat", "Owl": "Parrot"}
PETS = ("Cat", "Dog", "Panda", "Fox", "Tiger", "Rabbit", "Parrot", "Owl", "Fish", "Hero")
for _new, _like in KIN.items():
    for _table in (PET_SCALE, HANG, BODY_C, NAPE, MARGIN, REACH, SIT_H, HEIGHT, LOCO, WEIGHTS,
                   VOICE, VOICE_POOL, PICKUP_TEXT, FOOD_BALL):
        _table[_new] = _table[_like]
PET_LABEL.update(Fox="Fox", Tiger="Tiger", Rabbit="Rabbit", Owl="Owl")
for _pet, _name in (("Fox", "Rusty"), ("Tiger", "Raja"), ("Rabbit", "Clover"), ("Owl", "Sage")):
    VARIANTS[_pet] = tuple(realistic.BIRDS[_pet] if _pet in realistic.BIRDS
                           else realistic.QUADS[_pet][1])
    DEFAULT_NAMES[_pet] = DEFAULTS["names"][_pet] = _name
    DEFAULTS["variants"][_pet] = VARIANTS[_pet][0]
PET_BLURB.update(
    Fox="Sharp-eyed and curious, with a big brush of a tail.",
    Tiger="A striped big cat that fits on your taskbar.",
    Rabbit="Quiet and soft, with tall ears that are always listening.",
    Owl="A watchful night bird that glides across your screen.")
PET_SCALE.update(Tiger=1.2, Rabbit=1.0, Fox=1.02, Owl=1.0)
HEIGHT.update(Cat=76, Dog=76, Panda=84, Fox=82, Tiger=86, Rabbit=78, Parrot=70, Owl=72)
SIT_H.update(Cat=72, Dog=72, Panda=80, Fox=76, Tiger=78, Rabbit=64, Parrot=64, Owl=66)
MARGIN.update(Cat=62, Dog=62, Panda=58, Fox=70, Tiger=74, Rabbit=44)
REACH.update(Cat=62, Dog=62, Panda=62, Fox=70, Tiger=72, Rabbit=44)
HANG.update(Cat=64, Dog=64, Panda=58, Fox=64, Tiger=68, Rabbit=48, Parrot=56, Owl=56)


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


SKIP_CLASSES = ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                "TkTopLevel", "Windows.UI.Core.CoreWindow", "NotifyIconOverflowWindow",
                "XamlExplorerHostIslandWindow")


def idle_seconds():
    """Seconds since the last keyboard or mouse activity."""
    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(info)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
    now = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
    return ((now - info.dwTime) & 0xFFFFFFFF) / 1000.0


def cursor_pos():
    pt = POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def keys_pressed(previous):
    """Return (set of keys now down, number of new key presses).

    Only the fact that a key went down is used - never which key it was."""
    g = ctypes.windll.user32.GetAsyncKeyState
    down = {k for k in TYPE_KEYS if g(k) & 0x8000}
    return down, len(down - previous)


def work_area(root):
    """Screen area not covered by the taskbar: left, top, right, bottom."""
    try:
        rect = wintypes.RECT()
        ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)
        if rect.right > rect.left and rect.bottom > rect.top:
            return rect.left, rect.top, rect.right, rect.bottom
    except Exception:
        pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight() - 48


class APPBARDATA(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND),
                ("uCallbackMessage", wintypes.UINT), ("uEdge", wintypes.UINT),
                ("rc", wintypes.RECT), ("lParam", wintypes.LPARAM)]


def taskbar_autohide():
    try:
        data = APPBARDATA()
        data.cbSize = ctypes.sizeof(data)
        return bool(ctypes.windll.shell32.SHAppBarMessage(4, ctypes.byref(data)) & 1)
    except Exception:
        return False


def taskbar_rect():
    """Where the main taskbar is right now (it slides when it auto-hides)."""
    try:
        u = ctypes.windll.user32
        u.FindWindowW.restype = wintypes.HWND
        hwnd = u.FindWindowW("Shell_TrayWnd", None)
        if not hwnd:
            return None
        r = wintypes.RECT()
        u.GetWindowRect(hwnd, ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom
    except Exception:
        return None


class TaskbarWatch:
    """Tracks an auto-hidden bottom taskbar and guesses when it is about to appear."""

    def __init__(self):
        self.autohide = False
        self.thickness = 48
        self.next_state = 0.0
        self.last_cursor = None
        self.hold_until = 0.0

    def lift(self, now, screen_h):
        """How many pixels the floor has to rise for the taskbar."""
        if now >= self.next_state:
            self.next_state = now + 2.0
            self.autohide = taskbar_autohide()
        if not self.autohide:
            return 0
        rect = taskbar_rect()
        if rect is None:
            return 0
        left, top, right, bottom = rect
        width, height = right - left, bottom - top
        if height >= width or top < screen_h / 2:     # docked at a side or the top
            return 0
        self.thickness = height
        shown = max(0, min(height, screen_h - top))
        _x, y = cursor_pos()
        speed = 0.0
        if self.last_cursor is not None:
            speed = (y - self.last_cursor[0]) / max(now - self.last_cursor[1], 0.001)
        self.last_cursor = (y, now)
        # predict: the pointer is on the edge, or will reach it within a quarter second
        if y >= screen_h - 2 or (speed > 250 and y + speed * 0.25 >= screen_h - 1):
            self.hold_until = now + 0.6
        elif shown > 4 and y >= screen_h - self.thickness:
            self.hold_until = now + 0.3
        if now < self.hold_until:
            return self.thickness
        return shown if shown > 4 else 0


def _window_box(hwnd):
    r = wintypes.RECT()
    try:
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(
                hwnd, 9, ctypes.byref(r), ctypes.sizeof(r)) == 0:
            return r.left, r.top, r.right, r.bottom
    except Exception:
        pass
    ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def list_windows(max_items=10):
    """Visible normal windows, top of the stack first: (hwnd, l, t, r, b)."""
    out = []
    try:
        u = ctypes.windll.user32
        buf = ctypes.create_unicode_buffer(64)
        proc_type = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

        def cb(hwnd, _lp):
            try:
                if not u.IsWindowVisible(hwnd) or u.IsIconic(hwnd):
                    return True
                if u.GetWindowTextLengthW(hwnd) == 0:
                    return True
                if u.GetWindowLongW(hwnd, -20) & 0x80:          # tool window
                    return True
                u.GetClassNameW(hwnd, buf, 64)
                if buf.value in SKIP_CLASSES:
                    return True
                cloaked = ctypes.c_int(0)
                ctypes.windll.dwmapi.DwmGetWindowAttribute(
                    hwnd, 14, ctypes.byref(cloaked), 4)
                if cloaked.value:
                    return True
                out.append((int(hwnd),) + _window_box(hwnd))
            except Exception:
                pass
            return len(out) < max_items

        u.EnumWindows(proc_type(cb), 0)
    except Exception:
        pass
    return out


def window_rect(hwnd):
    """Current rectangle of a window, or None if it is gone or minimised."""
    try:
        u = ctypes.windll.user32
        if not u.IsWindow(hwnd) or not u.IsWindowVisible(hwnd) or u.IsIconic(hwnd):
            return None
        return _window_box(hwnd)
    except Exception:
        return None


def fullscreen_app_active():
    """True when a game or video player covers the whole screen."""
    try:
        u = ctypes.windll.user32
        hwnd = u.GetForegroundWindow()
        if not hwnd:
            return False
        buf = ctypes.create_unicode_buffer(64)
        u.GetClassNameW(hwnd, buf, 64)
        if buf.value in SKIP_CLASSES:
            return False
        # a maximised window also covers the screen when the taskbar auto-hides
        if u.IsZoomed(hwnd) and u.GetWindowLongW(hwnd, -16) & 0x00C00000 == 0x00C00000:
            return False
        r = wintypes.RECT()
        u.GetWindowRect(hwnd, ctypes.byref(r))
        return (r.left <= 0 and r.top <= 0 and r.right >= u.GetSystemMetrics(0)
                and r.bottom >= u.GetSystemMetrics(1))
    except Exception:
        return False


def dark_titlebar(win, dark=True):
    try:
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        value = ctypes.c_int(1 if dark else 0)
        for attr in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass


def set_startup(enable):
    """Add or remove the pet from the Windows startup list (current user)."""
    import winreg
    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                         r"Software\Microsoft\Windows\CurrentVersion\Run",
                         0, winreg.KEY_SET_VALUE)
    try:
        if enable:
            exe = sys.executable
            if getattr(sys, "frozen", False):
                command = f'"{exe}"'
            else:
                if exe.lower().endswith("python.exe"):
                    exe = exe[:-10] + "pythonw.exe"
                command = f'"{exe}" "{os.path.abspath(__file__)}"'
            winreg.SetValueEx(key, "DesktopPet", 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(key, "DesktopPet")
            except FileNotFoundError:
                pass
    finally:
        winreg.CloseKey(key)


class Ball:
    def __init__(self, x, y, vx, vy, r):
        self.x, self.y, self.vx, self.vy, self.r = x, y, vx, vy, r
        self.rot = 0.0
        self.age = 0.0
        self.held = False


_EDGE = object()
UNIT = {}
PINK_DOG = "#e9a7a0"
DG_TONGUE = "#f0818f"


def shade(color, f):
    """Make a '#rrggbb' colour darker (f < 1) or lighter (f > 1)."""
    c = color.lstrip("#")
    r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(v * f))) for v in (r, g, b))


# =========================================================
#   The pet
# =========================================================
Click = collections.namedtuple("Click", "x y")


class Pet:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Desktop Pet")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-transparentcolor", TRANSPARENT)
        self.root.config(bg=TRANSPARENT)
        self.root.report_callback_exception = self._callback_error

        base = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")),
                            "DesktopCat")
        self.settings_path = os.path.join(base, "settings.json")
        self.log_path = os.path.join(base, "desktop_pet_error.log")
        self.seen_errors = set()
        self._save_job = None
        self.settings = self.load_settings()
        apply_ui_theme(self.settings["theme"])
        set_ui_fps(self.settings["ui_fps"])
        apply_palettes(self.settings["variants"])
        self.pet = self.settings["pet"]
        self.speed = self.settings["speed"]
        self.apply_performance()
        self.taskbar = TaskbarWatch()
        self.lift = 0.0
        self.next_screen_check = 0.0
        self.update_queue = queue.SimpleQueue()
        self.update_busy = False
        self.update_status = ""
        self.control = None
        self.sfx = Sfx()
        self.hidden = False
        self.ui_hot_until = 0.0
        self.now = time.time()

        left, top, right, bottom = work_area(self.root)
        self.work_area_bounds = (left, top, right, bottom)
        self.screen_w = self.root.winfo_screenwidth()
        self.screen_h = self.root.winfo_screenheight()
        full_ocean = self.pet == "Fish" and self.settings["fish_scene"] == "Ocean"
        if full_ocean:
            area_x, area_y = 0, top
            self.W, self.H = self.screen_w, bottom - top
        else:
            area_x, area_y = left, top
            self.W = right - left
            self.H = bottom - top - 1
        self.wa_l, self.wa_t = area_x, area_y
        self.root.geometry(f"{self.W}x{self.H}+{area_x}+{area_y}")
        self.canvas = tk.Canvas(self.root, width=self.W, height=self.H,
                                bg=TRANSPARENT, highlightthickness=0)
        self.canvas.pack()
        self.base_floor = self.H if full_ocean else self.H - 2
        self.floor = self.base_floor
        self.recalc_scale()

        # Position and motion
        self.x = self.W * 0.5
        self.y = self.floor
        self.vx = self.vy = 0.0
        self.dir = 1
        self.phase = 0.0
        self.gait_amp = 9.0
        self.moving = False
        self.running = False
        self.t = 0.0
        self.last = time.perf_counter()

        # State machine
        self.state = "sit"
        self.st = 0.0
        self.sdur = 3.0
        self.forced = False
        self.run = False
        self.bat_hit = False
        self.bat_t = 0.0
        self.bat_cd = 0.0
        self.bat_back = "chase"
        self.hard = False
        self.after_land = None
        self.land_y0 = 0.0
        self.climb_x0 = 0.0
        self.climb_h = 0.0
        self.fall_ang0 = 0.0
        self.pitch = 0.0
        self.fly_amp = 1.0
        self.feet_down = False
        self.snd_t = 0.0
        self.dirt_t = 0.0

        # Window perching
        self.hop = None
        self.perch_hwnd = None
        self.perch_rect = None
        self.perch_end = 0.0
        self.perch_mode = "sit"
        self.perch_mode_t = 0.0
        self.win_check = 0.0
        self.next_perch = time.time() + random.uniform(40, 100)

        # Web hero
        self.swing_plan = None
        self.swing = None
        self.wh = None
        self.webs = []
        self.flash = None
        self.follow_web_t = 0.0
        self.cling_at = None
        self.cling_until = 0.0
        self.hero_gaze = None

        # Carrying
        self.pressing = False
        self.moved = False
        self.press_xy = (0, 0)
        self.last_m = (0, 0, time.time())
        self.mvx = self.mvy = 0.0
        self.cx = self.cy = 0.0
        self.px = self.py = 0.0
        self.carry_off = [0.0, 0.0]
        self.sway = 0.0
        self.sway_v = 0.0

        # Cursor and typing
        self.curx = self.cury = -999.0
        self.cursor_moved_at = 0.0
        self.cur_ref = (-999.0, -999.0)
        self.follow_cd = 0.0
        self.fish_ready = False
        self.fish = []
        self.fish_nap_until = 0.0
        self.keys_down = set()
        self.last_key = 0.0
        self.key_taps = [0.0, 0.0]
        self.tap_side = 0
        self.key_lit = {}

        # Extras
        self.ball = None
        self.next_ball = 0.0
        self.schedule_ball()
        self.dust = []
        self.hearts = []
        self.head_c = (self.x, self.floor - 40)
        self.head_tilt = 0.0
        self.greet_text = ""
        self.greet_until = 0.0
        self.greet_comic = False
        self.notice_text = ""
        self.notice_until = 0.0

        # Drawing transform
        self.ox = self.oy = 0.0
        self.fl = 1
        self.ang = 0.0
        self.piv = (0, 0)
        self.sx = self.sy = 1.0
        self.edge = OUTLINE
        self._tfkey = None
        self._tf = (1, 0, 0, 1, 0, 0)

        # Monitoring
        self.cpu = 0
        self.ram = 0
        self.disk = 0
        self.net_down = self.net_up = 0.0
        self._net = None
        self.cpu_hist = [0.0] * 60
        self.battery = None
        self.plugged = True
        self.work_secs = 0
        self.total_secs = 0
        self.water_secs = 0
        self.snooze_until = 0
        self.disk_warned = 0.0
        self.mood = "happy"
        self.message = ""
        self.break_msg = random.choice(BREAK_MESSAGES)
        self.show_stats_until = 0
        self.preview_mood = None
        self.preview_until = 0.0
        psutil.cpu_percent(interval=None)

        # Rendered pet
        self.frames = sprites.FrameCache(on_error=self.log_error)
        self.sprite = sprites.SpriteWindow(self.root)
        self.sprite_stamp = self.sprite_placed = self.last_frame = None
        self.sprite_used = False
        self.grabbed = self.was_left = self.was_right = False
        self.fish_photos = []

        # Mouse
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<Button-3>", self.on_right_click)

        if self.pet == "Fish":
            if self.settings["chatty"]:
                self.say(f"Hi! I'm {self.name()}!", 4, comic=False)
            self.voice()
        else:
            self.begin_intro()
        self.update_stats()
        self.keep_on_top()
        self.tick()
        self.poll_pet_mouse()
        self.root.after(1500, self.prewarm)
        updater.cleanup()
        if self.settings["startup"] and getattr(sys, "frozen", False):
            try:
                set_startup(True)          # keeps the entry right if the exe was moved
            except OSError:
                self.log_error()
        self.root.after(500, self.poll_updates)
        self.root.after(15000, self.auto_check_update)

    # =====================================================
    #   Performance, screen changes and updates
    # =====================================================
    def apply_performance(self):
        low = self.settings["low_power"]
        fps = self.settings["fps"]
        self.detail = 0.6 if low else (0.7 if fps == "30 FPS" else 1.0)
        set_ui_fps("45 FPS" if low else self.settings["ui_fps"])

    def frame_ms(self):
        fps = FPS[self.settings["fps"]]
        if self.settings["low_power"]:
            fps = min(fps, 30)
        # a resting pet barely moves, so it is drawn far less often
        quiet = (self.pet != "Fish" and self.state in ("sit", "sleep", "alert", "hungry")
                 and not (self.dust or self.hearts or self.ball or self.pressing))
        if quiet:
            fps = min(fps, 15 if self.settings["low_power"] or self.state == "sleep" else 24)
        return 1000.0 / fps

    def follow_screen(self, now, dt):
        """Keep the pet standing on the taskbar, hidden or not."""
        if now >= self.next_screen_check:
            self.next_screen_check = now + 2.0
            area = work_area(self.root)
            size = (self.root.winfo_screenwidth(), self.root.winfo_screenheight())
            if area != self.work_area_bounds or size != (self.screen_w, self.screen_h):
                x = self.x
                self.work_area_bounds = area
                self.screen_w, self.screen_h = size
                self._configure_canvas_area()
                self.x = max(0, min(self.W, x))
                self.fish_ready = False
        want = self.taskbar.lift(now, self.screen_h)
        if want:
            # only the part of the taskbar that reaches into the pet's window counts
            want = max(0, self.wa_t + self.base_floor - (self.screen_h - want))
        if abs(want - self.lift) < 1 and self.floor == self.base_floor - self.lift:
            return
        step = 420 * dt
        self.lift += max(-step, min(step * 2, want - self.lift))
        old = self.floor
        self.floor = self.base_floor - self.lift
        standing = self.state not in ("carried", "perch", "climb", "climbdown", "swing",
                                      "webhang", "hop", "fly", "takeoff", "landing",
                                      "fall", "intro")
        if standing and (abs(self.y - old) < 3 or self.y > self.floor):
            self.y = self.floor

    def auto_check_update(self):
        if self.settings["auto_update"]:
            self.check_update(manual=False)
        self.root.after(6 * 3600 * 1000, self.auto_check_update)

    def check_update(self, manual=True):
        if not updater.can_update():
            if manual:
                self.update_status = "Updates work in the exe built with a GitHub repository."
            return
        if self.update_busy:
            return
        self.update_busy = True
        self.update_status = "Looking for a new version..."

        def work():                      # network stays off the drawing thread
            try:
                found = updater.latest_release()
                if found is None:
                    self.update_queue.put(("none", None))
                    return
                version, url, sha = found
                self.update_queue.put(("downloading", version))
                self.update_queue.put(("ready", (version, updater.download(url, sha))))
            except Exception as exc:
                self.update_queue.put(("error", str(exc)))

        threading.Thread(target=work, daemon=True).start()

    def poll_updates(self):
        try:
            kind, value = self.update_queue.get_nowait()
        except queue.Empty:
            pass
        else:
            if kind == "none":
                self.update_busy = False
                self.update_status = "You have the newest version."
            elif kind == "downloading":
                self.update_status = f"Downloading version {value}..."
            elif kind == "error":
                self.update_busy = False
                self.update_status = "Couldn't update. It will try again later."
                self.log_error(f"Update failed: {value}")
            else:
                version, new = value
                self.update_status = f"Installing version {version}..."
                self.notice(f"Yay! Updating to version {version}. Back in a moment!", 4)
                self.root.after(3500, lambda: self.install_update(new))
        self.root.after(500, self.poll_updates)

    def install_update(self, new):
        try:
            self.save_now()
            updater.swap(new, sys.executable)
            updater.restart()
        except OSError:
            self.update_busy = False
            self.update_status = "Couldn't replace the exe. Move it to a folder you can write to."
            self.log_error()
            return
        self.quit()

    # =====================================================
    #   Settings, live changes and actions
    # =====================================================
    @property
    def kin(self):
        return KIN.get(self.pet, self.pet)

    def name(self, pet=None):
        return self.settings["names"][pet or self.pet]

    def load_settings(self):
        try:
            if os.path.exists(self.settings_path):
                with open(self.settings_path, encoding="utf-8") as f:
                    return sanitize(json.load(f))
        except (OSError, ValueError) as exc:
            messagebox.showwarning(
                "Desktop Pet",
                f"Couldn't read saved settings; defaults will be used.\n\n{exc}")
        return sanitize(None)

    def save_now(self):
        self._save_job = None
        try:
            os.makedirs(os.path.dirname(self.settings_path), exist_ok=True)
            tmp = self.settings_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.settings, f, indent=2)
            os.replace(tmp, self.settings_path)
        except OSError:
            self.log_error()

    def schedule_save(self):
        if self._save_job is not None:
            try:
                self.root.after_cancel(self._save_job)
            except Exception:
                pass
        self._save_job = self.root.after(600, self.save_now)

    def recalc_scale(self):
        self.S = self.settings["size"] * PET_SCALE[self.pet]
        self.ow = max(1, int(round(1.55 * self.S)))

    def set_setting(self, key, value):
        self.settings[key] = value
        self.apply_setting(key)
        self.schedule_save()

    def _configure_canvas_area(self):
        full_ocean = self.pet == "Fish" and self.settings["fish_scene"] == "Ocean"
        if full_ocean:
            _, top, _, bottom = self.work_area_bounds
            left = 0
            width, height = self.screen_w, bottom - top
        else:
            left, top, right, bottom = self.work_area_bounds
            width, height = right - left, bottom - top - 1
        self.wa_l, self.wa_t = left, top
        self.W, self.H = width, height
        self.base_floor = height if full_ocean else height - 2
        self.lift = 0.0
        self.floor = self.base_floor
        self.root.geometry(f"{width}x{height}+{left}+{top}")
        self.canvas.configure(width=width, height=height)
        self.canvas.update_idletasks()
        self.x = width / 2
        self.y = self.floor

    def set_variant(self, pet, name):
        self.settings["variants"][pet] = name
        apply_palettes(self.settings["variants"])
        self.schedule_save()

    def set_name(self, pet, text):
        self.settings["names"][pet] = (text.strip() or DEFAULT_NAMES[pet])[:16]
        self.schedule_save()

    def apply_setting(self, key):
        s = self.settings
        if key == "pet":
            self.change_pet()
        elif key == "size":
            self.recalc_scale()
            lo, hi = self.bounds()
            self.x = max(lo, min(hi, self.x))
        elif key == "speed":
            self.speed = s["speed"]
        elif key in ("fps", "ui_fps", "low_power"):
            self.apply_performance()
        elif key == "panic_alerts":
            self.compute_mood(idle_seconds())
            self.sync_mood()
        elif key == "theme":
            apply_ui_theme(s["theme"])
        elif key == "fish_scene":
            if self.pet == "Fish":
                self._configure_canvas_area()
            self.fish_ready = False
        elif key in ("fish_count_pond", "fish_count_ocean"):
            pass                      # the pond adds or removes fish by itself
        elif key in ("ball_min_sec", "ball_max_sec"):
            self.schedule_ball()
        elif key == "chase_cursor":
            if not s["chase_cursor"]:
                if self.state == "follow":
                    self.enter("sit", dur=2.0)
            else:
                self.cursor_moved_at = time.time()      # start right away: come and see me!
                self.follow_cd = 0.0
                self.say("Ooh! I'll follow your mouse!", 2.5, comic=self.pet == "Hero")
        elif key == "typing_anim" and not s["typing_anim"] and self.state == "type":
            self.enter("sit", dur=2.0)
        elif key == "startup":
            try:
                set_startup(s["startup"])
            except Exception as exc:
                s["startup"] = not s["startup"]
                messagebox.showerror("Launch at startup",
                                     f"Couldn't change the startup setting.\n\n{exc}")
                if self.control is not None and self.control.alive:
                    ctl = self.control.controls.get("startup")
                    if ctl is not None:
                        ctl.set(s["startup"])

    def begin_intro(self):
        """Start hidden behind the taskbar, say hello, then hop up onto it."""
        S = self.S
        self.x = self.W * random.uniform(0.35, 0.65)
        self.dir = random.choice((-1, 1))
        self.y = self.floor + SIT_H[self.pet] * S * 1.05
        self.enter("intro", dur=1e9)
        self.say(f"Hello! I'm {self.name()}!", 3.3, comic=False)
        self.voice()

    def update_intro(self, dt):
        S = self.S
        t = self.st
        peek = self.floor + SIT_H[self.pet] * S * 0.42
        deep = self.floor + SIT_H[self.pet] * S * 1.05
        if t < 0.7:
            k = t / 0.7
            self.y = deep + (peek - deep) * (k * k * (3 - 2 * k))
        elif t < 3.4:
            self.y = peek + math.sin(t * 3.2) * 0.8 * S
        else:
            self.start_hop(self.x, self.floor, None)
            self.say("Whee!", 1.2, comic=False)

    def change_pet(self):
        self.pet = self.settings["pet"]
        self.recalc_scale()
        self._configure_canvas_area()
        self.ang = 0.0
        self.dust = []
        self.hop = self.swing = self.wh = None
        self.perch_hwnd = None
        self.fish_ready = False
        if self.pet == "Fish":
            self.ball = None
        if self.ball is not None:
            self.ball.held = False
        if self.state != "carried":
            self.y = self.floor
            self.vx = self.vy = 0.0
            lo, hi = self.bounds(force_ground=True)
            self.x = max(lo, min(hi, self.x))
            self.enter("sit", dur=2.5)
        if self.settings["chatty"]:
            self.say(f"Hi! I'm {self.name()}!", 3.5, comic=False)
        self.voice()
        self.prewarm()

    def reset_defaults(self):
        had_startup = self.settings["startup"]
        self.settings = sanitize(None)
        apply_palettes(self.settings["variants"])
        self.speed = self.settings["speed"]
        apply_ui_theme(self.settings["theme"])
        self.apply_performance()
        self.change_pet()
        self.schedule_ball()
        if had_startup:
            try:
                set_startup(False)
            except Exception:
                pass
        self.save_now()
        if self.control is not None and self.control.alive:
            self.control.close()
            self.open_settings()

    def open_settings(self):
        if self.control is not None and self.control.alive:
            try:
                self.control.win.deiconify()
                self.control.win.lift()
                self.control.win.focus_force()
                return
            except tk.TclError:
                self.control = None
        self.control = ControlCenter(self)

    def say(self, text, secs=3.0, comic=None):
        self.greet_text = text
        self.greet_until = time.time() + secs
        self.greet_comic = (self.pet == "Hero") if comic is None else comic

    def notice(self, text, secs=9.0):
        """A message that is always shown, even when the pet is not chatty."""
        self.notice_text = text
        self.notice_until = time.time() + secs
        self.sound("ding")

    def sound(self, name):
        if self.settings["sounds"]:
            self.sfx.play(name, self.settings["volume"])

    def voice(self):
        self.sound(random.choice(VOICE_POOL.get(self.pet, (VOICE[self.pet],))))

    def preview(self, mood, secs=8):
        self.preview_mood = mood
        self.preview_until = time.time() + secs
        self.compute_mood(idle_seconds())

    def reset_work(self):
        self.work_secs = 0

    def snooze(self):
        self.snooze_until = time.time() + self.settings["snooze_min"] * 60

    def show_stats(self):
        self.show_stats_until = time.time() + 6

    def pet_it(self):
        """A friendly click: hearts, a happy sound and the stats bubble."""
        self.show_stats()
        self.spawn_hearts(5)
        self.sound("purr" if self.kin == "Cat" else "heart")
        if self.settings["chatty"] and self.state in ("sit", "walk", "sleep") and self.kin != "Cat":
            self.voice()

    def perch_now(self):
        if self.pet == "Fish":
            self.fish_jump_all()
            return
        if self.state not in ("sit", "walk", "preen", "sing", "flap", "eat", "bark", "dig",
                              "scratch", "pose", "roll", "follow", "type", "chase"):
            self.notice("Not right now - try again in a moment!", 3)
            return
        if not self.try_perch():
            self.notice("I can't see a window to jump on. Open one first!", 4)

    def throw_ball(self):
        if self.pet == "Fish":
            self.fish_feed(self.x + random.uniform(-80, 80) * self.S * 0.5)
            return
        if self.ball is None:
            self.spawn_ball()

    def nap_now(self):
        if self.pet == "Fish":
            self.fish_nap_until = time.time() + random.uniform(12, 22)
            return
        if self.state in ("carried", "fall", "land", "climb", "climbdown", "takeoff",
                          "landing", "swing", "webhang", "hop", "flip"):
            return
        if self.state == "perch":
            self.leave_perch()
            return
        if self.kin == "Parrot" and self.y < self.floor - 5:
            self.start_landing(after="sleep")
        else:
            self.enter("sleep", dur=random.uniform(15, 30))

    def quit(self):
        self.save_now()
        if self.control is not None and self.control.alive:
            self.control.close()
        self.root.destroy()

    def margin(self):
        return MARGIN[self.pet] * self.S

    def bounds(self, force_ground=False):
        """Left and right limits for the pet's x position."""
        if self.state == "perch" and self.perch_rect and not force_ground:
            l, _t, r, _b = self.perch_rect
            m = min(self.margin() * 0.7, (r - l) / 2 - 5)
            return l + m, r - m
        m = self.margin()
        return m, self.W - m

    # =====================================================
    #   Errors
    # =====================================================
    def log_error(self, text=None):
        text = text or traceback.format_exc()
        key = text.strip().splitlines()[-1] if text.strip() else "?"
        if key in self.seen_errors or len(self.seen_errors) > 30:
            return
        self.seen_errors.add(key)
        try:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n{text}\n")
        except Exception:
            pass

    def _callback_error(self, exc, val, tb):
        self.log_error("".join(traceback.format_exception(exc, val, tb)))

    # =====================================================
    #   Mouse
    # =====================================================
    def near_cat(self, mx, my):
        if self.pet == "Fish":
            return self.tank_hit(mx, my)
        if getattr(self, "grabbed", False):
            return True                      # the pet window already did an exact hit test
        S = self.S
        if self.state == "carried":
            return True
        reach = REACH[self.pet] * S
        top = max(90, HEIGHT[self.pet] * 1.25) * S
        return abs(mx - self.x) < reach and self.y - top < my < self.y + 8

    def on_press(self, e):
        if self.pet == "Fish":
            return self.fish_press(e)
        self.pressing = self.near_cat(e.x, e.y)
        self.moved = False
        self.press_xy = (e.x, e.y)
        self.last_m = (e.x, e.y, time.time())

    def on_drag(self, e):
        if self.pet == "Fish":
            return self.fish_drag(e)
        if not self.pressing:
            return
        if not self.moved:
            if math.hypot(e.x - self.press_xy[0], e.y - self.press_xy[1]) < 6:
                return
            self.moved = True
            self.begin_carry(e.x, e.y)
        x = max(0, min(self.W, e.x))
        y = max(0, min(self.H, e.y))
        now = time.time()
        dtm = max(now - self.last_m[2], 0.001)
        self.mvx = 0.6 * self.mvx + 0.4 * (x - self.last_m[0]) / dtm
        self.mvy = 0.6 * self.mvy + 0.4 * (y - self.last_m[1]) / dtm
        self.last_m = (x, y, now)
        self.cx, self.cy = x, y

    def on_release(self, e):
        if self.pet == "Fish":
            return self.fish_release(e)
        if not self.pressing:
            return
        self.pressing = False
        if self.moved:
            self.release()
        else:
            self.pet_it()

    def on_right_click(self, e):
        if self.near_cat(e.x, e.y):
            self.open_settings()

    # =====================================================
    #   Monitoring
    # =====================================================
    def update_stats(self):
        s = self.settings
        now = time.time()
        self.cpu = psutil.cpu_percent(interval=None)
        self.cpu_hist.append(self.cpu)
        del self.cpu_hist[0]
        self.ram = psutil.virtual_memory().percent
        batt = psutil.sensors_battery()
        if batt is not None:
            self.battery = batt.percent
            self.plugged = batt.power_plugged
        else:
            self.battery = None
            self.plugged = True
        try:
            net = psutil.net_io_counters()
            if self._net is not None:
                dtn = max(now - self._net[2], 0.5)
                self.net_down = (net.bytes_recv - self._net[0]) / dtn
                self.net_up = (net.bytes_sent - self._net[1]) / dtn
            self._net = (net.bytes_recv, net.bytes_sent, now)
        except Exception:
            pass
        if int(now) % 30 < 2 or self.disk == 0:
            try:
                drive = os.path.splitdrive(sys.executable)[0] + "\\"
                self.disk = psutil.disk_usage(drive if len(drive) > 1 else "/").percent
            except Exception:
                pass
            if (s["panic_alerts"] and self.disk >= s["disk_full"]
                    and now - self.disk_warned > 1800):
                self.disk_warned = now
                self.notice(f"Your disk is {int(self.disk)}% full. Time to clean up!")

        idle = idle_seconds()
        if idle < 120:
            self.work_secs += 2
            self.total_secs += 2
            self.water_secs += 2
            if (s["water_reminders"] and self.water_secs >= s["water_every_min"] * 60):
                self.water_secs = 0
                self.notice(random.choice(WATER_MESSAGES), 10)
        elif idle >= s["break_idle_min"] * 60:
            if self.work_secs > 0:
                self.break_msg = random.choice(BREAK_MESSAGES)
            self.work_secs = 0
            self.water_secs = 0
        self.compute_mood(idle)
        self.root.after(2000, self.update_stats)

    def compute_mood(self, idle):
        s = self.settings
        if time.time() < self.preview_until and self.preview_mood:
            self.mood = self.preview_mood
            self.message = {
                "tired": self.break_msg,
                "stressed": "Whoa, CPU at 97%! (preview)",
                "hungry": "Battery at 12%... I'm starving! (preview)",
            }.get(self.mood, "")
            return
        needs_break = (s["break_reminders"]
                       and self.work_secs >= s["break_every_min"] * 60
                       and time.time() > self.snooze_until)
        if needs_break:
            self.mood = "tired"
            self.message = self.break_msg
        elif (self.battery is not None and not self.plugged
              and self.battery <= s["battery_low"]):
            self.mood = "hungry"
            self.message = f"Battery at {int(self.battery)}%... I'm starving!"
        elif s["panic_alerts"] and (self.cpu >= s["cpu_stress"]
                                    or self.ram >= s["ram_stress"]):
            self.mood = "stressed"
            if self.cpu >= s["cpu_stress"]:
                self.message = f"Whoa, CPU at {int(self.cpu)}%!"
            else:
                self.message = f"Memory is {int(self.ram)}% full!"
        elif idle > 60 and s["sleep_idle"]:
            self.mood = "sleepy"
            self.message = ""
        else:
            self.mood = "happy"
            self.message = ""

    def stats_text(self):
        batt = "no battery" if self.battery is None else f"battery {int(self.battery)}%"
        return (f"{self.name()}'s report\n"
                f"CPU {int(self.cpu)}%  |  RAM {int(self.ram)}%  |  {batt}\n"
                f"Working: {self.fmt(self.work_secs)}  |  Today: {self.fmt(self.total_secs)}")

    @staticmethod
    def fmt(secs):
        h, m = divmod(int(secs) // 60, 60)
        return f"{h}h {m}m" if h else f"{m}m"

    def keep_on_top(self):
        try:
            if self.settings["hide_fullscreen"]:
                full = fullscreen_app_active()
                if full and not self.hidden:
                    self.hidden = True
                    self.sprite.hide()
                    self.root.withdraw()
                elif not full and self.hidden:
                    self.hidden = False
                    self.root.deiconify()
            elif self.hidden:
                self.hidden = False
                self.root.deiconify()
            if not self.hidden:
                self.root.attributes("-topmost", True)
                self.root.lift()
                self.sprite.raise_()
                if self.control is not None and self.control.alive:
                    self.control.win.lift()
        except Exception:
            pass
        self.root.after(1500 if self.hidden else 2500, self.keep_on_top)

    # =====================================================
    #   State machine
    # =====================================================
    def enter(self, state, dur=None, run=False, forced=False):
        self.state = state
        self.st = 0.0
        self.sdur = dur if dur is not None else 5.0
        self.run = run
        self.forced = forced
        self.bat_hit = False
        self.bat_t = 0.0
        self.snd_t = 0.0
        if state != "fetch" and self.ball is not None and self.ball.held:
            self.ball.held = False
        if state not in ("swing", "climb"):
            self.swing = None if state != "climbdown" else self.swing
        if state not in ("hop",):
            self.hop = None
        if state != "perch":
            self.perch_hwnd = None
            self.perch_rect = None
        if state != "webhang":
            self.wh = None

    def choose_next(self):
        now = time.time()
        if self.settings["perch"] and now > self.next_perch and self.mood == "happy":
            self.next_perch = now + random.uniform(60, 180)
            if self.try_perch():
                return
        table = WEIGHTS[self.pet][self.settings["behavior"]]
        act = random.choices(list(table), weights=list(table.values()))[0]
        d = random.choice((-1, 1))
        if self.x < self.W * 0.15:
            d = 1
        elif self.x > self.W * 0.85:
            d = -1
        if act == "walk":
            self.dir = d
            self.enter("walk", dur=random.uniform(4, 9))
        elif act == "run":
            self.dir = d
            self.enter("walk", dur=random.uniform(1.5, 3), run=True)
        elif act == "sit":
            self.enter("sit", dur=random.uniform(4, 9))
        elif act == "sleep":
            self.enter("sleep", dur=random.uniform(10, 25))
        elif act == "eat":
            self.enter("eat", dur=random.uniform(6, 10))
        elif act == "edge":
            self.dir = -1 if self.x < self.W / 2 else 1
            self.swing_plan = self.plan_swing() if self.pet == "Hero" else None
            self.enter("edge", dur=60)
        elif act == "preen":
            self.enter("preen", dur=random.uniform(4, 7))
        elif act == "sing":
            self.enter("sing", dur=random.uniform(4, 7))
        elif act == "flap":
            self.enter("flap", dur=random.uniform(1.8, 2.4))
        elif act == "fly":
            self.dir = d
            self.enter("takeoff", dur=random.uniform(2.8, 3.8))
        elif act == "bark":
            self.enter("bark", dur=2.2)
            self.say("Woof! Woof!", 1.8, comic=False)
            self.voice()
        elif act == "dig":
            self.dir = d
            self.enter("dig", dur=random.uniform(4, 6))
        elif act == "scratch":
            self.enter("scratch", dur=random.uniform(3, 4.5))
        elif act == "roll":
            self.dir = d
            self.enter("roll", dur=1.8)
            self.say("Wheee!", 1.6, comic=False)
            self.sound("boing")
        elif act == "dance":
            self.enter("dance", dur=random.uniform(4, 7))
            self.say(random.choice(("Feel the beat!", "Dance time!", "Boogie!")), 2.0)
            self.sound("chirp")
        elif act == "stretch":
            self.enter("stretch", dur=3.4)
            self.say("Ahhh... stretch!", 2.2)
        elif act == "pose":
            if self.pet == "Hero" and random.random() < 0.3:
                act = random.choice(HERO_COMBAT_ACTIONS)
                self.enter(act, dur=random.uniform(0.65, 1.0))
                self.say(random.choice(("HYAH!", "HUP!", "KAPOW!")), 1.0)
                self.sound("whoosh")
            else:
                self.enter("pose", dur=random.uniform(2.6, 4))
                self.say(random.choice(("HERO TIME!", "TA-DA!", "LOOK AT ME!")), 2.2)
        elif act == "look":
            self.enter("look", dur=random.uniform(3.4, 4.6))
        elif act == "inspect":
            self.enter("inspect", dur=random.uniform(3.5, 5.5))
            self.say(random.choice(("What's that?", "Hmm... interesting!", "I see you!")), 2.0)
        elif act == "crouch":
            self.enter("crouch", dur=random.uniform(2.0, 3.2))
            self.say("Sneaky sneaky...", 1.8)
        elif act == "backflip":
            self.dir = d
            self.enter("backflip", dur=1.1)
            self.say("BACKFLIP!", 1.1)
            self.sound("boing")
        elif act == "spinjump":
            self.dir = d
            self.enter("spinjump", dur=1.3)
            self.say("WHEEE!", 1.2)
            self.sound("boing")
        elif act == "flip":
            self.dir = d
            self.enter("flip", dur=1.0)
            self.say("HUP!", 1.0)
            self.sound("boing")
        elif act == "webzip":
            self.begin_webhang()

    def sync_mood(self):
        want = {"tired": "alert", "hungry": "hungry",
                "stressed": "panic", "sleepy": "sleep"}.get(self.mood)
        if want:
            if self.state != want:
                self.enter(want, dur=1e9, forced=True)
        elif (self.state in ("alert", "hungry", "panic")
              or (self.state == "sleep" and self.forced)):
            self.enter("sit", dur=2.0)

    def move(self, dist):
        lo, hi = self.bounds()
        self.x += self.dir * dist
        if self.x < lo:
            self.x = lo
            self.dir = 1
        elif self.x > hi:
            self.x = hi
            self.dir = -1

    def step(self, dist):
        """Advance the walk cycle so feet never slide on the ground."""
        self.phase += dist / (self.S * max(self.gait_amp, 1.0) * 0.53)

    def locomote(self, kind, dt):
        """Move along the ground at the pet's own pace and advance its gait."""
        spec = LOCO[self.pet]
        d = spec[kind] * self.S * self.speed * dt
        self.move(d)
        if "rate" in spec:
            self.phase += dt * spec["rate"][kind] * self.speed
        else:
            self.gait_amp = float(spec["amp"][kind])
            self.step(d)
        return d

    # ---------- carrying and falling ----------
    def begin_carry(self, mx, my):
        S = self.S
        nx, ny = NAPE[self.pet]
        nape = (self.x + self.dir * nx * S, self.y - ny * S)
        self.px, self.py = nape
        self.carry_off = [nape[0] - mx, nape[1] - my]
        self.cx, self.cy = mx, my
        self.sway = self.sway_v = 0.0
        self.mvx = self.mvy = 0.0
        self.swing = self.wh = self.hop = None
        self.enter("carried", dur=1e9)
        self.voice()

    def release(self):
        S = self.S
        self.vx = max(-500, min(500, self.mvx * 0.5))
        self.vy = max(-500, min(500, self.mvy * 0.5))
        self.x = max(30 * S, min(self.W - 30 * S, self.px))
        self.y = max(70 * S, min(self.py + HANG[self.pet] * S, self.floor))
        if abs(self.vx) > 60:
            self.dir = 1 if self.vx > 0 else -1
        self.fall_ang0 = 0.0
        self.enter("fall", dur=1e9)

    def land(self, impact):
        impact = max(0.0, impact)
        self.vx = self.vy = 0.0
        if self.pet == "Hero":                       # a hero always lands lightly
            impact = min(impact, 700.0)
        if impact < 200:
            self.enter("sit", dur=random.uniform(2, 4))
            return
        if self.pet == "Hero":                       # the classic hero landing
            self.spawn_dust(int(5 + impact / 140), 0.8)
            self.sound("thud")
            if self.settings["chatty"]:
                self.say("POW!", 1.0)
            self.enter("herolanding", dur=1.3)
            return
        self.hard = impact > 750
        self.spawn_dust(int(5 + impact / 140), 0.7 + impact / 1000.0)
        self.sound("thud")
        if self.pet == "Hero" and self.settings["chatty"]:
            self.say("POW!", 1.0)
        self.enter("land", dur=1.3 if self.hard else 0.5)

    def start_landing(self, dur=None, after=None):
        S = self.S
        self.land_y0 = min(self.y, self.floor)
        h = self.floor - self.land_y0
        if dur is None:
            dur = 0.5 if h < 10 else max(2.4, min(5.0, 1.6 + h / (60 * S)))
        self.after_land = after
        self.enter("landing", dur=dur)

    # ---------- wool ball (or seed), dust and hearts ----------
    def schedule_ball(self):
        self.next_ball = time.time() + random.uniform(
            self.settings["ball_min_sec"], self.settings["ball_max_sec"])

    def spawn_ball(self):
        S = self.S
        side = random.choice((-1, 1))
        x = 40 if side == 1 else self.W - 40
        self.ball = Ball(x, self.floor - 60 * S, side * random.uniform(300, 520),
                         -random.uniform(250, 500), 9 * S)
        self.schedule_ball()

    def update_ball(self, dt):
        b = self.ball
        if b is None or b.held:
            return
        b.age += dt
        b.vy += GRAVITY * (0.3 if self.pet == "Hero" else 0.9) * dt
        if self.pet == "Hero":
            b.vx *= max(0.0, 1 - 0.25 * dt)
        b.x += b.vx * dt
        b.y += b.vy * dt
        on_ground = False
        if b.y > self.floor - b.r:
            b.y = self.floor - b.r
            if b.vy > 140:
                b.vy = -b.vy * 0.55
            else:
                b.vy = 0.0
                on_ground = True
        if b.y < b.r:
            b.y = b.r
            b.vy = abs(b.vy)
        if on_ground:
            b.vx *= max(0.0, 1 - 0.9 * dt)
        if b.x < b.r:
            b.x = b.r
            b.vx = abs(b.vx) * 0.7
        elif b.x > self.W - b.r:
            b.x = self.W - b.r
            b.vx = -abs(b.vx) * 0.7
        b.rot += math.degrees(b.vx * dt / b.r)
        if b.age > 40:
            self.ball = None

    def spawn_dust(self, n, power, color=None, x=None):
        S = self.S
        px = self.x if x is None else x
        for _ in range(n):
            side = random.choice((-1, 1))
            self.dust.append({
                "x": px + side * random.uniform(5, 25) * S,
                "y": self.floor - 3,
                "vx": side * random.uniform(30, 150) * power,
                "vy": -random.uniform(10, 70) * power,
                "life": random.uniform(0.5, 0.95),
                "age": 0.0,
                "r": random.uniform(3, 6.5) * S,
                "col": color,
            })

    def update_dust(self, dt):
        if not self.dust:
            return
        alive = []
        for p in self.dust:
            p["age"] += dt
            if p["age"] >= p["life"]:
                continue
            p["x"] += p["vx"] * dt
            p["y"] += p["vy"] * dt
            p["vx"] *= max(0.0, 1 - 2.4 * dt)
            p["vy"] *= max(0.0, 1 - 2.0 * dt)
            alive.append(p)
        self.dust = alive

    def spawn_hearts(self, n):
        hx, hy = self.head_c
        for _ in range(n):
            self.hearts.append({"x": hx + random.uniform(-22, 22) * self.S * 0.6,
                                "y": hy - 20 * self.S,
                                "vx": random.uniform(-18, 18),
                                "vy": -random.uniform(45, 85),
                                "age": 0.0, "life": random.uniform(0.9, 1.5)})

    def update_hearts(self, dt):
        if not self.hearts:
            return
        alive = []
        for h in self.hearts:
            h["age"] += dt
            if h["age"] < h["life"]:
                h["x"] += h["vx"] * dt
                h["y"] += h["vy"] * dt
                alive.append(h)
        self.hearts = alive

    # =====================================================
    #   Main loop
    # =====================================================
    def tick(self):
        t0 = time.perf_counter()
        dt = min(t0 - self.last, 0.1)
        self.last = t0
        self.now = time.time()
        if self.hidden:
            self.root.after(300, self.tick)
            return
        self.t += dt
        try:
            self.follow_screen(self.now, dt)
            self.update(dt, self.now)
            self.draw()
        except Exception:
            self.log_error()
        base = self.frame_ms()
        spent = (time.perf_counter() - t0) * 1000.0
        self.root.after(max(1, round(base - spent)), self.tick)

    def update_input(self, now):
        s = self.settings
        if s["chase_cursor"] or self.pet in ("Hero", "Fish"):
            try:
                x, y = cursor_pos()
                cx, cy = x - self.wa_l, y - self.wa_t
                # slow, gentle mouse movement counts too: compare with the last spot
                # that "counted" instead of with the previous frame
                if abs(cx - self.cur_ref[0]) + abs(cy - self.cur_ref[1]) > 10:
                    self.cursor_moved_at = now
                    self.cur_ref = (cx, cy)
                self.curx, self.cury = cx, cy
            except Exception:
                pass
        if s["typing_anim"] or s["key_sound"]:
            try:
                self.keys_down, n = keys_pressed(self.keys_down)
            except Exception:
                n = 0
            if n:
                self.last_key = now
                for _ in range(min(n, 3)):
                    self.tap_side ^= 1
                    self.key_taps[self.tap_side] = now
                    self.key_lit[random.randrange(KB_COLS * KB_ROWS)] = now
                    if s["key_sound"]:
                        self.sound("click")

    def update(self, dt, now):
        if self.pet == "Fish":
            self.update_hearts(dt)
            self.update_input(now)
            self.update_fish(dt, now)
            return
        self.update_ball(dt)
        self.update_dust(dt)
        self.update_hearts(dt)
        self.update_input(now)
        if self.webs:
            self.webs = [w for w in self.webs if w[4] > now]
        self.st += dt
        self.bat_cd = max(0.0, self.bat_cd - dt)

        if (self.settings["auto_ball"] and self.ball is None and now > self.next_ball
                and self.mood == "happy" and self.state in CALM):
            self.spawn_ball()

        s = self.state
        if s == "carried":
            self.update_carried(dt)
        elif s == "fall":
            self.update_fall(dt)
        elif s == "climb":
            self.update_climb(dt)
        elif s == "climbdown":
            self.update_climbdown(dt)
        elif s == "swing":
            self.update_swing(dt)
        elif s == "webhang":
            self.update_webhang(dt)
        elif s in ("flip", "backflip", "spinjump"):
            self.update_flip(dt)
        elif s == "hop":
            self.update_hop(dt)
        elif s == "intro":
            self.update_intro(dt)
        elif s == "perch":
            self.update_perch(dt, now)
        elif s == "takeoff":
            self.update_takeoff(dt)
        elif s == "fly":
            self.update_flight(dt)
        elif s == "landing":
            self.update_landing(dt)
        elif s == "land":
            if self.st > self.sdur:
                self.enter("sit", dur=random.uniform(2, 4))
        else:
            self.update_ground(dt)

    def update_carried(self, dt):
        f = math.exp(-14 * dt)
        self.carry_off[0] *= f
        self.carry_off[1] *= f
        self.px = self.cx + self.carry_off[0]
        self.py = self.cy + self.carry_off[1]
        self.mvx *= math.pow(0.02, dt)
        self.mvy *= math.pow(0.02, dt)
        target = max(-1.0, min(1.0, self.mvx / 1000.0)) * 38 + math.sin(self.t * 2.5) * 3
        acc = -70 * (self.sway - target) - 6 * self.sway_v
        self.sway_v += acc * dt
        self.sway += self.sway_v * dt

    def update_fall(self, dt):
        S = self.S
        bird = self.kin == "Parrot"
        if bird:
            self.vy = min(self.vy + GRAVITY * 0.28 * dt, 300.0)
            self.vx *= max(0.0, 1 - 1.5 * dt)
            self.phase += dt * 16
            self.fly_amp = 1.15
            self.feet_down = False
            self.pitch = 8
        else:
            self.vy += GRAVITY * dt
        self.x += self.vx * dt
        self.y += self.vy * dt
        m = 30 * S
        if self.x < m:
            self.x = m
            self.vx = abs(self.vx) * 0.4
        elif self.x > self.W - m:
            self.x = self.W - m
            self.vx = -abs(self.vx) * 0.4
        if bird:
            if self.y >= self.floor - 60 * S and self.vy > 0:
                self.vx = 0.0
                self.start_landing(dur=1.1)
            return
        if self.y >= self.floor:
            self.y = self.floor
            self.land(self.vy)

    # ---------- climbing and the hero's web tricks ----------
    def plan_swing(self):
        """Work out a chain of web swings from one screen edge to the other."""
        S = self.S
        ay = 4.0
        body = 78 * S
        mx = 62 * S + 28
        for n in (2, 3, 4, 5):
            h = (self.W - 2 * mx) / (2 * n)
            if h < 60:
                return None
            L = max(220.0, 0.30 * self.H)
            while math.hypot(h, L) + body + ay > self.floor - 30 and L > 150:
                L -= 20
            if math.hypot(h, L) + body + ay <= self.floor - 30:
                goal = ay + L + 74 * S
                if goal < self.floor - 140 * S:
                    return dict(n=n, h=h, L=L, ay=ay, mx=mx, goal_y=goal)
        return None

    def update_climb(self, dt):
        S = self.S
        hero = self.pet == "Hero"
        p = min(1.0, self.st / 0.7)
        e = p * p * (3 - 2 * p)
        wall = 35 * S if self.dir < 0 else self.W - 35 * S
        self.x = self.climb_x0 + (wall - self.climb_x0) * e
        self.moving = True
        self.running = False
        self.gait_amp = 9.0
        clinging = False
        if hero and not self.swing_plan and p >= 1.0:           # stop and cling to the wall
            if self.cling_at is None:
                self.cling_at = self.floor - random.uniform(0.3, 0.55) * self.H
            if self.y <= self.cling_at and self.cling_until == 0.0:
                self.cling_until = self.now + random.uniform(2.5, 4.0)
                self.say(random.choice(("Nice view!", "Just hanging around!", "Whoa, so high!")), 2.2)
            if self.cling_until and self.now < self.cling_until:
                clinging = True
        if not clinging:
            self.phase += dt * (9 if hero else 7) * self.speed
            if p >= 1.0:
                pulse = (0.35 + 1.1 * abs(math.sin(self.phase))) if hero else 1.0
                self.climb_h += (85 if hero else 55) * S * self.speed * dt * pulse
        self.y = self.floor - 8 * S * e - self.climb_h
        if hero and self.swing_plan:
            if p >= 1.0 and self.y <= self.swing_plan["goal_y"]:
                self.begin_swing()
            return
        if self.st > self.sdur or self.y <= max(120 * S, self.H * 0.2):
            self.fall_ang0 = -82 * self.fl
            self.vx = -self.dir * 40 * S
            self.vy = 0.0
            self.enter("fall", dur=1e9)

    def begin_swing(self):
        plan = self.swing_plan
        S = self.S
        sgn = 1 if self.dir < 0 else -1          # left wall -> swing to the right
        wall_hand = (self.x, self.y - 74 * S)
        self.swing = dict(i=0, sgn=sgn, x0=plan["mx"] if sgn > 0 else self.W - plan["mx"],
                          phase="aim", t=0.0, th=0.0, hand=wall_hand, h0=wall_hand,
                          anchor=(0, plan["ay"]), ext=0.0, end_hand=wall_hand)
        self.enter("swing", dur=1e9)
        self.say(HERO_WORDS[0], 1.0)
        self.sound("whoosh")

    def update_swing(self, dt):
        sw, plan, S = self.swing, self.swing_plan, self.S
        if sw is None or plan is None:
            self.enter("fall", dur=1e9)
            return
        now = self.now
        sw["t"] += dt
        sgn, i = sw["sgn"], sw["i"]
        h, L, ay = plan["h"], plan["L"], plan["ay"]
        R = math.hypot(h, L)
        ax = sw["x0"] + sgn * (2 * i + 1) * h
        sw["anchor"] = (ax, ay)
        th0 = math.atan2(L, -sgn * h)
        self.dir = sgn
        if sw["phase"] == "aim":
            sw["ext"] = min(1.0, sw["t"] / 0.26)
            sw["th"] = th0
            if i > 0:
                sw["hand"] = sw["end_hand"]
            if sw["ext"] >= 1.0:
                sw["phase"], sw["t"] = "swing", 0.0
                self.sound("whoosh")
        elif sw["phase"] == "swing":
            total = (1.05 + R / 1700.0) / max(0.6, self.speed)
            u = min(1.0, sw["t"] / total)
            th = math.pi / 2 + (th0 - math.pi / 2) * math.cos(math.pi * u)
            hand = (ax + R * math.cos(th), ay + R * math.sin(th))
            if i == 0:
                b = min(1.0, sw["t"] / 0.2)
                b = b * b * (3 - 2 * b)
                hand = (sw["h0"][0] + (hand[0] - sw["h0"][0]) * b,
                        sw["h0"][1] + (hand[1] - sw["h0"][1]) * b)
            sw["th"], sw["hand"], sw["ext"] = th, hand, 1.0
            self.x = hand[0] + math.cos(th) * 48 * S
            self.y = hand[1] + math.sin(th) * 76 * S
            if u >= 1.0:
                self.webs.append((ax, ay, hand[0], hand[1], now + 0.9))
                sw["end_hand"] = hand
                sw["i"] += 1
                if sw["i"] >= plan["n"]:
                    sw["phase"], sw["t"] = "stick", 0.0
                    wall = self.W - 35 * S if sgn > 0 else 35 * S
                    self.x, self.y = wall, hand[1] + 74 * S
                    self.say("POW!", 1.1)
                    self.sound("thud")
                else:
                    sw["phase"], sw["t"] = "aim", 0.0
                    self.say(HERO_WORDS[sw["i"] % len(HERO_WORDS)], 1.0)
        else:                                                    # stick to the wall
            if sw["t"] > 0.45:
                self.climb_h = self.floor - self.y
                self.enter("climbdown", dur=1e9)

    def update_climbdown(self, dt):
        S = self.S
        self.moving = True
        self.running = False
        self.gait_amp = 9.0
        self.phase += dt * 9 * self.speed
        self.y += 120 * S * self.speed * dt
        if self.y >= self.floor:
            self.y = self.floor
            self.moving = False
            self.spawn_dust(4, 0.5)
            self.say("NAILED IT!", 1.6)
            self.enter("sit", dur=2.5)

    def begin_webhang(self):
        S = self.S
        self.wh = dict(ax=self.x, h0=self.floor - 78 * S,
                       ht=random.uniform(0.2, 0.38) * self.H + 20, hy=0.0, sway=0.0)
        self.enter("webhang", dur=5.8)
        self.wh = self.wh
        self.say("ZIP!", 1.0)
        self.sound("whoosh")

    def update_webhang(self, dt):
        S, wh, t = self.S, self.wh, self.st
        if wh is None:
            self.enter("sit", dur=2.0)
            return
        rise, stay, drop = 1.0, 3.4, 1.3
        if t < rise:
            e = t / rise
            e = e * e * (3 - 2 * e)
            wh["hy"] = wh["h0"] + (wh["ht"] - wh["h0"]) * e
            wh["sway"] = 3 * math.sin(t * 5)
        elif t < rise + stay:
            u = t - rise
            wh["hy"] = wh["ht"] + 5 * math.sin(u * 2.4)
            wh["sway"] = 15 * math.sin(u * 2.1)
            if 1.0 < u < 1.05:
                self.say("Hang in there!", 1.8)
        else:
            e = min(1.0, (t - rise - stay) / drop)
            e = e * e * (3 - 2 * e)
            wh["hy"] = wh["ht"] + (wh["h0"] - wh["ht"]) * e
            wh["sway"] = 6 * math.sin(t * 4) * (1 - e)
            if t - rise - stay < 0.05:
                self.sound("whoosh")
            if e >= 1.0:
                self.y = self.floor
                self.spawn_dust(3, 0.4)
                self.enter("sit", dur=2.0)
                return
        self.x = wh["ax"]
        self.y = wh["hy"] + 78 * S

    def update_flip(self, dt):
        S = self.S
        p = min(1.0, self.st / self.sdur)
        kind = self.state
        if kind == "backflip":
            self.move(-34 * S * self.speed * dt)
            lift = 135
        elif kind == "spinjump":
            self.move(26 * S * self.speed * dt)
            lift = 175
        else:
            self.move(70 * S * self.speed * dt)
            lift = 150
        self.y = self.floor - lift * S * math.sin(math.pi * p)
        if p >= 1.0:
            self.y = self.floor
            self.spawn_dust(4, 0.5)
            if kind == "flip":
                self.enter("pose", dur=1.8)
                self.say("TA-DA!", 1.4)
            else:
                self.sound("thud")
                self.enter("herolanding", dur=1.2)
                self.say("SUPER LANDING!", 1.3)

    # ---------- jumping onto windows ----------
    def to_canvas(self, r):
        return (r[0] - self.wa_l, r[1] - self.wa_t, r[2] - self.wa_l, r[3] - self.wa_t)

    def pick_window(self):
        S = self.S
        found = []
        for hwnd, l, t, r, b in list_windows(8):
            l, t, r, b = self.to_canvas((l, t, r, b))
            if r - l < 300 or t < 100 * S or t > self.floor - 70 * S:
                continue
            if r - l > self.W * 0.97:
                continue
            found.append((hwnd, l, t, r, b))
        return random.choice(found[:5]) if found else None

    def try_perch(self):
        if self.state in ("carried", "fall", "land", "climb", "swing", "webhang"):
            return False
        if self.kin == "Parrot" and self.y < self.floor - 5:
            return False
        win = self.pick_window()
        if win is None:
            return False
        hwnd, l, t, r, b = win
        m = min(self.margin() * 0.7, (r - l) / 2 - 5)
        self.start_hop(random.uniform(l + m, r - m), t, hwnd)
        if self.settings["chatty"]:
            self.say({"Cat": "Up I go!", "Dog": "Woof! Up there!", "Panda": "Hup!",
                      "Parrot": "Tweet! A new perch!", "Hero": "WHOOSH!"}[self.pet], 1.5)
        return True

    def start_hop(self, tx, ty, hwnd=None):
        S = self.S
        dist = math.hypot(tx - self.x, ty - self.y)
        up = ty < self.y
        self.hop = dict(x0=self.x, y0=self.y, x1=tx, y1=ty, hwnd=hwnd,
                        dur=max(0.8, min(1.7, 0.55 + dist / 800.0)),
                        arc=(70 * S + 0.12 * abs(ty - self.y)) if up else 45 * S)
        self.dir = 1 if tx > self.x else -1
        hop = self.hop
        self.enter("hop", dur=hop["dur"])
        self.hop = hop
        self.sound("boing")

    def update_hop(self, dt):
        h = self.hop
        if h is None:
            self.enter("sit", dur=2.0)
            return
        p = min(1.0, self.st / h["dur"])
        if h["hwnd"] is not None:
            r = window_rect(h["hwnd"])
            if r is None:
                self.hop = None
                self.vx = self.vy = 0.0
                self.enter("fall", dur=1e9)
                return
            l, t, rr, _b = self.to_canvas(r)
            m = min(self.margin() * 0.7, (rr - l) / 2 - 5)
            h["x1"] = max(l + m, min(rr - m, h["x1"]))
            h["y1"] = t
        self.x = h["x0"] + (h["x1"] - h["x0"]) * p
        self.y = h["y0"] + (h["y1"] - h["y0"]) * p - h["arc"] * math.sin(math.pi * p)
        self.moving = True
        if self.kin == "Parrot":
            self.phase += dt * 14
            self.fly_amp = 0.95
            self.feet_down = p < 0.15 or p > 0.8
            self.pitch = -14 * (1 - p) + 12 * p
        if p >= 1.0:
            self.finish_hop()

    def finish_hop(self):
        h = self.hop
        self.hop = None
        self.moving = False
        if h["hwnd"] is not None:
            r = window_rect(h["hwnd"])
            if r is None:
                self.vx = self.vy = 0.0
                self.enter("fall", dur=1e9)
                return
            rect = self.to_canvas(r)
            self.x = max(rect[0] + 20, min(rect[2] - 20, h["x1"]))
            self.y = rect[1]
            self.spawn_dust(3, 0.4, x=self.x)
            self.enter("perch", dur=1e9)
            self.perch_hwnd = h["hwnd"]
            self.perch_rect = rect
            self.perch_end = self.now + random.uniform(15, 40)
            self.perch_mode = "sit"
            self.perch_mode_t = self.now + random.uniform(2, 5)
            self.win_check = 0.0
        else:
            self.y = self.floor
            self.spawn_dust(3, 0.4)
            self.enter("sit", dur=2.5)

    def leave_perch(self):
        if self.state != "perch":
            return
        lo, hi = self.bounds(force_ground=True)
        tx = max(lo, min(hi, self.x + random.choice((-1, 1)) * random.uniform(40, 160)))
        self.start_hop(tx, self.floor, None)

    def update_perch(self, dt, now):
        S = self.S
        self.moving = False
        self.running = False
        if now >= self.win_check:
            self.win_check = now + 0.1
            r = window_rect(self.perch_hwnd) if self.perch_hwnd else None
            rect = self.to_canvas(r) if r else None
            if (rect is None or rect[3] - rect[1] < 40 or rect[2] - rect[0] < 200
                    or rect[1] < 60 * S or rect[1] > self.floor - 30):
                self.vx = self.vy = 0.0
                self.enter("fall", dur=1e9)
                return
            old = self.perch_rect
            if old is not None:
                self.x += rect[0] - old[0]            # ride along with the window
            self.perch_rect = rect
            self.y = rect[1]
            lo, hi = self.bounds()
            self.x = max(lo, min(hi, self.x))
        if self.mood != "happy" or now > self.perch_end:
            self.leave_perch()
            return
        if now > self.perch_mode_t:
            if self.perch_mode == "sit":
                self.perch_mode = "walk"
                self.dir = random.choice((-1, 1))
                self.perch_mode_t = now + random.uniform(2, 4.5)
            else:
                self.perch_mode = "sit"
                self.perch_mode_t = now + random.uniform(3, 7)
        if self.perch_mode == "walk":
            self.moving = True
            self.locomote("walk", dt)

    # ---------- the parrot's flight ----------
    def cruise_y(self):
        S = self.S
        y = self.floor - self.H * 0.48 + math.sin(self.t * 1.8) * 85 * S
        return max(100 * S, min(self.floor - 80 * S, y))

    def fly_move(self, speed, dt):
        m = self.margin()
        self.x += self.dir * speed * dt
        if self.x <= m:
            self.x = m
            self.dir = 1
        elif self.x >= self.W - m:
            self.x = self.W - m
            self.dir = -1

    def update_takeoff(self, dt):
        S = self.S
        self.moving = True
        self.running = False
        p = min(1.0, self.st / max(self.sdur, 0.1))
        e = p * p * (3 - 2 * p)
        self.fly_amp = 0.55 + 0.45 * e
        self.pitch = -22 * (1 - 0.6 * e)
        self.feet_down = p < 0.35
        self.phase += dt * (9 + 3 * e) * self.speed
        self.y = self.floor + (self.cruise_y() - self.floor) * e
        self.fly_move((22 + 60 * e) * S * self.speed, dt)
        if p >= 1.0:
            self.enter("fly", dur=random.uniform(3, 7))

    def update_flight(self, dt):
        S = self.S
        self.moving = True
        self.running = False
        self.fly_amp = 0.8
        self.feet_down = False
        self.phase += dt * 11 * self.speed
        self.fly_move(115 * S * self.speed, dt)
        self.y = self.cruise_y()
        self.pitch = 4 * math.cos(self.t * 1.8)
        if self.ball is not None and self.mood == "happy":
            self.enter("chase", dur=1e9)
        elif self.mood != "happy" or self.st > self.sdur:
            self.start_landing()

    def update_landing(self, dt):
        S = self.S
        self.moving = True
        self.running = False
        p = min(1.0, self.st / max(self.sdur, 0.1))
        e = 1 - (1 - p) ** 2                      # fast glide, soft touchdown
        s1 = min(1.0, p / 0.6)
        s1 = s1 * s1 * (3 - 2 * s1)
        s2 = max(0.0, min(1.0, (p - 0.55) / 0.45))
        s2 = s2 * s2 * (3 - 2 * s2)
        self.pitch = 8 * (1 - s1) - 32 * s2        # nose down, then flare up
        self.fly_amp = 0.5 + 0.7 * s2
        self.feet_down = p > 0.45
        self.phase += dt * (8 + 7 * s2)
        self.y = self.land_y0 + (self.floor - self.land_y0) * e
        self.fly_move(95 * S * self.speed * (1 - p) ** 1.5, dt)
        if p >= 1.0:
            self.y = self.floor
            self.spawn_dust(3, 0.35)
            nxt, self.after_land = self.after_land, None
            if nxt == "sleep":
                self.enter("sleep", dur=random.uniform(15, 30))
            else:
                self.enter("sit", dur=random.uniform(2, 4))

    # ---------- everything that happens on the ground ----------
    def update_ground(self, dt):
        S = self.S
        pet = self.pet
        now = self.now
        cfg = self.settings
        self.moving = False
        self.running = False
        self.sync_mood()
        st0 = self.state
        if st0 not in ("chase", "follow") and self.y < self.floor:
            self.y = min(self.floor, self.y + 300 * S * dt)

        grounded = not (KIN.get(pet, pet) == "Parrot" and self.y < self.floor - 6 * S)
        if (cfg["typing_anim"] and now - self.last_key < 0.6
                and st0 in TYPE_FROM and grounded):
            self.enter("type", dur=1e9)
        elif self.ball is not None and self.mood == "happy" and st0 in BALL_FROM:
            self.enter("chase", dur=1e9)
        elif (cfg["chase_cursor"] and st0 in CURSOR_FROM
              and now > self.follow_cd and now - self.cursor_moved_at < 3.0
              and 0 <= self.curx <= self.W and -50 <= self.cury <= self.H + 50
              and (abs(self.curx - self.x) > 110 * S
                   or (KIN.get(pet, pet) == "Parrot" and abs(self.cury - self.y) > 110 * S))):
            self.enter("follow", dur=1e9)

        s = self.state
        if s == "walk":
            self.moving = True
            self.running = self.run
            self.locomote("run" if self.run else "walk", dt)
            if self.st > self.sdur:
                self.choose_next()
        elif s in ("sit", "preen", "sing", "flap", "eat", "pose", "bark", "scratch",
                   "dance", "stretch", "look", "inspect", "crouch", "herolanding") or (
                pet == "Hero" and s in HERO_COMBAT_ACTIONS):
            if s in ("sing", "eat") and self.st >= self.snd_t:
                self.snd_t = self.st + (1.3 if s == "sing" else 0.8)
                self.sound("chirp" if s == "sing" else "munch")
            if self.st > self.sdur:
                self.choose_next()
        elif s == "dig":
            if self.st >= self.dirt_t:
                self.dirt_t = self.st + 0.12
                self.spawn_dust(2, 0.8, color="#8a6a4a", x=self.x + self.dir * 34 * S)
            if self.st > self.sdur:
                self.choose_next()
        elif s == "roll":
            self.move(26 * S * self.speed * dt)
            if self.st > self.sdur:
                self.enter("sit", dur=2.0)
        elif s == "sleep":
            if not self.forced and self.st > self.sdur:
                self.enter("sit", dur=2.0)
        elif s == "type":
            if now - self.last_key > 1.8 or not cfg["typing_anim"]:
                self.enter("sit", dur=1.5)
        elif s == "edge":
            self.moving = True
            self.gait_amp = 9.0 if pet == "Panda" else 8.0
            d = 30 * S * self.speed * dt
            self.x += self.dir * d
            self.step(d)
            stop = 60 * S
            if (self.dir < 0 and self.x <= stop) or (self.dir > 0 and self.x >= self.W - stop):
                self.climb_x0 = self.x
                self.climb_h = 0.0
                self.cling_at = None
                self.cling_until = 0.0
                self.enter("climb", dur=1e9 if pet == "Hero" else random.uniform(3, 5))
        elif s == "panic":
            self.moving = True
            self.running = True
            self.locomote("panic", dt)
            if random.random() < dt * 0.8:
                self.dir *= -1
        elif s == "peck":
            if KIN.get(pet, pet) == "Parrot" and self.ball is not None:
                self.ball.held = True
                self.ball.x = self.x + self.dir * 27 * S
                self.ball.y = self.y - 10 * S
                if self.st >= 0.7:
                    self.ball = None
                    self.sound("munch")
                    self.spawn_hearts(2)
            if self.st > self.sdur:
                self.ball = None
                self.enter("sit", dur=2.0)
        elif s == "fetch":
            self.update_fetch(dt)
        elif s == "chase" and KIN.get(pet, pet) == "Parrot":
            self.chase_bird(dt, self.ball, "chase")
        elif s == "chase":
            self.chase_walker(dt)
        elif s == "follow" and KIN.get(pet, pet) == "Parrot":
            self.chase_bird(dt, None, "follow")
        elif s == "follow":
            self.follow_walker(dt)
        elif s == "bat":
            self.bat_t = self.st / 0.35
            b = self.ball
            if self.st >= 0.14 and not self.bat_hit:
                self.bat_hit = True
                if b is not None and abs(b.x - self.x) < 75 * S:
                    b.vx = self.dir * random.uniform(260, 520)
                    b.vy = -random.uniform(200, 460)
                    self.sound("pop")
            if self.st >= 0.35:
                self.bat_cd = 0.5
                self.enter(self.bat_back, dur=1e9)

    def chase_walker(self, dt):
        S = self.S
        b = self.ball
        if b is None or self.mood != "happy":
            self.enter("sit", dur=3.0)
            return
        dx = b.x - self.x
        far = abs(dx) > 90 * S
        if abs(dx) > 20 * S:
            self.dir = 1 if dx > 0 else -1
        if abs(dx) > 34 * S:
            self.moving = True
            self.running = far
            self.locomote("far" if far else "near", dt)
        elif self.kin in ("Dog", "Hero"):
            if b.y > self.floor - 60 * S:
                b.held = True
                self.enter("fetch", dur=random.uniform(4.5, 6.5))
                self.say("Got it!", 1.4, comic=False)
                self.voice()
        elif b.y > self.floor - 48 * S and self.bat_cd <= 0:
            self.bat_back = "chase"
            self.enter("bat", dur=0.35)

    def update_fetch(self, dt):
        S = self.S
        b = self.ball
        if b is None or self.mood != "happy":
            self.enter("sit", dur=2.0)
            return
        self.moving = True
        self.running = False
        self.locomote("walk", dt)
        if random.random() < dt * 0.4:
            self.dir *= -1
        hero = self.pet == "Hero"
        if hero:
            b.x = self.x + self.dir * 20 * S
            b.y = self.y - 40 * S + math.sin(self.phase * 2) * 1.2 * S
        else:
            b.x = self.x + self.dir * 46 * S
            b.y = self.y - 36 * S + math.sin(self.phase * 2) * 1.5 * S
        b.vx = b.vy = 0.0
        if self.st > self.sdur:
            b.held = False
            if hero:                                   # wind up and throw the disc far
                b.vx = self.dir * random.uniform(380, 560)
                b.vy = -random.uniform(180, 300)
                self.say("Catch!", 1.4)
                self.sound("whoosh")
                self.enter("sit", dur=1.2)
                return
            b.vx = self.dir * 140
            b.vy = -160
            self.say("Good dog!", 1.6, comic=False)
            self.spawn_hearts(3)
            self.enter("sit", dur=2.5)

    def follow_walker(self, dt):
        S = self.S
        now = self.now
        if (not self.settings["chase_cursor"] or now - self.cursor_moved_at > 12.0
                or (abs(self.curx - self.x) < 90 * S and now - self.cursor_moved_at > 4.0)):
            self.follow_cd = now + 3.0
            self.enter("sit", dur=2.5)
            return
        dx = self.curx - self.x
        ad = abs(dx)
        if ad > 24 * S:
            self.dir = 1 if dx > 0 else -1
        if ad > 80 * S:
            self.moving = True
            far = ad > 280 * S
            self.running = far
            self.locomote("far" if far else "near", dt)
        elif (self.kin in ("Cat", "Dog", "Hero") and self.cury > self.floor - 110 * S
              and self.bat_cd <= 0 and self.now - self.cursor_moved_at < 1.0):
            self.bat_back = "follow"
            self.bat_cd = 1.5
            self.enter("bat", dur=0.35)
        if (self.pet == "Hero" and now > self.follow_web_t and ad < 520 * S):
            self.follow_web_t = now + random.uniform(3.5, 7.0)
            self.flash = (self.curx, self.cury, now + 0.35)
            self.say(random.choice(("ZAP!", "THWACK!", "GOTCHA!")), 0.9)
            self.sound("whoosh")

    def chase_bird(self, dt, target, mode):
        """Parrot: fly after the seed (mode chase) or the mouse pointer (mode follow)."""
        S = self.S
        airborne = self.y < self.floor - 6 * S
        now = self.now
        if mode == "follow":
            ok = (self.settings["chase_cursor"]
                  and now - self.cursor_moved_at < 12.0)
            tx, ty = self.curx, max(100 * S, min(self.floor - 40 * S, self.cury + 20 * S))
        else:
            ok = target is not None and self.mood == "happy"
            tx = target.x if target else self.x
            ty = (target.y + 44 * S) if target else self.floor
        if not ok:
            if mode == "follow":
                self.follow_cd = now + 3.0
            if airborne:
                self.start_landing()
            else:
                self.enter("sit", dur=3.0)
            return
        if mode == "chase":
            self.dir = 1 if tx >= self.x else -1
            perch_x = tx - self.dir * 27 * S
            dx = perch_x - self.x
        else:
            dx = tx - self.x
        far = abs(dx) > 60 * S
        if mode == "follow" and abs(dx) > 16 * S:
            self.dir = 1 if dx > 0 else -1
        if mode == "follow":
            self.y += (ty - self.y) * min(1.0, 3.0 * dt)
            self.y = min(self.floor, self.y)
        else:
            target_y = self.floor - 28 * S if far else min(self.floor, ty)
            ratio = max(-1.0, min(1.0, (target_y - self.y) / (20 * S)))
            self.y = min(self.floor, self.y + ratio * 110 * S * self.speed * dt)
        move_threshold = 5 * S if mode == "chase" else 16 * S
        if abs(dx) > move_threshold:
            self.moving = True
            move_dir = 1 if dx > 0 else -1
            self.x += move_dir * (135 if far else 55) * S * self.speed * dt
            movement_margin = 28 * S if mode == "chase" else self.margin()
            self.x = max(movement_margin, min(self.W - movement_margin, self.x))
        self.phase += dt * 12 * self.speed
        self.fly_amp = 0.85
        self.feet_down = (not far) if mode == "chase" else self.y > self.floor - 30 * S
        self.pitch = 6 if far else 16
        if (mode == "chase" and target is not None
                and abs(tx - (self.x + self.dir * 27 * S)) <= 13 * S
                and target.y >= self.floor - 28 * S
                and self.y >= self.floor - 4 * S):
            self.y = self.floor
            self.enter("peck", dur=2.4)
            target.held = True
            target.x = self.x + self.dir * 27 * S
            target.y = self.y - 10 * S

    # =====================================================
    #   Drawing helpers
    # =====================================================
    def tf(self):
        """Affine matrix (a, b, c, d, e, f): X = a*x + b*y + e, Y = c*x + d*y + f."""
        key = (self.ox, self.oy, self.fl, self.sx, self.sy, self.ang, self.piv, self.S)
        if key != self._tfkey:
            S = self.S
            A, B = self.sx * self.fl, self.sy
            if self.ang:
                px, py = self.piv[0] * A, self.piv[1] * B
                r = math.radians(self.ang)
                ca, sa = math.cos(r), math.sin(r)
                self._tf = (S * ca * A, -S * sa * B, S * sa * A, S * ca * B,
                            self.ox + S * (px - ca * px + sa * py),
                            self.oy + S * (py - sa * px - ca * py))
            else:
                self._tf = (S * A, 0.0, 0.0, S * B, self.ox, self.oy)
            self._tfkey = key
        return self._tf

    def T(self, x, y):
        a, b, c, d, e, f = self.tf()
        return a * x + b * y + e, c * x + d * y + f

    def pts(self, lst):
        a, b, c, d, e, f = self.tf()
        out = []
        for x, y in lst:
            out.append(a * x + b * y + e)
            out.append(c * x + d * y + f)
        return out

    def poly(self, lst, fill, outline=_EDGE):
        if outline is _EDGE:
            outline = self.edge
        self.canvas.create_polygon(self.pts(lst), fill=fill, outline=outline,
                                   width=self.ow, joinstyle=tk.ROUND)

    def soft_poly(self, lst, fill, outline=_EDGE):
        if outline is _EDGE:
            outline = self.edge
        self.canvas.create_polygon(self.pts(lst), fill=fill, outline=outline,
                                   width=self.ow if outline else 0,
                                   joinstyle=tk.ROUND, smooth=True,
                                   splinesteps=max(6, int(12 * self.detail)))

    def ellipse(self, cx, cy, rx, ry, fill, rot=0, outline=_EDGE, n=36):
        if outline is _EDGE:
            outline = self.edge
        n = max(10, int(n * self.detail))
        cs = UNIT.get(n)
        if cs is None:
            cs = UNIT[n] = [(math.cos(2 * math.pi * i / n), math.sin(2 * math.pi * i / n))
                            for i in range(n)]
        a, b, c, d, e, f = self.tf()
        if rot:
            r = math.radians(rot)
            cr, sr = math.cos(r), math.sin(r)
        else:
            cr, sr = 1.0, 0.0
        out = []
        for ca, sa in cs:
            ex, ey = rx * ca, ry * sa
            lx = cx + ex * cr - ey * sr
            ly = cy + ex * sr + ey * cr
            out.append(a * lx + b * ly + e)
            out.append(c * lx + d * ly + f)
        self.canvas.create_polygon(out, fill=fill, outline=outline,
                                   width=self.ow if outline else 0, joinstyle=tk.ROUND)

    def limb(self, lst, w, color):
        p = self.pts(lst)
        steps = max(6, int(12 * self.detail))
        self.canvas.create_line(p, width=w * self.S + 2 * self.ow, fill=self.edge,
                                capstyle=tk.ROUND, joinstyle=tk.ROUND,
                                smooth=True, splinesteps=steps)
        self.canvas.create_line(p, width=w * self.S, fill=color,
                                capstyle=tk.ROUND, joinstyle=tk.ROUND,
                                smooth=True, splinesteps=steps)

    def line(self, lst, color, w=1.5):
        self.canvas.create_line(self.pts(lst), fill=color, capstyle=tk.ROUND,
                                joinstyle=tk.ROUND,
                                width=max(1, int(round(w * self.S * 0.75))),
                                smooth=len(lst) > 2, splinesteps=max(6, int(12 * self.detail)))

    @staticmethod
    def gait(u, amp, lift):
        """Foot offset for one leg: slides back on the ground, swings forward."""
        u %= 1.0
        if u < 0.6:
            return amp * (1 - 2 * (u / 0.6)), 0.0
        k = (u - 0.6) / 0.4
        return -amp + 2 * amp * k, lift * math.sin(math.pi * k)

    def tail_pts(self, bx, by, a0, n, seg, curl, wag, spd):
        pts = [(bx, by)]
        a, x, y = a0, bx, by
        for i in range(n):
            a += curl + math.sin(self.t * spd + i * 0.55) * wag
            x += seg * math.cos(a)
            y += seg * math.sin(a)
            pts.append((x, y))
        return pts

    def draw_tail(self, pts, w):
        self.limb(pts, w, FUR)
        self.limb(pts[-3:], w, FUR_DARK)

    def shadow(self, cx, height, ground=None):
        if self.pet != "Hero":          # the dotted shadow spoils the rendered animals
            return
        S = self.S
        g = self.floor if ground is None else ground
        w = 30 * S / (1 + max(0.0, height) / (140 * S))
        ry = 3 * S
        self.canvas.create_oval(cx - w, g - ry, cx + w, g + ry,
                                fill="#000000", stipple="gray25", outline="")

    # ---------- the little keyboard every pet types on ----------
    def tap_amt(self, side):
        """1.0 the moment a paw taps a key, fading to 0 within a fraction of a second."""
        return max(0.0, 1.0 - (self.now - self.key_taps[side]) / 0.14)

    def draw_keyboard(self, x0, y0, w=40.0, h=12.0):
        now = self.now
        for idx in [k for k, v in self.key_lit.items() if now - v > 0.6]:
            del self.key_lit[idx]
        self.poly([(x0 - 1.5, y0 + 1.8), (x0 + w + 1.5, y0 + 1.8),
                   (x0 + w - 2.5, y0 - h - 1.2), (x0 + 2.5, y0 - h - 1.2)],
                  "#3b4252", outline="#1d2230")
        bl, br, tl, tr = (x0, y0), (x0 + w, y0), (x0 + 4, y0 - h), (x0 + w - 4, y0 - h)

        def at(u, v):
            bx, by = bl[0] + (br[0] - bl[0]) * u, bl[1] + (br[1] - bl[1]) * u
            tx, ty = tl[0] + (tr[0] - tl[0]) * u, tl[1] + (tr[1] - tl[1]) * u
            return bx + (tx - bx) * v, by + (ty - by) * v

        for r in range(KB_ROWS - 1, -1, -1):
            for c in range(KB_COLS):
                idx = r * KB_COLS + c
                u0, u1 = (c + 0.1) / KB_COLS, (c + 0.9) / KB_COLS
                v0, v1 = (r + 0.12) / KB_ROWS, (r + 0.88) / KB_ROWS
                quad = [at(u0, v0), at(u1, v0), at(u1, v1), at(u0, v1)]
                age = now - self.key_lit.get(idx, -9.0)
                if age < 0.5:
                    f = age / 0.5
                    rgb = colorsys.hsv_to_rgb((idx * 0.071 + self.t * 0.3) % 1.0, 0.6, 1.0)
                    base = (0.87, 0.89, 0.93)
                    col = "#%02x%02x%02x" % tuple(
                        int(255 * (rgb[i] * (1 - f) + base[i] * f)) for i in range(3))
                    quad = [(x, y + 0.9) for x, y in quad]
                else:
                    col = "#dfe4ee"
                self.poly(quad, col, outline="")
    def hero_eye(self, px, py, k, eye, blink, lk=(0.0, 0.0)):
        dark = HR_OUT
        if eye == "closed" or (blink and eye == "open"):
            self.line([(px - 3 * k, py - 0.2), (px, py + 1.6 * k), (px + 3 * k, py - 0.2)], dark, 1.5)
        elif eye == "x":
            self.line([(px - 2.6 * k, py - 2.6 * k), (px + 2.6 * k, py + 2.6 * k)], dark, 1.6)
            self.line([(px - 2.6 * k, py + 2.6 * k), (px + 2.6 * k, py - 2.6 * k)], dark, 1.6)
        elif eye == "wide":
            self.ellipse(px, py, 4.1 * k, 4.6 * k, "#ffffff", outline=dark, n=22)
            self.ellipse(px + 0.6 + lk[0] * 1.0, py + 0.1 + lk[1] * 0.8, 2.2 * k, 2.6 * k, "#33231c", outline="", n=14)
            self.ellipse(px + 1.3 + lk[0] * 1.0, py - 0.9 + lk[1] * 0.8, 0.9 * k, 0.9 * k, "white", outline="", n=8)
        else:
            self.ellipse(px, py, 3.3 * k, 4.0 * k, "#ffffff", outline=dark, n=24)
            self.ellipse(px + 0.7 * k + lk[0] * 1.1, py + 0.3 + lk[1] * 0.9, 2.2 * k, 3.0 * k, "#33231c", outline="", n=16)
            self.ellipse(px + 1.4 * k + lk[0] * 1.1, py - 1.0 * k + lk[1] * 0.9, 0.95 * k, 0.95 * k, "white", outline="", n=10)
            if eye == "sad":
                self.line([(px - 3.4 * k, py - 5.6 * k), (px + 3.4 * k, py - 7.8 * k)], dark, 1.4)
            if eye == "half":
                self.poly([(px - 4 * k, py - 4.6 * k), (px + 4 * k, py - 4.6 * k),
                           (px + 4 * k, py - 0.6), (px - 4 * k, py - 0.6)], HR_FACE, outline="")
                self.line([(px - 3.6 * k, py - 0.6), (px + 3.6 * k, py - 0.6)], dark, 1.5)

    def hero_gaze_vec(self):
        """Where the eyes look: a forced direction, the mouse pointer, or an idle glance."""
        g = self.hero_gaze
        if g is not None:
            return g
        hx, hy = self.head_c
        dx, dy = self.curx - hx, self.cury - hy
        if self.curx > -500 and math.hypot(dx, dy) > 4:
            sc = 55 * self.S
            return (max(-1.0, min(1.0, dx * self.fl / sc)), max(-1.0, min(1.0, dy / sc)))
        return (math.sin(self.t * 0.7) * 0.8, 0.0)

    def hero_head(self, hx, hy, eye="open", mouth=0.0, tilt=0.0):
        """Draw the hero's red mask with sharp white eye lenses and web lines."""
        a = math.radians(tilt)
        ca, sa = math.cos(a), math.sin(a)

        def h(x, y):
            return (hx + x * ca - y * sa, hy + x * sa + y * ca)

        def hl(lst):
            return [h(x, y) for x, y in lst]

        self.head_c = self.T(hx, hy)
        mask = [(-14.2, -5), (-12.8, -12), (-7.5, -16.2), (0, -17),
                (7.5, -16.2), (12.8, -12), (14.2, -5), (12.6, 1.5),
                (9, 8), (4.8, 12.8), (0, 14.6), (-4.8, 12.8), (-9, 8), (-12.6, 1.5)]
        self.soft_poly(hl(mask), HR_SUIT, outline=HR_OUT)
        web = HR_WEB
        origin = (0.0, -2.0)
        for end in ((-13.8, -5), (-12.5, -11.5), (-7.5, -16),
                    (0, -16.8), (7.5, -16), (12.5, -11.5), (13.8, -5),
                    (11.8, 2.5), (7.2, 9.5), (0, 14.3), (-7.2, 9.5),
                    (-11.8, 2.5)):
            self.line(hl([origin, end]), web, 0.85)
        for y, half_width in ((-12.0, 8.3), (-8.5, 11.5), (-4.5, 13.4),
                              (0.0, 13.2), (4.5, 11.2), (8.7, 7.5)):
            self.line(hl([(-half_width, y + 1.2), (-half_width * 0.55, y),
                          (0, y - 0.7), (half_width * 0.55, y),
                          (half_width, y + 1.2)]), web, 0.75)
        blink = (self.t % 4.5) < 0.12
        for sx in (-1, 1):
            eyepoly = [(sx * 11.8, -3.4), (sx * 8.6, -3.9), (sx * 5.0, -3.4),
                       (sx * 2.6, -1.6), (sx * 3.8, 0.8), (sx * 7.6, 1.0)]
            if eye == "closed" or (blink and eye == "open"):
                self.line(hl([(sx * 11.8, -2.6), (sx * 7.4, -0.5),
                              (sx * 2.8, -1.2)]), "#ffffff", 1.8)
                continue
            if eye == "x":
                cx_, cy_ = sx * 7.2, -1.2
                self.line(hl([(cx_ - 2, cy_ - 2), (cx_ + 2, cy_ + 2)]), "#ffffff", 1.5)
                self.line(hl([(cx_ - 2, cy_ + 2), (cx_ + 2, cy_ - 2)]), "#ffffff", 1.5)
                continue
            self.poly(hl(eyepoly), "#ffffff", outline=web)
            if eye == "half":
                self.poly(hl([(sx * 12.4, -4.6), (sx * 2.2, -4.6),
                              (sx * 2.2, -1.0), (sx * 12.4, -1.0)]),
                          HR_SUIT, outline="")
                self.line(hl([(sx * 12.0, -1.0), (sx * 2.6, -1.0)]),
                          "#ffffff", 1.6)

    # ----- limbs -----
    def hero_arm(self, pts, near=True, glow=False):
        col = HR_ACC if near else shade(HR_ACC, 0.8)
        self.limb(pts, 5.2, col)
        (x0, y0), (x1, y1) = pts[-2], pts[-1]
        dx, dy = x1 - x0, y1 - y0
        L = math.hypot(dx, dy) or 1.0
        ux, uy = dx / L, dy / L
        self.limb([(x1 - ux * 5.0, y1 - uy * 5.0), (x1 - ux * 3.2, y1 - uy * 3.2)],
                  5.8, HR_GLOVE)
        self.ellipse(x1 + ux * 0.8, y1 + uy * 0.8, 3.4, 3.2, HR_FACE,
                     outline=HR_OUT, n=18)

    def hero_leg(self, pts, near=True, shoe=None):
        col = HR_ACC if near else shade(HR_ACC, 0.8)
        self.limb(pts[:-1], 6.2, col)
        self.limb(pts[-2:], 5.8, HR_SUIT)
        if len(pts) > 2:
            x0, y0 = pts[0]
            x1, y1 = pts[1]
            self.line([(x0 + (1.4 if near else -1.4), y0 + 1),
                       (x1 + (1.4 if near else -1.4), y1)], HR_SUIT, 1.5)
        x, y = pts[-1]
        dx, dy, rx, ry, rot = shoe if shoe else (2.6, 0.9, 6.2, 3.3, 0)
        self.ellipse(x + dx, y + dy, rx, ry, HR_GLOVE, outline=HR_OUT, rot=rot, n=24)
        if not rot:
            self.line([(x + dx - rx + 1.2, y + dy + ry - 1.0), (x + dx + rx - 0.6, y + dy + ry - 1.0)],
                      "#f7f2ea", 1.3)

    def hero_torso(self, wx, wy, lean=0.0, sq=1.1):
        """Jacket + hips. (wx, wy) is the waist; lean tips the body forward (degrees).
        Returns (shoulder, neck) points for attaching the arms and head."""
        a = math.radians(lean)
        ca, sa = math.cos(a), math.sin(a)

        def r(x, y):
            return (wx + x * ca - y * sa * sq, wy + x * sa + y * ca * sq)

        def rl(lst):
            return [r(x, y) for x, y in lst]

        self.ellipse(*r(0.5, 3), 9.2, 5.4, HR_ACC, rot=lean, n=24)
        self.soft_poly(rl([(-8.2, 1), (-9, -9), (-8, -19), (-3.4, -22.6), (4.4, -22.6),
                           (8.6, -19), (9.4, -9), (8.4, 1)]), HR_SUIT)
        self.soft_poly(rl([(-8.2, 1), (-9, -9), (-8, -19), (-3.2, -20), (-3.1, -8), (-3.5, 1)]),
                       HR_ACC_D, outline="")
        self.soft_poly(rl([(3.4, -19), (8.6, -17), (9.1, -7), (5.0, -4), (4.4, -11)]),
                       HR_ACC, outline="")
        self.soft_poly(rl([(-2.9, -21), (2.7, -21), (2.9, -4), (-2.9, -4)]),
                       HR_SUIT_L, outline="")
        self.poly(rl([(-8.4, 1.6), (8.6, 1.6), (8.2, -2.6), (-8.6, -2.6)]), HR_SUIT_D)
        web = HR_WEB
        for end in ((-8.4, 1.2), (-7.6, -10), (-5.3, -18.2), (0, -21.5),
                    (5.3, -18.2), (7.6, -10), (8.4, 1.2)):
            self.line(rl([(0, -21.5), end]), web, 0.8)
        for y, half_width in ((-18.5, 4.8), (-15.5, 6.4), (-12.2, 7.5),
                              (-8.8, 8.0), (-5.2, 8.4), (-1.8, 8.5)):
            self.line(rl([(-half_width, y + 1.2), (-half_width * 0.55, y),
                          (0, y - 0.65), (half_width * 0.55, y),
                          (half_width, y + 1.2)]), web, 0.75)
        bx, by = r(0, -13.5)
        self.ellipse(bx, by, 4.0, 4.0, HR_ACC_D, outline=HR_OUT, n=20)
        self.soft_poly([(bx, by - 2.7), (bx + 0.9, by - 0.8), (bx + 2.7, by),
                        (bx + 0.9, by + 0.8), (bx, by + 2.7), (bx - 0.9, by + 0.8),
                        (bx - 2.7, by), (bx - 0.9, by - 0.8)], HR_EYE, outline="")
        return r(1.2, -19.6), r(1.4, -22.4)

    def hero_collar(self, neck, lean=0.0):
        """A plain human neck with a small V neckline (no scarf)."""
        self.ellipse(neck[0], neck[1] - 0.6, 3.3, 4.3, shade(HR_FACE, 0.92), rot=lean,
                     outline=HR_OUT, n=16)
        self.line([(neck[0] - 4.6, neck[1] + 1.4), (neck[0], neck[1] + 3.4),
                   (neck[0] + 4.6, neck[1] + 1.4)], HR_OUT, 0.9)

    def pose_hero(self, kind, eye="open", mouth=0.0, fluff=False):
        self.edge = HR_OUT
        self.hero_gaze = None
        if kind in ("crouch", "herolanding"):
            self.hero_crouch(kind == "herolanding")
        elif kind == "look":
            ph = self.st % 3.4
            if ph < 1.1:
                self.hero_gaze = (-1.0 * self.fl, -0.1)
                self.head_tilt = 7
            elif ph < 2.3:
                self.hero_gaze = (1.0 * self.fl, -0.1)
                self.head_tilt = -7
            else:
                self.hero_gaze = (0.0, 0.0)
            self.hero_walk("look", "closed" if 2.5 < ph < 2.72 else "open", 0.0)
            self.hero_gaze = None
        elif kind == "inspect":
            self.hero_walk("inspect", eye, 0.0)
        elif kind in HERO_COMBAT_ACTIONS:
            self.hero_combat(kind, eye, mouth)
        elif kind in ("sit", "type", "eat", "bark", "scratch"):
            self.hero_sit(kind, eye, mouth)
        elif kind == "sleep":
            self.hero_sleep()
        elif kind in ("hang", "swing"):
            self.hero_dangle(kind)
        elif kind == "climb":
            self.hero_crawl(eye, mouth)
        elif kind == "dance":
            self.hero_dance(eye)
        elif kind == "stretch":
            self.hero_stretch()
        else:
            self.hero_walk(kind, eye, mouth, fluff)

    # ----- standing / walking / running -----
    def hero_legpts(self, hip, foot):
        return [hip, self.hero_ik(hip, foot, 15.0, 15.0), foot]

    def hero_ik(self, a, b, l1, l2):
        """Knee position for a two-bone leg from hip a to foot b (knee bends forward)."""
        dx, dy = b[0] - a[0], b[1] - a[1]
        full = math.hypot(dx, dy) or 0.001
        ux, uy = dx / full, dy / full
        d = max(0.001, min(full, l1 + l2 - 0.05))
        along = (l1 * l1 - l2 * l2 + d * d) / (2 * d)
        h = math.sqrt(max(0.0, l1 * l1 - along * along))
        k1 = (a[0] + ux * along - uy * h, a[1] + uy * along + ux * h)
        k2 = (a[0] + ux * along + uy * h, a[1] + uy * along - ux * h)
        return k1 if k1[0] >= k2[0] else k2

    def hero_walk(self, mode="walk", eye="open", mouth=0.0, fluff=False):
        run, moving, ph, t = self.running, self.moving, self.phase, self.t
        amp, pi = self.gait_amp, math.pi
        crouch = 4 if self.state == "bat" else (1.5 if run else 0)
        bob = (abs(math.sin(ph)) * (2.2 if run else 1.7)) if moving else math.sin(t * 2.0) * 0.4
        by = -bob + crouch * 0.5
        hip_y = -31.5 + crouch
        lean = 14 if (run and moving) else (3 if moving else 0)
        panic = self.state == "panic"
        wy = hip_y + by
        pose = mode == "pose"
        if pose:
            lean = -4
        inspect = mode == "inspect"
        if inspect:
            lean = 6
        # torso first, so we know where the shoulders are
        sh, nk = self.hero_torso_pos(-1.5, wy, lean)

        if mode == "spread":
            fl = math.sin(t * 14) * 3
            legs = [[(-2, hip_y), (9, -15), (17, -5 + fl)], [(-2, hip_y), (-10, -14), (-19, -7 - fl)]]
            arms = [[sh, (12, sh[1] - 8), (22, sh[1] - 20 + fl)],
                    [sh, (-11, sh[1] - 7), (-21, sh[1] - 17 - fl)]]
            shoes = [None, None]
        elif pose:
            legs = [[(-2, hip_y), (8, -12), (11, -3.4)], [(-2, hip_y), (-8, -12), (-12, -3.4)]]
            arms = [[sh, (14, sh[1] + 5), (6.5, sh[1] + 12)],
                    [sh, (-11, sh[1] + 5), (-4, sh[1] + 12)]]
            shoes = [None, None]
        else:
            stride = 10.0 if run else 6.8
            lift_h = 6.5 if run else 4.4
            hip = (-2, hip_y + by)

            def leg(off):
                rot = 0
                if moving:
                    c = (ph / (2 * pi) + off) % 1.0
                    if c < 0.58:                           # stance: foot planted, slides back
                        k = c / 0.58
                        fx, fy = stride * (1 - 2 * k), 0.0
                        if k > 0.86:
                            rot = 16 * (k - 0.86) / 0.14   # heel comes up at toe-off
                            fy = 1.2 * (k - 0.86) / 0.14
                    else:                                  # swing: lift, reach, heel-strike
                        k = (c - 0.58) / 0.42
                        e = k * k * (3 - 2 * k)
                        fx = -stride + 2 * stride * e
                        fy = lift_h * math.sin(math.pi * k) ** 0.8
                        rot = 16 * (1 - k * 1.6) if k < 0.62 else -12 * (k - 0.62) / 0.38
                    foot = (-1 + fx, -3.4 - fy)
                else:
                    foot = (0.5, -3.4)
                return [hip, self.hero_ik(hip, foot, 15.0, 15.0), foot], (2.6, 0.9, 6.2, 3.3, rot)
            (l0, s0), (l1, s1) = leg(0.5), leg(0.0)
            legs = [l0, l1]
            shoes = [s0, s1]
            sw = math.sin(ph) if moving else math.sin(t * 1.8) * 0.15
            reach = 11 if run else 7.5
            bend = 6 if run else 2.5
            arms = [[sh, (sh[0] + 2.5 + sw * reach * 0.35, sh[1] + 9.5),
                     (sh[0] + 4 + sw * reach, sh[1] + 18.5 - abs(sw) * 3.5 - bend)],
                    [sh, (sh[0] + 2.5 - sw * reach * 0.35, sh[1] + 9.5),
                     (sh[0] + 4 - sw * reach, sh[1] + 18.5 - abs(sw) * 3.5 - bend)]]
            if self.state == "bat":
                lift = math.sin(math.pi * min(1.0, self.bat_t))
                arms[1] = [sh, (sh[0] + 9 + 6 * lift, sh[1] + 4), (sh[0] + 16 + 18 * lift, sh[1] + 8 - 8 * lift)]

        legs = [self.hero_legpts(l[0], l[2]) for l in legs]
        self.hero_leg(legs[0], False, shoes[0])
        self.hero_arm(arms[0], False)
        self.hero_torso(-1.5, wy, lean)
        self.hero_leg(legs[1], True, shoes[1])
        self.hero_collar(nk, lean)
        if not inspect:
            self.hero_arm(arms[1], True, glow=mode in ("spread", "pose"))
        dx = 4 + (2 if run else 0)
        self.hero_head(nk[0] + dx, nk[1] - 14, eye, mouth,
                       tilt=self.head_tilt + (6 if run else 0) + (-6 if pose else 0)
                       + (5 if inspect else 0))
        if inspect:                              # a hand over the brow, peering at the pointer
            self.hero_arm([sh, (sh[0] + 11, sh[1] - 1), (sh[0] + 16.5, sh[1] - 15.5)], True, glow=True)
        if pose:
            tw = (math.sin(t * 7) + 1) * 0.5
            for sx, sy_, r in ((-28, -78, 4), (30, -74, 3.4), (-32, -60, 2.6)):
                self.poly([(sx, sy_ - r * (1 + tw)), (sx + r * 0.35, sy_ - r * 0.35),
                           (sx + r * (1 + tw), sy_), (sx + r * 0.35, sy_ + r * 0.35),
                           (sx, sy_ + r * (1 + tw)), (sx - r * 0.35, sy_ + r * 0.35),
                           (sx - r * (1 + tw), sy_), (sx - r * 0.35, sy_ - r * 0.35)],
                          "#ffe066", outline="#c89b1a")

    def hero_crouch(self, fist=False):
        """Crouching low. With fist=True it is the classic one-fist hero landing."""
        t = self.t
        p = min(1.0, self.st / max(self.sdur, 0.1))
        rise = max(0.0, (p - 0.72) / 0.28) if fist else 0.0
        wx, wy, lean = -2.0, -10.0 - 8.0 * rise, 55 - 45 * rise
        sh, nk = self.hero_torso_pos(wx, wy, lean)
        self.hero_leg([(wx - 1, wy), (3, -13), (-8, -3.4)], False, (2.4, 0.8, 5.4, 3.0, 0))
        if fist:
            self.hero_arm([sh, (sh[0] - 8, sh[1] + 2), (sh[0] - 15, sh[1] - 2)], False)
        else:
            self.hero_arm([sh, (sh[0] + 3, sh[1] + 8), (sh[0] + 9, sh[1] + 11)], False)
        self.hero_torso(wx, wy, lean)
        self.hero_leg([(wx + 1, wy), (10, -16 - 4 * rise), (7, -3.4)], True, (2.4, 0.8, 5.4, 3.0, 0))
        self.hero_collar(nk, lean)
        if fist:
            floor_y = -3.6 - 8 * rise
            self.hero_arm([sh, (sh[0] + 3, sh[1] + 8), (sh[0] + 5.5, max(floor_y, sh[1] + 17))], True, glow=True)
        else:
            self.hero_arm([sh, (sh[0] + 6, sh[1] + 8), (sh[0] + 13, sh[1] + 5)], True)
        self.hero_head(nk[0] + 7, nk[1] - 12, "open", 0.0, tilt=-16 + 3 * math.sin(t * 2))

    def hero_combat(self, kind, eye="open", mouth=0.0):
        p = min(1.0, self.st / max(self.sdur, 0.1))
        pulse = math.sin(math.pi * p)
        dodge = kind == "dodge"
        wy = -24 if dodge else -31.5
        lean = -8 if dodge else 9
        wx = -3 if dodge else -1.5
        sh, nk = self.hero_torso_pos(wx, wy, lean)
        legs = [[(wx, wy), (-7, -13), (-14, -3.4)],
                [(wx + 2, wy), (5, -13), (12, -3.4)]]
        arms = [[sh, (sh[0] - 8, sh[1] + 5), (sh[0] - 13, sh[1] + 12)],
                [sh, (sh[0] + 8, sh[1] + 5), (sh[0] + 13, sh[1] + 12)]]
        if kind in ("left_punch", "combo_attack"):
            if kind == "left_punch" or int(self.st * 12) % 2 == 0:
                arms[1] = [sh, (sh[0] + 15, sh[1] + 1), (sh[0] + 28 + 8 * pulse, sh[1] + 2)]
            else:
                arms[0] = [sh, (sh[0] - 15, sh[1] + 1), (sh[0] - 28 - 8 * pulse, sh[1] + 2)]
        elif kind == "right_punch":
            arms[0] = [sh, (sh[0] - 15, sh[1] + 1), (sh[0] - 28 - 8 * pulse, sh[1] + 2)]
        elif kind == "uppercut":
            arms[1] = [sh, (sh[0] + 12, sh[1] - 5), (sh[0] + 16, sh[1] - 23 - 7 * pulse)]
        elif kind in ("web_shoot", "web_trap"):
            arms[0] = [sh, (sh[0] - 7, sh[1] + 2), (sh[0] + 20, sh[1] - 4)]
            arms[1] = [sh, (sh[0] + 11, sh[1] - 5), (sh[0] + 29, sh[1] - 7)]
        elif kind == "kick":
            legs[1] = [(wx + 2, wy), (10, -15), (25 + 11 * pulse, -13)]
        if dodge:
            legs[0] = [(wx, wy), (-13, -11), (-24, -3.4)]
            legs[1] = [(wx + 2, wy), (9, -15), (18, -3.4)]
            arms = [[sh, (sh[0] - 7, sh[1] - 2), (sh[0] - 2, sh[1] - 10)],
                    [sh, (sh[0] + 9, sh[1] - 4), (sh[0] + 2, sh[1] - 12)]]
        legs = [self.hero_legpts(l[0], l[2]) for l in legs]
        self.hero_leg(legs[0], False)
        self.hero_arm(arms[0], False)
        self.hero_torso(wx, wy, lean)
        self.hero_leg(legs[1], True)
        self.hero_collar(nk, lean)
        self.hero_arm(arms[1], True, glow=not dodge)
        self.hero_head(nk[0] + 4, nk[1] - 14, eye, mouth, tilt=self.head_tilt + (10 if dodge else -4))
        if kind in ("left_punch", "right_punch", "uppercut", "combo_attack", "kick"):
            x, y = (27, -47) if kind != "kick" else (28, -22)
            r = 3 + 3 * pulse
            self.poly([(x, y - r), (x + r * 0.35, y - r * 0.35), (x + r, y), (x + r * 0.35, y + r * 0.35),
                       (x, y + r), (x - r * 0.35, y + r * 0.35), (x - r, y), (x - r * 0.35, y - r * 0.35)],
                      "#ffe066", outline="#c89b1a")
        elif kind == "web_shoot":
            self.line([(29, -46), (44 + 28 * pulse, -44 - 3 * pulse)], "#f3fbff", 2.0)
            self.ellipse(44 + 28 * pulse, -44 - 3 * pulse, 2.2, 2.2, "#c7f4ff", outline="", n=12)
        elif kind == "web_trap":
            radius = 10 + 18 * pulse
            for angle in (0, 45, 90, 135):
                a = math.radians(angle)
                dx, dy = math.cos(a) * radius, math.sin(a) * radius
                self.line([(35 - dx, -47 - dy), (35 + dx, -47 + dy)], "#eafaff", 1.2)
            for sc in (0.35, 0.68, 1.0):
                rr = radius * sc
                self.line([(35 - rr, -47 - rr * 0.65), (35 + rr, -47 - rr * 0.65),
                           (35 + rr, -47 + rr * 0.65), (35 - rr, -47 + rr * 0.65),
                           (35 - rr, -47 - rr * 0.65)], "#c7f4ff", 0.9)

    def hero_torso_pos(self, wx, wy, lean, sq=1.1):
        """Where the shoulder and neck are for a given waist position (no drawing)."""
        a = math.radians(lean)
        ca, sa = math.cos(a), math.sin(a)

        def r(x, y):
            return (wx + x * ca - y * sa * sq, wy + x * sa + y * ca * sq)
        return r(1.2, -19.6), r(1.4, -22.4)

    # ----- climbing the screen edge (the wall is the ground line here) -----
    def hero_crawl(self, eye="open", mouth=0.0):
        """Climbing: body flat along the wall, diagonal hand/foot pairs reach, grip and push."""
        ph, t = self.phase, self.t
        c = (ph / (2 * math.pi)) % 1.0
        ra = math.sin(2 * math.pi * c)            # diagonal pair A reaches when > 0
        rb = -ra
        la = max(0.0, math.cos(2 * math.pi * c))  # pair A is lifted off the wall
        lb = max(0.0, -math.cos(2 * math.pi * c))
        pull = abs(math.sin(2 * math.pi * c))
        wx, wy, lean = -15 + 1.2 * ra, -19 - 1.4 * pull, 80
        sh, nk = self.hero_torso_pos(wx, wy, lean)
        gy = -4.0                                  # the wall surface
        # far limbs (pair B), then body, then near limbs (pair A)
        far_hand = (sh[0] + 13 + 8 * rb, gy - 3 - 7 * lb)
        far_foot = (wx - 4 + 8 * ra, gy - 0.5 - 6 * la)
        self.hero_leg([(wx - 1, wy), (wx + 6 + 2 * ra, wy + 2 - 6 * la), far_foot], False,
                      (1.6, 0.4, 5.2, 3.0, 0))
        self.hero_arm([sh, ((sh[0] + far_hand[0]) / 2, (sh[1] + far_hand[1]) / 2 - 3 - 3 * lb),
                       far_hand], False)
        self.hero_torso(wx, wy, lean)
        near_foot = (wx - 4 + 8 * rb, gy - 0.5 - 6 * lb)
        self.hero_leg([(wx + 1, wy), (wx + 7 + 2 * rb, wy + 2 - 6 * lb), near_foot], True,
                      (1.6, 0.4, 5.2, 3.0, 0))
        self.hero_collar(nk, lean)
        near_hand = (sh[0] + 13 + 8 * ra, gy - 3 - 7 * la)
        self.hero_arm([sh, ((sh[0] + near_hand[0]) / 2, (sh[1] + near_hand[1]) / 2 - 3 - 3 * la),
                       near_hand], True, glow=True)
        self.hero_head(nk[0] + 12, nk[1] - 3, eye, mouth, tilt=14 + 3 * math.sin(t * 4) + self.head_tilt)

    # ----- sitting (and typing, eating, waving) -----
    def hero_sit(self, kind, eye, mouth):
        t = self.t
        breath = math.sin(t * 1.7)
        typing = kind == "type"
        eating = kind == "eat"
        wave = 0.0
        if kind == "sit" and (t % 9.0) < 1.5:
            wave = math.sin(math.pi * (t % 9.0) / 1.5)
        bob = breath * 0.4
        lean = 9 if typing else (3 + 2 * breath * 0.3)
        wx, wy = -3, -7 + bob * 0.5
        sh, nk = self.hero_torso_pos(wx, wy, lean, 0.95)
        if typing:
            self.draw_keyboard(24, -1.0, w=38, h=12)
            self.hero_leg([(wx - 1, -6), (12, -8.5), (1, -3.6)], False, (2.4, 0.8, 5.4, 3.0, 0))
            self.hero_arm([sh, (sh[0] + 10, sh[1] + 8), (40, -8 + 2.5 * self.tap_amt(1))], False)
        else:
            self.hero_leg([(wx - 1, -7), (11, -20.5), (20, -3.4)], False)
            self.hero_arm([sh, (sh[0] - 5, sh[1] + 11), (-9, -2.5)], False)
        self.hero_torso(wx, wy, lean, 0.95)
        if typing:
            self.hero_leg([(wx + 1, -6), (14, -6.5), (3, -2.4)], True, (2.4, 0.8, 5.4, 3.0, 0))
            self.hero_collar(nk, lean)
            self.hero_arm([sh, (sh[0] + 8, sh[1] + 9), (30, -8 + 2.5 * self.tap_amt(0))], True)
            tilt = 9
        else:
            self.hero_leg([(wx + 1, -7), (13.5, -17), (22, -3.4)], True)
            self.hero_collar(nk, lean)
            if wave > 0.02:
                sw = math.sin(t * 14) * 3 * wave
                self.hero_arm([sh, (sh[0] + 8, sh[1] - 4 * wave), (sh[0] + 11 + sw, sh[1] - 15 * wave)],
                              True)
            elif eating:
                cyc = (t % 2.6) / 2.6
                up = max(0.0, math.sin(math.pi * min(1.0, cyc / 0.5))) if cyc < 0.5 else 0.0
                hand = (sh[0] + 10 + 1 * up, sh[1] + 10 - 12 * up)
                self.hero_arm([sh, (sh[0] + 8, sh[1] + 12 - 3 * up), hand], True)
                sx, sy = hand
                self.poly([(sx + 1, sy - 5), (sx + 11, sy - 2.5), (sx + 5, sy + 5)], "#ffd35a",
                          outline="#a56a1a")
                self.poly([(sx + 9.5, sy - 3.2), (sx + 12, sy - 2.2), (sx + 6.2, sy + 5.8),
                           (sx + 4.4, sy + 4.6)], "#d98a3a", outline="#a56a1a")
                for dx_, dy_ in ((4.2, -0.8), (7, -0.3), (5.6, 2.0)):
                    self.ellipse(sx + dx_, sy + dy_, 0.9, 0.9, "#d6402c", outline="", n=8)
                mouth = 0.6 if up > 0.5 else (0.3 if math.sin(t * 12) > 0 and cyc > 0.5 and cyc < 0.85 else 0.0)
            else:
                self.hero_arm([sh, (sh[0] + 7, sh[1] + 11), (14, -23)], True)
            tilt = 3 * math.sin(t * 0.9) + 2 * wave
        self.hero_head(nk[0] + 4, nk[1] - 14 + bob, eye, 0.7 if wave > 0.3 else mouth,
                       tilt=(tilt if not typing else tilt) + self.head_tilt)

    # ----- lying on its back and sleeping -----
    def hero_sleep(self):
        t = self.t
        br = math.sin(t * 1.8)
        wx, wy = 9, -8.5
        sh, nk = self.hero_torso_pos(wx, wy, -90, 1.0)
        self.hero_leg([(wx + 1, wy), (22, -17), (31, -4)], False, (0, -2.0, 3.3, 5.0, 8))
        self.hero_leg([(wx + 1, wy + 1), (24, -6), (38, -4)], True, (0, -2.2, 3.3, 5.4, 8))
        self.soft_poly([(-44, -1), (-34, -9), (-18, -9), (-16, -1)], "#f2efff", outline=HR_OUT)  # pillow
        self.hero_torso(wx, wy - br * 0.35, -90, 1.0)
        self.hero_collar(nk, 90)
        self.hero_arm([sh, (-1, -16), (4, -13.5 - br * 0.4)], True)
        self.hero_head(nk[0] - 14, nk[1] - 2, eye="closed", tilt=-88)

    # ----- being held up / swinging on a web (origin = the raised hand) -----
    def hero_dangle(self, kind):
        t = self.t
        held = kind == "hang"
        sw = math.sin(t * (9 if held else 6))
        wx, wy, lean = 1, 56, (sw * 6 if held else -8)
        sh, nk = self.hero_torso_pos(wx, wy, lean)
        # the raised, gripping arm (behind the head)
        self.hero_arm([(sh[0] - 1, sh[1] + 1), (sh[0] - 2, sh[1] - 12), (0, 1)], False, glow=not held)
        self.hero_leg([(wx - 1, wy + 2), (-2 - sw * 2, 73), (-7 - sw * 4, 87)], False,
                      (2.4, 0.9, 5.4, 3.0, 0))
        self.hero_torso(wx, wy, lean)
        self.hero_leg([(wx + 1, wy + 2), (6, 72), (9 + sw * 4, 87)], True, (2.4, 0.9, 5.4, 3.0, 0))
        self.hero_collar(nk, lean)
        if held:
            self.hero_arm([sh, (sh[0] + 9 + sw * 3, sh[1] + 8), (sh[0] + 17 + sw * 5, sh[1] + 2)], True)
            self.hero_head(nk[0] + 4, nk[1] - 14, eye="wide", mouth=1.0, tilt=sw * 4)
        else:
            self.hero_arm([sh, (sh[0] + 10, sh[1] + 6), (sh[0] + 20, sh[1] - 2)], True, glow=True)
            self.hero_head(nk[0] + 4, nk[1] - 14, eye="open", mouth=0.8, tilt=-6)

    # ----- new human things to do -----
    def hero_dance(self, eye="open"):
        t = self.t
        beat = math.sin(t * 7.0)
        b2 = math.sin(t * 7.0 + 1.6)
        bob = abs(beat) * 2.6
        hip_y = -31.5 + bob * 0.5
        lean = 6 * beat
        wx, wy = -1.5, hip_y - bob * 0.3
        sh, nk = self.hero_torso_pos(wx, wy, lean)
        legs = [[(-2, hip_y), (-2 + 3.5 * beat, -12), (-6 + 3 * beat, -3.4 - max(0.0, -beat) * 3.5)],
                [(-2, hip_y), (4 + 3.5 * beat, -12), (6 + 3 * beat, -3.4 - max(0.0, beat) * 3.5)]]
        legs = [self.hero_legpts(l[0], l[2]) for l in legs]
        self.hero_leg(legs[0], False)
        self.hero_arm([sh, (sh[0] - 10, sh[1] - 4 + 4 * b2), (sh[0] - 15, sh[1] - 14 - 8 * max(0.0, b2))], False)
        self.hero_torso(wx, wy, lean)
        self.hero_leg(legs[1], True)
        self.hero_collar(nk, lean)
        self.hero_arm([sh, (sh[0] + 10, sh[1] - 4 - 4 * b2), (sh[0] + 16, sh[1] - 14 + 8 * min(0.0, b2) * -1 - 8)], True,
                      glow=True)
        self.hero_head(nk[0] + 4, nk[1] - 14, eye, 0.7, tilt=-8 * beat + self.head_tilt)

    def hero_stretch(self):
        t = self.t
        p = min(1.0, self.st / max(self.sdur, 0.1))
        amt = math.sin(math.pi * min(1.0, p * 1.15)) ** 0.6
        hip_y = -31.5
        lean = -7 * amt
        wx, wy = -1.5, hip_y
        sh, nk = self.hero_torso_pos(wx, wy, lean)
        top = sh[1] - 30 - 10 * amt
        self.hero_leg(self.hero_legpts((-2, hip_y), (-7, -3.4)), False)
        self.hero_arm([sh, (sh[0] - 9 * amt - 3, sh[1] - 14), (sh[0] - 14 * amt - 3, top)], False)
        self.hero_torso(wx, wy, lean)
        self.hero_leg(self.hero_legpts((-2, hip_y), (7, -3.4)), True)
        self.hero_collar(nk, lean)
        self.hero_arm([sh, (sh[0] + 9 * amt + 3, sh[1] - 14), (sh[0] + 15 * amt + 3, top)], True,
                      glow=True)
        yawn = amt > 0.45
        self.hero_head(nk[0] + 3, nk[1] - 14, "closed" if yawn else "open", 1.0 if yawn else 0.0,
                       tilt=-12 * amt + self.head_tilt)

    # =====================================================
    #   Scene
    # =====================================================
    # quads and birds are rendered; the web hero is still drawn with lines
    POSE_FRAMES = {"walk": 12, "run": 10, "fly": 10, "panic": 8, "flap": 8, "eat": 6, "type": 6,
                   "sit": 8, "stand": 8, "sleep": 6, "hang": 6}

    def frame_count(self, pose):
        n = self.POSE_FRAMES.get(pose, 6)
        return max(4, n // 2) if self.settings["low_power"] else n

    def sprite_pose(self, kind):
        bird = self.kin == "Parrot"
        if kind == "walk":
            if self.state == "panic" and not bird:
                return "panic", self.t * 2.2
            if self.moving:
                return ("run" if self.running and not bird else "walk"), self.phase / (2 * math.pi)
            return "stand", self.t * 0.3
        if kind == "climb":
            return "walk", self.phase / (2 * math.pi)
        if bird:
            fixed = {"fly": ("fly", 2.6), "swing": ("fly", 2.6), "panic": ("panic", 3.0),
                     "flap": ("flap", 2.4), "sleep": ("sleep", 0.3), "hang": ("hang", 0.8),
                     "preen": ("preen", 0.8), "peck": ("peck", 1.4), "sing": ("stand", 1.0),
                     "eat": ("peck", 1.4), "spread": ("fly", 2.6)}
            pose, rate = fixed.get(kind, ("stand", 0.3))
        else:
            fixed = {"spread": ("spread", 0.0), "sleep": ("sleep", 0.3), "hang": ("hang", 0.8),
                     "eat": ("eat", 1.4), "dig": ("eat", 2.6), "scratch": ("eat", 2.6),
                     "type": ("type", 4.0), "bark": ("sit", 0.3)}
            pose, rate = fixed.get(kind, ("sit", 0.3))
        return pose, self.t * rate

    def frame_key(self, pose, progress, eyes, mouth):
        n = self.frame_count(pose)
        return (self.pet, self.settings["variants"][self.pet], pose, int(progress % 1.0 * n) % n, n,
                eyes, mouth, round(self.S, 2))

    def prewarm(self):
        if self.pet in ("Hero", "Fish"):
            return
        poses = ("walk", "stand", "fly") if self.kin == "Parrot" else ("walk", "sit", "stand")
        self.frames.prewarm([self.frame_key(pose, i / self.frame_count(pose), "open", 0)
                             for pose in poses for i in range(self.frame_count(pose))])

    def draw_pet(self, kind, eye="open", mouth=0.0, fluff=False):
        if self.pet == "Hero":
            self.pose_hero(kind, eye, mouth, fluff)
            return
        pose, progress = self.sprite_pose(kind)
        if eye == "open" and (self.t % 4.3) < 0.13:
            eye = "closed"
        if pose == "sleep":
            eye = "closed"
        open_mouth = 1 if (mouth > 0.4 or kind == "bark" and math.sin(self.t * 9) > 0) else 0
        if kind == "type":
            self.draw_keyboard(19, -1.0)
        look = (self.pet, self.settings["variants"][self.pet], round(self.S, 2))
        fallback = self.last_frame[1] if self.last_frame and self.last_frame[0] == look else None
        frame = self.frames.get(self.frame_key(pose, progress, eye, open_mouth), fallback)
        self.last_frame = (look, frame)
        img, origin, head = frame
        matrix = self.tf()
        stamp = (id(img), tuple(round(v, 2) for v in matrix))
        if stamp != self.sprite_stamp:           # re-transform only when something moved
            self.sprite_stamp = stamp
            self.sprite_placed = sprites.transform(img, origin, matrix, self.S)
        shown, left, top = self.sprite_placed
        self.sprite.show(shown, self.wa_l + left, self.wa_t + top)
        self.sprite_used = True
        self.head_c = self.T(*head)

    def poll_pet_mouse(self):
        """The pet lives in its own window; watch the mouse buttons over it."""
        try:
            u = ctypes.windll.user32
            swapped = u.GetSystemMetrics(23)
            left = bool(u.GetAsyncKeyState(2 if swapped else 1) & 0x8000)
            right = bool(u.GetAsyncKeyState(1 if swapped else 2) & 0x8000)
            x, y = cursor_pos()
            event = Click(x - self.wa_l, y - self.wa_t)
            if left and not self.was_left and self.sprite.under(x, y):
                self.grabbed = True
                self.on_press(event)
            elif left and self.grabbed:
                self.on_drag(event)
            elif not left and self.grabbed:
                self.on_release(event)
                self.grabbed = False
            if right and not self.was_right and self.sprite.under(x, y):
                self.open_settings()
            self.was_left, self.was_right = left, right
        except Exception:
            self.log_error()
        self.root.after(15, self.poll_pet_mouse)

    def draw(self):
        if self.pet == "Fish":
            self.sprite.hide()
            return self.draw_tank()
        self.sprite_used = False
        c = self.canvas
        c.delete("all")
        S = self.S
        st = self.state
        pet = self.pet
        bc = BODY_C[pet]
        self.sx = self.sy = 1.0
        self.ang = 0.0
        self.piv = (0, 0)
        self.head_tilt = 0.0
        self.fl = self.dir
        self.edge = OUTLINE
        extra = None

        if st == "carried":
            self.shadow(self.px, self.floor - (self.py + HANG[pet] * S))
        elif st == "perch":
            self.shadow(self.x, 0, ground=self.y)
        elif st == "intro":
            pass
        else:
            self.shadow(self.x, self.floor - self.y)
        self.draw_ball()
        self.draw_webs()

        self.ox, self.oy = self.x, self.y
        bird = KIN.get(pet, pet) == "Parrot"
        airborne = bird and self.y < self.floor - 6 * S

        if st == "carried":
            self.ox, self.oy = self.px, self.py
            self.ang = self.sway
            self.draw_pet("hang")
        elif st == "fall":
            base = self.fall_ang0 * max(0.0, 1 - self.st / 0.45)
            self.piv = (0, bc)
            if bird:
                self.draw_pet("fly", "wide", 1.0)
                self.ang += math.sin(self.t * 10) * 6
            else:
                self.ang = base + max(-1.0, min(1.0, self.vx / 450.0)) * 15 \
                    + math.sin(self.t * 12) * 6
                self.draw_pet("spread", "wide", 1.0)
        elif st == "climb":
            p = min(1.0, self.st / 0.7)
            self.ang = -82 * self.fl * p * p * (3 - 2 * p)
            self.piv = (0, bc)
            self.draw_pet("climb")
        elif st == "climbdown":
            self.fl = -self.dir
            self.ang = -82 * self.dir
            self.piv = (0, bc)
            self.draw_pet("climb")
        elif st == "swing":
            self.draw_swing()
        elif st == "webhang":
            wh = self.wh
            if wh is not None:
                self.ox, self.oy = wh["ax"], wh["hy"]
                self.ang = wh["sway"]
                self.draw_web_line(wh["ax"], 0, wh["ax"], wh["hy"])
                self.draw_pet("swing")
        elif st in ("flip", "backflip", "spinjump"):
            p = min(1.0, self.st / max(self.sdur, 0.1))
            self.piv = (0, bc)
            if st == "spinjump":
                cs = math.cos(math.radians(720 * p))
                self.sx = cs if abs(cs) > 0.14 else (0.14 if cs >= 0 else -0.14)
            else:
                self.ang = (-360 if st == "backflip" else 360) * p * self.fl
            self.draw_pet("spread", "open")
        elif st == "roll":
            p = min(1.0, self.st / max(self.sdur, 0.1))
            self.ang = 360 * p * self.fl
            self.piv = (0, bc)
            self.draw_pet("spread", "closed", 0.6)
        elif st == "hop":
            h = self.hop
            if bird:
                self.draw_pet("fly")
            else:
                p = min(1.0, self.st / max(self.sdur, 0.1))
                self.ang = -22 * math.cos(math.pi * p) * self.fl
                self.piv = (0, bc)
                self.draw_pet("spread", "open")
        elif st in ("takeoff", "fly", "landing"):
            self.draw_pet("fly")
        elif st in ("chase", "follow") and bird:
            self.draw_pet("fly" if airborne else ("walk" if self.moving else "stand"))
        elif st == "follow":
            if self.moving:
                self.draw_pet("walk")
            else:
                if self.cury < self.floor - 230 * S:
                    self.head_tilt = -16
                self.draw_pet("sit")
        elif st == "perch":
            self.draw_pet("walk" if self.perch_mode == "walk" and self.moving else "sit")
        elif st == "land":
            self.sy = 0.72 + 0.28 * min(1.0, self.st / 0.18)
            self.sx = 1 + (1 - self.sy) * 0.9
            self.moving = self.running = False
            if self.hard:
                self.head_tilt = math.sin(self.t * 8) * 10
                self.draw_pet("walk", "x")
                extra = "stars"
            else:
                self.draw_pet("walk", "closed")
        elif st == "intro":
            talk = 0.7 * abs(math.sin(self.t * 11)) if self.st < 2.4 else 0.0
            self.oy = self.y
            self.draw_pet("sit", "open", talk)
        elif st in ("sit", "alert", "hungry"):
            hop = 0.0
            eye, mouth = "open", 0.0
            if st == "alert":
                ph = (self.st % 3.0) / 0.5
                if ph < 1:
                    hop = math.sin(math.pi * ph) * 9
                    mouth = 1.0
                eye = "half"
            elif st == "hungry":
                eye = "sad"
                mouth = 1.0 if math.sin(self.t * 3) > 0.8 else 0.0
            self.oy = self.y - hop * S
            self.draw_pet("sit", eye, mouth)
        elif st == "eat":
            self.draw_pet("eat")
        elif st == "sleep":
            self.draw_pet("sleep")
            extra = "zzz"
        elif st == "panic":
            if bird:
                self.draw_pet("panic")
            else:
                self.draw_pet("walk", "wide", 1.0, fluff=True)
            extra = "sweat"
        elif st in ("preen", "sing", "flap", "peck", "bark", "dig", "scratch", "pose",
                    "type", "dance", "stretch", "look", "inspect", "crouch", "herolanding") or (
                pet == "Hero" and st in HERO_COMBAT_ACTIONS):
            self.draw_pet(st)
            if st in ("sing", "dance"):
                extra = "notes"
        elif st == "fetch":
            self.draw_pet("walk", "open", 0.0)
        else:  # walk, bat, edge
            self.draw_pet("walk")

        if not self.sprite_used:
            self.sprite.hide()
        self.sx = self.sy = 1.0
        self.draw_dust()
        self.draw_flash()
        self.draw_hearts()

        hx, hy = self.head_c
        if extra == "stars":
            for i in range(3):
                a = self.t * 6 + i * 2.09
                c.create_text(hx + math.cos(a) * 28 * S, hy - 26 * S + math.sin(a) * 7 * S,
                              text="\u2605", fill="#f4c430",
                              font=("Segoe UI", max(8, int(9 * S))))
        elif extra == "zzz":
            for i in range(3):
                ph = (self.t * 0.5 + i / 3.0) % 1.0
                c.create_text(hx + self.dir * (14 + ph * 18) * S, hy - (16 + ph * 34) * S,
                              text="z", fill="#3f5f9a",
                              font=("Segoe UI", max(8, int((7 + ph * 7) * S * 0.8)), "bold"))
        elif extra == "notes":
            for i in range(3):
                ph = (self.t * 0.7 + i / 3.0) % 1.0
                c.create_text(hx + self.dir * (18 + ph * 22) * S + math.sin(ph * 9) * 4 * S,
                              hy - (6 + ph * 34) * S,
                              text="\u266a" if i % 2 == 0 else "\u266b", fill="#7a4bd6",
                              font=("Segoe UI", max(9, int(11 * S * 0.8)), "bold"))
        elif extra == "sweat":
            drop = (self.t * 40) % 14
            r = 3 * S
            cx = hx - self.dir * 16 * S
            cy = hy - 8 * S + drop
            c.create_oval(cx - r, cy - r, cx + r, cy + r, fill="#6ec1ff", outline="#2a7fc1")

        text, comic = self.current_message()
        if text:
            if comic:
                self.draw_comic(text)
            else:
                self.draw_bubble(text)

    def draw_swing(self):
        sw = self.swing
        S, bc = self.S, BODY_C[self.pet]
        if sw is None:
            self.draw_pet("walk")
            return
        sgn, phase = sw["sgn"], sw["phase"]
        ax, ay = sw["anchor"]
        if phase == "stick" or (phase == "aim" and sw["i"] == 0):
            self.fl = sgn if phase == "stick" else -sgn
            self.ang = -82 * self.fl
            self.piv = (0, bc)
            self.moving = True
            hx, hy = (self.x, self.y - 74 * S) if phase == "stick" else sw["h0"]
            if phase == "aim":
                self.ox, self.oy = self.x, self.y
                p = sw["ext"]
                self.draw_web_line(hx, hy, hx + (ax - hx) * p, hy + (ay - hy) * p)
            self.draw_pet("climb")
            return
        hx, hy = sw["hand"]
        p = sw["ext"] if phase == "aim" else 1.0
        self.draw_web_line(hx, hy, hx + (ax - hx) * p, hy + (ay - hy) * p)
        self.ox, self.oy = hx, hy
        self.fl = sgn
        self.ang = math.degrees(sw["th"] - math.pi / 2)
        self.piv = (0, 0)
        self.draw_pet("swing")

    def draw_web_line(self, x1, y1, x2, y2, fade=1.0):
        c = self.canvas
        c.create_line(x1, y1, x2, y2, fill="#39425a", width=max(3, int(4.5 * fade)),
                      capstyle=tk.ROUND)
        c.create_line(x1, y1, x2, y2, fill="#f6f9ff", width=max(1, int(2.2 * fade)),
                      capstyle=tk.ROUND)

    def draw_webs(self):
        now = self.now
        for x1, y1, x2, y2, until in self.webs:
            f = max(0.2, min(1.0, (until - now) / 0.9))
            self.draw_web_line(x1, y1, x2, y2, f)

    def draw_flash(self):
        if self.flash and self.now < self.flash[2]:
            hx, hy = self.head_c
            self.draw_web_line(hx + self.dir * 10 * self.S, hy + 30 * self.S,
                               self.flash[0], self.flash[1])

    def draw_hearts(self):
        for h in self.hearts:
            f = h["age"] / h["life"]
            size = max(8, int((12 + 8 * math.sin(math.pi * min(1.0, f * 1.6))) * self.S * 0.6))
            self.canvas.create_text(h["x"], h["y"], text="\u2665",
                                    fill="#ff5d8f" if f < 0.7 else "#ff9ab8",
                                    font=("Segoe UI Symbol", size, "bold"))

    def current_message(self):
        now = time.time()
        if now < self.show_stats_until:
            return self.stats_text(), False
        s = self.state
        if s == "intro":
            return (self.greet_text if now < self.greet_until else ""), False
        if now < self.notice_until:
            return self.notice_text, False
        if s in ("alert", "hungry", "panic") or (
                self.pet == "Fish" and self.mood in ("tired", "hungry", "stressed")):
            return self.message, False
        if not self.settings["chatty"]:
            return "", False
        if now < self.greet_until:
            return self.greet_text, self.greet_comic
        if s == "carried":
            return PICKUP_TEXT[self.pet], self.pet == "Hero"
        if s == "land" and self.hard:
            return "Ouch!", False
        return "", False

    def draw_ball(self):
        b = self.ball
        if b is None:
            return
        c = self.canvas
        r = b.r
        if self.kin == "Parrot":
            c.create_oval(b.x - r * 1.25, b.y - r * 0.75, b.x + r * 1.25, b.y + r * 0.75,
                          fill="#d7aa49", outline="#77552a", width=self.ow)
            c.create_line(b.x - r * 0.55, b.y - r * 0.4, b.x + r * 0.55, b.y + r * 0.4,
                          fill="#f5db89", width=max(1, self.ow - 1))
            return
        if self.pet == "Hero":                       # a flying disc that tumbles in the air
            tilt = 0.28 + 0.72 * abs(math.cos(math.radians(b.rot * 0.7)))
            w, h = r * 1.55, r * 0.62 * tilt
            c.create_oval(b.x - w, b.y - h, b.x + w, b.y + h, fill="#2fb7e8",
                          outline="#14566e", width=self.ow)
            c.create_oval(b.x - w * 0.62, b.y - h * 0.55, b.x + w * 0.62, b.y + h * 0.55,
                          fill="#8fe3ff", outline="#14566e", width=1)
            c.create_oval(b.x - w * 0.22, b.y - h * 0.2, b.x + w * 0.22, b.y + h * 0.2,
                          fill="#2fb7e8", outline="")
            return
        c.create_oval(b.x - r, b.y - r, b.x + r, b.y + r, fill="#d9534f",
                      outline="#493326", width=self.ow)
        for k in range(3):
            c.create_arc(b.x - r * 0.8, b.y - r * 0.8, b.x + r * 0.8, b.y + r * 0.8,
                         start=(b.rot + k * 60) % 360, extent=110, style="arc",
                         outline="#f4b3ae", width=2)

    def draw_dust(self):
        c = self.canvas
        for p in self.dust:
            f = p["age"] / p["life"]
            r = p["r"] * (1 + f * 1.6) * (1 - f ** 3)
            if r < 0.5:
                continue
            if p.get("col"):
                fill, edge = p["col"], shade(p["col"], 0.75)
            else:
                fill = "#e3d8c6" if f < 0.4 else ("#ebe2d3" if f < 0.75 else "#f2ece1")
                edge = "#bfb29c"
            c.create_oval(p["x"] - r, p["y"] - r, p["x"] + r, p["y"] + r,
                          fill=fill, outline=edge)

    def draw_bubble(self, text):
        c = self.canvas
        hx, hy = self.head_c
        ay = hy - 30 * self.S
        t = c.create_text(hx, ay - 8, text=text, width=240, anchor="s",
                          justify="center", font=("Segoe UI", 10), fill="#222222")
        x1, y1, x2, y2 = c.bbox(t)
        pad = 7
        shift = 0
        if x1 - pad < 2:
            shift = 2 - (x1 - pad)
        elif x2 + pad > self.W - 2:
            shift = (self.W - 2) - (x2 + pad)
        if shift:
            c.move(t, shift, 0)
            x1 += shift
            x2 += shift
        bottom = y2 + pad
        tx = min(max(hx, x1 + 8), x2 - 8)
        c.create_polygon(tx - 7, bottom - 1, tx + 7, bottom - 1, tx, bottom + 10,
                         fill="white", outline="#444444", width=2)
        c.create_rectangle(x1 - pad, y1 - pad, x2 + pad, bottom, fill="white",
                           outline="#444444", width=2)
        c.create_line(tx - 6, bottom, tx + 6, bottom, fill="white", width=3)
        c.tag_raise(t)

    def draw_comic(self, text):
        """A loud comic-book burst, used for the hero's shouts."""
        c = self.canvas
        hx, hy = self.head_c
        size = max(13, int(13 * min(self.S, 2.0) * 0.8 + 6))
        pulse = 1 + 0.05 * math.sin(self.t * 16)
        t = c.create_text(0, 0, text=text, font=("Comic Sans MS", size, "bold italic"))
        x1, y1, x2, y2 = c.bbox(t)
        c.delete(t)
        rx = ((x2 - x1) / 2 + 22) * pulse
        ry = ((y2 - y1) / 2 + 16) * pulse
        cx = max(rx + 4, min(self.W - rx - 4, hx))
        cy = max(ry + 4, hy - 36 * self.S - ry)
        rnd = random.Random(sum(map(ord, text)))
        n = 16
        pts, shadow = [], []
        for i in range(n * 2):
            a = math.pi * i / n + 0.12 * math.sin(self.t * 5)
            k = 1.0 if i % 2 == 0 else 0.68 + rnd.uniform(-0.04, 0.06)
            px, py = cx + math.cos(a) * rx * k, cy + math.sin(a) * ry * k
            pts += [px, py]
            shadow += [px + 4, py + 4]
        c.create_polygon(shadow, fill="#2b2b2b", outline="")
        c.create_polygon(pts, fill="#ffe14d", outline="#d62828", width=3, joinstyle=tk.MITER)
        c.create_text(cx + 2, cy + 2, text=text, fill="#2b2b2b",
                      font=("Comic Sans MS", size, "bold italic"))
        c.create_text(cx, cy, text=text, fill="#d62828",
                      font=("Comic Sans MS", size, "bold italic"))

    def run_app(self):
        self.root.mainloop()
    # =====================================================
    #   GOLDFISH: a garden POND (a few fish) or the open OCEAN (a school), waves and splashes
    # =====================================================
    FISH_G = 1650.0
    FISH_K = 0.95                       # fish size compared with the pet scale

    # ---------- the pool ----------
    def is_ocean(self):
        return self.settings.get("fish_scene") == "Ocean"

    def fish_wanted(self):
        st = self.settings
        return int(st["fish_count_ocean"] if self.is_ocean() else st["fish_count_pond"])

    def tank_geom(self):
        S = self.S
        if self.is_ocean():
            tw = float(self.W)
            td = float(self.settings["ocean_height"])
            left = 0.0
        else:
            cnt = max(2, int(self.settings["fish_count_pond"]))
            tw = max(190.0, min(self.W - 80.0 * S, (280.0 + 40.0 * cnt) * S))
            td = 88.0 * S
            left = max(30.0 * S, min(self.W - 30.0 * S - tw, self.x - tw / 2))
        self.x = left + tw / 2
        n = int(tw / (6.0 * max(1.0, S * 0.8))) + 2
        if getattr(self, "wave_n", 0) != n:
            self.wave_n = n
            self.wave_h = [0.0] * n
            self.wave_v = [0.0] * n
            self.wave_acc = 0.0
        return left, left + tw, self.floor - td, self.floor

    def tank_hit(self, mx, my):
        left, right, top, bot = self.tank_geom()
        pad = 6 if self.is_ocean() else 34 * self.S
        return left - pad <= mx <= right + pad and top - 70 * self.S <= my <= bot + 6

    def surface_y(self, x):
        left, right, top, bot = self.tank_geom()
        n = self.wave_n
        u = (x - left) / max(1.0, (right - left)) * (n - 1)
        i = int(max(0, min(n - 2, u)))
        f = max(0.0, min(1.0, u - i))
        h = self.wave_h[i] * (1 - f) + self.wave_h[i + 1] * f
        S = self.S
        amb = (math.sin(self.t * 1.7 + x * 0.025) * 1.3 + math.sin(self.t * 1.1 - x * 0.011)) * S
        return top + h + amb

    def update_waves(self, dt):
        self.wave_acc += dt * 60.0
        steps = int(self.wave_acc)
        self.wave_acc -= steps
        h, v = self.wave_h, self.wave_v
        n = len(h)
        lim = 16.0 * self.S
        for _ in range(min(steps, 4)):
            for i in range(n):
                a = h[i - 1] if i > 0 else h[i]
                b = h[i + 1] if i < n - 1 else h[i]
                v[i] = (v[i] + (a + b - 2 * h[i]) * 0.34 - h[i] * 0.02) * 0.985
            for i in range(n):
                h[i] = max(-lim, min(lim, h[i] + v[i]))

    def splash_wave(self, x, amount):
        left, right, top, bot = self.tank_geom()
        n = self.wave_n
        c = (x - left) / max(1.0, (right - left)) * (n - 1)
        for j in range(int(c) - 3, int(c) + 5):
            if 0 <= j < n:
                self.wave_v[j] += amount * math.exp(-((j - c) ** 2) / 2.2)

    def add_ripple(self, x, strength=1.0):
        if len(self.ripples) < 14:
            self.ripples.append({"x": x, "age": 0.0, "life": 1.3 + 0.5 * strength, "s": strength})

    def add_bubble(self, x, y, r=None, vy=None):
        if len(self.bubbles) < 40:
            S = self.S
            self.bubbles.append({"x": x, "y": y, "r": r or random.uniform(1.6, 3.4) * S,
                                 "vy": vy or random.uniform(26, 46) * S,
                                 "ph": random.uniform(0, 6.3)})

    def add_drops(self, x, y, n, speed, spread=62):
        S = self.S
        for _ in range(n):
            a = math.radians(random.uniform(-spread, spread))
            sp = speed * random.uniform(0.45, 1.0)
            self.drops.append({"x": x + random.uniform(-5, 5) * S, "y": y,
                               "vx": math.sin(a) * sp, "vy": -math.cos(a) * sp,
                               "r": random.uniform(1.2, 2.8) * S})
        if len(self.drops) > 90:
            del self.drops[:len(self.drops) - 90]

    def fish_splash(self, x, strength, entering=True):
        S = self.S
        surf = self.surface_y(x)
        self.splash_wave(x, (4.5 if entering else 2.4) * S * strength)
        self.add_ripple(x, strength)
        if strength > 0.7:
            self.add_ripple(x + random.uniform(-6, 6) * S, strength * 0.6)
        self.add_drops(x, surf, int(7 + 9 * strength), (170 + 140 * strength) * S * 0.7)
        if entering:
            for _ in range(int(3 + 4 * strength)):
                self.add_bubble(x + random.uniform(-9, 9) * S, surf + random.uniform(4, 20) * S)
        self.sound("splash" if strength > 0.7 else "plop")

    # ---------- setting up ----------
    def new_fish(self, k, left, right, top, bot, count):
        lane = (k + 0.5) / max(1, count)
        return {
            "k": k, "x": left + (right - left) * (0.12 + 0.76 * lane),
            "y": top + (bot - top) * (0.35 + 0.35 * ((k * 0.618) % 1.0)), "vx": 0.0, "vy": 0.0,
            "dir": 1 if k % 2 == 0 else -1, "face": 1.0 if k % 2 == 0 else -1.0,
            "pitch": 0.0, "spin": 0.0, "spin_v": 0.0, "phase": random.uniform(0, 6.3),
            "mode": "swim", "mt": 0.0, "md": random.uniform(1.0, 3.0),
            "tx": 0.0, "ty": 0.0, "mouth": 0.0, "bump": 0.0, "amp": 0.5,
            "jump_cd": random.uniform(5, 12), "sync": 0.0, "shed": 0.0,
            "bub_t": random.uniform(2, 5), "eaten": 0, "look": (1.0, 0.0),
            "target": None, "jx": None, "jdelay": 0.0, "wide": 0.0, "dart": 0.0}

    def fish_init(self):
        self.fish_ready = True
        self.wave_n = 0
        left, right, top, bot = self.tank_geom()
        count = self.fish_wanted()
        self.fish = [self.new_fish(k, left, right, top, bot, count) for k in range(count)]
        self.food, self.bubbles, self.drops, self.ripples = [], [], [], []
        self.kiss = None
        self.next_kiss = time.time() + random.uniform(25, 60)
        self.glints = [random.random() for _ in range(6)]

    def fish_resize(self):
        """Add new fish (they splash in from above) or take fish away, live."""
        want = self.fish_wanted()
        S = self.S
        left, right, top, bot = self.tank_geom()
        while len(self.fish) < want:
            f = self.new_fish(len(self.fish), left, right, top, bot, want)
            f["x"] = random.uniform(left + 50 * S, right - 50 * S)
            f["y"] = self.surface_y(f["x"]) - 38 * S
            f["vx"], f["vy"] = random.uniform(-40, 40), 60.0
            f["mode"] = "air"
            self.fish.append(f)
            self.say("A new friend! Hello!", 1.8, comic=False)
        while len(self.fish) > want:
            f = self.fish.pop()
            for _ in range(4):
                self.add_bubble(f["x"] + random.uniform(-8, 8) * S, f["y"] + random.uniform(-6, 6) * S)
            self.add_ripple(f["x"], 0.4)
            self.sound("plop")
            if f["target"] is not None:
                f["target"] = None
        if self.kiss is not None and (self.kiss["a"] not in self.fish or self.kiss["b"] not in self.fish):
            self.kiss = None

    def fish_set(self, f, mode, dur=3.0):
        if f["mode"] != mode:
            f["mode"] = mode
            f["mt"] = 0.0
        f["md"] = dur

    # ---------- being touched ----------
    def fish_press(self, e):
        self.pressing = self.tank_hit(e.x, e.y)
        self.moved = False
        self.press_xy = (e.x, e.y)
        self.grab_dx = self.x - e.x

    def fish_drag(self, e):
        if not self.pressing or self.is_ocean():
            return
        if not self.moved:
            if math.hypot(e.x - self.press_xy[0], e.y - self.press_xy[1]) < 8:
                return
            self.moved = True
            self.say("Whee! The pond is moving!", 2.0, comic=False)
        old = self.x
        self.x = e.x + self.grab_dx
        self.tank_geom()
        if self.fish_ready:
            self.splash_wave(self.x + (self.x - old) * 3, (self.x - old) * 0.12 * self.S * 0.3)

    def fish_release(self, e):
        if not self.pressing:
            return
        self.pressing = False
        if not self.moved:
            self.fish_feed(e.x)

    def fish_feed(self, mx):
        if not self.fish_ready:
            return
        S = self.S
        left, right, top, bot = self.tank_geom()
        mx = max(left + 20 * S, min(right - 20 * S, mx))
        if len(self.food) > 18:
            self.notice("They are full! Wait a little, please.", 3)
            return
        for _ in range(5):
            self.food.append({"x": mx + random.uniform(-12, 12) * S,
                              "y": top - random.uniform(26, 48) * S, "vy": 0.0,
                              "st": "air", "t": 0.0, "col": random.choice(
                                  ("#ffb347", "#ff8a5c", "#ffd166", "#ff7a59")),
                              "ph": random.uniform(0, 6.3)})
        self.sound("plop")
        for f in self.fish:
            f["look"] = (mx - f["x"], top - f["y"])

    def fish_jump_all(self):
        if not self.fish_ready:
            return
        for k, f in enumerate(self.fish):
            if f["mode"] != "air":
                f["jump_cd"] = 0.0
                f["sync"] = time.time() + 0.28 * k
        self.say("Splash time!", 1.8, comic=False)

    # ---------- the simulation ----------
    def update_fish(self, dt, now):
        if not self.fish_ready:
            self.fish_init()
        S = self.S
        s = self.settings
        left, right, top, bot = self.tank_geom()
        if len(self.fish) != self.fish_wanted():
            self.fish_resize()
        self.head_c = (self.x, top + 4 * S)
        self.update_waves(dt)
        if self.is_ocean() and random.random() < dt * 1.3:           # bubbles from the sea floor
            self.add_bubble(random.uniform(left + 20, right - 20), bot - 12 * S)
        self.y = self.floor
        self.state = "sit"
        cursor_on = s["chase_cursor"] and now - self.cursor_moved_at < 5.0
        typing = bool(s["typing_anim"] and now - self.last_key < 1.2)

        # food drifting down
        keep = []
        for fl in self.food:
            fl["t"] += dt
            surf = self.surface_y(fl["x"])
            if fl["st"] == "air":
                fl["vy"] += 900.0 * dt
                fl["y"] += fl["vy"] * dt
                if fl["y"] >= surf:
                    fl["y"] = surf
                    fl["st"] = "float"
                    fl["t"] = 0.0
                    self.add_ripple(fl["x"], 0.35)
                    self.splash_wave(fl["x"], 0.7 * S)
            elif fl["st"] == "float":
                fl["y"] = surf + math.sin(self.t * 3 + fl["ph"]) * 0.8 * S
                if fl["t"] > 1.3:
                    fl["st"] = "sink"
                    fl["t"] = 0.0
            else:
                fl["y"] += 17 * S * dt
                fl["x"] += math.sin(self.t * 1.7 + fl["ph"]) * 5 * S * dt
                if fl["y"] >= bot - 5 * S:
                    fl["y"] = bot - 5 * S
                    fl["st"] = "rest"
                    fl["t"] = 0.0
            if fl["st"] == "rest" and fl["t"] > 6.0:
                continue
            keep.append(fl)
        self.food = keep

        # bubbles rise and pop
        alive = []
        for b in self.bubbles:
            b["y"] -= b["vy"] * dt
            b["x"] += math.sin(self.t * 4 + b["ph"]) * 6 * S * dt
            if b["y"] - b["r"] <= self.surface_y(b["x"]):
                self.splash_wave(b["x"], 0.25 * S)
                if random.random() < 0.5:
                    self.add_ripple(b["x"], 0.15)
                continue
            alive.append(b)
        self.bubbles = alive

        # drops fly and fall back in
        alive = []
        for d in self.drops:
            d["vy"] += self.FISH_G * dt * 0.8
            d["x"] += d["vx"] * dt
            d["y"] += d["vy"] * dt
            if d["vy"] > 0 and left < d["x"] < right and d["y"] >= self.surface_y(d["x"]):
                self.splash_wave(d["x"], 0.18 * S)
                if random.random() < 0.18:
                    self.add_ripple(d["x"], 0.18)
                continue
            if d["y"] > self.floor + 20:
                continue
            alive.append(d)
        self.drops = alive

        for r in self.ripples:
            r["age"] += dt
        self.ripples = [r for r in self.ripples if r["age"] < r["life"]]

        # the school
        self.kiss_update(now)
        nf = len(self.fish)
        for i, f in enumerate(self.fish):
            o = self.fish[(i + 1) % nf]
            self.fish_think(f, o, dt, now, left, right, top, bot, typing, cursor_on)
            self.fish_move(f, o, dt, now, left, right, top, bot)
        gap = 26 * S
        for i, fa in enumerate(self.fish):
            if fa["mode"] in ("air", "kiss"):
                continue
            for fb in self.fish[i + 1:]:
                if fb["mode"] in ("air", "kiss"):
                    continue
                dx, dy = fb["x"] - fa["x"], fb["y"] - fa["y"]
                d = math.hypot(dx, dy)
                if 0.1 < d < gap:
                    push = (gap - d) * 0.5 * min(1.0, 6 * dt)
                    fa["x"] -= dx / d * push
                    fa["y"] -= dy / d * push
                    fb["x"] += dx / d * push
                    fb["y"] += dy / d * push

    def kiss_update(self, now):
        k = self.kiss
        if k is None:
            return
        fa, fb = k["a"], k["b"]
        if (fa not in self.fish or fb not in self.fish
                or fa["mode"] != "kiss" or fb["mode"] != "kiss"):
            self.kiss = None
            for ff in (fa, fb):
                if ff in self.fish and ff["mode"] == "kiss":
                    self.fish_set(ff, "swim", 0.1)
            return
        S = self.S
        if k["stage"] == "approach":
            if abs(fa["x"] - fb["x"]) < 34 * S and abs(fa["y"] - fb["y"]) < 14 * S:
                k["stage"] = "hold"
                k["t0"] = now
                self.sound("heart")
                mx, my = (fa["x"] + fb["x"]) / 2, (fa["y"] + fb["y"]) / 2
                for _ in range(5):
                    self.hearts.append({"x": mx + random.uniform(-12, 12) * S, "y": my - 14 * S,
                                        "vx": random.uniform(-14, 14), "vy": -random.uniform(40, 70),
                                        "age": 0.0, "life": random.uniform(1.0, 1.6)})
            elif now - k["t0"] > 9:
                self.kiss = None
                for f in (fa, fb):
                    self.fish_set(f, "swim", 0.1)
        else:
            if self.t % 0.3 < 0.04 and len(self.bubbles) < 20:
                self.add_bubble((fa["x"] + fb["x"]) / 2, (fa["y"] + fb["y"]) / 2 - 6 * S)
            if now - k["t0"] > 1.8:
                self.kiss = None
                fa["tx"], fa["ty"] = fa["x"] - 80 * S, fa["y"] + random.uniform(-20, 20) * S
                fb["tx"], fb["ty"] = fb["x"] + 80 * S, fb["y"] + random.uniform(-20, 20) * S
                for f in (fa, fb):
                    self.fish_set(f, "swim", 3.0)
                    f["jump_cd"] = max(f["jump_cd"], 4.0)

    def fish_think(self, f, o, dt, now, left, right, top, bot, typing, cursor_on):
        S = self.S
        f["mt"] += dt
        f["jump_cd"] -= dt
        f["mouth"] = max(0.0, f["mouth"] - dt)
        f["happy"] = max(0.0, f.get("happy", 0.0) - dt)
        f["wide"] = max(0.0, f["wide"] - dt)
        if f["mode"] == "air":
            return
        mode = f["mode"]
        sleepy = self.mood == "sleepy" or now < self.fish_nap_until
        if sleepy:
            self.fish_set(f, "sleep", 5.0)
            return
        if mode == "sleep":
            self.fish_set(f, "swim", 0.2)
            f["wide"] = 0.0
            mode = "swim"
        if typing and f["k"] < 2:
            self.fish_set(f, "type", 3.0)
            return
        if mode == "type":
            self.fish_set(f, "swim", 0.2)
            mode = "swim"
        if self.food:
            if mode != "food" or f["target"] not in self.food:
                best = min(self.food, key=lambda fl: (fl["x"] - f["x"]) ** 2 + (fl["y"] - f["y"]) ** 2)
                f["target"] = best
            self.fish_set(f, "food", 4.0)
            return
        if mode == "food":
            self.fish_set(f, "swim", 0.2)
            mode = "swim"
        if self.mood in ("hungry", "tired"):
            self.fish_set(f, "beg", 5.0)
            return
        if self.mood == "stressed":
            self.fish_set(f, "panic", 5.0)
            return
        if mode in ("beg", "panic"):
            self.fish_set(f, "swim", 0.2)
            mode = "swim"
        if cursor_on:
            if mode != "cursor":
                self.fish_set(f, "cursor", 5.0)
            return
        if mode == "cursor":
            self.fish_set(f, "swim", 0.2)
            mode = "swim"
        if mode == "kiss" and (self.kiss is None or f not in (self.kiss["a"], self.kiss["b"])):
            self.fish_set(f, "swim", 0.1)
            mode = "swim"
        if f["sync"] and now > f["sync"] and mode in ("swim", "idle", "follow", "jumprun"):
            f["sync"] = 0.0
            self.fish_start_jump(f, left, right)
            return
        if mode == "startle" and f["mt"] > f["md"]:
            self.fish_set(f, "swim", 0.1)
            return
        if mode in ("swim", "idle", "follow", "kiss", "jumprun") and f["mt"] > f["md"]:
            self.fish_pick(f, o, now, left, right, top, bot)

    def fish_pick(self, f, o, now, left, right, top, bot):
        S = self.S
        r = random.random()
        social = o is not f
        if f["jump_cd"] <= 0 and r < 0.40 and o["mode"] != "kiss":
            self.fish_start_jump(f, left, right)
            if social and random.random() < 0.55 and o["mode"] in ("swim", "idle", "follow"):
                o["sync"] = now + random.uniform(0.18, 0.5)
        elif r < 0.60:
            self.fish_set(f, "idle", random.uniform(1.4, 3.4))
        elif r < 0.72 and social and o["mode"] in ("swim", "idle"):
            self.fish_set(f, "follow", random.uniform(4.0, 7.0))
        elif (r < 0.80 and social and now > self.next_kiss and o["mode"] in ("swim", "idle", "follow")
              and self.kiss is None):
            self.next_kiss = now + random.uniform(45, 90)
            self.kiss = {"stage": "approach", "t0": now, "a": f, "b": o,
                         "x": (f["x"] + o["x"]) / 2,
                         "y": top + (bot - top) * random.uniform(0.35, 0.65)}
            self.kiss["x"] = max(left + 60 * S, min(right - 60 * S, self.kiss["x"]))
            for ff in (f, o):
                self.fish_set(ff, "kiss", 12.0)
        else:
            self.fish_set(f, "swim", random.uniform(2.5, 5.5))
            f["tx"] = random.uniform(left + 30 * S, right - 30 * S)
            f["ty"] = random.uniform(top + 26 * S, bot - 16 * S)

    def fish_start_jump(self, f, left, right):
        S = self.S
        self.fish_set(f, "jumprun", 4.0)
        f["tx"] = max(left + 36 * S, min(right - 36 * S, f["x"] + random.uniform(-100, 100) * S))
        f["jx"] = None

    def fish_launch(self, f, o, now, left, right):
        S = self.S
        surf = self.surface_y(f["x"])
        h = random.uniform(46, 80) * S
        vy = -math.sqrt(2 * self.FISH_G * h)
        T = 2 * abs(vy) / self.FISH_G
        if f["jx"] is not None:
            land = f["jx"]
        else:
            land = f["x"] + random.uniform(-150, 150) * S
        land = max(left + 28 * S, min(right - 28 * S, land))
        f["vx"] = (land - f["x"]) / T
        f["vy"] = vy
        if abs(f["vx"]) > 8:
            f["dir"] = 1 if f["vx"] > 0 else -1
        f["spin"] = 0.0
        f["spin_v"] = (360.0 / T) * 0.92 if random.random() < 0.38 else 0.0
        f["mode"] = "air"
        f["mt"] = 0.0
        f["shed"] = 0.0
        f["jump_cd"] = random.uniform(9, 20)
        f["jx"] = None
        f["mouth"] = 0.5
        self.fish_splash(f["x"], 0.55, entering=False)

    def fish_air(self, f, o, dt, now, left, right, top, bot):
        S = self.S
        f["vy"] += self.FISH_G * dt
        f["x"] += f["vx"] * dt
        f["y"] += f["vy"] * dt
        f["x"] = max(left + 24 * S, min(right - 24 * S, f["x"]))
        f["pitch"] = max(-85.0, min(85.0, math.degrees(math.atan2(-f["vy"], abs(f["vx"]) + 60 * S))))
        f["spin"] += f["spin_v"] * dt
        f["phase"] += dt * 22
        f["amp"] = 1.0
        f["mouth"] = 0.2
        f["shed"] -= dt
        if f["shed"] <= 0 and f["y"] < self.surface_y(f["x"]) - 4 * S:
            f["shed"] = 0.04
            self.drops.append({"x": f["x"] + random.uniform(-8, 8) * S,
                               "y": f["y"] + random.uniform(-2, 8) * S,
                               "vx": random.uniform(-30, 30), "vy": random.uniform(0, 50),
                               "r": random.uniform(1.0, 2.0) * S})
        if f["vy"] > 0 and f["y"] >= self.surface_y(f["x"]) + 2 * S:
            f["mode"] = "swim"
            f["mt"] = 0.0
            f["md"] = random.uniform(2.0, 3.5)
            f["vy"] *= 0.3
            f["vx"] *= 0.4
            f["spin"] = f["spin_v"] = 0.0
            f["tx"] = f["x"] + f["dir"] * 40 * S
            f["ty"] = f["y"] + 22 * S
            self.fish_splash(f["x"], 1.0, entering=True)
            for ff in self.fish:
                if ff is not f and ff["mode"] != "air" and abs(ff["x"] - f["x"]) < 95 * S:
                    away = 1 if ff["x"] >= f["x"] else -1
                    ff["tx"] = ff["x"] + away * 120 * S
                    ff["ty"] = ff["y"] + 14 * S
                    ff["dart"] = 0.0
                    self.fish_set(ff, "startle", 0.5)
            f["pitch"] = 0.0

    def fish_move(self, f, o, dt, now, left, right, top, bot):
        S = self.S
        if f["mode"] == "air":
            self.fish_air(f, o, dt, now, left, right, top, bot)
            return
        mode = f["mode"]
        surf = self.surface_y(f["x"])
        lo_y = surf + 11 * S
        hi_y = bot - 12 * S
        tx, ty, sp, acc = f["tx"], f["ty"], 36 * S, 2.6
        look = None
        free_top = False
        if mode == "swim":
            if math.hypot(tx - f["x"], ty - f["y"]) < 16 * S or (tx == 0 and ty == 0):
                tx = f["tx"] = random.uniform(left + 40 * S, right - 40 * S)
                ty = f["ty"] = random.uniform(top + 26 * S, bot - 16 * S)
            sp = 38 * S
        elif mode == "idle":
            tx, ty, sp, acc = f["x"], f["y"] + math.sin(self.t * 1.3 + f["k"]) * 2 * S, 7 * S, 2.0
        elif mode == "follow":
            tx = o["x"] - o["dir"] * 36 * S
            ty = o["y"] + math.sin(self.t * 1.1) * 8 * S
            sp = 78 * S
            acc = 3.2
        elif mode == "kiss" and self.kiss:
            side = -1 if f is self.kiss["a"] else 1
            tx = self.kiss["x"] + side * 12 * S
            ty = self.kiss["y"]
            f["dir"] = -side
            sp = 55 * S
        elif mode == "food":
            fl = f["target"]
            if fl is None or fl not in self.food:
                self.fish_set(f, "swim", 0.1)
                return
            sgn = 1 if fl["x"] >= f["x"] else -1
            tx, ty = fl["x"] - sgn * 14.5 * S, fl["y"] + 1.5 * S
            sp, acc = 96 * S, 6.0
            free_top = True
            look = (fl["x"] - f["x"], fl["y"] - f["y"])
            if math.hypot(f["x"] + sgn * 14.5 * S - fl["x"], f["y"] - fl["y"]) < 9 * S:
                self.food.remove(fl)
                f["mouth"] = 0.35
                f["eaten"] += 1
                f["target"] = None
                self.add_bubble(f["x"] + sgn * 15 * S, f["y"] - 3 * S, r=1.8 * S)
                if fl["st"] in ("float", "air"):
                    self.add_ripple(fl["x"], 0.3)
                    self.splash_wave(fl["x"], 1.4 * S)
                self.sound("pop")
                if f["eaten"] % 4 == 0:
                    f["happy"] = 1.2
                    self.hearts.append({"x": f["x"], "y": f["y"] - 16 * S, "vx": 0.0,
                                        "vy": -50.0, "age": 0.0, "life": 1.2})
                    if self.settings["chatty"] and random.random() < 0.6:
                        self.say(random.choice(("Yum!", "Nom nom!", "Tasty!")), 1.4, comic=False)
        elif mode == "cursor":
            cx, cy = self.curx, self.cury
            inside = left <= cx <= right
            slot = (f["k"] % 3) - 1
            tx = max(left + 24 * S, min(right - 24 * S, cx + slot * 34 * S * 0.8))
            if inside and cy > surf:
                ty = max(lo_y, min(hi_y, cy + slot * 12 * S))
            else:
                ty = surf + 20 * S + (f["k"] % 3) * 22 * S
            sp, acc = 84 * S, 3.5
            look = (cx - f["x"], cy - f["y"])
            above = surf - cy
            if (inside and 20 * S < above < 150 * S and f["jump_cd"] <= 0
                    and abs(cx - f["x"]) < 140 * S):
                f["jx"] = cx
                f["tx"] = cx
                self.fish_set(f, "jumprun", 3.0)
                f["jump_cd"] = 0.0
                return
        elif mode == "type":
            kx = self.x + (-1 if f["k"] == 0 else 1) * 25 * S
            bump = self.tap_amt(f["k"] % 2)
            tx, ty = kx, surf + 12 * S - bump * 12 * S
            sp, acc = 100 * S, 7.0
            free_top = True
            f["amp"] = 0.8
        elif mode == "sleep":
            tx, ty, sp, acc = f["x"] + math.sin(self.t * 0.3 + f["k"]) * 4 * S, bot - 13 * S, 14 * S, 1.2
        elif mode == "beg":
            nfish = max(1, len(self.fish))
            span = min((right - left) * 0.8, 60 * S * nfish)
            tx = self.x + ((f["k"] + 0.5) / nfish - 0.5) * span
            ty = surf + 15 * S + math.sin(self.t * 2 + f["k"]) * 3 * S
            sp, acc = 60 * S, 3.0
            f["mouth"] = 0.2 if math.sin(self.t * 6 + f["k"] * 2) > 0.5 else f["mouth"]
        elif mode == "panic":
            f["dart"] -= dt
            if f["dart"] <= 0:
                f["dart"] = random.uniform(0.25, 0.55)
                f["tx"] = random.uniform(left + 26 * S, right - 26 * S)
                f["ty"] = random.uniform(top + 24 * S, bot - 14 * S)
            tx, ty, sp, acc = f["tx"], f["ty"], 170 * S, 7.0
            f["wide"] = 0.3
        elif mode == "startle":
            sp, acc = 230 * S, 9.0
            f["wide"] = 0.4
        elif mode == "jumprun":
            ty = surf + 10 * S
            f["tx"] = tx = f["jx"] if f["jx"] is not None else f["tx"]
            sp, acc = 150 * S, 5.5
            free_top = True
            if (f["y"] < surf + 26 * S and abs(f["x"] - tx) < 48 * S) or f["mt"] > f["md"]:
                if f["mt"] > f["md"] and f["y"] > surf + 40 * S:
                    self.fish_set(f, "swim", 0.1)
                else:
                    self.fish_launch(f, o, now, left, right)
                return
        # --- steering ---
        dx, dy = tx - f["x"], ty - f["y"]
        d = math.hypot(dx, dy)
        if d > 0.5:
            k = sp * min(1.0, d / (26 * S)) / d
            wvx, wvy = dx * k, dy * k
        else:
            wvx = wvy = 0.0
        a = min(1.0, acc * dt)
        f["vx"] += (wvx - f["vx"]) * a
        f["vy"] += (wvy - f["vy"]) * a
        f["x"] += f["vx"] * dt
        f["y"] += f["vy"] * dt
        if mode == "swim":
            f["y"] += math.sin(f["phase"] * 0.5) * 0.18 * S
        # stay in the pool
        if f["x"] < left + 30 * S:
            f["x"], f["vx"] = left + 30 * S, abs(f["vx"]) * 0.3
            if mode == "swim":
                f["tx"] = random.uniform(left + 60 * S, right - 60 * S)
        elif f["x"] > right - 30 * S:
            f["x"], f["vx"] = right - 30 * S, -abs(f["vx"]) * 0.3
            if mode == "swim":
                f["tx"] = random.uniform(left + 60 * S, right - 60 * S)
        top_lim = (surf + 2 * S) if free_top else lo_y
        if mode == "type":
            top_lim = surf - 8 * S
        if f["y"] < top_lim:
            f["y"], f["vy"] = top_lim, abs(f["vy"]) * 0.2
        if f["y"] > hi_y:
            f["y"], f["vy"] = hi_y, -abs(f["vy"]) * 0.2
        # facing, tilt, tail
        if mode != "kiss" and abs(f["vx"]) > 7 * S:
            f["dir"] = 1 if f["vx"] > 0 else -1
        f["face"] += (f["dir"] - f["face"]) * min(1.0, 7.5 * dt)
        spd = math.hypot(f["vx"], f["vy"])
        pt = math.degrees(math.atan2(-f["vy"], abs(f["vx"]) + 30 * S)) * 0.75
        if mode == "sleep":
            pt = 0.0
        f["pitch"] += (max(-38.0, min(38.0, pt)) - f["pitch"]) * min(1.0, 6 * dt)
        calm = 0.2 if mode == "sleep" else 0.0
        f["amp"] += ((0.32 + 0.68 * min(1.0, spd / (90 * S)) - calm) - f["amp"]) * min(1.0, 5 * dt)
        f["phase"] += dt * ((2.2 if mode == "sleep" else 4.2) + 11 * min(1.0, spd / (90 * S)))
        if look is None:
            look = (f["vx"] + f["dir"] * 20 * S, f["vy"])
        n = math.hypot(*look) or 1.0
        f["look"] = (look[0] / n, look[1] / n)
        # bubbles from the mouth
        f["bub_t"] -= dt
        if f["bub_t"] <= 0 and mode in ("swim", "idle", "beg", "sleep", "follow", "cursor"):
            f["bub_t"] = random.uniform(1.6, 4.5) if mode != "sleep" else random.uniform(1.4, 2.4)
            self.add_bubble(f["x"] + f["dir"] * 15 * S, f["y"] - 3 * S,
                            r=(2.6 if mode == "sleep" else 1.8) * S)
            if random.random() < 0.35:
                self.sound("bubble")

    # ---------- drawing ----------
    POND_EXTRA = (("#fff3e8", "#ffffff", "#ffd2b0", "#ff7a2a", "#7a3a1c"),     # koi
                  ("#ffa53a", "#ffdca0", "#ff7a1f", "", "#8a3d0a"),
                  ("#ffe9a0", "#fffbe0", "#ffcf5a", "", "#80631b"),
                  ("#fff0f0", "#ffffff", "#ffb0b8", "#e8434f", "#7a2a34"))
    OCEAN_EXTRA = (("#3fd0b4", "#c9fff0", "#1fa68e", "", "#124c42"),
                   ("#ff7f6b", "#ffd1b8", "#ef4f66", "", "#6c2437"),
                   ("#a68bf5", "#e3d9ff", "#7d62d6", "", "#3d2f70"),
                   ("#ffd23f", "#fff2a3", "#f09a2c", "", "#66501a"),
                   ("#4aa8ff", "#cfeaff", "#2a6fd8", "", "#143e7a"),
                   ("#ff9ad2", "#ffe0f0", "#ff63b4", "", "#7a2a5e"))

    def fish_pal(self, k):
        g = globals()
        if k >= 2:
            table = self.OCEAN_EXTRA if self.is_ocean() else self.POND_EXTRA
            return dict(zip(("body", "belly", "fin", "spot", "out"), table[(k - 2) % len(table)]))
        pre = "FS_" if k == 0 else "FB_"
        return {"body": g[pre + "BODY"], "belly": g[pre + "BELLY"], "fin": g[pre + "FIN"],
                "spot": g[pre + "SPOT"], "out": g[pre + "OUT"]}

    def draw_fish(self, f):
        S = self.S * self.FISH_K
        face = f["face"]
        fl = 1 if face >= 0 else -1
        sx = max(0.16, abs(face))
        ang = math.radians(-(f["pitch"] + f["spin"]) * fl)
        ca, sa = math.cos(ang), math.sin(ang)
        matrix = (S * ca * sx * fl, -S * sa, S * sa * sx * fl, S * ca, f["x"], f["y"])
        eyes = "closed" if f["mode"] == "sleep" else ("wide" if f["wide"] > 0 else "open")
        mouth = 1 if (f["mouth"] > 0.0 or f["mode"] == "air") else 0
        variants = VARIANTS["Fish"]
        variant = variants[(variants.index(self.settings["variants"]["Fish"]) + f["k"]) % len(variants)]
        key = ("Fish", variant, "swim", int(f["phase"] / (2 * math.pi) % 1.0 * 8) % 8, 8, eyes,
               mouth, round(S, 2))
        img, origin, _head = self.frames.get(key)
        shown, left, top = sprites.transform(img, origin, matrix, S)
        # the desktop shows through a colour key, so edges must be fully on or off
        shown = shown.copy()
        shown.putalpha(shown.getchannel("A").point(lambda a: 255 if a > 110 else 0))
        photo = ImageTk.PhotoImage(shown, master=self.root)
        self.fish_photos.append(photo)
        del self.fish_photos[:-28]
        self.canvas.create_image(left, top, image=photo, anchor="nw")

    def draw_tank(self):
        c = self.canvas
        c.delete("all")
        if not self.fish_ready:
            self.fish_init()
        S = self.S
        ocean = self.is_ocean()
        left, right, top, bot = self.tank_geom()
        self.head_c = (self.x, top + 4 * S)
        n = self.wave_n
        dx = (right - left) / (n - 1)
        surf = []
        t = self.t
        for i in range(n):
            x = left + i * dx
            amb = (math.sin(t * 1.7 + x * 0.025) * 1.3 + math.sin(t * 1.1 - x * 0.011)) * S
            surf.append((x, top + self.wave_h[i] + amb))
        flat_s = [v for p in surf for v in p]

        body = (self.ocean_back if ocean else self.pond_back)(c, left, right, top, bot, flat_s, surf)

        # --- fish under the surface ---
        air = []
        for f in self.fish:
            if f["y"] < self.surface_y(f["x"]) - 1 * S:
                air.append(f)
            else:
                self.draw_fish(f)
        for fl in self.food:                                  # sunken food
            if fl["st"] in ("sink", "rest"):
                self.draw_flake(fl)
        (self.ocean_front if ocean else self.pond_front)(c, left, right, top, bot, flat_s, surf, body)

        # --- fish in the air ---
        for f in air:
            self.draw_fish(f)
        for fl in self.food:
            if fl["st"] in ("air", "float"):
                self.draw_flake(fl)
        # --- ripples, bubbles, drops, hearts ---
        cols = (("#ffffff", "#c9f0ff", "#8fd8f7") if ocean else
                ("#ffffff", "#b6ebf7", "#81d5e9"))
        for rp in self.ripples:
            u = rp["age"] / rp["life"]
            rx = (6 + 62 * u) * S * (0.7 + 0.5 * rp["s"])
            rx = min(rx, max(6 * S, min(rp["x"] - left, right - rp["x"]) - 2))
            ry = rx * 0.16
            sy_ = self.surface_y(rp["x"]) + 1 * S
            col = cols[0] if u < 0.4 else (cols[1] if u < 0.75 else cols[2])
            c.create_oval(rp["x"] - rx, sy_ - ry, rp["x"] + rx, sy_ + ry, outline=col,
                          width=max(1, int((2.0 - u) * 1.4)))
        for b in self.bubbles:
            rr = b["r"]
            if b["y"] - rr <= self.surface_y(b["x"]):
                continue
            c.create_oval(b["x"] - rr, b["y"] - rr, b["x"] + rr, b["y"] + rr, outline="#e8fbff",
                          width=max(1, int(self.ow * 0.8)), fill="#bfeaff", stipple="gray25")
            c.create_oval(b["x"] - rr * 0.45, b["y"] - rr * 0.5, b["x"] - rr * 0.1,
                          b["y"] - rr * 0.15, fill="#ffffff", outline="")
        for d in self.drops:
            rr = d["r"]
            c.create_oval(d["x"] - rr, d["y"] - rr * 1.2, d["x"] + rr, d["y"] + rr * 1.2,
                          fill="#d6f6ff", outline="#5fb9e6", width=1)
        if self.state == "sit" and any(f["mode"] == "sleep" for f in self.fish):
            for i in range(3):
                ph = (self.t * 0.45 + i / 3.0) % 1.0
                zx = self.x + (i - 1) * 20 * S + ph * 14 * S
                c.create_text(zx, bot - (30 + ph * 54) * S, text="z", fill="#e8f6ff",
                              font=("Segoe UI", max(8, int((7 + ph * 8) * S * 0.8)), "bold"))
        self.draw_hearts()
        text, comic = self.current_message()
        if text:
            self.draw_bubble(text)

    # ---------- the glass POND aquarium ----------
    def pond_back(self, c, left, right, top, bot, flat_s, surf):
        S, t, ow = self.S, self.t, max(1, self.ow - 1)
        r = 7 * S
        bottom = [right, bot - r, right - r * 0.5, bot - r * 0.2, right - r, bot,
                  left + r, bot, left + r * 0.5, bot - r * 0.2, left, bot - r]
        body = flat_s + bottom
        mid = top + (bot - top) * 0.48
        c.create_polygon(body, fill="#75d3e8", stipple="gray25", outline="")
        c.create_polygon([left, mid, right, mid] + bottom, fill="#318eb0", stipple="gray25", outline="")
        for k in range(3):
            x0 = left + (right - left) * (0.2 + 0.3 * k) + math.sin(t * 0.35 + k * 2.0) * 14 * S
            c.create_polygon(x0 - 12 * S, top + 4 * S, x0 + 10 * S, top + 4 * S,
                             x0 + 37 * S, bot - 10 * S, x0 + 20 * S, bot - 10 * S,
                             fill="#ffffff", stipple="gray25", outline="")
        sand = 9 * S
        c.create_polygon(left + 4 * S, bot - sand, right - 4 * S, bot - sand,
                         right - 4 * S, bot, left + 4 * S, bot,
                         fill="#d9c58c", outline="#927d55", width=ow)
        gravel = ("#f0dba7", "#bca77a", "#e8d4a3", "#9d987d", "#d7b78b")
        width = right - left
        for k in range(24):
            px = left + width * (0.025 + 0.95 * ((k * 0.37) % 1.0))
            pr = (1.0 + (k % 4) * 0.55) * S
            py = bot - sand * (0.18 + (k % 3) * 0.18)
            c.create_oval(px - pr, py - pr * 0.7, px + pr, py + pr * 0.7,
                          fill=gravel[k % len(gravel)], outline="")
        for k, fx in enumerate((0.12, 0.22, 0.76, 0.88)):
            bx = left + width * fx
            height = (25 + (k % 2) * 12) * S
            for j in (-1, 0, 1):
                sway = math.sin(t * 1.4 + k + j) * 2.5 * S
                c.create_line(bx, bot - sand, bx + j * 3 * S + sway, bot - sand - height,
                              width=2.4 * S, fill=("#45ad72", "#318e62", "#69c77e")[(k + j) % 3],
                              capstyle=tk.ROUND, smooth=True)
        return body

    def pond_front(self, c, left, right, top, bot, flat_s, surf, body):
        S, ow = self.S, max(1, self.ow - 1)
        bottom = bot - 7 * S
        # A lightly tinted glass face leaves fish and plants visible behind it.
        c.create_polygon(body, fill="#d9f7ff", stipple="gray25", outline="")
        c.create_line(flat_s, fill="#eaffff", width=max(2, int(2.2 * S)), smooth=True,
                      capstyle=tk.ROUND)
        c.create_line(left + 5 * S, top + 3 * S, left + 5 * S, bottom,
                      fill="#d8fbff", stipple="gray50", width=max(2, int(2.8 * S)))
        c.create_line(right - 5 * S, top + 3 * S, right - 5 * S, bottom,
                      fill="#78cce3", stipple="gray50", width=max(1, int(1.5 * S)))
        c.create_line(left + 5 * S, bottom, left + 9 * S, bot - 3 * S,
                      right - 9 * S, bot - 3 * S, right - 5 * S, bottom,
                      fill="#8bd4e5", width=max(1, ow), smooth=True)
        c.create_line(left - 1 * S, top - 3 * S, right + 1 * S, top - 3 * S,
                      fill="#467f98", width=max(2, int(4 * S)), capstyle=tk.ROUND)
        c.create_line(left + 2 * S, top - 5 * S, right - 2 * S, top - 5 * S,
                      fill="#c8f4ff", width=max(2, int(2 * S)), capstyle=tk.ROUND)
        c.create_line(left + 8 * S, top + 2 * S, right - 8 * S, top + 2 * S,
                      fill="#73bbd1", width=max(1, ow))

    # ---------- the open OCEAN ----------
    def ocean_back(self, c, left, right, top, bot, flat_s, surf):
        S, t = self.S, self.t
        H = bot - top
        w = right - left
        body = flat_s + [right, bot, left, bot]
        y1, y2 = top + H * 0.28, top + H * 0.6
        c.create_polygon(body, fill="#4fc0f2", stipple="gray25", outline="")
        c.create_polygon(left, y1, right, y1, right, bot, left, bot, fill="#1c6fd6",
                         stipple="gray25", outline="")
        c.create_polygon(left, y2, right, y2, right, bot, left, bot, fill="#0a2a80",
                         stipple="gray50", outline="")
        for k in range(7):                                    # god rays from the sun
            x0 = left + w * (k + 0.5) / 7 + math.sin(t * 0.25 + k * 1.7) * 36 * S
            x1 = x0 + 90 * S
            c.create_polygon(max(left, x0), top + 4 * S, min(right, x0 + 30 * S), top + 4 * S,
                             min(right, x1 + 40 * S), bot - 8 * S, max(left, x1), bot - 8 * S,
                             fill="#ffffff", stipple="gray12", outline="")
        # sandy sea floor
        steps = 56
        sand = []
        for i in range(steps + 1):
            x = left + w * i / steps
            y = bot - (7 + 2.6 * math.sin(i * 0.55) + 1.6 * math.sin(i * 1.37 + 1)) * S
            sand += [x, y]
        c.create_polygon(sand + [right, bot, left, bot], fill="#efd9a2", outline="#b8935a", width=1)
        for i in range(2, steps, 4):
            x, y = sand[2 * i], sand[2 * i + 1]
            c.create_line(x - 7 * S, y + 3.2 * S, x + 7 * S, y + 3.6 * S, fill="#d4b676",
                          width=max(1, int(1.4 * S)), capstyle=tk.ROUND)
        gy = bot - 8.5 * S
        count = max(5, int(w / (125 * S)))
        coral_cols = (("#ff7aa8", "#a82a5a"), ("#ff9a52", "#9a4a14"), ("#b58cff", "#5a3a9a"),
                      ("#ff6a5a", "#8a2a1f"))
        for i in range(count):
            rnd = random.Random(i * 31 + 7)
            x = left + w * (i + 0.5) / count + rnd.uniform(-0.3, 0.3) * w / count
            kind = i % 4
            col, dark = coral_cols[rnd.randrange(4)]
            if kind == 0:                                     # branching coral
                h = rnd.uniform(34, 52) * S
                lw = 4.6 * S
                segs = [[(x, gy), (x + S, gy - h * 0.5)], [(x + S, gy - h * 0.5), (x - 11 * S, gy - h * 0.82)],
                        [(x + S, gy - h * 0.5), (x + 12 * S, gy - h * 0.78)],
                        [(x + S, gy - h * 0.5), (x + 2 * S, gy - h)]]
                for pts in segs:
                    c.create_line(pts, width=lw + 2 * self.ow, fill=dark, capstyle=tk.ROUND)
                for pts in segs:
                    c.create_line(pts, width=lw, fill=col, capstyle=tk.ROUND)
                for pts in segs[1:]:
                    ex, ey = pts[1]
                    c.create_oval(ex - 2 * S, ey - 2 * S, ex + 2 * S, ey + 2 * S, fill="#fff3d6",
                                  outline="")
            elif kind == 1:                                   # kelp
                h = min(rnd.uniform(70, 105) * S, max(0.0, gy - (top + 10 * S)))
                for off in (-5, 5):
                    pts = []
                    for j in range(7):
                        pts += [x + off * S + math.sin(t * 1.15 + j * 0.7 + i + off) * (1 + j * 1.7) * S,
                                gy - h * (0.85 if off < 0 else 1.0) * j / 6]
                    c.create_line(pts, width=5.4 * S + 2 * self.ow, fill="#1c6a3a", smooth=True,
                                  capstyle=tk.ROUND)
                    c.create_line(pts, width=5.4 * S, fill="#3fbf6e" if off > 0 else "#2f9a56",
                                  smooth=True, capstyle=tk.ROUND)
            elif kind == 2:                                   # dome (brain) coral
                rx, ry = rnd.uniform(15, 22) * S, rnd.uniform(11, 16) * S
                pts = []
                for a in range(180, 361, 15):
                    ar = math.radians(a)
                    pts += [x + math.cos(ar) * rx, gy + 3 * S + math.sin(ar) * ry]
                c.create_polygon(pts, fill=col, outline=dark, width=max(1, self.ow))
                for q in (-0.5, 0.0, 0.5):
                    c.create_line(x + q * rx - 3 * S, gy - ry * 0.2, x + q * rx, gy - ry * 0.7,
                                  x + q * rx + 3 * S, gy - ry * 0.3, fill=dark, smooth=True,
                                  width=max(1, int(1.6 * S)))
            else:                                             # starfish on a rock
                rr = 9 * S
                c.create_oval(x - rr * 1.5, gy - rr * 0.6, x + rr * 1.5, gy + 3 * S, fill="#7d8aa8",
                              outline="#3f4a66", width=max(1, self.ow))
                sx_, sy_ = x + 3 * S, gy - rr * 0.55
                st = []
                for a in range(10):
                    rad = (6.2 if a % 2 == 0 else 2.7) * S
                    ar = math.radians(a * 36 - 90)
                    st += [sx_ + math.cos(ar) * rad, sy_ + math.sin(ar) * rad]
                c.create_polygon(st, fill="#ff9a52", outline="#a8501f", width=max(1, self.ow - 1))
        # the crab strolls back and forth along the sand
        ph = t * 0.05 + 0.5
        cxp = left + w * (0.5 + 0.4 * math.sin(ph))
        walk = abs(math.cos(ph))
        face = 1 if math.cos(ph) >= 0 else -1
        self.draw_crab(c, cxp, gy - 3 * S, face, walk)
        return body

    def draw_crab(self, c, x, y, face, walk):
        S, t = self.S, self.t
        step = math.sin(t * 11) * walk
        for side in (-1, 1):                                   # legs
            for j in range(3):
                bx = x + side * (3 + j * 3.2) * S
                kx = bx + side * 6 * S
                ky = y + (2 + 2.5 * math.sin(t * 11 + j * 1.9 + side) * walk) * S
                c.create_line(bx, y + 2 * S, kx, y + 5 * S - 3 * S * (j == 1), kx + side * 2 * S,
                              ky + 3 * S, width=1.8 * S + 2, fill="#8a2a1c", capstyle=tk.ROUND)
                c.create_line(bx, y + 2 * S, kx, y + 5 * S - 3 * S * (j == 1), kx + side * 2 * S,
                              ky + 3 * S, width=1.8 * S, fill="#ff6a4d", capstyle=tk.ROUND)
        for side in (-1, 1):                                   # claws
            lift = (0.5 + 0.5 * math.sin(t * 3.0 + side)) * 5 * S
            ax, ay = x + side * 13 * S, y - 4 * S - lift
            c.create_line(x + side * 7 * S, y - S, ax, ay, width=2.4 * S + 2, fill="#8a2a1c",
                          capstyle=tk.ROUND)
            c.create_line(x + side * 7 * S, y - S, ax, ay, width=2.4 * S, fill="#ff6a4d",
                          capstyle=tk.ROUND)
            c.create_oval(ax - 4.6 * S, ay - 4 * S, ax + 4.6 * S, ay + 3.6 * S, fill="#ff6a4d",
                          outline="#8a2a1c", width=max(1, self.ow))
            c.create_polygon(ax, ay - 4 * S, ax + side * 3 * S, ay - 6.5 * S, ax + side * 5 * S, ay - 3 * S,
                             ax, ay - 1 * S, fill="#ff6a4d", outline="#8a2a1c", width=max(1, self.ow - 1))
        c.create_oval(x - 10 * S, y - 6 * S, x + 10 * S, y + 5 * S + step * 0.4, fill="#ff6a4d",
                      outline="#8a2a1c", width=max(1, self.ow))
        c.create_oval(x - 6 * S, y - 4.8 * S, x + 2 * S, y - 1 * S, fill="#ff9a86", outline="")
        for side in (-1, 1):                                   # eyes on stalks
            ex = x + side * 3.6 * S
            c.create_line(ex, y - 5 * S, ex, y - 9 * S, width=1.4 * S, fill="#8a2a1c")
            c.create_oval(ex - 2.6 * S, y - 12.2 * S, ex + 2.6 * S, y - 7 * S, fill="white",
                          outline="#8a2a1c", width=1)
            c.create_oval(ex - 0.9 * S + face * S, y - 10.6 * S, ex + 1.1 * S + face * S, y - 8.6 * S,
                          fill="#1f1620", outline="")

    def ocean_front(self, c, left, right, top, bot, flat_s, surf, body):
        S, t = self.S, self.t
        w = right - left
        n = len(surf)
        c.create_polygon(body, fill="#bfeaff", stipple="gray12", outline="")
        for k, (off, col) in enumerate(((12, "#a6e4ff"), (30, "#7fc8f2"))):    # rolling swells
            pts = []
            for i in range(0, 41):
                x = left + w * i / 40
                pts += [x, top + off * S + math.sin(x * 0.018 + t * (1.3 - 0.4 * k) + k * 2) * 4 * S]
            c.create_line(pts, fill=col, width=max(1, int(2.0 * S)), smooth=True, stipple="gray50")
        c.create_line(flat_s, fill="#f4ffff", width=max(2, int(3.0 * S)), smooth=True,
                      capstyle=tk.ROUND)
        c.create_line([v for (x, y) in surf for v in (x, y + 3.6 * S)], fill="#9fdcff",
                      width=max(1, int(1.6 * S)), smooth=True, stipple="gray50")
        for k in range(max(6, int(w / (110 * S)))):            # whitecaps rolling along
            fx = ((k * 0.137 + t * 0.012 * (1 + (k % 3) * 0.3)) % 1.0)
            idx = int(fx * (n - 1))
            x, y = surf[idx]
            c.create_oval(x - 7 * S, y - 3 * S, x + 7 * S, y + 2 * S, fill="#f4ffff", outline="")
            c.create_oval(x - 3.5 * S, y - 5 * S, x + 3.5 * S, y - 0.5 * S, fill="#ffffff", outline="")
        for i in range(0, n, 3):                               # foam on the high crests
            x, y = surf[i]
            lift = top - y
            if lift > 1.0 * S:
                rr = min(5.5 * S, 1.8 * S + lift * 0.6)
                c.create_oval(x - rr, y - rr * 0.6, x + rr, y + rr * 0.5, fill="#ffffff", outline="")
        for k, g in enumerate(self.glints):
            gx = left + ((g + t * 0.03 * (1 + k * 0.2)) % 1.0) * w
            gy = self.surface_y(gx)
            c.create_line(gx - 8 * S, gy - 1.5 * S, gx + 8 * S, gy - 1.5 * S, fill="#ffffff",
                          width=max(1, int(1.8 * S)), capstyle=tk.ROUND)

    def draw_flake(self, fl):
        S = self.S
        r = 2.4 * S
        self.canvas.create_oval(fl["x"] - r, fl["y"] - r * 0.7, fl["x"] + r, fl["y"] + r * 0.7,
                                fill=fl["col"], outline="#a8501f", width=1)


# =========================================================
#   Control Center (the settings window)
# =========================================================
UI_BG = "#080c17"
UI_PANEL = "#0f1627"
UI_PANEL2 = "#17223a"
UI_PANEL3 = "#1e2c4a"
UI_LINE = "#243252"
UI_TEXT = "#e8f1ff"
UI_MUTED = "#8ea3c7"
UI_ACCENT = "#2de2ff"
UI_ACCENT2 = "#a47bff"
UI_OK = "#3dffa8"
UI_WARN = "#ffb84d"
UI_BAD = "#ff5d7d"
FONT = "Segoe UI"
SYMBOL = "Segoe UI Symbol"

UI_THEMES = {
    "Neon": {
        "UI_BG": "#04070f", "UI_PANEL": "#091120", "UI_PANEL2": "#0e1b30",
        "UI_PANEL3": "#132742", "UI_LINE": "#17496b", "UI_TEXT": "#e4f6ff",
        "UI_MUTED": "#7d9cbe", "UI_ACCENT": "#19e3ff", "UI_ACCENT2": "#ff7ac8",
        "UI_OK": "#2dffb3", "UI_WARN": "#ffc04d", "UI_BAD": "#ff4f7e",
    },
    "Dark": {
        "UI_BG": "#080c17", "UI_PANEL": "#0f1627", "UI_PANEL2": "#17223a",
        "UI_PANEL3": "#1e2c4a", "UI_LINE": "#243252", "UI_TEXT": "#e8f1ff",
        "UI_MUTED": "#8ea3c7", "UI_ACCENT": "#2de2ff", "UI_ACCENT2": "#a47bff",
        "UI_OK": "#3dffa8", "UI_WARN": "#ffb84d", "UI_BAD": "#ff5d7d",
    },
    "Light": {
        "UI_BG": "#f1f5fb", "UI_PANEL": "#ffffff", "UI_PANEL2": "#e8eef7",
        "UI_PANEL3": "#dce5f1", "UI_LINE": "#c6d1e0", "UI_TEXT": "#172033",
        "UI_MUTED": "#59677d", "UI_ACCENT": "#087ea4", "UI_ACCENT2": "#7050b5",
        "UI_OK": "#17834f", "UI_WARN": "#9a5a00", "UI_BAD": "#c23753",
    },
}


def apply_ui_theme(theme):
    """Set the palette used by settings-window widgets and custom controls."""
    palette = UI_THEMES.get(theme)
    if palette is None:
        raise ValueError(f"Unsupported settings theme: {theme}")
    globals().update(palette)


UI_FPS_NOW = 60


def set_ui_fps(mode):
    global UI_FPS_NOW
    UI_FPS_NOW = FPS.get(mode, 60)


def ui_next_frame(previous_due):
    """Return a Tk delay and the next deadline without accumulating callback drift."""
    now = time.perf_counter()
    period = 1.0 / UI_FPS_NOW
    if previous_due <= 0.0:
        due = now + period
    else:
        due = previous_due + period
        if due <= now:
            missed = math.floor((now - due) / period) + 1
            due += missed * period
    return max(1, int(math.ceil((due - now) * 1000.0))), due


def mix(c1, c2, f):
    f = max(0.0, min(1.0, f))
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(int(a[i] + (b[i] - a[i]) * f) for i in range(3))


HEAD_FONT = "Bahnschrift"


def chamfer(c, x1, y1, x2, y2, cut, **kw):
    """A soft-cornered panel."""
    return rrect(c, x1, y1, x2, y2, min(cut * 1.5, (x2 - x1) / 2, (y2 - y1) / 2), **kw)


def rrect(c, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
           x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return c.create_polygon(pts, smooth=True, **kw)


_PHOTOS = {}


def logo_image(master, pet, variant, size):
    key = (str(master.winfo_toplevel()), pet, variant, size)
    if key not in _PHOTOS:
        data = LOGOS.get((pet, variant, size))
        _PHOTOS[key] = tk.PhotoImage(master=master, data=data) if data else None
    return _PHOTOS[key]


def draw_badge(c, pet, variant, cx, cy, r):
    """The pet's logo, used on the picker cards."""
    img = logo_image(c, pet, variant, 80 if r > 20 else 40)
    if img is not None:
        c.create_image(cx, cy, image=img)


class Toggle(tk.Canvas):
    """An ON/OFF switch that slides."""

    def __init__(self, parent, value, command, bg=None):
        bg = UI_PANEL if bg is None else bg
        super().__init__(parent, width=66, height=30, bg=bg, highlightthickness=0,
                         cursor="hand2")
        self.value = bool(value)
        self.pos = 1.0 if self.value else 0.0
        self.command = command
        self._job = None
        self._anim_start = 0.0
        self._anim_from = self.pos
        self._anim_to = self.pos
        self._next_frame_at = 0.0
        self.bind("<Button-1>", self._click)
        self._draw()

    def _draw(self):
        self.delete("all")
        track = mix(UI_PANEL3, UI_ACCENT, self.pos)
        chamfer(self, 2, 3, 64, 27, 7, fill=mix(UI_PANEL3, UI_ACCENT, self.pos * 0.45),
                outline=mix(UI_LINE, UI_ACCENT, self.pos))
        x = 16 + 34 * self.pos
        self.create_text(46 if self.pos < 0.5 else 20, 15, text="OFF" if self.pos < 0.5 else "ON",
                         font=(FONT, 8, "bold"), fill=UI_TEXT if self.pos < 0.5 else "#ffffff")
        self.create_oval(x - 10, 5, x + 10, 25,
                         fill="#ffffff" if self.pos > 0.5 else UI_MUTED, outline="")
        if self.pos > 0.5:
            self.create_text(x, 15, text="\u2665", font=(SYMBOL, 9), fill=UI_ACCENT2)

    def _anim(self):
        target = self._anim_to
        progress = min(1.0, (time.perf_counter() - self._anim_start) / 0.16)
        eased = 1.0 - (1.0 - progress) ** 3
        self.pos = self._anim_from + (target - self._anim_from) * eased
        self._draw()
        if progress < 1.0:
            delay, self._next_frame_at = ui_next_frame(self._next_frame_at)
            self._job = self.after(delay, self._anim)
        else:
            self.pos = target
            self._job = None

    def set(self, value):
        value = bool(value)
        target = 1.0 if value else 0.0
        if value == self.value and (self._job is not None or self.pos == target):
            return
        self.value = value
        self._start_animation()

    def _click(self, _e):
        self.value = not self.value
        self._start_animation()
        self.command(self.value)

    def _start_animation(self):
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except (tk.TclError, ValueError):
                pass
            self._job = None
        self._anim_from = self.pos
        self._anim_to = 1.0 if self.value else 0.0
        if self._anim_from == self._anim_to:
            self.pos = self._anim_to
            self._draw()
            return
        self._anim_start = time.perf_counter()
        self._next_frame_at = self._anim_start
        delay, self._next_frame_at = ui_next_frame(self._next_frame_at)
        self._job = self.after(delay, self._anim)


class Slider(tk.Canvas):
    def __init__(self, parent, lo, hi, value, command, fmt="{:.1f}", width=330,
                 step=0.05, bg=None):
        bg = UI_PANEL if bg is None else bg
        super().__init__(parent, width=width, height=34, bg=bg, highlightthickness=0,
                         cursor="hand2")
        self.lo, self.hi, self.command = lo, hi, command
        self.fmt, self.step, self.w, self.value = fmt, step, width, value
        self.hover = False
        self.bind("<Button-1>", self._drag)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<Enter>", lambda _e: self._hover(True))
        self.bind("<Leave>", lambda _e: self._hover(False))
        self._draw()

    def _hover(self, on):
        self.hover = on
        self._draw()

    def _span(self):
        return self.w - 86

    def _drag(self, e):
        frac = max(0.0, min(1.0, (e.x - 14) / self._span()))
        v = self.lo + frac * (self.hi - self.lo)
        v = round(v / self.step) * self.step
        v = max(self.lo, min(self.hi, v))
        if abs(v - self.value) > 1e-9:
            self.value = v
            self._draw()
            self.command(v)

    def set(self, value):
        self.value = value
        self._draw()

    def _draw(self):
        self.delete("all")
        span = self._span()
        frac = (self.value - self.lo) / (self.hi - self.lo)
        x = 14 + frac * span
        rrect(self, 12, 12, 14 + span + 2, 21, 4, fill=UI_PANEL3, outline="")
        if frac > 0.01:
            rrect(self, 12, 12, max(20, x), 21, 4, fill=UI_ACCENT, outline="")
        r = 11 if self.hover else 9.5
        self.create_oval(x - r - 3, 17 - r - 3, x + r + 3, 17 + r + 3,
                         fill=mix(UI_PANEL, UI_ACCENT, 0.25 if self.hover else 0.1), outline="")
        self.create_oval(x - r, 17 - r, x + r, 17 + r, fill="#ffffff", outline=UI_ACCENT, width=2)
        rrect(self, self.w - 70, 6, self.w - 2, 28, 10, fill=UI_PANEL2, outline="")
        self.create_text(self.w - 36, 17, text=self.fmt.format(self.value), fill=UI_TEXT,
                         font=(FONT, 10, "bold"))


class Stepper(tk.Frame):
    """A number with round - and + buttons."""

    def __init__(self, parent, lo, hi, value, command, step=1, suffix="", bg=None):
        bg = UI_PANEL if bg is None else bg
        super().__init__(parent, bg=bg)
        self.lo, self.hi, self.step, self.suffix = lo, hi, step, suffix
        self.value, self.command, self._job = value, command, None
        self._button("−", -step)
        self.label = tk.Label(self, text="", width=9, font=(FONT, 11, "bold"),
                              fg=UI_TEXT, bg=UI_PANEL2)
        self.label.pack(side="left", padx=2)
        self._button("+", step)
        self._show()

    def _button(self, text, delta):
        b = tk.Label(self, text=text, width=3, font=(FONT, 12, "bold"), bg=UI_PANEL3,
                     fg=UI_ACCENT, cursor="hand2")
        b.pack(side="left")
        b.bind("<ButtonPress-1>", lambda _e: self._start(delta))
        b.bind("<ButtonRelease-1>", lambda _e: self._stop())
        b.bind("<Enter>", lambda _e: b.config(bg=mix(UI_PANEL3, UI_ACCENT, 0.25)))
        b.bind("<Leave>", lambda _e: b.config(bg=UI_PANEL3))

    def _show(self):
        self.label.config(text=f"{self.value}{self.suffix}")

    def _bump(self, delta):
        v = max(self.lo, min(self.hi, self.value + delta))
        if v != self.value:
            self.value = v
            self._show()
            self.command(v)

    def _start(self, delta):
        self._bump(delta)
        self._job = self.after(380, lambda: self._repeat(delta))

    def _repeat(self, delta):
        self._bump(delta)
        self._job = self.after(70, lambda: self._repeat(delta))

    def _stop(self):
        if self._job is not None:
            self.after_cancel(self._job)
            self._job = None

    def set(self, value):
        self.value = value
        self._show()


class RichSelect(tk.Canvas):
    """A modern drop-down: shows the choice, opens a card list with a short explanation each.

    The list is drawn inside the settings window itself (not a separate window), so it
    always opens, never hides behind something and slides open smoothly."""

    def __init__(self, parent, options, value, command, width=250, bg=None):
        bg = UI_PANEL if bg is None else bg
        super().__init__(parent, width=width, height=38, bg=bg, highlightthickness=0,
                         cursor="hand2")
        self.options = options          # list of (key, label, description)
        self.value, self.command, self.w = value, command, width
        self.popup = None
        self.closed_at = 0.0
        self.hover = False
        self._anim_job = None
        self._anim_started = 0.0
        self._next_frame_at = 0.0
        self.bind("<Button-1>", self._toggle)
        self.bind("<Enter>", lambda _e: self._hover(True))
        self.bind("<Leave>", lambda _e: self._hover(False))
        self._draw()

    def _hover(self, on):
        self.hover = on
        self._draw()

    def _label(self, key):
        for k, label, _d in self.options:
            if k == key:
                return label
        return str(key)

    def _draw(self):
        self.delete("all")
        rrect(self, 1, 1, self.w - 1, 37, 12, fill=UI_PANEL3 if self.hover else UI_PANEL2,
              outline=UI_ACCENT if (self.hover or self.popup) else UI_LINE)
        self.create_text(16, 19, text=self._label(self.value), anchor="w", fill=UI_TEXT,
                         font=(FONT, 10, "bold"))
        if self.popup is not None:        # arrow flips while the list is open
            tri = (self.w - 30, 22, self.w - 18, 22, self.w - 24, 14)
        else:
            tri = (self.w - 30, 15, self.w - 18, 15, self.w - 24, 23)
        self.create_polygon(*tri, fill=UI_ACCENT, outline="")

    def set(self, value):
        self.value = value
        self._draw()

    def _toggle(self, _e):
        if self.popup is not None:
            self._close()
        elif time.time() - self.closed_at > 0.15:
            self._open()

    def _open(self):
        top = self.winfo_toplevel()
        old = getattr(top, "_open_menu", None)
        if old is not None and old is not self:
            old._close()
        top.update_idletasks()
        pop = self.popup = tk.Frame(top, bg=UI_ACCENT, bd=0)
        inner = tk.Frame(pop, bg=UI_PANEL2)
        inner.place(x=1, y=1, width=self.w - 2)
        rows = []
        for key, label, desc in self.options:
            row = tk.Frame(inner, bg=UI_PANEL2, cursor="hand2")
            row.pack(fill="x")
            t1 = tk.Label(row, text=("\u2713  " if key == self.value else "     ") + label,
                          font=(FONT, 10, "bold"),
                          fg=UI_ACCENT if key == self.value else UI_TEXT, bg=UI_PANEL2,
                          anchor="w", padx=12, cursor="hand2")
            t1.pack(fill="x", pady=(8, 0))
            t2 = tk.Label(row, text=desc, font=(FONT, 8), fg=UI_MUTED, bg=UI_PANEL2,
                          anchor="w", padx=12, wraplength=self.w - 50, justify="left",
                          cursor="hand2")
            t2.pack(fill="x", pady=(0, 8), padx=(18, 0))
            rows.append((row, t1, t2))
            base = mix(UI_PANEL2, UI_ACCENT, 0.14) if key == self.value else UI_PANEL2
            for w_ in (row, t1, t2):
                w_.config(bg=base) if False else None
            for w_ in (row, t1, t2):
                w_.bind("<Button-1>", lambda _e, k=key: self._pick(k))
                w_.bind("<Enter>", lambda _e, r=row, a=t1, b=t2: [
                    x_.config(bg=UI_PANEL3) for x_ in (r, a, b)])
                w_.bind("<Leave>", lambda _e, r=row, a=t1, b=t2, bb=base: [
                    x_.config(bg=bb) for x_ in (r, a, b)])
            for w_ in (row, t1, t2):
                w_.config(bg=base)
        inner.update_idletasks()
        full = inner.winfo_reqheight() + 2
        # where to open: below the box, or above it when there is no room
        x = self.winfo_rootx() - top.winfo_rootx()
        y = self.winfo_rooty() - top.winfo_rooty() + 42
        room = top.winfo_height() - y - 8
        up = full > room and self.winfo_rooty() - top.winfo_rooty() > room
        if up:
            y = self.winfo_rooty() - top.winfo_rooty() - 4 - full
        y = max(4, y)
        self._geom = (x, y, full, up)
        pop.place(x=x, y=y if not up else y + full, width=self.w, height=1)
        pop.lift()
        top._open_menu = self
        self._anim_started = time.perf_counter()
        self._next_frame_at = self._anim_started
        self._anim()
        self._draw()

    def _anim(self):
        if self.popup is None:
            self._anim_job = None
            return
        x, y, full, up = self._geom
        p = min(1.0, (time.perf_counter() - self._anim_started) / 0.16)
        e = 1 - (1 - p) ** 3
        h = max(1, int(full * e))
        try:
            self.popup.place(x=x, y=(y + full - h) if up else y, width=self.w, height=h)
            self.popup.lift()
        except tk.TclError:
            self._anim_job = None
            return
        if p < 1.0:
            delay, self._next_frame_at = ui_next_frame(self._next_frame_at)
            self._anim_job = self.after(delay, self._anim)
        else:
            self._anim_job = None

    def contains(self, widget):
        pop = self.popup
        if pop is None:
            return False
        w = widget
        while w is not None:
            if w is pop or w is self:
                return True
            w = getattr(w, "master", None)
        return False

    def _pick(self, key):
        self.value = key
        self._close()
        self.command(key)

    def _close(self):
        if self._anim_job is not None:
            try:
                self.after_cancel(self._anim_job)
            except (tk.TclError, ValueError):
                pass
            self._anim_job = None
        if self.popup is not None:
            try:
                top = self.winfo_toplevel()
                if getattr(top, "_open_menu", None) is self:
                    top._open_menu = None
                self.popup.destroy()
            except tk.TclError:
                pass
            self.popup = None
            self.closed_at = time.time()
            try:
                self._draw()
            except tk.TclError:
                pass


class SwatchPicker(tk.Canvas):
    """Round two-tone colour dots with their names underneath."""

    def __init__(self, parent, pet, options, value, command, bg=None):
        bg = UI_PANEL if bg is None else bg
        self.cell = 78
        super().__init__(parent, width=self.cell * len(options), height=74, bg=bg,
                         highlightthickness=0, cursor="hand2")
        self.pet, self.options, self.value, self.command = pet, options, value, command
        self.bind("<Button-1>", self._click)
        self._draw()

    def _draw(self):
        self.delete("all")
        for i, name in enumerate(self.options):
            cx = self.cell * i + self.cell / 2
            a, b = swatch(self.pet, name)
            on = name == self.value
            if on:
                self.create_oval(cx - 25, 5, cx + 25, 55, outline=UI_ACCENT, width=3)
            self.create_arc(cx - 19, 11, cx + 19, 49, start=90, extent=180, fill=a, outline="",
                            style="pieslice")
            self.create_arc(cx - 19, 11, cx + 19, 49, start=270, extent=180, fill=b, outline="",
                            style="pieslice")
            self.create_oval(cx - 19, 11, cx + 19, 49, outline=mix(a, "#000000", 0.4), width=1)
            self.create_text(cx, 65, text=name, fill=UI_TEXT if on else UI_MUTED,
                             font=(FONT, 9, "bold" if on else "normal"))

    def _click(self, e):
        i = int(e.x // self.cell)
        if 0 <= i < len(self.options):
            self.value = self.options[i]
            self._draw()
            self.command(self.value)

    def set(self, value):
        self.value = value
        self._draw()


class PetCard(tk.Canvas):
    """A big clickable picture card for choosing a pet."""

    def __init__(self, parent, pet, variant, selected, command, bg=None):
        bg = UI_PANEL if bg is None else bg
        super().__init__(parent, width=112, height=132, bg=bg, highlightthickness=0,
                         cursor="hand2")
        self.pet, self.variant, self.selected, self.command = pet, variant, selected, command
        self.hover = False
        self.bind("<Button-1>", lambda _e: self.command(self.pet))
        self.bind("<Enter>", lambda _e: self._hover(True))
        self.bind("<Leave>", lambda _e: self._hover(False))
        self._draw()

    def _hover(self, on):
        self.hover = on
        self._draw()

    def _draw(self):
        self.delete("all")
        fill = mix(UI_PANEL2, UI_ACCENT, 0.16) if self.selected else (
            UI_PANEL3 if self.hover else UI_PANEL2)
        rrect(self, 3, 3, 109, 129, 16, fill=fill,
              outline=UI_ACCENT if self.selected else UI_LINE, width=2 if self.selected else 1)
        draw_badge(self, self.pet, self.variant, 56, 52, 31)
        self.create_text(56, 105, text=PET_LABEL[self.pet], fill=UI_TEXT,
                         font=(FONT, 11, "bold"))
        if self.selected:
            self.create_oval(86, 10, 102, 26, fill=UI_ACCENT, outline="")
            self.create_text(94, 18, text="✓", fill="#04121a", font=(FONT, 9, "bold"))
        else:
            self.create_text(56, 121, text="tap to pick", fill=UI_MUTED, font=(FONT, 7))

    def update_card(self, variant, selected):
        self.variant, self.selected = variant, selected
        self._draw()


class Gauge(tk.Canvas):
    def __init__(self, parent, width=430, bg=None):
        bg = UI_PANEL if bg is None else bg
        super().__init__(parent, width=width, height=26, bg=bg, highlightthickness=0)
        self.w = width

    def set(self, frac, text, invert=False):
        frac = max(0.0, min(1.0, frac))
        if invert:
            color = UI_OK if frac > 0.3 else (UI_WARN if frac > 0.15 else UI_BAD)
        else:
            color = UI_OK if frac < 0.7 else (UI_WARN if frac < 0.9 else UI_BAD)
        self.delete("all")
        rrect(self, 4, 8, self.w - 92, 19, 5, fill=UI_PANEL3, outline="")
        if frac > 0.01:
            rrect(self, 4, 8, 4 + (self.w - 96) * frac, 19, 5, fill=color, outline="")
        self.create_text(self.w - 4, 13, text=text, anchor="e", fill=UI_TEXT,
                         font=(FONT, 10, "bold"))


class Sparkline(tk.Canvas):
    def __init__(self, parent, width=430, height=50, bg=None):
        bg = UI_PANEL if bg is None else bg
        super().__init__(parent, width=width, height=height, bg=bg, highlightthickness=0)
        self.w, self.h = width, height

    def set(self, values):
        self.delete("all")
        rrect(self, 2, 2, self.w - 2, self.h - 2, 8, fill=UI_PANEL, outline=UI_LINE)
        n = len(values)
        pts = [(6 + (self.w - 12) * i / (n - 1), self.h - 6 - (self.h - 12) * v / 100.0)
               for i, v in enumerate(values)]
        poly = [6, self.h - 6] + [c for p in pts for c in p] + [self.w - 6, self.h - 6]
        self.create_polygon(poly, fill=mix(UI_PANEL, UI_ACCENT, 0.22), outline="")
        self.create_line([c for p in pts for c in p], fill=UI_ACCENT, width=2, smooth=True)


class TechButton(tk.Canvas):
    """A cut-corner button that lights up."""

    def __init__(self, parent, text, command, colors, width=None):
        self.text, self.colors = text.upper(), colors
        probe = tkfont.Font(family=HEAD_FONT, size=10)
        w = max(probe.measure(self.text) + 30, (width or 0) * 9)
        h = probe.metrics("linespace") + 18
        super().__init__(parent, width=w, height=h, bg=parent.cget("bg"),
                         highlightthickness=0, cursor="hand2")
        self.hover = False
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", lambda _e: self._hover(True))
        self.bind("<Leave>", lambda _e: self._hover(False))
        self.bind("<Button-1>", lambda _e: command())

    def _hover(self, on):
        self.hover = on
        self._draw()

    def _draw(self):
        self.delete("all")
        w, h = max(self.winfo_width(), 2), max(self.winfo_height(), 2)
        fill, text, _hot, edge = self.colors
        chamfer(self, 1, 1, w - 2, h - 2, 9, fill=self.colors[2] if self.hover else fill,
                outline=edge, width=2 if self.hover else 1)
        self.create_text(w // 2, h // 2, text=self.text, fill=text, font=(HEAD_FONT, 10))


def make_button(parent, text, command, kind="normal", width=None):
    def tone(color, strength):
        return mix(UI_PANEL, color, strength)

    light = UI_BG == "#f1f5fb"
    colors = {"normal": (UI_PANEL2, UI_TEXT, tone(UI_ACCENT, 0.22), UI_LINE),
              "accent": (UI_ACCENT, "#ffffff" if light else "#03131c",
                         mix(UI_ACCENT, UI_TEXT, 0.25), UI_ACCENT),
              "danger": (tone(UI_BAD, 0.12), UI_BAD, tone(UI_BAD, 0.3), tone(UI_BAD, 0.7)),
              "purple": (tone(UI_ACCENT2, 0.18), UI_TEXT, tone(UI_ACCENT2, 0.38),
                         tone(UI_ACCENT2, 0.8))}[kind]
    return TechButton(parent, text, command, colors, width)


def card(parent, title, icon="", sub=None):
    outer = tk.Canvas(parent, bg=UI_BG, highlightthickness=0, height=40)
    inner = tk.Frame(outer, bg=UI_PANEL)
    win = outer.create_window(6, 8, window=inner, anchor="nw")

    def paint(width, height):
        outer.delete("shape")
        rrect(outer, 1, 1, width - 2, height - 2, 24, fill=UI_PANEL, outline=UI_LINE,
              width=1, tags="shape")
        outer.create_line(28, 1, 130, 1, fill=UI_ACCENT, width=3, capstyle=tk.ROUND,
                          tags="shape")
        outer.create_line(width - 90, height - 2, width - 28, height - 2, fill=UI_ACCENT2,
                          width=3, capstyle=tk.ROUND, tags="shape")
        outer.tag_lower("shape")

    def widen(e):
        outer.itemconfigure(win, width=max(1, e.width - 12))
        paint(e.width, e.height)

    def grow(_e):
        height = inner.winfo_reqheight() + 16
        if int(outer.cget("height")) != height:
            outer.configure(height=height)

    outer.bind("<Configure>", widen)
    inner.bind("<Configure>", grow)
    if title:
        head = tk.Frame(inner, bg=UI_PANEL)
        head.pack(fill="x", padx=14, pady=(6, 0))
        paw = tk.Canvas(head, width=22, height=20, bg=UI_PANEL, highlightthickness=0)
        paw.pack(side="left", padx=(0, 8))
        paw.create_oval(6, 9, 17, 19, fill=UI_ACCENT2, outline="")
        for x, y in ((1, 6), (6, 1), (12, 1), (17, 6)):
            paw.create_oval(x, y, x + 5, y + 6, fill=UI_ACCENT2, outline="")
        tk.Label(head, text=title.upper(), font=(HEAD_FONT, 13), fg=UI_TEXT,
                 bg=UI_PANEL).pack(side="left")
        if sub:
            tk.Label(inner, text=sub, font=(FONT, 9), fg=UI_MUTED, bg=UI_PANEL, anchor="w",
                     wraplength=620, justify="left").pack(fill="x", padx=14, pady=(2, 0))
        tk.Frame(inner, bg=UI_LINE, height=1).pack(fill="x", padx=14, pady=(8, 2))
    body = tk.Frame(inner, bg=UI_PANEL)
    body.pack(fill="both", expand=True, padx=14, pady=(2, 6))
    return outer, body


def setting_row(parent, title, hint=None):
    row = tk.Frame(parent, bg=UI_PANEL)
    row.pack(fill="x", pady=7)
    left = tk.Frame(row, bg=UI_PANEL)
    left.pack(side="left", fill="x", expand=True)
    tk.Label(left, text=title, font=(FONT, 10, "bold"), fg=UI_TEXT, bg=UI_PANEL,
             anchor="w").pack(anchor="w")
    if hint:
        tk.Label(left, text=hint, font=(FONT, 9), fg=UI_MUTED, bg=UI_PANEL,
                 wraplength=330, justify="left", anchor="w").pack(anchor="w", pady=(1, 0))
    right = tk.Frame(row, bg=UI_PANEL)
    right.pack(side="right", padx=(12, 0))
    return right


class ScrollPage(tk.Frame):
    """A page that scrolls: mouse wheel (smooth), draggable scroll bar, click on the track."""

    BAR_W = 16
    ARW = 16

    def __init__(self, parent):
        super().__init__(parent, bg=UI_BG)
        self.canvas = tk.Canvas(self, bg=UI_BG, highlightthickness=0, bd=0)
        self.bar = tk.Canvas(self, bg=UI_BG, width=self.BAR_W, highlightthickness=0, bd=0)
        self.bar.pack(side="right", fill="y", padx=(6, 0))
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=UI_BG)
        self.win = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.offset = 0.0           # where the page really is (pixels)
        self.target = 0.0           # where it is gliding to
        self._scroll_velocity = 0.0
        self.anim = None
        self._last_scroll_time = 0.0
        self._next_frame_at = 0.0
        self.total = 1
        self.view = 1
        self.hover = False
        self.drag_dy = None
        self.body.bind("<Configure>", lambda _e: self._resize())
        self.canvas.bind("<Configure>", self._on_canvas)
        self.bar.bind("<Configure>", lambda _e: self._draw_bar())
        self.bar.bind("<Button-1>", self._bar_press)
        self.bar.bind("<B1-Motion>", self._bar_drag)
        self.bar.bind("<ButtonRelease-1>", self._bar_release)
        self._rep = None
        self.bar.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bar.bind("<Leave>", lambda _e: self._set_hover(False))

    # ----- sizes -----
    def _on_canvas(self, e):
        self.canvas.itemconfigure(self.win, width=e.width)
        self._resize()

    def _resize(self):
        try:
            self.total = max(1, self.body.winfo_reqheight())
            self.view = max(1, self.canvas.winfo_height())
        except tk.TclError:
            return
        self.canvas.configure(scrollregion=(0, 0, 1, max(self.total, self.view)))
        limit = self.max_offset()
        self.offset = min(limit, self.offset)
        self.target = min(limit, self.target)
        self._set(self.offset)

    def max_offset(self):
        return max(0.0, float(self.total - self.view))

    def _set(self, off):
        off = max(0.0, min(self.max_offset(), off))
        self.offset = off
        self.canvas.coords(self.win, 0, -off)
        self._draw_bar()

    # ----- scrolling -----
    def scroll_by(self, px):
        if self.max_offset() <= 0:
            return
        self.target = max(0.0, min(self.max_offset(), self.target + px))
        if self.anim is None:
            self._last_scroll_time = time.perf_counter()
            self._next_frame_at = self._last_scroll_time
            delay, self._next_frame_at = ui_next_frame(self._next_frame_at)
            self.anim = self.after(delay, self._step)

    def scroll_to(self, px, smooth=True):
        self._cancel_scroll_animation()
        self.target = max(0.0, min(self.max_offset(), px))
        self._scroll_velocity = 0.0
        self._set(self.target)

    def _cancel_scroll_animation(self):
        if self.anim is not None:
            try:
                self.after_cancel(self.anim)
            except (tk.TclError, ValueError):
                pass
            self.anim = None

    def _step(self):
        self.anim = None
        diff = self.target - self.offset
        if abs(diff) < 0.5 and abs(self._scroll_velocity) < 5.0:
            self._scroll_velocity = 0.0
            self._set(self.target)
            return
        now = time.perf_counter()
        elapsed = min(0.05, max(0.001, now - self._last_scroll_time))
        self._last_scroll_time = now
        omega = 24.0
        coupling = self._scroll_velocity + omega * diff
        decay = math.exp(-omega * elapsed)
        movement = (diff + coupling * elapsed) * decay
        self._scroll_velocity = (self._scroll_velocity - omega * coupling * elapsed) * decay
        next_offset = self.target - movement
        if next_offset <= 0.0 or next_offset >= self.max_offset():
            next_offset = max(0.0, min(self.max_offset(), next_offset))
            self._scroll_velocity = 0.0
        self._set(next_offset)
        delay, self._next_frame_at = ui_next_frame(self._next_frame_at)
        self.anim = self.after(delay, self._step)

    def reset(self):
        self._cancel_scroll_animation()
        self._scroll_velocity = 0.0
        self.target = self.offset = 0.0
        self._set(0.0)

    # ----- the bar (thumb, track and two little arrow buttons) -----
    def _thumb(self):
        h = max(1, self.bar.winfo_height())
        if self.max_offset() <= 0:
            return None
        track = max(10.0, h - 2.0 * self.ARW)
        th = min(track, max(34.0, track * self.view / self.total))
        top = self.ARW + (track - th) * (self.offset / self.max_offset())
        return top, top + th, h

    def _set_hover(self, on):
        self.hover = on
        self._draw_bar()

    def _draw_bar(self):
        bar = self.bar
        bar.delete("all")
        w, h = self.BAR_W, max(1, bar.winfo_height())
        rrect(bar, 2, 0, w - 1, h, 6, fill=UI_PANEL, outline=UI_LINE)
        t = self._thumb()
        live = t is not None
        if live:
            top, bot, _h = t
            col = UI_ACCENT if (self.hover or self.drag_dy is not None) else mix(UI_PANEL3, UI_ACCENT, 0.45)
            rrect(bar, 3, top + 1, w - 2, bot - 1, 5, fill=col, outline="")
        ac = UI_ACCENT if live else UI_LINE
        mid = w / 2.0 + 0.5
        bar.create_polygon(mid, 5, mid - 4, 11, mid + 4, 11, fill=ac, outline="")
        bar.create_polygon(mid, h - 5, mid - 4, h - 11, mid + 4, h - 11, fill=ac, outline="")

    def _bar_press(self, e):
        h = max(1, self.bar.winfo_height())
        if self.max_offset() <= 0:
            return
        if e.y < self.ARW:
            return self._hold(-1)
        if e.y > h - self.ARW:
            return self._hold(1)
        t = self._thumb()
        top, bot, _h = t
        if top <= e.y <= bot:
            self.drag_dy = e.y - top
        else:                                   # click on the track: jump a page
            self.scroll_by((self.view * 0.9) * (1 if e.y > bot else -1))
        self._draw_bar()

    def _hold(self, d):
        self.scroll_by(d * 90)
        self._rep = self.after(280, lambda: self._hold_repeat(d))

    def _hold_repeat(self, d):
        self.scroll_by(d * 50)
        self._rep = self.after(70, lambda: self._hold_repeat(d))

    def _bar_release(self, _e):
        self.drag_dy = None
        if self._rep is not None:
            try:
                self.after_cancel(self._rep)
            except (tk.TclError, ValueError):
                pass
            self._rep = None
        self._draw_bar()

    def _bar_drag(self, e):
        t = self._thumb()
        if t is None or self.drag_dy is None:
            return
        self._cancel_scroll_animation()
        self._scroll_velocity = 0.0
        top, bot, h = t
        span = max(1.0, h - 2.0 * self.ARW - (bot - top))
        frac = (e.y - self.drag_dy - self.ARW) / span
        self.target = max(0.0, min(self.max_offset(), frac * self.max_offset()))
        self._set(self.target)


FRIENDLY_STATE = {
    "look": "Looking around", "inspect": "Checking out your mouse", "crouch": "Crouching",
    "herolanding": "Hero landing", "backflip": "Doing a backflip", "spinjump": "Spin jump",
    "left_punch": "Training", "right_punch": "Training", "kick": "Training", "uppercut": "Training",
    "dodge": "Dodging", "combo_attack": "Training", "web_shoot": "Shooting a web",
    "web_trap": "Making a web", "dance": "Dancing", "stretch": "Stretching", "walk": "Walking", "sit": "Sitting", "sleep": "Sleeping", "eat": "Eating",
    "preen": "Cleaning feathers", "sing": "Singing", "flap": "Stretching wings",
    "fly": "Flying", "takeoff": "Taking off", "landing": "Landing", "chase": "Chasing a toy",
    "follow": "Following your mouse", "type": "Typing with you", "bark": "Barking",
    "dig": "Digging", "scratch": "Scratching", "roll": "Rolling over", "fetch": "Fetching",
    "edge": "Heading to the edge", "climb": "Climbing", "climbdown": "Climbing down",
    "swing": "Swinging on webs", "webhang": "Hanging on a web", "flip": "Doing a flip",
    "pose": "Striking a pose", "hop": "Jumping", "perch": "Sitting on a window",
    "carried": "Being carried", "fall": "Falling", "land": "Landing", "alert": "Needs a break",
    "hungry": "Hungry", "panic": "Panicking", "peck": "Pecking", "bat": "Playing",
}


class ControlCenter:
    PAGES = ("Home", "My Pet", "Play", "Reminders", "Sound", "Display", "Help")
    ICONS = {"Home": "⌂", "My Pet": "♥", "Play": "★", "Reminders": "⏰",
             "Sound": "♫", "Display": "▣", "Help": "?"}

    def __init__(self, pet, initial_page="Home"):
        self.pet = pet
        self.alive = True
        self.controls = {}
        self.twins = {}
        self._ui_timer_period_active = False
        self._ui_timer_period_api = None
        w = self.win = tk.Toplevel(pet.root)
        w.title("Pet Control Center")
        icon = logo_image(w, pet.pet, pet.settings["variants"][pet.pet], 80)
        if icon is not None:
            w.iconphoto(False, icon)
        w.configure(bg=UI_BG)
        w.attributes("-topmost", True)
        width, height = 1000, 740
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        width, height = min(width, sw - 40), min(height, sh - 80)
        w.geometry(f"{width}x{height}+{max(0, (sw - width) // 2)}+{max(0, (sh - height) // 2 - 20)}")
        w.minsize(900, 600)
        w.protocol("WM_DELETE_WINDOW", self.close)
        dark_titlebar(w, pet.settings["theme"] == "Dark")

        self.pages, self.navs = {}, {}
        self.build_shell()
        builders = {"Home": self.page_home, "My Pet": self.page_pet, "Play": self.page_play,
                    "Reminders": self.page_reminders, "Sound": self.page_sound,
                    "Display": self.page_display,
                    "Help": self.page_help}
        self.builders = builders
        self.built = set()
        for name in self.PAGES:
            self.pages[name] = ScrollPage(self.content)
        self.anim_id = None
        self.marker_anim_id = None
        self.wheel_bindings = []
        self.hot_bindings = []
        self._native_wheel_next_at = 0.0
        self.wheel_tag = f"ControlCenterWheel{id(self)}"
        self.current = None
        self.show(initial_page, animate=False)
        try:
            self.refresh()
        except Exception:
            pet.log_error()
        w.after(400, lambda: self._prebuild(iter(self.PAGES)))
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            binding_id = w.bind_class(self.wheel_tag, sequence, self._on_wheel)
            self.wheel_bindings.append((self.wheel_tag, sequence, binding_id))
            binding_id = w.bind_all(sequence, self._on_wheel, "+")
            self.wheel_bindings.append(("all", sequence, binding_id))
        self._install_wheel_tag(w)
        # Keep activity tracking global, but let wheel events use the earlier, scoped tag.
        for sequence in ("<B1-Motion>", "<ButtonPress>"):
            binding_id = w.bind_all(sequence, self._hot, "+")
            self.hot_bindings.append((sequence, binding_id))
        w.bind("<Button-1>", self._on_click_anywhere, "+")
        w.bind("<Escape>", lambda _e: self._close_menu())
        for key in ("<Up>", "<Down>", "<Prior>", "<Next>", "<Home>", "<End>"):
            w.bind(key, self._on_key)
        w.bind("<Enter>", lambda _e: self._take_focus(), "+")
        w.bind("<Button-1>", lambda _e: self._take_focus(), "+")
        w.after(120, self._take_focus)
        self._set_ui_timer_period(True)
        self._start_native_wheel_listener()

    # ---------- shell ----------
    def build_shell(self):
        header = tk.Frame(self.win, bg=UI_BG)
        header.pack(fill="x", padx=22, pady=(16, 8))
        self.header_logo = tk.Label(header, bg=UI_BG)
        self.header_logo.pack(side="left", padx=(0, 8))
        tk.Label(header, text="PET // CONTROL CENTER", font=(HEAD_FONT, 18),
                 fg=UI_TEXT, bg=UI_BG).pack(side="left")
        tk.Label(header, text="  \u2665 ONLINE", font=(HEAD_FONT, 9), fg=UI_ACCENT2,
                 bg=UI_BG).pack(side="left", pady=(5, 0))
        self.status = tk.Label(header, text="", font=(FONT, 10), fg=UI_MUTED, bg=UI_BG)
        self.status.pack(side="right")
        bar = tk.Frame(self.win, bg=UI_ACCENT, height=1)
        bar.pack(fill="x", padx=22)

        body = tk.Frame(self.win, bg=UI_BG)
        body.pack(fill="both", expand=True, padx=22, pady=14)
        side = tk.Frame(body, bg=UI_BG, width=186)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        for name in self.PAGES:
            row = tk.Frame(side, bg=UI_BG, cursor="hand2")
            row.pack(fill="x", pady=2)
            mark = tk.Frame(row, bg=UI_BG, width=4)
            mark.pack(side="left", fill="y")
            ico = tk.Label(row, text=self.ICONS[name], font=(SYMBOL, 12), fg=UI_MUTED,
                           bg=UI_BG, width=3, pady=9, cursor="hand2")
            ico.pack(side="left")
            lab = tk.Label(row, text=name.upper(), font=(HEAD_FONT, 11), fg=UI_MUTED, bg=UI_BG,
                           anchor="w", pady=9, cursor="hand2")
            lab.pack(side="left", fill="x", expand=True)
            for widget in (row, ico, lab):
                widget.bind("<Button-1>", lambda _e, n=name: self.show(n))
                widget.bind("<Enter>", lambda _e, n=name: self._nav_hover(n, True))
                widget.bind("<Leave>", lambda _e, n=name: self._nav_hover(n, False))
            self.navs[name] = (mark, ico, lab, row)
        tk.Frame(side, bg=UI_BG).pack(fill="both", expand=True)
        make_button(side, "Reset everything", self.confirm_reset).pack(fill="x", pady=(0, 6))
        make_button(side, "Quit pet", self.pet.quit, "danger").pack(fill="x")

        self.side = side
        self.marker = tk.Frame(side, bg=UI_ACCENT, width=4)
        self.content = tk.Frame(body, bg=UI_BG)
        self.content.pack(side="left", fill="both", expand=True, padx=(18, 0))
        self.current = None

    def _hot(self, _e=None):
        """Tell the pet the settings window is being used, so it draws less often."""
        self.pet.ui_hot_until = time.time() + 0.7

    def _set_ui_timer_period(self, enabled):
        if sys.platform != "win32" or enabled == self._ui_timer_period_active:
            return
        try:
            if enabled:
                api = ctypes.WinDLL("winmm")
                api.timeBeginPeriod.argtypes = (ctypes.c_uint,)
                api.timeBeginPeriod.restype = ctypes.c_uint
                result = api.timeBeginPeriod(1)
                if result != 0:
                    self.pet.log_error(
                        f"Could not enable 1 ms UI timer resolution (MMRESULT {result}).")
                    return
                api.timeEndPeriod.argtypes = (ctypes.c_uint,)
                api.timeEndPeriod.restype = ctypes.c_uint
                self._ui_timer_period_api = api
                self._ui_timer_period_active = True
            else:
                result = self._ui_timer_period_api.timeEndPeriod(1)
                self._ui_timer_period_active = False
                self._ui_timer_period_api = None
                if result != 0:
                    self.pet.log_error(
                        f"Could not restore Windows timer resolution (MMRESULT {result}).")
        except (AttributeError, OSError) as exc:
            self.pet.log_error(f"Could not update Windows UI timer resolution: {exc}")

    def _build_page(self, name):
        if name not in self.built:
            self.built.add(name)
            self.builders[name](self.pages[name].body)
            self._install_wheel_tag(self.pages[name])

    def _install_wheel_tag(self, widget):
        tags = widget.bindtags()
        if self.wheel_tag not in tags:
            widget.bindtags((self.wheel_tag,) + tags)
        for child in widget.winfo_children():
            self._install_wheel_tag(child)

    def _prebuild(self, it):
        """Build the other pages a little at a time while the window sits idle."""
        if not self.alive:
            return
        name = next(it, None)
        if name is None:
            return
        try:
            self._build_page(name)
        except tk.TclError:
            return
        self.win.after(180, lambda: self._prebuild(it))

    def _nav_hover(self, name, on):
        if name == self.current:
            return
        mark, ico, lab, row = self.navs[name]
        bg = UI_PANEL if on else UI_BG
        for w in (row, ico, lab):
            w.config(bg=bg)

    # ---------- wheel / menus ----------
    def _close_menu(self):
        m = getattr(self.win, "_open_menu", None)
        if m is not None:
            m._close()

    def _on_click_anywhere(self, e):
        m = getattr(self.win, "_open_menu", None)
        if m is not None and not m.contains(e.widget):
            m._close()

    def _take_focus(self):
        """On Windows the mouse wheel goes to the focused window, so keep focus here."""
        try:
            f = self.win.focus_displayof()
            if f is None or f.winfo_toplevel() is not self.win:
                self.win.focus_force()
        except (tk.TclError, KeyError, AttributeError):
            pass

    def _start_native_wheel_listener(self):
        if sys.platform != "win32":
            return
        self._native_wheel_events = queue.SimpleQueue()
        self._native_wheel_ready = threading.Event()
        x, y = self.win.winfo_rootx(), self.win.winfo_rooty()
        self._native_wheel_bounds = (
            x, y, x + self.win.winfo_width(), y + self.win.winfo_height())
        self._native_wheel_thread = threading.Thread(
            target=self._native_wheel_loop, name="ControlCenterWheelHook", daemon=True)
        self._native_wheel_thread.start()
        if not self._native_wheel_ready.wait(2.0):
            self.pet.log_error("Windows wheel listener did not initialize within 2 seconds.")
            self._stop_native_wheel_listener()
            return
        if getattr(self, "_native_wheel_error", None):
            self.pet.log_error("Windows wheel listener failed:\n" + self._native_wheel_error)
            self._stop_native_wheel_listener()
            return
        self._poll_native_wheel()

    def _native_wheel_loop(self):
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        class MouseHookData(ctypes.Structure):
            _fields_ = (("pt", wintypes.POINT), ("mouseData", wintypes.DWORD),
                        ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                        ("dwExtraInfo", ctypes.c_size_t))

        callback_type = ctypes.WINFUNCTYPE(
            ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

        def handle_mouse(code, message, data_ptr):
            if code < 0 or message != 0x020A:  # WH_MOUSE_LL, WM_MOUSEWHEEL
                return user32.CallNextHookEx(None, code, message, data_ptr)
            try:
                data = ctypes.cast(data_ptr, ctypes.POINTER(MouseHookData)).contents
                x, y = data.pt.x, data.pt.y
                left, top, right, bottom = self._native_wheel_bounds
                if left <= x < right and top <= y < bottom:
                    delta = ctypes.c_short((data.mouseData >> 16) & 0xffff).value
                    if delta:
                        self._native_wheel_events.put((delta, x, y))
                        return 1
            except Exception:
                self._native_wheel_events.put(("error", traceback.format_exc()))
            return user32.CallNextHookEx(None, code, message, data_ptr)

        callback = callback_type(handle_mouse)
        hook = None
        try:
            user32.SetWindowsHookExW.argtypes = (
                ctypes.c_int, callback_type, wintypes.HINSTANCE, wintypes.DWORD)
            user32.SetWindowsHookExW.restype = wintypes.HHOOK
            user32.UnhookWindowsHookEx.argtypes = (wintypes.HHOOK,)
            user32.UnhookWindowsHookEx.restype = wintypes.BOOL
            user32.CallNextHookEx.argtypes = (
                wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
            user32.CallNextHookEx.restype = ctypes.c_ssize_t
            kernel32.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)
            kernel32.GetModuleHandleW.restype = wintypes.HMODULE
            user32.GetMessageW.argtypes = (
                ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
            user32.GetMessageW.restype = ctypes.c_int
            user32.PeekMessageW.argtypes = (
                ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT,
                wintypes.UINT, wintypes.UINT)
            user32.PeekMessageW.restype = wintypes.BOOL
            user32.TranslateMessage.argtypes = (ctypes.POINTER(wintypes.MSG),)
            user32.DispatchMessageW.argtypes = (ctypes.POINTER(wintypes.MSG),)
            kernel32.GetCurrentThreadId.restype = wintypes.DWORD
            user32.PostThreadMessageW.argtypes = (
                wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
            user32.PostThreadMessageW.restype = wintypes.BOOL

            thread_id = kernel32.GetCurrentThreadId()
            hook = user32.SetWindowsHookExW(
                14, callback, kernel32.GetModuleHandleW(None), 0)  # WH_MOUSE_LL
            if not hook:
                raise ctypes.WinError(ctypes.get_last_error())
            self._native_wheel_thread_id = thread_id
            self._native_wheel_hook = hook
            self._native_wheel_callback = callback
            msg = wintypes.MSG()
            user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
            self._native_wheel_ready.set()

            while True:
                result = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if result == 0:
                    break
                if result == -1:
                    raise ctypes.WinError(ctypes.get_last_error())
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            self._native_wheel_error = traceback.format_exc()
            self._native_wheel_ready.set()
        finally:
            if hook:
                if not user32.UnhookWindowsHookEx(hook):
                    self._native_wheel_events.put(
                        ("error", "UnhookWindowsHookEx failed in wheel listener thread."))
            self._native_wheel_hook = None
            self._native_wheel_callback = None
            self._native_wheel_ready.set()

    def _poll_native_wheel(self):
        if not self.alive:
            return
        try:
            if self.win.winfo_ismapped():
                x, y = self.win.winfo_rootx(), self.win.winfo_rooty()
                self._native_wheel_bounds = (
                    x, y, x + self.win.winfo_width(), y + self.win.winfo_height())
            else:
                self._native_wheel_bounds = (0, 0, 0, 0)

            while True:
                try:
                    event = self._native_wheel_events.get_nowait()
                except queue.Empty:
                    break
                if event[0] == "error":
                    self.pet.log_error("Native mouse-wheel listener error:\n" + event[1])
                    continue
                delta, x, y = event
                under = self.win.winfo_containing(x, y)
                menu = getattr(self.win, "_open_menu", None)
                if menu is not None and under is not None and menu.contains(under):
                    continue
                page = self.pages.get(self.current)
                if page is None:
                    continue
                step = -delta / 120.0
                if abs(delta) < 16:
                    step *= 12.0
                self._close_menu()
                self._hot()
                page.scroll_by(step * 90)
        except tk.TclError:
            return
        if self._native_wheel_next_at == 0.0:
            self._native_wheel_next_at = time.perf_counter()
        delay, self._native_wheel_next_at = ui_next_frame(self._native_wheel_next_at)
        self._native_wheel_poll_id = self.win.after(delay, self._poll_native_wheel)

    def _stop_native_wheel_listener(self):
        thread = getattr(self, "_native_wheel_thread", None)
        thread_id = getattr(self, "_native_wheel_thread_id", None)
        if thread is None or not thread.is_alive() or thread_id is None:
            return
        try:
            posted = ctypes.windll.user32.PostThreadMessageW(thread_id, 0x0012, 0, 0)
            if not posted:
                raise ctypes.WinError(ctypes.get_last_error())
            thread.join(1.0)
            if thread.is_alive():
                raise RuntimeError("Windows wheel listener thread did not stop.")
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError):
            self.pet.log_error("Could not stop Windows wheel listener:\n" + traceback.format_exc())

    def _on_wheel(self, e):
        if not self.alive:
            return None
        event_widget = getattr(e, "widget", None)
        under = None
        try:
            pointer_x, pointer_y = self.win.winfo_pointerxy()
            under = self.win.winfo_containing(pointer_x, pointer_y)
        except (tk.TclError, KeyError, AttributeError):
            pass
        if under is None:
            under = event_widget

        num = getattr(e, "num", 0)
        if num == 4:
            step = -1.0
        elif num == 5:
            step = 1.0
        else:
            try:
                d = float(getattr(e, "delta", 0))
            except (TypeError, ValueError):
                return "break"
            if not d or not math.isfinite(d):
                return "break"
            step = -d / 120.0
            if abs(d) < 16:
                step = -d / 120.0 * 12.0
        m = getattr(self.win, "_open_menu", None)
        if m is not None and under is not None and m.contains(under):
            return "break"
        self._close_menu()
        self._hot()
        page = self.pages.get(self.current)
        if page is not None:
            page.scroll_by(step * 90)
        return "break"

    def _on_key(self, e):
        if not self.alive:
            return None
        f = self.win.focus_get() if self.win.focus_displayof() is not None else None
        if isinstance(f, tk.Entry):
            return None
        page = self.pages.get(self.current)
        if page is None:
            return None
        k = e.keysym
        if k in ("Up", "Prior", "Down", "Next", "Home", "End"):
            sign = -1 if k in ("Up", "Prior") else 1
            if k == "Home":
                page.scroll_to(0)
            elif k == "End":
                page.scroll_to(1e9)
            else:
                page.scroll_by(sign * (page.view * 0.85 if k in ("Prior", "Next") else 80))
            return "break"
        return None

    # ---------- changing pages ----------
    def _nav_style(self, name, on):
        mark, ico, lab, row = self.navs[name]
        bg = UI_PANEL2 if on else UI_BG
        for w_ in (row, ico, lab):
            w_.config(bg=bg)
        ico.config(fg=UI_ACCENT if on else UI_MUTED)
        lab.config(fg=UI_ACCENT if on else UI_MUTED)

    def _move_marker(self, name, animate):
        if self.marker_anim_id is not None:
            try:
                self.win.after_cancel(self.marker_anim_id)
            except (tk.TclError, ValueError):
                pass
            self.marker_anim_id = None
        row = self.navs[name][3]
        self.side.update_idletasks()
        y1, h = row.winfo_y(), max(1, row.winfo_height())
        if not animate or not self.marker.winfo_ismapped():
            self.marker.place(x=0, y=y1, height=h)
            self.marker.lift()
            return
        y0 = self.marker.winfo_y()
        t0 = time.perf_counter()
        next_frame_at = t0

        def step():
            nonlocal next_frame_at
            if not self.alive:
                return
            p = min(1.0, (time.perf_counter() - t0) / 0.18)
            e = 1 - (1 - p) ** 3
            try:
                self.marker.place(x=0, y=int(y0 + (y1 - y0) * e), height=h)
            except tk.TclError:
                self.marker_anim_id = None
                return
            if p < 1.0:
                delay, next_frame_at = ui_next_frame(next_frame_at)
                self.marker_anim_id = self.win.after(delay, step)
            else:
                self.marker_anim_id = None
        step()

    def show(self, name, animate=True):
        if name == self.current:
            return
        self._close_menu()
        self._build_page(name)
        old = self.current
        for n in self.pages:
            self._nav_style(n, n == name)
        self.current = name
        new = self.pages[name]
        new.reset()
        new.place(x=0, y=0, relwidth=1, relheight=1)
        new.lift()
        if old is not None:
            self.pages[old].place_forget()
        self._move_marker(name, animate)

    def close(self):
        self.alive = False
        self._set_ui_timer_period(False)
        poll_id = getattr(self, "_native_wheel_poll_id", None)
        if poll_id is not None:
            try:
                self.win.after_cancel(poll_id)
            except (tk.TclError, ValueError):
                pass
            self._native_wheel_poll_id = None
        self._stop_native_wheel_listener()
        for tag, sequence, binding_id in self.wheel_bindings:
            if binding_id:
                try:
                    self.win._root()._unbind(("bind", tag, sequence), binding_id)
                except tk.TclError:
                    pass
        for sequence, binding_id in self.hot_bindings:
            if binding_id:
                try:
                    self.win._root()._unbind(("bind", "all", sequence), binding_id)
                except tk.TclError:
                    pass
        if self.marker_anim_id is not None:
            try:
                self.win.after_cancel(self.marker_anim_id)
            except (tk.TclError, ValueError):
                pass
            self.marker_anim_id = None
        try:
            self.win.destroy()
        except tk.TclError:
            pass
        if self.pet.control is self:
            self.pet.control = None

    def confirm_reset(self):
        if messagebox.askyesno("Reset everything",
                               "Put every setting back to how it was at the start?",
                               parent=self.win):
            self.pet.reset_defaults()

    # ---------- live refresh ----------
    @staticmethod
    def speed_text(v):
        for unit, size in (("MB/s", 1024 * 1024), ("KB/s", 1024)):
            if v >= size:
                return f"{v / size:.1f} {unit}"
        return f"{int(v)} B/s"

    def refresh(self):
        if not self.alive:
            return
        p = self.pet
        try:
            mood = {"happy": "Happy", "tired": "Needs a break", "stressed": "Stressed",
                    "hungry": "Hungry", "sleepy": "Sleepy"}.get(p.mood, p.mood)
            self.status.config(text=f"{p.name()}  \u00b7  {PET_LABEL[p.pet]}  \u00b7  {mood}")
            img = logo_image(self.win, p.pet, p.settings["variants"][p.pet], 40)
            if img is not None:
                self.header_logo.config(image=img)
            if "Display" in self.built:
                self.lbl_update.config(text=p.update_status)
            if self.current == "Home":
                self.g_cpu.set(p.cpu / 100.0, f"{int(p.cpu)}%")
                self.g_ram.set(p.ram / 100.0, f"{int(p.ram)}%")
                self.g_disk.set(p.disk / 100.0, f"{int(p.disk)}%")
                if p.battery is None:
                    self.g_bat.set(0, "no battery")
                else:
                    tag = " \u26a1" if p.plugged else ""
                    self.g_bat.set(p.battery / 100.0, f"{int(p.battery)}%{tag}", invert=True)
                self.spark.set(p.cpu_hist)
                self.lbl_net.config(text=f"Internet   \u2193 {self.speed_text(p.net_down)}"
                                         f"     \u2191 {self.speed_text(p.net_up)}")
                self.lbl_work.config(text=f"Working now: {p.fmt(p.work_secs)}")
                self.lbl_today.config(text=f"Today: {p.fmt(p.total_secs)}")
                self.lbl_mood.config(text=f"Mood: {mood}")
                self.lbl_state.config(text=f"Doing: {FRIENDLY_STATE.get(p.state, p.state)}")
                self.hello.config(text=f"Hi! I'm {p.name()}!")
        except tk.TclError:
            return
        self.win.after(1500, self.refresh)

    # ---------- row helpers ----------
    def toggle_row(self, parent, title, hint, key, on_change=None):
        right = setting_row(parent, title, hint)

        def changed(v):
            self.pet.set_setting(key, v)
            self.sync_toggle(key, v)
            if on_change:
                on_change(v)
        t = Toggle(right, self.pet.settings[key], changed)
        t.pack()
        self.controls[key] = t
        self.twins.setdefault(key, []).append(t)

    def sync_toggle(self, key, value):
        """Some switches appear on two pages; keep both in step."""
        for t in self.twins.get(key, ()):
            t.set(value)

    def stepper_row(self, parent, title, hint, key, lo, hi, step=1, suffix="", cmd=None):
        right = setting_row(parent, title, hint)
        st = Stepper(right, lo, hi, self.pet.settings[key],
                     cmd or (lambda v: self.pet.set_setting(key, v)), step, suffix)
        st.pack()
        self.controls[key] = st

    def slider_row(self, parent, title, hint, key, lo, hi, fmt, step, integer=False):
        right = setting_row(parent, title, hint)
        sl = Slider(right, lo, hi, self.pet.settings[key],
                    lambda v: self.pet.set_setting(key, int(round(v)) if integer else round(v, 2)),
                    fmt=fmt, step=step, width=300)
        sl.pack()
        self.controls[key] = sl

    # ---------- pages ----------
    def page_home(self, f):
        p = self.pet
        outer, b = card(f, None)
        outer.pack(fill="x", pady=(0, 12))
        top = tk.Frame(b, bg=UI_PANEL)
        top.pack(fill="x", pady=(8, 4))
        self.home_badge = tk.Canvas(top, width=96, height=96, bg=UI_PANEL, highlightthickness=0)
        self.home_badge.pack(side="left", padx=(0, 16))
        self.draw_home_badge()
        txt = tk.Frame(top, bg=UI_PANEL)
        txt.pack(side="left", fill="x", expand=True)
        self.hello = tk.Label(txt, text="", font=(FONT, 18, "bold"), fg=UI_TEXT, bg=UI_PANEL,
                              anchor="w")
        self.hello.pack(fill="x")
        tk.Label(txt, text="This is your pet's home. Right-click your pet any time to come back "
                           "here. Everything you change works straight away!",
                 font=(FONT, 10), fg=UI_MUTED, bg=UI_PANEL, anchor="w", justify="left",
                 wraplength=520).pack(fill="x", pady=(2, 0))
        info = tk.Frame(txt, bg=UI_PANEL)
        info.pack(fill="x", pady=(8, 0))
        for attr in ("lbl_state", "lbl_mood", "lbl_work", "lbl_today"):
            lab = tk.Label(info, text="", font=(FONT, 10, "bold"), fg=UI_ACCENT, bg=UI_PANEL,
                           anchor="w")
            lab.pack(side="left", padx=(0, 18))
            setattr(self, attr, lab)

        outer, b = card(f, "Your computer's health", "♥",
                        "Your pet watches these for you. Green is good, red means trouble!")
        outer.pack(fill="x", pady=(0, 12))
        for label, attr in (("CPU (the brain)", "g_cpu"), ("Memory", "g_ram"),
                            ("Disk space used", "g_disk"), ("Battery", "g_bat")):
            row = tk.Frame(b, bg=UI_PANEL)
            row.pack(fill="x", pady=2)
            tk.Label(row, text=label, width=15, anchor="w", font=(FONT, 10), fg=UI_MUTED,
                     bg=UI_PANEL).pack(side="left")
            g = Gauge(row)
            g.pack(side="left")
            setattr(self, attr, g)
        tk.Label(b, text="CPU over the last minute", font=(FONT, 9), fg=UI_MUTED, bg=UI_PANEL,
                 anchor="w").pack(fill="x", pady=(8, 2))
        self.spark = Sparkline(b, width=600)
        self.spark.pack(anchor="w")
        self.lbl_net = tk.Label(b, text="", font=(FONT, 10), fg=UI_TEXT, bg=UI_PANEL, anchor="w")
        self.lbl_net.pack(fill="x", pady=(8, 0))

        outer, b = card(f, "Play with your pet", "★", "Press a button and watch what happens!")
        outer.pack(fill="x", pady=(0, 12))
        grid = tk.Frame(b, bg=UI_PANEL)
        grid.pack(fill="x", pady=(6, 0))
        actions = [("Throw a toy", p.throw_ball, "accent"),
                   ("Take a nap", p.nap_now, "normal"),
                   ("Jump on a window", p.perch_now, "purple"),
                   ("Show my stats", p.show_stats, "normal"),
                   ("I took a break", p.reset_work, "normal"),
                   ("Quiet for a while", p.snooze, "normal"),
                   ("Say hello", lambda: (p.say(f"Hi! I'm {p.name()}!", 3), p.voice()),
                    "normal"),
                   ("Give a hug", lambda: (p.spawn_hearts(8), p.sound("heart")), "normal")]
        for i, (text, cmd, kind) in enumerate(actions):
            make_button(grid, text, cmd, kind).grid(row=i // 4, column=i % 4, padx=4, pady=4,
                                                    sticky="ew")
        for col in range(4):
            grid.columnconfigure(col, weight=1)

        outer, b = card(f, "Quick switches", "⚙", "Turn the fun things on or off.")
        outer.pack(fill="x", pady=(0, 6))
        self.toggle_row(b, "Follow my mouse", "Your pet runs after your mouse pointer.",
                        "chase_cursor")
        self.toggle_row(b, "Type with me", "Your pet types on a tiny keyboard when you type.",
                        "typing_anim")
        self.toggle_row(b, "Pet sounds", "Meows, barks, chirps and more.", "sounds")
        self.toggle_row(b, "Panic alerts",
                        "Your pet panics when the CPU, memory or storage is very full.",
                        "panic_alerts")

    def draw_home_badge(self):
        c = self.home_badge
        c.delete("all")
        p = self.pet
        rrect(c, 2, 2, 94, 94, 20, fill=UI_PANEL2, outline=UI_LINE)
        draw_badge(c, p.pet, p.settings["variants"][p.pet], 48, 46, 30)

    def page_pet(self, f):
        p = self.pet
        s = p.settings
        outer, b = card(f, "Pick your friend", "♥",
                        "Tap a picture to choose who lives on your screen.")
        outer.pack(fill="x", pady=(0, 12))
        row = tk.Frame(b, bg=UI_PANEL)
        row.pack(anchor="w", pady=(8, 0))
        self.cards = {}
        for i, pet in enumerate(PETS):
            cd = PetCard(row, pet, s["variants"][pet], pet == s["pet"], self.on_pet)
            cd.grid(row=i // 4, column=i % 4, padx=(0, 10), pady=(0, 10))
            self.cards[pet] = cd
        self.lbl_blurb = tk.Label(b, text=PET_BLURB[s["pet"]], font=(FONT, 10), fg=UI_ACCENT,
                                  bg=UI_PANEL, wraplength=640, justify="left", anchor="w")
        self.lbl_blurb.pack(fill="x", pady=(10, 0))

        outer, b = card(f, "Pick a colour", "◐",
                        "Choose the colour of your pet's fur, feathers or suit. Each pet remembers its own colour.")
        outer.pack(fill="x", pady=(0, 12))
        self.swatch_holder = tk.Frame(b, bg=UI_PANEL)
        self.swatch_holder.pack(anchor="w", pady=(8, 0))
        self.fill_variants()

        outer, b = card(f, "Give names", "✎",
                        "Type a name for each pet. Your pet says its name when it says hello!")
        outer.pack(fill="x", pady=(0, 12))
        self.name_vars = {}
        for pet in PETS:
            line = tk.Frame(b, bg=UI_PANEL)
            line.pack(fill="x", pady=4)
            bc = tk.Canvas(line, width=44, height=44, bg=UI_PANEL, highlightthickness=0)
            bc.pack(side="left", padx=(0, 12))
            draw_badge(bc, pet, s["variants"][pet], 22, 22, 15)
            tk.Label(line, text=PET_LABEL[pet], width=10, anchor="w", font=(FONT, 10, "bold"),
                     fg=UI_TEXT, bg=UI_PANEL).pack(side="left")
            var = tk.StringVar(value=s["names"][pet])
            var.trace_add("write", lambda *_a, pt=pet, v=var: p.set_name(pt, v.get()))
            self.name_vars[pet] = var
            tk.Entry(line, textvariable=var, width=20, bg=UI_PANEL2, fg=UI_TEXT,
                     insertbackground=UI_ACCENT, relief="flat", font=(FONT, 11),
                     highlightthickness=1, highlightbackground=UI_LINE,
                     highlightcolor=UI_ACCENT).pack(side="left", ipady=5)

        outer, b = card(f, "Size and speed", "↔")
        outer.pack(fill="x", pady=(0, 6))
        self.slider_row(b, "How big is your pet?",
                        "Slide right to make your pet bigger. Slide left to make it smaller.",
                        "size", 0.7, 2.4, "{:.2f}x", 0.05)
        self.slider_row(b, "How fast does it move?",
                        "Slide right and your pet walks, runs and flies faster.",
                        "speed", 0.5, 2.0, "{:.2f}x", 0.05)

        outer, b = card(f, "Goldfish home", "≈",
                        "Pick a cosy garden pond or the open ocean, then add or remove fish. "
                        "It all changes right away!")
        outer.pack(fill="x", pady=(0, 6))
        right = setting_row(b, "Where do the fish live?",
                            "Pond: a small garden pond you can drag around. Ocean: deep blue water "
                            "across the whole screen, just above the taskbar.")
        RichSelect(right, [
            ("Pond", "Garden pond", "Stone banks, lily pads, reeds and a dragonfly. Start with 2 fish."),
            ("Ocean", "Open ocean", "Wide blue sea with waves, coral, kelp and a crab. A big school!"),
        ], s["fish_scene"], lambda v: p.set_setting("fish_scene", v), width=290).pack()
        self.stepper_row(b, "Fish in the pond", "How many fish swim in the pond (1 to 6).",
                         "fish_count_pond", 1, 6)
        self.stepper_row(b, "Fish in the ocean", "How many fish swim in the ocean (1 to 14).",
                         "fish_count_ocean", 1, 14)
        self.slider_row(b, "Ocean height",
                        "Adjust the open ocean's vertical depth (100 to 420 pixels). "
                        "This setting does not change the pond.",
                        "ocean_height", 100, 420, "{:.0f} px", 10, True)
        right = setting_row(b, "Quick add or remove", "Changes the home you are using right now.")
        row = tk.Frame(right, bg=UI_PANEL)
        row.pack()
        make_button(row, "+ Add a fish", lambda: self.bump_fish(1), "accent").pack(side="left", padx=(0, 6))
        make_button(row, "\u2212 Remove a fish", lambda: self.bump_fish(-1)).pack(side="left")

    def bump_fish(self, delta):
        p = self.pet
        key = "fish_count_ocean" if p.settings["fish_scene"] == "Ocean" else "fish_count_pond"
        hi = 14 if key == "fish_count_ocean" else 6
        v = max(1, min(hi, p.settings[key] + delta))
        p.set_setting(key, v)
        self.controls[key].set(v)

    def fill_variants(self):
        for child in self.swatch_holder.winfo_children():
            child.destroy()
        p = self.pet
        pet = p.settings["pet"]
        SwatchPicker(self.swatch_holder, pet, VARIANTS[pet], p.settings["variants"][pet],
                     lambda v: self.on_variant(pet, v)).pack()

    def on_variant(self, pet, name):
        self.pet.set_variant(pet, name)
        self.cards[pet].update_card(name, pet == self.pet.settings["pet"])
        self.draw_home_badge()

    def on_pet(self, name):
        self.pet.set_setting("pet", name)
        self.lbl_blurb.config(text=PET_BLURB[name])
        for pet, cd in self.cards.items():
            cd.update_card(self.pet.settings["variants"][pet], pet == name)
        self.fill_variants()
        self.draw_home_badge()

    def page_play(self, f):
        p = self.pet
        s = p.settings
        outer, b = card(f, "How busy is your pet?", "✦",
                        "Pick how much your pet likes to move around.")
        outer.pack(fill="x", pady=(0, 12))
        right = setting_row(b, "Activity level", None)
        opts = [("Relaxed", "Lazy", "Sits and naps a lot. Very calm."),
                ("Balanced", "Normal", "Does a bit of everything."),
                ("Playful", "Super active", "Runs, jumps, flies and climbs a lot!")]
        self.sel_behavior = RichSelect(right, opts, s["behavior"], self.on_behavior, width=260)
        self.sel_behavior.pack()
        self.lbl_behavior = tk.Label(b, text=BEHAVIOR_BLURB[s["behavior"]], font=(FONT, 9),
                                     fg=UI_MUTED, bg=UI_PANEL, anchor="w")
        self.lbl_behavior.pack(fill="x")

        outer, b = card(f, "Fun with you", "★", "Ways your pet plays together with you.")
        outer.pack(fill="x", pady=(0, 12))
        self.toggle_row(b, "Follow my mouse",
                        "Your pet runs after your mouse pointer. Wiggle the mouse and see! "
                        "The parrot flies after it. The hero shoots webs at it.",
                        "chase_cursor")
        self.toggle_row(b, "Type with me",
                        "Pets with typing animations tap along on a tiny keyboard. Goldfish "
                        "don't use a keyboard. The pet only detects that you are typing, never what.",
                        "typing_anim")
        self.toggle_row(b, "Sit on my windows",
                        "Your pet jumps on top of your open windows and rides along when "
                        "you move them.", "perch")
        self.toggle_row(b, "Talk in speech bubbles",
                        "Your pet says things like hello, ouch and woof.", "chatty")
        self.toggle_row(b, "Sleep when I'm away",
                        "Your pet takes a nap when you haven't touched the computer for a minute.",
                        "sleep_idle")

        outer, b = card(f, "Toys", "●",
                        "A toy (a ball, wool or a seed) shows up now and then. Your pet loves it!")
        outer.pack(fill="x", pady=(0, 6))
        self.toggle_row(b, "Toys appear by themselves",
                        "Turn off if you only want toys when you press 'Throw a toy' on Home.",
                        "auto_ball")
        self.stepper_row(b, "Earliest toy time", "The shortest wait before a toy appears.",
                         "ball_min_sec", 30, 1800, 10, " s", self.on_ball_min)
        self.stepper_row(b, "Latest toy time", "The longest wait before a toy appears.",
                         "ball_max_sec", 60, 3600, 10, " s", self.on_ball_max)

    def on_behavior(self, key):
        self.pet.set_setting("behavior", key)
        self.lbl_behavior.config(text=BEHAVIOR_BLURB[key])

    def on_ball_min(self, v):
        self.pet.set_setting("ball_min_sec", v)
        if v > self.pet.settings["ball_max_sec"]:
            self.pet.set_setting("ball_max_sec", v)
            self.controls["ball_max_sec"].set(v)

    def on_ball_max(self, v):
        self.pet.set_setting("ball_max_sec", v)
        if v < self.pet.settings["ball_min_sec"]:
            self.pet.set_setting("ball_min_sec", v)
            self.controls["ball_min_sec"].set(v)

    def page_reminders(self, f):
        p = self.pet
        outer, b = card(f, "Rest reminder", "⏰",
                        "Working for a long time is tiring. Your pet tells you when to rest.")
        outer.pack(fill="x", pady=(0, 12))
        self.toggle_row(b, "Remind me to rest",
                        "Your pet gets tired and asks you to take a break.", "break_reminders")
        self.stepper_row(b, "Remind me after", "How long you can work before your pet asks for a break.",
                         "break_every_min", 15, 180, 5, " min")
        self.stepper_row(b, "A real break lasts",
                         "If you stay away this long, your pet counts it as a real break.",
                         "break_idle_min", 1, 30, 1, " min")
        self.stepper_row(b, "Quiet time", "How long the reminder stays quiet after you press "
                                          "'Quiet for a while'.", "snooze_min", 5, 60, 5, " min")

        outer, b = card(f, "Water reminder", "▽",
                        "Don't forget to drink! Your pet will remind you.")
        outer.pack(fill="x", pady=(0, 12))
        self.toggle_row(b, "Remind me to drink water", "A friendly message pops up from your pet.",
                        "water_reminders")
        self.stepper_row(b, "Remind me every", "How many minutes between water reminders.",
                         "water_every_min", 15, 180, 5, " min")

        outer, b = card(f, "Computer warnings", "▲",
                        "Your pet gets scared or hungry when something is wrong with the computer.")
        outer.pack(fill="x", pady=(0, 12))
        self.toggle_row(b, "Panic alerts",
                        "Off by default. Turn on to let your pet panic about CPU, memory "
                        "and storage, using the levels below.", "panic_alerts")
        self.slider_row(b, "Panic when the CPU is busy",
                        "Your pet panics when the computer's brain works this hard.",
                        "cpu_stress", 50, 100, "{:.0f}%", 1, True)
        self.slider_row(b, "Panic when memory is full",
                        "Your pet panics when the computer's memory is this full.",
                        "ram_stress", 50, 100, "{:.0f}%", 1, True)
        self.slider_row(b, "Hungry when the battery is low",
                        "Your pet gets hungry when the battery is below this and not charging.",
                        "battery_low", 5, 50, "{:.0f}%", 1, True)
        self.slider_row(b, "Warn when the disk is full",
                        "Your pet tells you when your storage is almost full.",
                        "disk_full", 70, 100, "{:.0f}%", 1, True)

        outer, b = card(f, "Try it out!", "▶", "See how your pet looks for 8 seconds.")
        outer.pack(fill="x", pady=(0, 6))
        row = tk.Frame(b, bg=UI_PANEL)
        row.pack(fill="x", pady=(6, 0))
        for text, mood in (("Needs a break", "tired"), ("Computer too busy", "stressed"),
                           ("Low battery", "hungry"), ("Fall asleep", "sleepy")):
            make_button(row, text, lambda m=mood: p.preview(m)).pack(side="left", padx=(0, 8))
        make_button(row, "Water time", lambda: p.notice(random.choice(WATER_MESSAGES), 6),
                    "purple").pack(side="left")

    def page_sound(self, f):
        p = self.pet
        outer, b = card(f, "Sounds", "♫", "Your pet makes its own real-sounding noises.")
        outer.pack(fill="x", pady=(0, 12))
        self.toggle_row(b, "Pet sounds", "Meows, purrs, barks, squeaks, chirps, hero grunts and a little 'ding' for reminders.",
                        "sounds", lambda v: v and p.voice())
        self.slider_row(b, "Volume", "Slide right for louder sounds.", "volume", 0, 100,
                        "{:.0f}%", 5, True)
        self.toggle_row(b, "Keyboard clicks",
                        "A tiny click for every key you press while the pet types with you.",
                        "key_sound")

        outer, b = card(f, "Hear them!", "▶", "Press a button to test a sound.")
        outer.pack(fill="x", pady=(0, 6))
        row = tk.Frame(b, bg=UI_PANEL)
        row.pack(fill="x", pady=(6, 0))
        tests = [("Pet voice", p.voice), ("Meow", lambda: p.sound("meow")),
                 ("Purr", lambda: p.sound("purr")), ("Bark", lambda: p.sound("bark")),
                 ("Squeak", lambda: p.sound("squeak")), ("Chirp", lambda: p.sound("chirp")),
                 ("Squawk", lambda: p.sound("squawk")), ("Hero grunt", lambda: p.sound("hup")),
                 ("Whoosh", lambda: p.sound("whoosh")), ("Ding", lambda: p.sound("ding"))]
        for i, (text, cmd) in enumerate(tests):
            make_button(row, text, cmd).grid(row=i // 5, column=i % 5, padx=4, pady=4, sticky="ew")
        for col in range(5):
            row.columnconfigure(col, weight=1)

    def page_display(self, f):
        p = self.pet
        outer, b = card(f, "Appearance", "◐",
                        "Choose a neon, dark or light look for the settings window.")
        outer.pack(fill="x", pady=(0, 12))
        right = setting_row(b, "Settings theme", None)
        themes = [("Neon", "Neon", "Deep blue with glowing cyan."),
                  ("Dark", "Dark", "A low-light palette."),
                  ("Light", "Light", "A bright, high-contrast palette.")]
        RichSelect(right, themes, p.settings["theme"], self.on_theme, width=260).pack()

        outer, b = card(f, "Pet animation speed", "⚡",
                        "How many frames per second your pet is drawn at. Higher looks smoother but uses more power.")
        outer.pack(fill="x", pady=(0, 12))
        right = setting_row(b, "Pet frame rate", None)
        opts = [(mode, mode, f"Targets {mode.split()[0]} frames per second.")
                for mode in FPS_MODES]
        RichSelect(right, opts, p.settings["fps"], self.on_fps, width=260).pack()
        self.toggle_row(b, "Hide in full-screen",
                        "Your pet hides while you watch a movie or play a game in full screen.",
                        "hide_fullscreen")

        outer, b = card(f, "Settings window speed", "▣",
                        "How many frames per second this settings window animates at (scrolling, switches, menus). Up to 120.")
        outer.pack(fill="x", pady=(0, 12))
        right = setting_row(b, "Settings frame rate", None)
        uopts = [(mode, mode, f"The settings window animates at {mode.split()[0]} frames per second.")
                 for mode in FPS_MODES]
        RichSelect(right, uopts, p.settings["ui_fps"], self.on_ui_fps, width=260).pack()

        outer, b = card(f, "Slower computer?", "❀",
                        "Draws the pet with less detail and fewer frames so it stays light.")
        outer.pack(fill="x", pady=(0, 12))
        self.toggle_row(b, "Low-power mode",
                        "Turns on by itself on computers with 4 or fewer cores, or 6 GB of "
                        "memory or less.", "low_power")

        outer, b = card(f, "Updates", "↻", f"You are using version {VERSION}.")
        outer.pack(fill="x", pady=(0, 12))
        self.toggle_row(b, "Update automatically",
                        "Your pet fetches new versions from GitHub and restarts itself.",
                        "auto_update")
        right = setting_row(b, "Check right now", None)
        make_button(right, "Check for updates", p.check_update, "accent").pack()
        self.lbl_update = tk.Label(b, text=p.update_status, font=(FONT, 9), fg=UI_MUTED,
                                   bg=UI_PANEL, anchor="w")
        self.lbl_update.pack(fill="x")

        outer, b = card(f, "Start-up", "⏻")
        outer.pack(fill="x", pady=(0, 6))
        self.toggle_row(b, "Start with Windows",
                        "Your pet wakes up by itself when you turn on your computer.", "startup")

    def on_fps(self, key):
        self.pet.set_setting("fps", key)

    def on_ui_fps(self, key):
        self.pet.set_setting("ui_fps", key)

    def on_theme(self, theme):
        if theme == self.pet.settings["theme"]:
            return
        page = self.current or "Display"
        self.pet.set_setting("theme", theme)
        self.close()
        self.pet.control = ControlCenter(self.pet, initial_page=page)

    def page_help(self, f):
        outer, b = card(f, "How to play", "?")
        outer.pack(fill="x", pady=(0, 6))
        sections = [
            ("Using the mouse",
             "Click your pet to give it a hug and see its stats. Drag it to pick it up. "
             "Let go and it falls and lands softly. Right-click your pet to open this window. "
             "Scroll with your mouse wheel, or drag the bar on the right, to see more."),
            ("Cat",
             "Walks, runs, sits, naps and chases wool. Loves to bat a ball with its paw."),
            ("Dog",
             "Barks, digs holes, scratches its ear and rolls over. Chases a ball, picks it up "
             "and trots around with it!"),
            ("Panda",
             "Waddles, waves hello, eats bamboo, naps on its side and climbs the screen edge."),
            ("Parrot",
             "Hops, preens, sings, flaps and flies. It glides down slowly to land and swoops "
             "after a tossed seed."),
            ("Web Hero",
             "A cheerful kid hero with web gadgets on both wrists. Walks, runs, sits and waves, "
             "eats a slice of pizza, dances, stretches and naps on its back. Its eyes follow your "
             "mouse pointer, and it looks around, peers at the pointer, crouches, rolls, does "
             "flips and spin jumps and lands in a hero pose. It climbs the screen edges, clings "
             "to the wall, shoots webs and swings across the screen with loud comic words."),
            ("Goldfish",
             "Choose a cosy garden POND (a few fish, drag the sandy bottom to move it) or the open "
             "OCEAN (a whole school, wide across the screen above the taskbar) on the My Pet "
             "page, and add or remove fish any time. They swim, play follow-the-leader, kiss, "
             "and leap out of the water with big splashes and waves. Click the water to drop "
             "fish food and watch them race to eat it. Press 'Throw a toy' to drop food and "
             "'Jump on a window' to make them jump!"),
            ("Sitting on windows",
             "When 'Sit on my windows' is on, your pet jumps on top of a window and rides "
             "along if you drag the window."),
            ("Typing",
             "When 'Type with me' is on, pets with typing animations sit at a tiny keyboard "
             "and tap along while you type. Goldfish do not use a keyboard."),
            ("Hidden taskbar",
             "If your taskbar hides itself, your pet watches for it and hops up just before "
             "it slides into view."),
            ("Moods",
             "Tired = time for a break. Panic = the computer is too busy (only when Panic "
             "alerts is on). Hungry = low "
             "battery. Sleepy = you've been away. Try them on the Reminders page."),
            ("Where are the files?",
             "Your settings are saved in %APPDATA%\\DesktopCat\\settings.json. If something "
             "looks wrong, look for desktop_pet_error.log in the same folder."),
        ]
        for title, text in sections:
            tk.Label(b, text=title, font=(FONT, 11, "bold"), fg=UI_ACCENT, bg=UI_PANEL,
                     anchor="w").pack(fill="x", pady=(10, 0))
            tk.Label(b, text=text, font=(FONT, 10), fg=UI_TEXT, bg=UI_PANEL, anchor="w",
                     justify="left", wraplength=640).pack(fill="x")


def single_instance(wait):
    """Return a handle that stays held while the pet runs, or None if one is running."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = wintypes.HANDLE
    k.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    k.CloseHandle.argtypes = (wintypes.HANDLE,)
    deadline = time.time() + wait
    while True:
        ctypes.set_last_error(0)
        handle = k.CreateMutexW(None, False, "Local\\DesktopPetSingleInstance")
        if ctypes.get_last_error() != 183:          # ERROR_ALREADY_EXISTS
            return handle
        k.CloseHandle(handle)
        if time.time() >= deadline:
            return None
        time.sleep(0.3)                              # the old version is still closing


if __name__ == "__main__":
    lock = single_instance(20 if "--after-update" in sys.argv else 0)
    if lock:
        Pet().run_app()