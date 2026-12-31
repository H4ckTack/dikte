"""Deciding whether a recording actually contains speech.

Absolute thresholds don't travel between machines: one laptop's built-in mic
sits at -70 dBFS when the room is quiet, another clips the same room at -35.
So the main test is relative: speech has to rise clearly above *this
recording's own* noise floor, and it has to last long enough to be a word.

The transcription models are the reason this matters: fed near-silence they
don't return an empty string, they invent one. Whisper is famous for it
("Thanks for watching", "Altyazı M.K."), which is what the phrase list below
catches as a second line of defence.
"""

import math
import re
import unicodedata

# Stock phrases the models produce when handed silence. Kept deliberately
# narrow: only sentences nobody dictates on purpose in a two-second clip.
# Whisper does invent "you" and "bye" too, but people dictate both as whole
# answers, so a single word never belongs here.
HALLUCINATIONS = {
    "altyazi mk", "altyazi m k", "altyazi", "altyazilar",
    "abone olmayi unutmayin", "izlediginiz icin tesekkurler",
    "izlediginiz icin tesekkur ederim", "izlediginiz icin tesekkur ederiz",
    "kanalima abone olmayi unutmayin", "altyazi mk altyazi mk",
    "thanks for watching", "thank you for watching", "thanks for watching!",
    "please subscribe", "subscribe to my channel",
    "mbc masr", "sous titres realises par la communaute damara org",
    "amara org community", "sous titrage st 501",
}
# Every word a Turkish subtitle credit is built from. Whisper strings these
# together in new orders ("Çeviri ve Altyazı M.K.", "Altyazı ve Çeviri M.K."),
# so a short clip made only of them, with the M.K. signature in it, is a credit
# line nobody dictated, whatever the order.
_CREDIT_WORDS = {"ceviri", "ve", "altyazi", "altyazilar", "mk", "m", "k"}
_PUNCTUATION = re.compile(r"[^\w\s]", re.UNICODE)
_SPACES = re.compile(r"\s+")

# Hybrid adaptive VAD thresholds for high-floor / high-gain digital mics (Issue #187).
# Only relax the relative gate when both the floor and the speech peaks sit high
# AND the recording still shows meaningful dynamic separation above steady hum/fan.
HIGH_NOISE_FLOOR_DB = -35.0
HIGH_LEVEL_SPEECH_DB = -25.0
MIN_ADAPTIVE_DYNAMIC_DB = 4.0
MIN_ADAPTIVE_MARGIN_DB = 4.0
ADAPTIVE_MARGIN_SCALE = 0.4

REASON_BELOW_FLOOR = "below_silence_floor"
REASON_INSUFFICIENT_VOICED = "insufficient_voiced_duration"
REASON_FLAT_DYNAMICS = "flat_dynamics_near_floor"
REASON_SPEECH_DETECTED = "speech_detected"


def to_db(value):
    return 20 * math.log10(value) if value > 0 else -120.0


def _percentile(values, fraction):
    if not values:
        return 0.0
    index = min(len(values) - 1, max(0, int(len(values) * fraction)))
    return values[index]


def effective_margin_db(noise_db, speech_db, margin_db=10.0):
    """Return the relative speech gate margin, relaxed for high-floor mics.

    On high-gain laptop/digital microphones, real speech often reaches strong
    absolute levels (>= -25 dB) while staying only 4-7 dB above a noisy floor
    (>= -35 dB). Steady fan noise and flat hum fail either the speech level or
    the minimum dynamic check, so they keep the full configured margin.
    """
    dynamic_db = speech_db - noise_db
    if (noise_db >= HIGH_NOISE_FLOOR_DB
            and speech_db >= HIGH_LEVEL_SPEECH_DB
            and dynamic_db >= MIN_ADAPTIVE_DYNAMIC_DB):
        return min(margin_db, max(MIN_ADAPTIVE_MARGIN_DB,
                                  margin_db * ADAPTIVE_MARGIN_SCALE))
    return margin_db


def analyse(rms_values, chunk_seconds, margin_db=10.0):
    """Turn per-chunk RMS levels into the numbers the decision needs."""
    if not rms_values:
        return {"noise_db": -120.0, "speech_db": -120.0,
                "dynamic_db": 0.0, "voiced_seconds": 0.0,
                "effective_margin_db": float(margin_db)}

    ordered = sorted(rms_values)
    noise = _percentile(ordered, 0.10)
    speech = _percentile(ordered, 0.90)
    noise_db, speech_db = to_db(noise), to_db(speech)

    # Anything this far above the recording's own floor counts as voice.
    eff_margin = effective_margin_db(noise_db, speech_db, margin_db)
    gate_db = noise_db + eff_margin
    voiced = sum(1 for value in rms_values if to_db(value) >= gate_db)

    return {
        "noise_db": noise_db,
        "speech_db": speech_db,
        "dynamic_db": speech_db - noise_db,
        "voiced_seconds": voiced * chunk_seconds,
        "effective_margin_db": eff_margin,
    }


def diagnose(stats, silence_db=-55.0, margin_db=10.0, min_voiced_seconds=0.3):
    """Return ``(silent, reason_code)`` explaining the silence decision.

    Three independent rejection reasons, any one of which is enough:
      * ``below_silence_floor``: loud end is below the absolute floor
      * ``insufficient_voiced_duration``: not enough time above the gate
      * ``flat_dynamics_near_floor``: steady hiss, hum or fan noise near floor
    Otherwise returns ``(False, "speech_detected")``.
    """
    if stats["speech_db"] < silence_db:
        return True, REASON_BELOW_FLOOR
    if stats["voiced_seconds"] < min_voiced_seconds:
        return True, REASON_INSUFFICIENT_VOICED
    # Only distrust flat dynamics near the floor; a loud, evenly-spoken
    # sentence legitimately has a narrow range.
    if stats["speech_db"] < silence_db + 12 and stats["dynamic_db"] < margin_db * 0.6:
        return True, REASON_FLAT_DYNAMICS
    return False, REASON_SPEECH_DETECTED


def is_silent(stats, silence_db=-55.0, margin_db=10.0, min_voiced_seconds=0.3):
    """True when the recording holds no speech worth sending to the API."""
    silent, _ = diagnose(stats, silence_db, margin_db, min_voiced_seconds)
    return silent


def _is_subtitle_credit(words):
    if not set(words) <= _CREDIT_WORDS or not {"altyazi", "altyazilar"} & set(words):
        return False
    joined = " ".join(words)
    return "mk" in words or "m k" in joined


def _normalise(text):
    folded = unicodedata.normalize("NFKD", text.lower())
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    folded = folded.replace("ı", "i").replace("ş", "s").replace("ğ", "g")
    return _SPACES.sub(" ", _PUNCTUATION.sub("", folded)).strip()


def looks_like_hallucination(text, duration_seconds, max_duration=6.0):
    """A stock phrase returned for a short clip is almost certainly invented."""
    if duration_seconds > max_duration:
        return False
    normalised = _normalise(text)
    if not normalised:
        return True
    if normalised in HALLUCINATIONS:
        return True
    words = normalised.split()
    if _is_subtitle_credit(words):
        return True
    # "Altyazı M.K. Altyazı M.K. Altyazı M.K.": the same stock line repeated.
    for phrase in HALLUCINATIONS:
        parts = phrase.split()
        if len(parts) >= 2 and words and len(words) % len(parts) == 0:
            if " ".join(words) == " ".join(parts * (len(words) // len(parts))):
                return True
    return False
