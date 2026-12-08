"""Deterministic AFG rules, version 1.0. Indices are never rounded for decisions."""
from fractions import Fraction

XP = {1: 9, 2: 6, 3: 3, 4: 1}
CUTS = (Fraction(40, 100), Fraction(65, 100), Fraction(85, 100))


def band(mastery):
    return 1 + sum(mastery >= cutoff for cutoff in CUTS)


def decide(arm, level, streak, prior_scores, score):
    """streak is signed: +1 = less reward, -1 = restore; None = missed probe."""
    if arm not in ("static", "afg") or level not in XP or streak not in (-1, 0, 1):
        raise ValueError("Invalid state")
    if score is None:
        return level, 0, None, "missing"
    if any(type(s) is not int or s not in (0, 1, 2) for s in [*prior_scores, score]):
        raise ValueError("Scores must be integers from 0 to 2")
    window = [*prior_scores, score][-3:]
    if len(window) < 3:
        return level, 0, None, "warmup"
    mastery = Fraction(sum(window), 6)
    if arm == "static":
        return 1, 0, mastery, "static"
    target = band(mastery)
    direction = (target > level) - (target < level)
    if direction and direction == streak:
        return level + direction, 0, mastery, "fade" if direction > 0 else "restore"
    return level, direction, mastery, "confirm" if direction else "hold"

