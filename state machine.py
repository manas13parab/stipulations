from .models import Incident, State

S = State
TRANSITIONS = {
    S.UNVERIFIED: {S.PROBABLE, S.CONFIRMED, S.FALSE_POSITIVE},
    S.PROBABLE: {S.CONFIRMED, S.FALSE_POSITIVE},
    S.CONFIRMED: {S.RESPONDING, S.FALSE_POSITIVE},
    S.RESPONDING: {S.CONTAINED},
    S.CONTAINED: {S.CLOSURE_PENDING, S.REIGNITED},
    S.CLOSURE_PENDING: {S.CLOSED, S.REIGNITED},
    S.CLOSED: {S.REIGNITED},
    S.REIGNITED: {S.RESPONDING},
    S.FALSE_POSITIVE: set(),            # terminal
}

ROLES_ALLOWED = {
    S.PROBABLE: {"system", "verifier", "officer"},
    S.CONFIRMED: {"system", "verifier", "officer"},
    S.RESPONDING: {"officer", "responder"},
    S.CONTAINED: {"officer", "responder"},
    S.CLOSURE_PENDING: {"officer", "responder"},
    S.CLOSED: {"verifier", "officer"},
    S.FALSE_POSITIVE: {"verifier", "officer"},
    S.REIGNITED: {"officer", "responder", "verifier"},
}


class InvalidTransition(Exception):
    pass


def transition(inc: Incident, new: State, actor: str, role: str) -> State:
    """Validate and apply a state change. Raises InvalidTransition on any violation."""
    if new not in TRANSITIONS[inc.state]:
        raise InvalidTransition(f"{inc.state.value} -> {new.value} is not allowed")
    if role not in ROLES_ALLOWED[new]:
        raise InvalidTransition(f"role '{role}' cannot move an incident to {new.value}")
    if new is S.CLOSED:
        if actor == inc.contained_by:
            raise InvalidTransition("closSure must be verified by someone other than "
                                    "the person who declared containment")
        if inc.conflict:
            raise InvalidTransition("unresolved conflicting reports block closure")
    if new is S.CONTAINED:
        inc.contained_by = actor
    inc.state = new
    return new