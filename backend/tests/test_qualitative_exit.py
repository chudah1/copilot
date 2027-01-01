"""An opinion is evidence to consider, not proof of a personal decision."""
import pytest

from app.services.qualitative_exit import requires_review


@pytest.mark.parametrize("exit_condition", [
    "I'd exit if flying with them started to feel impersonal to me.",
    "I'd sell if I ever felt the service was impersonal.",
    "I'm done if the new service strikes me as impersonal.",
    "I'd let go if I lost my personal connection.",
    "I would leave if I lost confidence in how they treat staff.",
    "I'd be done if I stopped trusting the founders.",
    "I would pull out if I lost faith in the people running it.",
])
def test_public_opinions_cannot_establish_a_private_exit(exit_condition):
    event = "Passengers say the new service feels impersonal."
    assert requires_review({"break1": exit_condition}, event)


def test_subjective_motivation_does_not_override_observable_exit():
    assert not requires_review({"break1": "I sell if customers lose trust and cancel their contracts."},
                               "Customers lost trust and cancelled their contracts.")
    assert not requires_review(
        {"why1": "The people feel like family to me.", "break1": "The last route closing is enough for me to exit."},
        "The airline has closed its last route.")
    assert not requires_review(
        {"break1": "I'm out if passengers tell the regulator the service feels unsafe."},
        "Passengers told the regulator the service feels unsafe.")


@pytest.mark.parametrize("status,review", [
    ("It remains on the licensed register.", True),
    ("It is still on the licensed service register.", True),
    ("It has been struck off the licensed service register.", False),
    ("It is still on a separate marketing register.", False),
    ("It is no longer on the licensed service register but still supplies maintenance.", False),
])
def test_losing_preference_does_not_prove_loss_of_a_required_status(status, review):
    cited = {"must1": "They should keep their top ranking.",
             "break1": "Removal from the licensed service register ends my case."}
    assert requires_review(cited, "The operator was downgraded. " + status) is review


def test_a_different_authorisation_or_an_explicit_exception_can_survive_a_breach():
    assert not requires_review(
        {"break1": "I'm out on loss of the UK route licence."},
        "The UK regulator revoked the UK route licence. It retains its EU route licence.")
    assert not requires_review(
        {"break1": "I'd sell if they lose their rail licence even if they keep the ferry permit."},
        "The rail licence was withdrawn. The ferry division still holds the ferry permit.")
    assert not requires_review(
        {"break1": "I'd sell if they lose the operating permit."},
        "The operator still hasn't renewed its operating permit. The permit has lapsed.")
