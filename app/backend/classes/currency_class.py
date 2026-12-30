from app.backend.db.models import CurrencyModel
from app.backend.services.crud.base_domain_service import BaseDomainService


class CurrencyClass(BaseDomainService):
    @staticmethod
    def _serialize_row(currency):
        return {
            "currency_id": currency.currency_id,
            "currency": currency.currency,
            "currency_symbol": currency.currency_symbol,
        }

    def get_list(self):
        query = (
            self.db.query(
                CurrencyModel.currency_id,
                CurrencyModel.currency,
                CurrencyModel.currency_symbol,
            )
            .order_by(CurrencyModel.currency_id)
        )
        return self.list_wrapped(query, self._serialize_row)
