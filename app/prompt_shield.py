"""Azure Prompt Shields: no local bypass and no raw text logging."""
import logging
import os
import time
import httpx

log = logging.getLogger(__name__)


class ShieldUnavailable(Exception):
    pass


class PromptShield:
    def check(self, message: str, trace_id: str) -> bool:
        start = time.monotonic()
        endpoint = os.getenv('CONTENT_SAFETY_ENDPOINT', '').rstrip('/')
        key = os.getenv('CONTENT_SAFETY_KEY')
        status = 'unavailable'
        error_type = 'none'
        try:
            if not endpoint:
                raise ShieldUnavailable()
            headers = {'Content-Type': 'application/json'}
            if key:
                headers['Ocp-Apim-Subscription-Key'] = key
            else:
                from azure.identity import DefaultAzureCredential
                headers['Authorization'] = 'Bearer ' + DefaultAzureCredential().get_token(
                    'https://cognitiveservices.azure.com/.default').token
            with httpx.Client(timeout=float(os.getenv('PROMPT_SHIELD_TIMEOUT_SECONDS', '5'))) as client:
                response = client.post(endpoint + '/contentsafety/text:shieldPrompt',
                    params={'api-version': os.getenv('CONTENT_SAFETY_API_VERSION', '2024-09-01')},
                    headers=headers, json={'userPrompt': message, 'documents': []})
                response.raise_for_status()
                attack = response.json()['userPromptAnalysis']['attackDetected']
                if type(attack) is not bool:
                    raise ValueError('Invalid shield response')
                status = 'blocked' if attack else 'passed'
                return attack
        except Exception as exc:
            error_type = type(exc).__name__
            raise ShieldUnavailable() from None
        finally:
            log.info('shield trace_id=%s status=%s latency_ms=%d error_type=%s', trace_id, status,
                     (time.monotonic() - start) * 1000, error_type)
            from opentelemetry import trace
            current = trace.get_current_span()
            current.set_attribute('shield.status', status)
            current.set_attribute('shield.latency_ms', (time.monotonic()-start)*1000)
            current.set_attribute('shield.error_type', error_type)
