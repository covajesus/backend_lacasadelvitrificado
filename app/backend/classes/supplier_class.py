from datetime import datetime

from fastapi import HTTPException

from app.backend.db.models import CurrencyModel, SupplierModel
from app.backend.services.crud.base_domain_service import BaseDomainService


class SupplierClass(BaseDomainService):
    def _currency_id_by_code(self, currency_code):
        currency = (
            self.db.query(CurrencyModel.currency_id)
            .filter(CurrencyModel.currency == currency_code)
            .first()
        )
        return int(currency.currency_id) if currency else None

    def _resolve_currency_id(self, currency_id, supplier_type_id):
        try:
            parsed_id = int(currency_id) if currency_id is not None else None
        except (TypeError, ValueError):
            parsed_id = None
        if parsed_id:
            exists = (
                self.db.query(CurrencyModel.currency_id)
                .filter(CurrencyModel.currency_id == parsed_id)
                .first()
            )
            if exists:
                return parsed_id
        default_code = "EUR" if int(supplier_type_id or 2) == 1 else "CLP"
        return self._currency_id_by_code(default_code)

    @staticmethod
    def _serialize_row(supplier):
        return {
            "id": supplier.id,
            "identification_number": supplier.identification_number,
            "supplier": supplier.supplier,
            "address": supplier.address,
            "supplier_type_id": int(getattr(supplier, "supplier_type_id", None) or 2),
            "currency_id": getattr(supplier, "currency_id", None),
            "currency": getattr(supplier, "currency", None),
            "currency_symbol": getattr(supplier, "currency_symbol", None),
            "added_date": supplier.added_date.strftime("%Y-%m-%d %H:%M:%S")
            if supplier.added_date
            else None,
        }

    def _supplier_query(self):
        return (
            self.db.query(
                SupplierModel.id,
                SupplierModel.identification_number,
                SupplierModel.supplier,
                SupplierModel.address,
                SupplierModel.supplier_type_id,
                SupplierModel.currency_id,
                CurrencyModel.currency,
                CurrencyModel.currency_symbol,
                SupplierModel.added_date,
            )
            .outerjoin(CurrencyModel, CurrencyModel.currency_id == SupplierModel.currency_id)
            .order_by(SupplierModel.id)
        )

    def get_all(self, page=0, items_per_page=10):
        return self.list_query(
            self._supplier_query(),
            page=page,
            items_per_page=items_per_page,
            serialize_row=self._serialize_row,
        )

    def get_list(self, page=0, items_per_page=10):
        result = self.list_wrapped(self._supplier_query(), self._serialize_row)
        if isinstance(result, dict) and result.get("data") == []:
            return {"status": "error", "message": "No data found"}
        return result

    def store(self, supplier_inputs):
        try:
            return self._store(supplier_inputs)
        except Exception as e:
            self.db.rollback()
            raise HTTPException(status_code=500, detail=f"Error: {str(e)}") from e

    def _store(self, supplier_inputs):
        supplier_type_id = 1 if int(getattr(supplier_inputs, "supplier_type_id", 2) or 2) == 1 else 2
        new_supplier = SupplierModel(
            identification_number=supplier_inputs.identification_number,
            supplier=supplier_inputs.supplier,
            address=supplier_inputs.address,
            supplier_type_id=supplier_type_id,
            currency_id=self._resolve_currency_id(
                getattr(supplier_inputs, "currency_id", None),
                supplier_type_id,
            ),
            added_date=datetime.now(),
            updated_date=datetime.now(),
        )
        self.db.add(new_supplier)
        self.db.commit()
        self.db.refresh(new_supplier)
        return {"status": "Proveedor registrado exitosamente.", "supplier_id": new_supplier.id}

    def update(self, id, supplier_inputs):
        existing_supplier = self.db.query(SupplierModel).filter(SupplierModel.id == id).one_or_none()
        if not existing_supplier:
            return "No data found"
        return self.safe(lambda: self._update(existing_supplier, supplier_inputs), rollback=True)

    def _update(self, existing_supplier, supplier_inputs):
        supplier_type_id = 1 if int(getattr(supplier_inputs, "supplier_type_id", 2) or 2) == 1 else 2
        existing_supplier.identification_number = supplier_inputs.identification_number
        existing_supplier.supplier = supplier_inputs.supplier
        existing_supplier.address = supplier_inputs.address
        existing_supplier.supplier_type_id = supplier_type_id
        existing_supplier.currency_id = self._resolve_currency_id(
            getattr(supplier_inputs, "currency_id", None),
            supplier_type_id,
        )
        existing_supplier.updated_date = datetime.utcnow()
        self.db.commit()
        self.db.refresh(existing_supplier)
        return "Supplier updated successfully"

    def get(self, id):
        return self.safe(
            lambda: self.get_or_error(
                self._supplier_query().filter(SupplierModel.id == id).first(),
                data_key="supplier_data",
                serialize=self._serialize_row,
            )
        )

    def delete(self, id):
        return self.delete_entity(SupplierModel, id)
