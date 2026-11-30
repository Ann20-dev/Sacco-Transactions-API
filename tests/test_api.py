from decimal import Decimal


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_create_member(client):
    resp = client.post("/members", json={"full_name": "Jane Wanjiku", "phone": "+254711111111"})
    assert resp.status_code == 201
    body = resp.json()
    assert body["member_number"].startswith("SAC-")
    assert Decimal(body["balance"]) == Decimal("0")


def test_create_member_rejects_bad_phone(client):
    resp = client.post("/members", json={"full_name": "Jane", "phone": "not-a-phone"})
    assert resp.status_code == 422


def test_deposit_then_balance(client, member):
    resp = client.post(f"/members/{member['id']}/deposit", json={"amount": "1500.50"})
    assert resp.status_code == 201
    assert resp.json()["type"] == "DEPOSIT"
    assert Decimal(resp.json()["balance_after"]) == Decimal("1500.50")

    resp = client.get(f"/members/{member['id']}/balance")
    assert resp.status_code == 200
    assert Decimal(resp.json()["balance"]) == Decimal("1500.50")


def test_withdraw_reduces_balance(client, member):
    client.post(f"/members/{member['id']}/deposit", json={"amount": "1000"})
    resp = client.post(f"/members/{member['id']}/withdraw", json={"amount": "400"})
    assert resp.status_code == 201
    assert Decimal(resp.json()["balance_after"]) == Decimal("600")


def test_withdraw_insufficient_funds(client, member):
    client.post(f"/members/{member['id']}/deposit", json={"amount": "100"})
    resp = client.post(f"/members/{member['id']}/withdraw", json={"amount": "500"})
    assert resp.status_code == 400
    assert resp.json()["detail"] == "Insufficient funds"
    balance = client.get(f"/members/{member['id']}/balance").json()["balance"]
    assert Decimal(balance) == Decimal("100")


def test_non_positive_amount_rejected(client, member):
    for amount in ("0", "-50"):
        resp = client.post(f"/members/{member['id']}/deposit", json={"amount": amount})
        assert resp.status_code == 422


def test_unknown_member_returns_404(client):
    assert client.get("/members/9999/balance").status_code == 404
    assert client.post("/members/9999/deposit", json={"amount": "10"}).status_code == 404


def test_transaction_history(client, member):
    client.post(f"/members/{member['id']}/deposit", json={"amount": "200"})
    client.post(f"/members/{member['id']}/withdraw", json={"amount": "50"})
    resp = client.get(f"/members/{member['id']}/transactions")
    assert [t["type"] for t in resp.json()] == ["WITHDRAWAL", "DEPOSIT"]


def test_metrics_exposed(client, member):
    client.post(f"/members/{member['id']}/deposit", json={"amount": "10"})
    resp = client.get("/metrics")
    assert resp.status_code == 200
    text = resp.text
    assert "http_requests_total" in text
    assert 'sacco_transactions_total{outcome="success",type="deposit"}' in text
    # Route templates, not raw IDs, are used as labels.
    assert 'path="/members/{member_id}/deposit"' in text
