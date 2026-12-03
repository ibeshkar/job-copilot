# What: tests for the profile, preferences and onboarding endpoints.
# Why: the web app's first-run guidance is derived from what is saved on the server, per
#      user; these tests pin the status steps, the validation messages per field, and that
#      one user's profile is never another's.

from tests.api_helpers import API, PROFILE, api  # noqa: F401


def test_onboarding_status_follows_what_is_saved(api) -> None:  # noqa: F811
    client = api.client
    status = client.get(f"{API}/profile/onboarding").json()
    assert (status["has_profile"], status["has_documents"], status["is_ready"]) == (
        False,
        False,
        False,
    )
    assert status["next_step"] == "profile" and status["message"]
    assert [s["id"] for s in status["steps"]] == ["profile", "documents", "preferences"]

    saved = client.put(f"{API}/profile", json=PROFILE)
    assert saved.status_code == 200
    assert saved.json()["profile"]["email"] == "alex.novak@example.com"
    status = client.get(f"{API}/profile/onboarding").json()
    assert status["has_profile"] is True and status["next_step"] == "documents"

    api.set_up()
    status = client.get(f"{API}/profile/onboarding").json()
    assert status["is_ready"] is True and status["next_step"] is None
    assert status["document_count"] == 2 and status["chunk_count"] == 2
    assert status["message"] == ""


def test_profile_validation_names_each_wrong_field(api) -> None:  # noqa: F811
    response = api.client.put(
        f"{API}/profile",
        json={**PROFILE, "email": "not-an-email", "target_roles": [], "phone": "12"},
    )

    error = response.json()["error"]
    assert response.status_code == 422 and error["code"] == "invalid_input"
    assert {"email", "target_roles", "phone"} <= set(error["fields"])
    assert api.client.get(f"{API}/profile").json()["profile"] is None  # nothing was saved


def test_preferences_save_tone_and_reset(api) -> None:  # noqa: F811
    client = api.client
    saved = client.put(
        f"{API}/profile/preferences",
        json={"tone": "formal", "letter_length": "short", "deal_breakers": ["Night shifts"]},
    )
    assert saved.status_code == 200 and saved.json()["tone"] == "formal"
    assert client.get(f"{API}/profile/onboarding").json()["has_preferences"] is True

    tone = client.put(f"{API}/profile/preferences/tone", json={"tone": "concise"}).json()
    assert tone["tone"] == "concise" and tone["letter_length"] == "short"  # the rest is kept

    bad = client.put(f"{API}/profile/preferences/tone", json={"tone": "shouty"})
    assert bad.status_code == 422 and "tone" in bad.json()["error"]["fields"]

    reset = client.delete(f"{API}/profile/preferences").json()
    assert reset["tone"] == "friendly" and reset["deal_breakers"] == []


def test_profiles_are_private_to_their_user(api) -> None:  # noqa: F811
    api.client.put(f"{API}/profile", json=PROFILE)
    bob = api.second_user()

    assert bob.get(f"{API}/profile").json()["profile"] is None
    assert bob.get(f"{API}/profile/onboarding").json()["has_profile"] is False

    bob.put(f"{API}/profile", json={**PROFILE, "name": "Bob Builder", "email": "bob@example.com"})
    assert bob.delete(f"{API}/profile").status_code == 204
    assert api.client.get(f"{API}/profile").json()["profile"]["name"] == "Alex Novak"


def test_demo_persona_fills_in_what_is_missing_once(api) -> None:  # noqa: F811
    client = api.client
    demo = client.get(f"{API}/profile/demo").json()
    assert demo["profile"]["name"] == "Alex Novak" and demo["files"]

    first = client.post(f"{API}/profile/demo", headers={"Idempotency-Key": "demo-1"})
    assert first.status_code == 202 and first.json()["status"] == "succeeded"
    assert set(first.json()["result"]["added"]) == set(demo["files"])
    assert client.get(f"{API}/profile/onboarding").json()["is_ready"] is True

    again = client.post(f"{API}/profile/demo", headers={"Idempotency-Key": "demo-1"})
    assert again.json()["id"] == first.json()["id"] and again.json()["deduplicated"] is True
