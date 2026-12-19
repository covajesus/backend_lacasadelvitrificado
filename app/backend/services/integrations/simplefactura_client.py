"""Cliente HTTP para integración SimpleFactura."""

from urllib.parse import quote

import requests


class SimpleFacturaClient:
    BASE_URL = "https://api.simplefactura.cl"
    EMISOR_RUT = "77176777-K"
    BRANCH_NAME = "Casa Matriz"
    BRANCH_PATH_FALLBACK = "Casa_Matriz"
    PRODUCTION_ENVIRONMENT = 1
    CREDIT_NOTE_REASON_CUSTOMER_CLAIM = 2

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

    def issue_credit_note(self, access_token: str, payload: dict, reason: int | None = None) -> dict:
        motivo = int(reason if reason is not None else self.CREDIT_NOTE_REASON_CUSTOMER_CLAIM)
        headers = self._auth_headers(access_token)
        branch_candidates = [self.BRANCH_NAME, self.BRANCH_PATH_FALLBACK]
        last_result = {"status_code": 0, "body": {"message": "No se pudo emitir la nota de crédito"}}

        for branch in branch_candidates:
            url = (
                f"{self.BASE_URL}/invoiceCreditDebitNotesV2/"
                f"{quote(branch, safe='')}/{motivo}"
            )
            response = requests.post(url, json=payload, headers=headers, timeout=45)
            try:
                body = response.json()
            except ValueError:
                body = {"message": response.text}
            last_result = {"status_code": response.status_code, "body": body}
            if response.status_code == 200:
                return last_result
            message = str(body.get("message") or body.get("errors") or response.text or "").lower()
            if "sucursal" not in message and response.status_code not in (404, 500):
                return last_result
        return last_result
