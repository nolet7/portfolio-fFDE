import httpx


class CustomerSystems:
    def __init__(self, claims_url, payments_url):
        self.claims_url = claims_url
        self.payments_url = payments_url

    def claim(self, tenant, claim_id):
        response = httpx.get(f"{self.claims_url}/claims/{tenant}/{claim_id}", timeout=3)
        response.raise_for_status()
        return response.json()

    def payment(self, key, payload):
        response = httpx.put(f"{self.payments_url}/payments/{key}", json=payload, timeout=3)
        response.raise_for_status()
        return response.json()
