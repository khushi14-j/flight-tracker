from datetime import date, timedelta

from sqlalchemy import func, select

from app.models import RouteQuery


def body(**overrides):
    b = {
        "origin": "del",
        "dest": "BOM",
        "depart_date": (date.today() + timedelta(days=30)).isoformat(),
        "contact": "tg:1",
        "rule_type": "below",
        "threshold": 400000,
    }
    b.update(overrides)
    return b


def test_same_route_is_shared_across_users(client, session_factory):
    a = client.post("/watches", json=body(contact="tg:1"))
    b = client.post("/watches", json=body(contact="tg:2"))
    assert a.status_code == b.status_code == 201
    assert a.json()["route_query_id"] == b.json()["route_query_id"]
    with session_factory() as s:
        assert s.scalar(select(func.count()).select_from(RouteQuery)) == 1


def test_one_way_and_return_are_different_routes(client):
    a = client.post("/watches", json=body())
    ret = (date.today() + timedelta(days=35)).isoformat()
    b = client.post("/watches", json=body(return_date=ret))
    assert a.json()["route_query_id"] != b.json()["route_query_id"]


def test_validation(client):
    assert client.post("/watches", json=body(dest="DEL")).status_code == 422
    assert client.post("/watches", json=body(depart_date="2020-01-01")).status_code == 422
    assert client.post("/watches", json=body(rule_type="drop_pct", threshold=150)).status_code == 422
    assert client.post("/watches", json=body(origin="DELHI")).status_code == 422


def test_list_and_delete(client):
    w = client.post("/watches", json=body()).json()
    assert len(client.get("/watches", params={"contact": "tg:1"}).json()) == 1
    assert client.delete(f"/watches/{w['id']}").status_code == 204
    assert client.get("/watches", params={"contact": "tg:1"}).json() == []
    assert client.delete("/watches/999").status_code == 404


def test_route_prices_404(client):
    assert client.get("/routes/999/prices").status_code == 404


def test_direct_only_is_a_separate_route(client):
    a = client.post("/watches", json=body())
    b = client.post("/watches", json=body(max_stops=0))
    assert a.json()["route_query_id"] != b.json()["route_query_id"]
    assert client.post("/watches", json=body(max_stops=5)).status_code == 422
