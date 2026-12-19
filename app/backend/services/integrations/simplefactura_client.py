"""Cliente HTTP para integración SimpleFactura."""

import requests


class SimpleFacturaClient:
    BASE_URL = "https://api.simplefactura.cl"
    EMISOR_RUT = "77176777-K"
    BRANCH_NAME = "Casa Matriz"
    PRODUCTION_ENVIRONMENT = 1

    def fetch_token(self, email: str, password: str) -> dict:
        response = requests.post(
            f"{self.BASE_URL}/token",
            json={"email": email, "password": password},
            headers={"Content-Type": "application/json"},
            timeout=30,
        )
        response.raise_for_status()
        return response.json()

    def is_token_valid(self, access_token: str) -> bool:
        response = requests.get(
            f"{self.BASE_URL}/token/expire",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=30,
        )
        return response.status_code == 200

    def _auth_headers(self, access_token: str) -> dict:
        return {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        }

    def build_dte_payload(self, folio: int, dte_type_code: int) -> dict:
        return {
            "credenciales": {
                "rutEmisor": self.EMISOR_RUT,
                "nombreSucursal": self.BRANCH_NAME,
            },
            "dteReferenciadoExterno": {
                "folio": int(folio),
                "codigoTipoDte": int(dte_type_code),
                "ambiente": self.PRODUCTION_ENVIRONMENT,
            },
        }

    def fetch_issued_traces(self, access_token: str, folio: int, dte_type_code: int) -> dict:
        payload = self.build_dte_payload(folio, dte_type_code)
        response = requests.post(
            f"{self.BASE_URL}/dte/trazasIssued",
            json=payload,
            headers=self._auth_headers(access_token),
            timeout=30,
        )
        try:
            body = response.json()
        except ValueError:
            body = {"message": response.text}
        return {"status_code": response.status_code, "body": body}

    def fetch_issued_documents(
        self,
        access_token: str,
        folio: int,
        dte_type_code: int,
        date_from: str,
        date_to: str,
    ) -> dict:
        payload = {
            "credenciales": {
                "rutEmisor": self.EMISOR_RUT,
                "nombreSucursal": self.BRANCH_NAME,
            },
            "ambiente": self.PRODUCTION_ENVIRONMENT,
            "folio": int(folio),
            "codigoTipoDte": int(dte_type_code),
            "desde": date_from,
            "hasta": date_to,
        }
        response = requests.post(
            f"{self.BASE_URL}/documentsIssued",
            json=payload,
            headers=self._auth_headers(access_token),
            timeout=30,
        )
        try:
            body = response.json()
        except ValueError:
            body = {"message": response.text}
        return {"status_code": response.status_code, "body": body}

    def fetch_pdf(self, access_token: str, folio: int, dte_type_code: int) -> requests.Response:
        payload = self.build_dte_payload(folio, dte_type_code)
        headers = self._auth_headers(access_token)
        response = requests.post(
            f"{self.BASE_URL}/dte/pdf",
            json=payload,
            headers=headers,
            timeout=45,
        )
        if response.status_code == 200 and response.content[:4] == b"%PDF":
            return response

        fallback = requests.post(
            f"{self.BASE_URL}/getPdf",
            json=payload,
            headers=headers,
            timeout=45,
        )
        return fallback
