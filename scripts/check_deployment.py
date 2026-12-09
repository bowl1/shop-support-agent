"""Wait for a deployed API and verify that seeded PostgreSQL data is readable."""
import os
import time
import httpx

url = os.environ['API_URL'].rstrip('/')
for attempt in range(24):
    try:
        with httpx.Client(timeout=30) as client:
            client.get(url + '/health').raise_for_status()
            response = client.get(url + '/api/scenarios')
            response.raise_for_status()
            assert response.json(), 'No scenarios returned'
        print('API and seeded database verified.')
        break
    except (httpx.HTTPError, AssertionError):
        if attempt == 23:
            raise
        time.sleep(10)
