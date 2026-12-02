"""Who may see and do what, checked through the real HTTP stack and database."""
from app.tests.integration.helpers import login_headers, make_employee, make_user
from app.tests.integration.test_full_flow import API, MANAGER, PRIYA, RAHUL, create_meeting_with_audio, setup_people


async def test_meeting_detail_lists_participants_and_audio(client, sessions):
    """Regression: GET /meetings/{id} used to answer 500 for everyone (a lazy='raise' relationship was read)."""
    people = await setup_people(sessions)
    manager = await login_headers(client, MANAGER)
    meeting_id = await create_meeting_with_audio(client, manager, people)
    for who in (manager, await login_headers(client, RAHUL)):  # the manager and a participant
        r = await client.get(f"{API}/meetings/{meeting_id}", headers=who)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["id"] == meeting_id and body["has_audio"] is True and body["recording_consent_confirmed"] is True
        assert {p["employee_id"] for p in body["participants"]} == {str(p.id) for p in people}


async def test_anonymous_calls_are_rejected(client):
    for path in ("/meetings", "/tasks", "/employees", "/dashboard"):
        r = await client.get(f"{API}{path}")
        assert r.status_code == 401, path


async def test_an_employee_cannot_use_manager_or_admin_functions(client, sessions):
    people = await setup_people(sessions)
    employee = await login_headers(client, RAHUL)
    assert (await client.post(f"{API}/meetings", headers=employee, json={"title": "x"})).status_code == 403
    assert (await client.get(f"{API}/employees", headers=employee)).status_code == 403
    assert (await client.post(f"{API}/employees", headers=employee, json={
        "employee_code": "X1", "full_name": "Eve", "email": "eve@test.example.com"})).status_code == 403
    assert (await client.get(f"{API}/admin/settings", headers=employee)).status_code == 403


async def test_a_meeting_is_hidden_from_people_who_were_not_in_it(client, sessions):
    anita, rahul, priya = await setup_people(sessions)
    manager = await login_headers(client, MANAGER)
    meeting_id = await create_meeting_with_audio(client, manager, (anita, rahul))  # Priya was not invited
    outsider = await login_headers(client, PRIYA)
    assert (await client.get(f"{API}/meetings/{meeting_id}", headers=outsider)).status_code == 404
    for sub in ("transcript", "tasks", "decisions", "mom", "speakers", "status"):
        assert (await client.get(f"{API}/meetings/{meeting_id}/{sub}", headers=outsider)).status_code in (403, 404), sub
    assert (await client.get(f"{API}/meetings", headers=outsider)).json()["total"] == 0


async def test_a_deactivated_user_loses_access_immediately(client, sessions):
    await setup_people(sessions)
    headers = await login_headers(client, RAHUL)
    assert (await client.get(f"{API}/auth/me", headers=headers)).status_code == 200
    from sqlalchemy import update

    from app.models import User
    async with sessions() as db:
        await db.execute(update(User).where(User.email == RAHUL).values(is_active=False))
        await db.commit()
    assert (await client.get(f"{API}/auth/me", headers=headers)).status_code == 401
