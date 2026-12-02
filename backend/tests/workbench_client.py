"""Test-only authenticated client which uses the production login flow."""
from fastapi.testclient import TestClient
from quant_workbench.infrastructure.auth import DEFAULT_PASSWORD, DEFAULT_USERNAME


class AuthenticatedClient(TestClient):
    def __enter__(self):
        super().__enter__()
        try:
            headers = {'Origin': f'http://{self.base_url.host}:5173'}
            response = self.post('/api/v1/auth/login', headers=headers, json={
                'username': DEFAULT_USERNAME,
                'password': DEFAULT_PASSWORD,
            })
            assert response.status_code == 200, response.text
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise
