from app.backend.db.models import SaleModel, CustomerModel, SettingModel, RegionModel, CommuneModel, SaleProductModel, ProductModel, InventoryModel, UnitMeasureModel, SupplierModel, CategoryModel, LotItemModel, LotModel, InventoryMovementModel, LogsModel
from datetime import datetime, timedelta
from app.backend.classes.setting_class import SettingClass
from app.backend.services.integrations.simplefactura_client import SimpleFacturaClient
from sqlalchemy import func
import requests
import json
import os
import re
from fastapi import HTTPException
from fastapi.responses import Response

class DteClass:
    SII_EPR_MARKERS = (
        "envio procesado",
        "envío procesado",
        "aceptado",
    )
    SII_REJECTED_MARKERS = (
        "rechaz",
    )

    def __init__(self, db):
        self.db = db
        self._simplefactura = SimpleFacturaClient()


    def generate_dte(self, id):
        sale = self.db.query(SaleModel).filter(SaleModel.id == id).first()
        
        if not sale:
            print(f"[ERROR DTE] Venta {id} no encontrada")
            return 0

        customer = self.db.query(CustomerModel).filter(CustomerModel.id == sale.customer_id).first()
        
        if not customer:
            print(f"[ERROR DTE] Cliente no encontrado para la venta {id}")
            return 0

        commune = self.db.query(CommuneModel).filter(CommuneModel.id == customer.commune_id).first()
        region = self.db.query(RegionModel).filter(RegionModel.id == customer.region_id).first()
        
        # Validar que commune y region existan (necesarios para facturas)
        is_boleta_doc = sale.dte_type_id in (1, 39)
        if not commune and not is_boleta_doc:
            print(f"[ERROR DTE] Comuna no encontrada para el cliente {customer.id}")
            return 0
        
        if not region and not is_boleta_doc:
            print(f"[ERROR DTE] Región no encontrada para el cliente {customer.id}")
            return 0

        validate_token = SettingClass(self.db).validate_token()

        setting_data = SettingClass(self.db).get(1)

        if validate_token == 0:
            SettingClass(self.db).get_simplefactura_token()
            token = setting_data["setting_data"]["simplefactura_token"]
        else:
            token = setting_data["setting_data"]["simplefactura_token"]

        sales_products = self.db.query(
            SaleProductModel,
            ProductModel
        ).join(
            ProductModel, SaleProductModel.product_id == ProductModel.id
        ).filter(SaleProductModel.sale_id == id).all()

        if not sales_products or len(sales_products) == 0:
            print(f"[ERROR DTE] No se encontraron productos para la venta {id}")
            print(f"[ERROR DTE] Verificando productos sin join...")
            # Verificar si hay productos sin join para debug
            products_check = self.db.query(SaleProductModel).filter(SaleProductModel.sale_id == id).all()
            print(f"[ERROR DTE] Productos encontrados sin join: {len(products_check) if products_check else 0}")
            if products_check:
                for p in products_check:
                    print(f"[ERROR DTE] - Producto ID: {p.product_id}, Quantity: {p.quantity}, Price: {p.price}, Inventory Movement ID: {p.inventory_movement_id}")
            return 0
        
        print(f"[DEBUG DTE] Se encontraron {len(sales_products)} productos para la venta {id}")

        added_date_str = sale.added_date.strftime("%Y-%m-%d")
        due_date = (sale.added_date + timedelta(days=30)).strftime('%Y-%m-%d')

        # Construir el detalle con todos los productos
        items = []
        for idx, (sp, product) in enumerate(sales_products, start=1):
            items.append({
                "NroLinDet": idx,
                "NmbItem": product.product,  # o product.product si ese es el campo correcto
                "QtyItem": sp.quantity,
                "UnmdItem": "un",  # puedes cambiar la unidad si es necesario
                "PrcItem": int(sp.price),  # precio unitario sin IVA
                "MontoItem": int(int(sp.price) * int(sp.quantity))  # monto total línea
            })

        if sale.shipping_method_id == 2:
            subtotal = sale.subtotal + sale.shipping_cost
        else:
            subtotal = sale.subtotal

        print(f"[DEBUG DTE] Generando DTE para venta {id}")
        print(f"[DEBUG DTE] dte_type_id en venta: {sale.dte_type_id}")
        # Interno: 1=Boleta, 2=Factura | legacy SII: 39=Boleta, 33=Factura
        is_boleta = sale.dte_type_id in (1, 39)
        if is_boleta:
            print(f"[DEBUG DTE] Generando BOLETA (dte_type_id = {sale.dte_type_id})")
            # Armar el payload
            payload = {
                "Documento": {
                    "Encabezado": {
                        "IdDoc": {
                            "TipoDTE": 39,
                            "FchEmis": added_date_str,
                            "FchVenc": due_date,
                        },
                        "Emisor": {
                            "RUTEmisor": "77176777-K",
                            "RznSocEmisor": "Vitrificados Chile Compaaañia Limitada",
                            "GiroEmisor": "VENTA AL POR MENOR DE ARTICULOS DE FERRETERIA Y MATERIALES DE CONSTRUCCION",
                            "DirOrigen": "Santiago",
                            "CmnaOrigen": "Santiago"
                        },
                        "Receptor": {
                            "RUTRecep": customer.identification_number,
                            "RznSocRecep": customer.social_reason
                        },
                        "Totales": {
                            "MntNeto": round(subtotal),
                            "IVA": round(sale.tax),
                            "MntTotal": round(sale.total)
                        }
                    },
                    "Detalle": items
                }
            }

            headers = {
                'Authorization': f'Bearer {token}',
                'Content-Type': 'application/json'
            }
         
            response = requests.post(
                'https://api.simplefactura.cl/invoiceV2/Casa_Matriz',
                data=json.dumps(payload),
                headers=headers
            )

            print(f"[DEBUG BOLETA] Response status: {response.status_code}")
            print(f"[DEBUG BOLETA] Response text: {response.text}")
            
            # Guardar log de la respuesta (truncar a 255 caracteres si es necesario)
            try:
                log_message = f"BOLETA - Venta ID: {id} | Status: {response.status_code} | Response: {response.text} | Payload: {json.dumps(payload)}"
                if len(log_message) > 255:
                    log_message = log_message[:252] + "..."
                
                log_entry = LogsModel(
                    log=log_message,
                    added_date=datetime.now(),
                    updated_date=datetime.now()
                )
                self.db.add(log_entry)
                self.db.commit()
            except Exception as log_error:
                print(f"[ERROR] No se pudo guardar log: {str(log_error)}")
                self.db.rollback()

            if response.status_code == 200:
                try:
                    # Obtener el folio de la respuesta
                    response_data = response.json()
                    print(f"[DEBUG BOLETA] Response data completa: {response_data}")
                    # El folio está dentro del campo 'data'
                    data_section = response_data.get('data', {})
                    folio = data_section.get('folio', None)
                    print(f"[DEBUG BOLETA] Folio obtenido: {folio}")
                    
                    if folio:
                        print(f"[DEBUG BOLETA] DTE generado exitosamente con folio: {folio}")
                        return folio
                    else:
                        print("[DEBUG BOLETA] No se pudo obtener el folio de la respuesta")
                        print(f"[DEBUG BOLETA] Estructura de data: {data_section}")
                        return 0
                except Exception as e:
                    print(f"[ERROR BOLETA] Error parseando respuesta JSON: {str(e)}")
                    print(f"[ERROR BOLETA] Response text: {response.text}")
                    return 0
            else:
                print(f"[DEBUG BOLETA] Error en la respuesta: {response.status_code}")
                print(f"[DEBUG BOLETA] Response text: {response.text}")
                try:
                    error_data = response.json()
                    print(f"[DEBUG BOLETA] Error data: {error_data}")
                except:
                    pass
                return 0
        else:
            print(f"[DEBUG DTE] Generando FACTURA (dte_type_id != 1, valor: {sale.dte_type_id})")
            payload = {
                "Documento": {
                    "Encabezado": {
                        "IdDoc": {
                            "TipoDTE": 33,
                            "FchEmis": added_date_str,
                            "FchVenc": due_date,
                        },
                        "Emisor": {
                            "RUTEmisor": "77176777-K",
                            "RznSoc": "Vitrificados Chile Compañia Limitada",
                            "GiroEmis": "VENTA AL POR MENOR DE ARTICULOS DE FERRETERIA Y MATERIALES DE CONSTRUCCION",
                            "DirOrigen": "Santiago",
                            "CmnaOrigen": "Santiago"
                        },
                        "Receptor": {
                            "RUTRecep": customer.identification_number,
                            "RznSocRecep": customer.social_reason,
                            "CorreoRecep": customer.email if customer.email else "",
                            "DirRecep": customer.address if customer.address else "",
                            "GiroRecep": customer.activity if customer.activity else "",
                            "CmnaRecep": commune.commune if commune else "",
                            "CiudadRecep": region.region if region else ""
                        },
                        "Totales": {
                            "MntNeto": round(subtotal),
                            "IVA": round(sale.tax),
                            "MntTotal": round(sale.total)
                        }
                    },
                    "Detalle": items
                }
            }

            headers = {
                'Authorization': f'Bearer {token}',
                'Content-Type': 'application/json'
            }
         
            response = requests.post(
                'https://api.simplefactura.cl/invoiceV2/Casa_Matriz',
                data=json.dumps(payload),
                headers=headers
            )

            print(f"[DEBUG FACTURA] Response status: {response.status_code}")
            print(f"[DEBUG FACTURA] Response text: {response.text}")
            
            # Guardar log de la respuesta (truncar a 255 caracteres si es necesario)
            try:
                log_message = f"FACTURA - Venta ID: {id} | Status: {response.status_code} | Response: {response.text} | Payload: {json.dumps(payload)}"
                if len(log_message) > 255:
                    log_message = log_message[:252] + "..."
                
                log_entry = LogsModel(
                    log=log_message,
                    added_date=datetime.now(),
                    updated_date=datetime.now()
                )
                self.db.add(log_entry)
                self.db.commit()
            except Exception as log_error:
                print(f"[ERROR] No se pudo guardar log: {str(log_error)}")
                self.db.rollback()

            if response.status_code == 200:
                try:
                    # Obtener el folio de la respuesta
                    response_data = response.json()
                    print(f"[DEBUG FACTURA] Response data completa: {response_data}")
                    # El folio está dentro del campo 'data'
                    data_section = response_data.get('data', {})
                    folio = data_section.get('folio', None)
                    print(f"[DEBUG FACTURA] Folio obtenido: {folio}")
                    
                    if folio:
                        print(f"[DEBUG FACTURA] DTE generado exitosamente con folio: {folio}")
                        return folio
                    else:
                        print("[DEBUG FACTURA] No se pudo obtener el folio de la respuesta")
                        print(f"[DEBUG FACTURA] Estructura de data: {data_section}")
                        return 0
                except Exception as e:
                    print(f"[ERROR FACTURA] Error parseando respuesta JSON: {str(e)}")
                    print(f"[ERROR FACTURA] Response text: {response.text}")
                    return 0
            else:
                print(f"[DEBUG FACTURA] Error en la respuesta: {response.status_code}")
                print(f"[DEBUG FACTURA] Response text: {response.text}")
                try:
                    error_data = response.json()
                    print(f"[DEBUG FACTURA] Error data: {error_data}")
                except:
                    pass
                return 0

    def _normalize_rut(self, value) -> str:
        return re.sub(r"[^0-9kK]", "", str(value or "")).upper()

    def _sii_dte_type_code(self, dte_type_id) -> int:
        if dte_type_id in (1, 39):
            return 39
        return 33

    def _document_label(self, dte_type_id) -> str:
        return "boleta" if self._sii_dte_type_code(dte_type_id) == 39 else "factura"

    def _get_simplefactura_token(self) -> str:
        setting_class = SettingClass(self.db)
        if setting_class.validate_token() == 0:
            setting_class.get_simplefactura_token()
        setting_data = setting_class.get(1)
        token = (setting_data or {}).get("setting_data", {}).get("simplefactura_token")
        if not token:
            raise HTTPException(status_code=502, detail="No hay token de SimpleFactura disponible")
        return token

    def _flatten_trace_text(self, value) -> str:
        if value is None:
            return ""
        if isinstance(value, str):
            return value
        if isinstance(value, dict):
            parts = []
            for key in ("descripcion", "description", "estado", "status", "glosa", "message", "detalle"):
                if value.get(key):
                    parts.append(str(value.get(key)))
            if not parts:
                parts = [str(item) for item in value.values() if item not in (None, "")]
            return " ".join(parts)
        if isinstance(value, list):
            return " ".join(self._flatten_trace_text(item) for item in value)
        return str(value)

    def _status_text_is_rejected(self, text: str) -> bool:
        lowered = (text or "").lower()
        if any(marker in lowered for marker in self.SII_REJECTED_MARKERS):
            return True
        return bool(re.search(r"\b(rch|rfr|rsc|rct)\b", lowered))

    def _status_text_is_epr(self, text: str) -> bool:
        lowered = (text or "").lower()
        if re.search(r"\bepr\b", lowered):
            return True
        return any(marker in lowered for marker in self.SII_EPR_MARKERS)

    def classify_sii_status(self, traces_body) -> str:
        payload = traces_body
        if isinstance(traces_body, dict):
            payload = traces_body.get("data", traces_body)

        full_text = self._flatten_trace_text(payload)
        if isinstance(traces_body, dict):
            full_text = f"{full_text} {self._flatten_trace_text(traces_body)}"

        items = payload if isinstance(payload, list) else [payload]
        latest_text = ""
        for item in reversed(items):
            latest_text = self._flatten_trace_text(item)
            if latest_text:
                break

        if self._status_text_is_epr(full_text):
            return "EPR"
        if self._status_text_is_rejected(latest_text) or self._status_text_is_rejected(full_text):
            return "REJECTED"
        return "PENDING"

    def _classify_issued_document(self, document: dict) -> str:
        text = f"{document.get('estadoSII') or ''} {document.get('estado') or ''}"
        if self._status_text_is_epr(text):
            return "EPR"
        if self._status_text_is_rejected(text):
            return "REJECTED"
        return "PENDING"

    def _lookup_issued_folio_status(self, folio: int, dte_type_code: int, added, token: str) -> str:
        reference_date = added or datetime.now()
        listed = self._simplefactura.fetch_issued_documents(
            token,
            folio=int(folio),
            dte_type_code=int(dte_type_code),
            date_from=(reference_date - timedelta(days=2)).strftime("%Y-%m-%d"),
            date_to=datetime.now().strftime("%Y-%m-%d"),
        )
        if listed["status_code"] != 200:
            return ""
        body = listed["body"]
        data = body.get("data") if isinstance(body, dict) else body
        if not isinstance(data, list):
            return ""

        expected_type = int(dte_type_code)
        expected_folio = int(folio)
        for document in data:
            if not isinstance(document, dict):
                continue
            try:
                document_folio = int(document.get("folio") or 0)
            except (TypeError, ValueError):
                continue
            if document_folio != expected_folio:
                continue
            document_type = str(
                document.get("tipoDte")
                or document.get("tipoDTE")
                or document.get("codigoTipoDte")
                or ""
            )
            type_digits = re.sub(r"\D", "", document_type)
            if type_digits and int(type_digits) != expected_type:
                continue
            return self._classify_issued_document(document)
        return ""

    def _lookup_issued_document_status(self, sale: SaleModel, token: str) -> str:
        return self._lookup_issued_folio_status(
            int(sale.folio),
            self._sii_dte_type_code(sale.dte_type_id),
            sale.added_date,
            token,
        )

    def _traces_are_epr(self, traces_body) -> bool:
        return self.classify_sii_status(traces_body) == "EPR"

    def _assert_sale_access(self, sale: SaleModel, session_user) -> None:
        rol_id = getattr(session_user, "rol_id", None)
        if rol_id in (1, 2, 6):
            return
        customer = self.db.query(CustomerModel).filter(CustomerModel.id == sale.customer_id).first()
        user_rut = self._normalize_rut(getattr(session_user, "rut", None))
        customer_rut = self._normalize_rut(getattr(customer, "identification_number", None) if customer else None)
        if not user_rut or user_rut != customer_rut:
            raise HTTPException(status_code=403, detail="No tiene permiso para descargar este documento")

    def refresh_sale_sii_status(self, sale: SaleModel, token: str | None = None) -> str:
        if not sale.folio:
            sale.sii_status = None
            return ""
        access_token = token or self._get_simplefactura_token()
        status = self._lookup_issued_document_status(sale, access_token)
        if status != "EPR":
            traces = self._simplefactura.fetch_issued_traces(
                access_token,
                int(sale.folio),
                self._sii_dte_type_code(sale.dte_type_id),
            )
            if traces["status_code"] == 200:
                traces_status = self.classify_sii_status(traces["body"])
                if traces_status == "EPR" or not status:
                    status = traces_status
            elif not status:
                raise RuntimeError("No se pudo consultar el estado SII del documento")
        if not status:
            status = "PENDING"
        sale.sii_status = status
        sale.updated_date = datetime.now()
        self.db.commit()
        return status

    def get_sale_sii_status(self, sale_id: int, session_user=None) -> dict:
        sale = self.db.query(SaleModel).filter(SaleModel.id == sale_id).first()
        if not sale:
            raise HTTPException(status_code=404, detail="Pedido no encontrado")
        if session_user is not None:
            self._assert_sale_access(sale, session_user)

        current = (sale.sii_status or "").upper()
        if sale.folio and current not in ("EPR", "REJECTED"):
            try:
                current = self.refresh_sale_sii_status(sale)
            except Exception as exc:
                print(f"[SII_STATUS] Error venta {sale.id}: {exc}")
                current = current or "PENDING"

        credit_note_status = (sale.credit_note_sii_status or "").upper()
        if sale.credit_note_folio and credit_note_status not in ("EPR", "REJECTED"):
            try:
                credit_note_status = self.refresh_credit_note_sii_status(sale)
            except Exception as exc:
                print(f"[SII_STATUS] Error NC venta {sale.id}: {exc}")
                credit_note_status = credit_note_status or "PENDING"

        return {
            "sale_id": sale.id,
            "folio": sale.folio or 0,
            "dte_type_id": sale.dte_type_id,
            "sii_status": current or None,
            "credit_note_folio": sale.credit_note_folio or 0,
            "credit_note_sii_status": credit_note_status or None,
        }

    def refresh_sales_sii_statuses(self, sale_ids: list[int], session_user=None) -> list[dict]:
        import time

        results = []
        unique_ids = []
        for sale_id in sale_ids:
            if sale_id not in unique_ids:
                unique_ids.append(sale_id)

        for idx, sale_id in enumerate(unique_ids[:10]):
            if idx > 0:
                time.sleep(0.6)
            try:
                results.append(self.get_sale_sii_status(sale_id, session_user))
            except HTTPException as exc:
                if exc.status_code in (403, 404):
                    results.append({"sale_id": sale_id, "folio": 0, "sii_status": None, "error": exc.detail})
                    continue
                raise
        return results

    def sync_pending_sii_statuses(self, limit: int = 20) -> dict:
        import time
        from sqlalchemy import or_

        sales = (
            self.db.query(SaleModel)
            .filter(SaleModel.folio.isnot(None), SaleModel.folio != 0)
            .filter(or_(SaleModel.sii_status.is_(None), SaleModel.sii_status == "", SaleModel.sii_status == "PENDING"))
            .order_by(SaleModel.id.desc())
            .limit(limit)
            .all()
        )
        credit_note_sales = (
            self.db.query(SaleModel)
            .filter(SaleModel.credit_note_folio.isnot(None), SaleModel.credit_note_folio != 0)
            .filter(
                or_(
                    SaleModel.credit_note_sii_status.is_(None),
                    SaleModel.credit_note_sii_status == "",
                    SaleModel.credit_note_sii_status == "PENDING",
                )
            )
            .order_by(SaleModel.id.desc())
            .limit(limit)
            .all()
        )
        token = self._get_simplefactura_token() if sales or credit_note_sales else None
        updated = 0
        epr = 0
        rejected = 0
        pending = 0
        errors = 0
        details = []

        for idx, sale in enumerate(sales):
            try:
                if idx > 0:
                    time.sleep(1.2)
                status = self.refresh_sale_sii_status(sale, token)
                updated += 1
                if status == "EPR":
                    epr += 1
                elif status == "REJECTED":
                    rejected += 1
                else:
                    pending += 1
                details.append({"sale_id": sale.id, "folio": sale.folio, "sii_status": status})
            except Exception as exc:
                errors += 1
                details.append({"sale_id": sale.id, "folio": sale.folio, "error": str(exc)})
                print(f"[SII_STATUS] Error venta {sale.id}: {exc}")

        for idx, sale in enumerate(credit_note_sales):
            try:
                if sales or idx > 0:
                    time.sleep(1.2)
                status = self.refresh_credit_note_sii_status(sale, token)
                updated += 1
                if status == "EPR":
                    epr += 1
                elif status == "REJECTED":
                    rejected += 1
                else:
                    pending += 1
                details.append({
                    "sale_id": sale.id,
                    "credit_note_folio": sale.credit_note_folio,
                    "credit_note_sii_status": status,
                })
            except Exception as exc:
                errors += 1
                details.append({
                    "sale_id": sale.id,
                    "credit_note_folio": sale.credit_note_folio,
                    "error": str(exc),
                })
                print(f"[SII_STATUS] Error NC venta {sale.id}: {exc}")

        return {
            "status": "success",
            "processed": len(sales) + len(credit_note_sales),
            "updated": updated,
            "epr": epr,
            "rejected": rejected,
            "pending": pending,
            "errors": errors,
            "details": details,
        }

    def _assert_sii_epr(self, sale: SaleModel, token: str) -> None:
        if (sale.sii_status or "").upper() == "EPR":
            return
        try:
            status = self.refresh_sale_sii_status(sale, token)
        except Exception:
            raise HTTPException(
                status_code=409,
                detail="No se pudo consultar el estado SII del documento. Intente nuevamente.",
            )
        if status != "EPR":
            raise HTTPException(
                status_code=409,
                detail="El documento aún no está en estado EPR en el SII. Espere a que el envío sea procesado para descargarlo.",
            )

    def _pdf_response(self, sale: SaleModel, token: str) -> Response:
        folio = int(sale.folio)
        dte_type_code = self._sii_dte_type_code(sale.dte_type_id)
        self._assert_sii_epr(sale, token)

        response = self._simplefactura.fetch_pdf(token, folio, dte_type_code)
        if response.status_code != 200 or not response.content:
            raise HTTPException(
                status_code=502,
                detail="SimpleFactura no pudo generar el PDF del documento.",
            )
        if response.content[:4] != b"%PDF":
            raise HTTPException(
                status_code=502,
                detail="SimpleFactura no devolvió un PDF válido.",
            )

        label = self._document_label(sale.dte_type_id)
        filename = f"{label}_{folio}.pdf"
        return Response(
            content=response.content,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f"attachment; filename={filename}",
                "Content-Type": "application/pdf",
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0",
            },
        )

    def get_sale_pdf_bytes(self, sale: SaleModel):
        """Devuelve el PDF del DTE si el SII ya lo dejó en EPR."""
        if not sale or not sale.folio:
            return None, "Este pedido aún no tiene boleta o factura emitida"
        try:
            token = self._get_simplefactura_token()
            self._assert_sii_epr(sale, token)
            folio = int(sale.folio)
            dte_type_code = self._sii_dte_type_code(sale.dte_type_id)
            response = self._simplefactura.fetch_pdf(token, folio, dte_type_code)
        except HTTPException as pdf_error:
            detail = pdf_error.detail if isinstance(pdf_error.detail, str) else "No se pudo obtener el PDF del documento."
            return None, detail
        except Exception as pdf_error:
            print(f"[DTE_PDF] sale {getattr(sale, 'id', None)}: {pdf_error}")
            return None, "No se pudo obtener el PDF de la boleta o factura."
        if response.status_code != 200 or not response.content or response.content[:4] != b"%PDF":
            return None, "SimpleFactura no devolvió un PDF válido."
        filename = f"{self._document_label(sale.dte_type_id)}_{folio}.pdf"
        return response.content, filename

    def download_by_sale(self, sale_id: int, session_user=None):
        sale = self.db.query(SaleModel).filter(SaleModel.id == sale_id).first()
        if not sale:
            raise HTTPException(status_code=404, detail="Pedido no encontrado")
        if session_user is not None:
            self._assert_sale_access(sale, session_user)
        if not sale.folio:
            raise HTTPException(status_code=409, detail="Este pedido aún no tiene boleta o factura emitida")
        token = self._get_simplefactura_token()
        return self._pdf_response(sale, token)

    def download(self, folio, session_user=None):
        """
        Descarga el PDF del DTE por folio, solo si el SII lo tiene en EPR.
        """
        sale = self.db.query(SaleModel).filter(SaleModel.folio == folio).first()
        if not sale:
            raise HTTPException(status_code=404, detail="DTE no encontrado")
        if session_user is not None:
            self._assert_sale_access(sale, session_user)
        token = self._get_simplefactura_token()
        return self._pdf_response(sale, token)

    def refresh_credit_note_sii_status(self, sale: SaleModel, token: str | None = None) -> str:
        if not sale.credit_note_folio:
            sale.credit_note_sii_status = None
            return ""
        access_token = token or self._get_simplefactura_token()
        status = self._lookup_issued_folio_status(
            int(sale.credit_note_folio),
            61,
            sale.updated_date or sale.added_date,
            access_token,
        )
        if status != "EPR":
            traces = self._simplefactura.fetch_issued_traces(
                access_token,
                int(sale.credit_note_folio),
                61,
            )
            if traces["status_code"] == 200:
                traces_status = self.classify_sii_status(traces["body"])
                if traces_status == "EPR" or not status:
                    status = traces_status
            elif not status:
                raise RuntimeError("No se pudo consultar el estado SII de la nota de crédito")
        if not status:
            status = "PENDING"
        sale.credit_note_sii_status = status
        sale.updated_date = datetime.now()
        self.db.commit()
        return status

    def _assert_credit_note_epr(self, sale: SaleModel, token: str) -> None:
        if (sale.credit_note_sii_status or "").upper() == "EPR":
            return
        try:
            status = self.refresh_credit_note_sii_status(sale, token)
        except Exception:
            raise HTTPException(
                status_code=409,
                detail="No se pudo consultar el estado SII de la nota de crédito. Intente nuevamente.",
            )
        if status != "EPR":
            raise HTTPException(
                status_code=409,
                detail="La nota de crédito aún no está en estado EPR en el SII. Espere a que el envío sea procesado para descargarla.",
            )

    def download_credit_note_by_sale(self, sale_id: int, session_user=None):
        sale = self.db.query(SaleModel).filter(SaleModel.id == sale_id).first()
        if not sale:
            raise HTTPException(status_code=404, detail="Pedido no encontrado")
        if session_user is not None:
            self._assert_sale_access(sale, session_user)
        if not sale.credit_note_folio:
            raise HTTPException(status_code=409, detail="Este pedido aún no tiene nota de crédito")
        token = self._get_simplefactura_token()
        self._assert_credit_note_epr(sale, token)

        response = self._simplefactura.fetch_pdf(token, int(sale.credit_note_folio), 61)
        if response.status_code != 200 or not response.content:
            raise HTTPException(
                status_code=502,
                detail="SimpleFactura no pudo generar el PDF de la nota de crédito.",
            )
        if response.content[:4] != b"%PDF":
            raise HTTPException(
                status_code=502,
                detail="SimpleFactura no devolvió un PDF válido.",
            )

        filename = f"nota_credito_{sale.credit_note_folio}.pdf"
        return Response(
            content=response.content,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f"attachment; filename={filename}",
                "Content-Type": "application/pdf",
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0",
            },
        )

    def _assert_credit_note_permission(self, session_user) -> None:
        rol_id = getattr(session_user, "rol_id", None)
        if rol_id not in (1, 2):
            raise HTTPException(status_code=403, detail="No tiene permiso para generar notas de crédito")

    def _sale_document_subtotal(self, sale: SaleModel):
        if sale.shipping_method_id == 2:
            return (sale.subtotal or 0) + (sale.shipping_cost or 0)
        return sale.subtotal or 0

    def _sale_dte_items(self, sale_id: int) -> list[dict]:
        sales_products = (
            self.db.query(SaleProductModel, ProductModel)
            .join(ProductModel, SaleProductModel.product_id == ProductModel.id)
            .filter(SaleProductModel.sale_id == sale_id)
            .all()
        )
        items = []
        for idx, (sale_product, product) in enumerate(sales_products, start=1):
            quantity = int(sale_product.quantity or 0)
            price = int(sale_product.price or 0)
            items.append({
                "NroLinDet": idx,
                "NmbItem": product.product,
                "QtyItem": quantity,
                "UnmdItem": "un",
                "PrcItem": price,
                "MontoItem": price * quantity,
            })
        return items

    def _credit_note_preview_products(self, sale_id: int) -> list[dict]:
        sales_products = (
            self.db.query(SaleProductModel, ProductModel)
            .join(ProductModel, SaleProductModel.product_id == ProductModel.id)
            .filter(SaleProductModel.sale_id == sale_id)
            .all()
        )
        from app.backend.classes.inventory_stock import stock_sum_for_product

        products = []
        for sale_product, product in sales_products:
            quantity = int(sale_product.quantity or 0)
            price = float(sale_product.price or 0)
            products.append({
                "product_id": sale_product.product_id,
                "product": product.product or "Producto",
                "quantity": quantity,
                "price": price,
                "line_total": price * quantity,
                "stock": int(stock_sum_for_product(self.db, sale_product.product_id) or 0),
            })
        return products

    def _credit_note_block_reason(self, sale: SaleModel, refresh_status: bool = False) -> str:
        if not sale.folio:
            return "Este pedido aún no tiene boleta o factura emitida."
        if sale.credit_note_folio:
            return f"Este pedido ya tiene la nota de crédito N° {sale.credit_note_folio}."
        if sale.status_id not in (2, 4):
            return "Solo se puede generar nota de crédito en pedidos en proceso o entregados."
        status = (sale.sii_status or "").upper()
        if refresh_status and status not in ("EPR", "REJECTED"):
            try:
                status = self.refresh_sale_sii_status(sale)
            except Exception:
                status = status or "PENDING"
        if status == "REJECTED":
            return "El documento fue rechazado por el SII. No se puede generar la nota de crédito."
        if status != "EPR":
            label = self._document_label(sale.dte_type_id)
            return f"La {label} aún no está en EPR en el SII. Espere a que el envío sea procesado."
        return ""

    def preview_credit_note(self, sale_id: int, session_user=None) -> dict:
        sale = self.db.query(SaleModel).filter(SaleModel.id == sale_id).first()
        if not sale:
            raise HTTPException(status_code=404, detail="Pedido no encontrado")
        if session_user is not None:
            self._assert_credit_note_permission(session_user)
            self._assert_sale_access(sale, session_user)

        from app.backend.classes.sale_class import SaleClass

        subtotal, tax, total = SaleClass(self.db)._resolve_sale_totals(
            sale.id, sale.subtotal, sale.tax, sale.total
        )
        products = self._credit_note_preview_products(sale.id)
        block_reason = self._credit_note_block_reason(sale, refresh_status=True)
        customer = self.db.query(CustomerModel).filter(CustomerModel.id == sale.customer_id).first()
        return {
            "sale_id": sale.id,
            "customer_id": sale.customer_id,
            "customer_name": customer.social_reason if customer else "",
            "folio": sale.folio or 0,
            "dte_type_id": sale.dte_type_id,
            "document_label": self._document_label(sale.dte_type_id),
            "sii_status": sale.sii_status,
            "credit_note_folio": sale.credit_note_folio or 0,
            "subtotal": subtotal,
            "tax": tax,
            "shipping_cost": sale.shipping_cost or 0,
            "shipping_method_id": sale.shipping_method_id,
            "default_shipping_cost": SaleClass(self.db).get_shipping_cost(),
            "total": total,
            "products": products,
            "can_generate": block_reason == "",
            "block_reason": block_reason,
        }

    def _build_credit_note_payload(self, sale: SaleModel) -> dict:
        customer = self.db.query(CustomerModel).filter(CustomerModel.id == sale.customer_id).first()
        if not customer:
            raise HTTPException(status_code=409, detail="No se encontró el cliente del pedido")

        commune = self.db.query(CommuneModel).filter(CommuneModel.id == customer.commune_id).first()
        region = self.db.query(RegionModel).filter(RegionModel.id == customer.region_id).first()
        items = self._sale_dte_items(sale.id)
        if not items:
            raise HTTPException(status_code=409, detail="El pedido no tiene productos para devolver")

        today = datetime.now().strftime("%Y-%m-%d")
        reference_date = (sale.added_date or datetime.now()).strftime("%Y-%m-%d")
        referenced_type = str(self._sii_dte_type_code(sale.dte_type_id))
        document_label = self._document_label(sale.dte_type_id)
        subtotal = self._sale_document_subtotal(sale)

        return {
            "Documento": {
                "Encabezado": {
                    "IdDoc": {
                        "TipoDTE": 61,
                        "FchEmis": today,
                        "FchVenc": today,
                    },
                    "Emisor": {
                        "RUTEmisor": "77176777-K",
                        "RznSoc": "Vitrificados Chile Compañia Limitada",
                        "GiroEmis": "VENTA AL POR MENOR DE ARTICULOS DE FERRETERIA Y MATERIALES DE CONSTRUCCION",
                        "DirOrigen": "Santiago",
                        "CmnaOrigen": "Santiago",
                    },
                    "Receptor": {
                        "RUTRecep": customer.identification_number,
                        "RznSocRecep": customer.social_reason,
                        "CorreoRecep": customer.email if customer.email else "",
                        "DirRecep": customer.address if customer.address else "",
                        "GiroRecep": customer.activity if customer.activity else "",
                        "CmnaRecep": commune.commune if commune else "",
                        "CiudadRecep": region.region if region else "",
                    },
                    "Totales": {
                        "MntNeto": round(subtotal),
                        "IVA": round(sale.tax or 0),
                        "MntTotal": round(sale.total or 0),
                    },
                },
                "Detalle": items,
                "Referencia": [
                    {
                        "NroLinRef": 1,
                        "TpoDocRef": referenced_type,
                        "FolioRef": str(sale.folio),
                        "FchRef": reference_date,
                        "CodRef": 1,
                        "RazonRef": f"Anula {document_label} {sale.folio}",
                    }
                ],
            }
        }

    def _extract_simplefactura_folio(self, body) -> int:
        if not isinstance(body, dict):
            return 0
        data_section = body.get("data", body)
        if isinstance(data_section, dict):
            folio = data_section.get("folio") or data_section.get("Folio")
            try:
                return int(folio or 0)
            except (TypeError, ValueError):
                return 0
        return 0

    def _simplefactura_error_message(self, body, fallback: str) -> str:
        if isinstance(body, dict):
            for key in ("message", "detail", "errors"):
                value = body.get(key)
                if value:
                    return str(value)
        if body:
            return str(body)
        return fallback

    def generate_credit_note(self, sale_id: int, session_user=None) -> dict:
        sale = self.db.query(SaleModel).filter(SaleModel.id == sale_id).first()
        if not sale:
            raise HTTPException(status_code=404, detail="Pedido no encontrado")
        if session_user is not None:
            self._assert_credit_note_permission(session_user)
            self._assert_sale_access(sale, session_user)

        block_reason = self._credit_note_block_reason(sale, refresh_status=True)
        if block_reason:
            raise HTTPException(status_code=409, detail=block_reason)

        payload = self._build_credit_note_payload(sale)
        token = self._get_simplefactura_token()
        issued = self._simplefactura.issue_credit_note(token, payload)
        body = issued.get("body")
        status_code = issued.get("status_code")

        try:
            log_message = (
                f"NC - Venta ID: {sale.id} | Status: {status_code} | "
                f"Response: {body} | Payload: {json.dumps(payload)}"
            )
            if len(log_message) > 255:
                log_message = log_message[:252] + "..."
            self.db.add(LogsModel(log=log_message, added_date=datetime.now(), updated_date=datetime.now()))
            self.db.commit()
        except Exception as log_error:
            print(f"[ERROR] No se pudo guardar log NC: {str(log_error)}")
            self.db.rollback()

        if status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=self._simplefactura_error_message(
                    body, "SimpleFactura no pudo emitir la nota de crédito."
                ),
            )

        credit_note_folio = self._extract_simplefactura_folio(body)
        if not credit_note_folio:
            raise HTTPException(
                status_code=502,
                detail="SimpleFactura emitió la nota de crédito, pero no devolvió el folio.",
            )

        sale.credit_note_folio = credit_note_folio
        sale.credit_note_sii_status = "PENDING"
        sale.updated_date = datetime.now()
        self.db.commit()

        from app.backend.classes.sale_class import SaleClass

        reverse_result = SaleClass(self.db).reverse(sale.id)
        sale = self.db.query(SaleModel).filter(SaleModel.id == sale_id).first()
        sale.status_id = 3
        sale.updated_date = datetime.now()
        self.db.commit()

        inventory_ok = reverse_result == "Inventory reversed successfully"
        message = (
            f"Nota de crédito N° {credit_note_folio} generada. "
            "Los productos volvieron al inventario."
        )
        if not inventory_ok:
            message = (
                f"Nota de crédito N° {credit_note_folio} generada, "
                "pero no se pudieron devolver todos los productos al inventario."
            )

        return {
            "sale_id": sale.id,
            "credit_note_folio": credit_note_folio,
            "status_id": sale.status_id,
            "inventory_returned": inventory_ok,
            "message": message,
        }

    def _original_document_type_id(self, dte_type_id) -> int:
        if dte_type_id in (1, 2, 33, 39):
            return int(dte_type_id)
        return 1 if self._sii_dte_type_code(dte_type_id) == 39 else 2

    def _latest_public_sale_price(self, product_id: int) -> float:
        price = (
            self.db.query(func.max(LotItemModel.public_sale_price))
            .filter(LotItemModel.product_id == product_id)
            .scalar()
        )
        return float(price or 0)

    def _original_sale_product_maps(self, sale_id: int) -> tuple[dict, dict]:
        rows = self.db.query(SaleProductModel).filter(SaleProductModel.sale_id == sale_id).all()
        quantities = {}
        prices = {}
        for row in rows:
            product_id = int(row.product_id)
            quantities[product_id] = quantities.get(product_id, 0) + int(row.quantity or 0)
            prices[product_id] = float(row.price or 0)
        return quantities, prices

    def _resolve_exchange_lines(self, sale: SaleModel, products) -> tuple[list[dict], dict]:
        if not products:
            raise HTTPException(status_code=400, detail="Debe dejar al menos un producto en el nuevo pedido")

        original_quantities, original_prices = self._original_sale_product_maps(sale.id)
        merged = {}
        for item in products:
            product_id = int(getattr(item, "product_id", 0) or 0)
            quantity = int(getattr(item, "quantity", 0) or 0)
            if product_id <= 0 or quantity <= 0:
                continue
            merged[product_id] = merged.get(product_id, 0) + quantity

        if not merged:
            raise HTTPException(status_code=400, detail="Debe dejar al menos un producto en el nuevo pedido")

        lines = []
        for product_id, quantity in merged.items():
            product = self.db.query(ProductModel).filter(ProductModel.id == product_id).first()
            if not product:
                raise HTTPException(status_code=409, detail=f"No se encontró el producto {product_id}")
            price = original_prices.get(product_id)
            if price is None:
                price = self._latest_public_sale_price(product_id)
            if price <= 0:
                raise HTTPException(
                    status_code=409,
                    detail=f"El producto {product.product} no tiene precio de venta",
                )
            lines.append({
                "product_id": product_id,
                "product": product.product or "Producto",
                "quantity": quantity,
                "price": int(round(price)),
            })
        return lines, original_quantities

    def _assert_exchange_stock(self, lines: list[dict], original_quantities: dict) -> None:
        from app.backend.classes.inventory_stock import stock_sum_for_product
        from app.backend.classes.sale_class import SaleClass

        sale_class = SaleClass(self.db)
        failed = []
        for line in lines:
            product_id = line["product_id"]
            needed = sale_class._order_qty_to_base_units(product_id, line["quantity"])
            returning = sale_class._order_qty_to_base_units(
                product_id, original_quantities.get(product_id, 0)
            )
            available = int(stock_sum_for_product(self.db, product_id) or 0) + int(returning or 0)
            if needed > available:
                failed.append(line["product"])
        if failed:
            raise HTTPException(
                status_code=409,
                detail="No hay productos en stock",
            )

    def _resolve_exchange_shipping(self, sale: SaleModel, shipping_method_id=None) -> tuple[int, float]:
        from app.backend.classes.sale_class import SaleClass

        method_id = int(shipping_method_id or sale.shipping_method_id or 1)
        if method_id not in (1, 2):
            method_id = 1
        if method_id != 2:
            return 1, 0.0
        shipping_cost = float(sale.shipping_cost or 0) if sale.shipping_method_id == 2 else 0.0
        if shipping_cost <= 0:
            shipping_cost = float(SaleClass(self.db).get_shipping_cost() or 0)
        return 2, shipping_cost

    def _exchange_totals(
        self, sale: SaleModel, lines: list[dict], shipping_method_id=None
    ) -> tuple[float, float, float, float, int]:
        subtotal = float(sum(int(line["price"]) * int(line["quantity"]) for line in lines))
        method_id, shipping_cost = self._resolve_exchange_shipping(sale, shipping_method_id)
        tax_base = subtotal + shipping_cost
        tax = tax_base * 0.19
        total = tax_base + tax
        return subtotal, tax, total, shipping_cost, method_id

    def _create_exchange_sale(self, original: SaleModel, lines: list[dict], shipping_method_id=None) -> SaleModel:
        subtotal, tax, total, shipping_cost, method_id = self._exchange_totals(
            original, lines, shipping_method_id
        )
        new_sale = SaleModel(
            customer_id=original.customer_id,
            shipping_method_id=method_id,
            dte_type_id=self._original_document_type_id(original.dte_type_id),
            dte_status_id=1,
            status_id=1,
            folio=0,
            subtotal=subtotal,
            tax=tax,
            shipping_cost=shipping_cost,
            total=total,
            payment_support=original.payment_support,
            delivery_address=original.delivery_address,
            coupon_code=None,
            added_date=datetime.now(),
            updated_date=datetime.now(),
        )
        self.db.add(new_sale)
        self.db.flush()
        for line in lines:
            self.db.add(
                SaleProductModel(
                    sale_id=new_sale.id,
                    product_id=line["product_id"],
                    inventory_movement_id=None,
                    inventory_id=None,
                    lot_item_id=None,
                    quantity=line["quantity"],
                    price=line["price"],
                )
            )
        self.db.commit()
        self.db.refresh(new_sale)
        return new_sale

    def _issue_exchange_dte(self, sale: SaleModel) -> int:
        import time

        time.sleep(1.2)
        folio = self.generate_dte(sale.id)
        if not folio:
            return 0
        sale.folio = folio
        sale.sii_status = "PENDING"
        sale.updated_date = datetime.now()
        self.db.commit()

        customer = self.db.query(CustomerModel).filter(CustomerModel.id == sale.customer_id).first()
        if customer and customer.phone:
            try:
                from app.backend.classes.whatsapp_class import WhatsappClass

                dte_type = "Boleta Electrónica" if sale.dte_type_id in (1, 39) else "Factura Electrónica"
                WhatsappClass(self.db).send_dte(
                    customer_phone=customer.phone,
                    dte_type=dte_type,
                    folio=sale.folio,
                    date=sale.added_date.strftime("%d-%m-%Y"),
                    amount=int(sale.total or 0),
                    dynamic_value=sale.folio,
                    sale_id=sale.id,
                )
            except Exception as whatsapp_error:
                print(f"[EXCHANGE] WhatsApp DTE no enviado: {whatsapp_error}")
        return int(folio)

    def generate_exchange(self, sale_id: int, products, session_user=None, shipping_method_id=None) -> dict:
        sale = self.db.query(SaleModel).filter(SaleModel.id == sale_id).first()
        if not sale:
            raise HTTPException(status_code=404, detail="Pedido no encontrado")
        if session_user is not None:
            self._assert_credit_note_permission(session_user)
            self._assert_sale_access(sale, session_user)

        block_reason = self._credit_note_block_reason(sale, refresh_status=True)
        if block_reason:
            raise HTTPException(status_code=409, detail=block_reason)

        lines, original_quantities = self._resolve_exchange_lines(sale, products)
        self._assert_exchange_stock(lines, original_quantities)

        original_dte_type_id = self._original_document_type_id(sale.dte_type_id)
        document_label = self._document_label(original_dte_type_id)
        credit_note = self.generate_credit_note(sale_id, session_user)
        sale = self.db.query(SaleModel).filter(SaleModel.id == sale_id).first()

        try:
            new_sale = self._create_exchange_sale(sale, lines, shipping_method_id)
        except Exception as create_error:
            raise HTTPException(
                status_code=500,
                detail=(
                    f"Nota de crédito N° {credit_note['credit_note_folio']} generada, "
                    f"pero no se pudo crear el nuevo pedido: {create_error}"
                ),
            )

        from app.backend.classes.sale_class import SaleClass

        change_result = SaleClass(self.db).change_status(new_sale.id, 2)
        if isinstance(change_result, dict) and change_result.get("status") == "error":
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Nota de crédito N° {credit_note['credit_note_folio']} generada y pedido "
                    f"N° {new_sale.id} creado, pero no se pudo descontar inventario: "
                    f"{change_result.get('message')}"
                ),
            )

        new_sale = self.db.query(SaleModel).filter(SaleModel.id == new_sale.id).first()
        new_sale.dte_status_id = 1
        new_sale.dte_type_id = original_dte_type_id
        new_sale.updated_date = datetime.now()
        self.db.commit()
        self.db.refresh(new_sale)

        if self._sii_dte_type_code(new_sale.dte_type_id) != self._sii_dte_type_code(original_dte_type_id):
            raise HTTPException(
                status_code=500,
                detail=f"El nuevo pedido no conservó la {document_label} original.",
            )

        new_folio = self._issue_exchange_dte(new_sale)
        message = (
            f"Nota de crédito N° {credit_note['credit_note_folio']} generada. "
            f"Pedido N° {new_sale.id} creado."
        )
        if new_folio:
            message += f" Nueva {document_label} N° {new_folio} emitida."
        else:
            message += f" La nueva {document_label} quedó pendiente de emisión."

        return {
            "sale_id": sale.id,
            "credit_note_folio": credit_note["credit_note_folio"],
            "new_sale_id": new_sale.id,
            "new_folio": new_folio,
            "status_id": 3,
            "message": message,
        }