from .models import Observation

PROBABLE_AT = 0.3
CONFIRMED_AT = 0.6


def compute_confidence(obs: list[Observation]) -> float:
    """0.2 for the first source, +0.2 per extra independent source type,
    +0.05 per repeat from a type (max +0.15), +0.3 for field confirmation,
    all scaled by average source reliability. Capped at 1.0."""
    if not obs:
        return 0.0
    types = {o.source for o in obs}
    score = 0.2 + 0.2 * (len(types) - 1)
    score += min(0.15, 0.05 * (len(obs) - len(types)))
    if any(o.field_confirmed for o in obs):
        score += 0.3
    score *= sum(o.reliability for o in obs) / len(obs)
    return round(min(1.0, score), 3)