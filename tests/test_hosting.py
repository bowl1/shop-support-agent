"""Hosting boundaries that matter for independently deployed frontend/API."""
import importlib
from unittest.mock import Mock
from fastapi.testclient import TestClient
from app import database_auth


def test_database_auth_refreshes_token_for_each_new_connection(monkeypatch):
    credential = Mock()
    credential.get_token.side_effect = [Mock(token='first'), Mock(token='second')]
    monkeypatch.setattr(database_auth, 'database_credential', lambda: credential)
    params = {}
    database_auth.supply_database_token(None, None, [], params)
    assert params['password'] == 'first'
    database_auth.supply_database_token(None, None, [], params)
    assert params['password'] == 'second'
    credential.get_token.assert_called_with(database_auth.SCOPE)


def test_cors_preflight_and_quota_response(monkeypatch):
    import app.main as main
    monkeypatch.setenv('FRONTEND_ORIGINS', 'https://support.example.com')
    monkeypatch.setenv('DEMO_DAILY_REQUEST_LIMIT', '0')
    importlib.reload(main)
    try:
        client = TestClient(main.app)
        headers = {'Origin': 'https://support.example.com',
                   'Access-Control-Request-Method': 'POST',
                   'Access-Control-Request-Headers': 'authorization,content-type'}
        response = client.options('/api/chat', headers=headers)
        assert response.status_code == 200
        assert response.headers['access-control-allow-origin'] == headers['Origin']
        response = client.post('/api/chat', json={'message': 'Hello'}, headers={'Origin': headers['Origin']})
        assert response.status_code == 429
        assert response.headers['access-control-allow-origin'] == headers['Origin']
        headers['Origin'] = 'https://untrusted.example.com'
        response = client.options('/api/chat', headers=headers)
        assert response.status_code == 400
        assert 'access-control-allow-origin' not in response.headers
    finally:
        monkeypatch.undo()
        importlib.reload(main)
