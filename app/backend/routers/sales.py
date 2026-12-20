from fastapi import APIRouter, Depends, Query
from app.backend.db.database import get_db
from sqlalchemy.orm import Session
from app.backend.schemas import UserLogin, StoreSale, SaleList, SalesReportFilter, CreditSaleResendRequest, DteResendRequest
from app.backend.classes.sale_class import SaleClass
from app.backend.auth.auth_user import get_current_active_user
from app.backend.classes.file_class import FileClass
from fastapi import File, UploadFile, HTTPException
from app.backend.classes.dte_class import DteClass
from app.backend.classes.inventory_class import InventoryClass
from app.backend.classes.whatsapp_class import WhatsappClass
from app.backend.db.models import SaleModel, CustomerModel
from datetime import datetime
from typing import Optional
import uuid

sales = APIRouter(
    prefix="/sales",
    tags=["Sales"]
)


def _validate_report_dates(desde: Optional[str], hasta: Optional[str]):
    desde_date = None
    hasta_date = None

    if desde:
        try:
            desde_date = datetime.strptime(desde, "%Y-%m-%d")
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="Formato de fecha 'desde' inválido. Use YYYY-MM-DD"
            )

    if hasta:
        try:
            hasta_date = datetime.strptime(hasta, "%Y-%m-%d")
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="Formato de fecha 'hasta' inválido. Use YYYY-MM-DD"
            )

    if desde_date and hasta_date and desde_date > hasta_date:
        raise HTTPException(
            status_code=400,
            detail="La fecha 'desde' debe ser anterior o igual a la fecha 'hasta'"
        )

    return desde_date, hasta_date


def _report_response(report):
    if report.get("status") == "error":
        raise HTTPException(status_code=500, detail=report.get("message", "Error al generar informe"))
    return {
        "status": "success",
        "message": report
    }

@sales.post("/")
def index(sale_inputs: SaleList, session_user: UserLogin = Depends(get_current_active_user), db: Session = Depends(get_db)):
    data = SaleClass(db).get_all(
        sale_inputs.rol_id,
        sale_inputs.rut,
        sale_inputs.page,
        identification_number=sale_inputs.identification_number,
        social_reason=sale_inputs.social_reason,
        delivery_address=sale_inputs.delivery_address,
        status_id=sale_inputs.status_id,
    )

    return {"message": data}

@sales.get("/show/{id}")
def edit(id: int, session_user: UserLogin = Depends(get_current_active_user), db: Session = Depends(get_db)):
    data = SaleClass(db).get(id)

    return {"message": data}

@sales.get("/details/{id}")
def edit(id: int, session_user: UserLogin = Depends(get_current_active_user), db: Session = Depends(get_db)):
    data = SaleClass(db).details(id)

    return {"message": data}

@sales.get("/ws")
def edit(db: Session = Depends(get_db)):
    data = WhatsappClass(db).send()

    return {"message": data}

@sales.get("/accept_sale_payment/{id}/{dte_type_id}/{status_id}/{dte_status_id}")
def accept_sale_payment(id: int, dte_type_id: int, status_id: int, dte_status_id: int, session_user: UserLogin = Depends(get_current_active_user), db: Session = Depends(get_db)):
    if status_id == 2:
        try:
            change_status_result = SaleClass(db).change_status(id, status_id)

            # Verificar si el resultado es un diccionario con error
            if isinstance(change_status_result, dict) and change_status_result.get("status") == "error":
                raise HTTPException(status_code=500, detail=change_status_result.get("message", "Error al cambiar estado de la venta"))
            
            # Si ya está en ese estado, retornar mensaje
            if change_status_result == "Sale already in this status":
                return {"message": {"status": "info", "message": "La venta ya está en este estado"}}
            
            if change_status_result == "No data found":
                raise HTTPException(status_code=404, detail="Venta no encontrada")
        except HTTPException:
            # Re-lanzar HTTPException sin modificar
            raise
        except Exception as e:
            # Manejar error de bloqueo de fila
            error_msg = str(e).lower()
            error_msg_original = str(e)
            
            if "could not obtain lock" in error_msg or "lock" in error_msg or "deadlock" in error_msg or "being processed" in error_msg or "timeout" in error_msg or "wait" in error_msg:
                print(f"[ERROR] Error de bloqueo al aceptar pago de venta {id}: {error_msg_original}")
                raise HTTPException(status_code=409, detail="La venta está siendo procesada por otro usuario. Por favor, espere unos segundos e intente nuevamente.")
            
            # Verificar si es un error de stock o validación
            if "stock" in error_msg or "insuficiente" in error_msg or "disponible" in error_msg or "lotes" in error_msg or "inventario" in error_msg:
                print(f"[ERROR] Error de stock al aceptar pago de venta {id}: {error_msg_original}")
                raise HTTPException(status_code=400, detail=f"Error de validación: {error_msg_original}")
            
            # Log del error para debugging
            print(f"[ERROR] Error inesperado al aceptar pago de venta {id}: {error_msg_original}")
            print(f"[ERROR] Tipo de error: {type(e).__name__}")
            import traceback
            print(f"[ERROR] Traceback: {traceback.format_exc()}")
            raise HTTPException(status_code=500, detail=f"Error al aceptar el pago: {error_msg_original}")

        # Actualizar dte_type_id y dte_status_id según si se genera DTE o no
        # Si dte_status_id == 1: usar el dte_type_id del parámetro (1=Boleta, 2=Factura)
        # Si dte_status_id != 1: establecer dte_type_id = 2 (Sin DTE)
        sale = db.query(SaleModel).filter(SaleModel.id == id).first()
        if sale:
            print(f"[DEBUG] Parámetros recibidos - dte_status_id: {dte_status_id}, dte_type_id: {dte_type_id}")
            print(f"[DEBUG] dte_type_id actual en venta: {sale.dte_type_id}")
            
            # Guardar dte_status_id
            sale.dte_status_id = dte_status_id
            
            if dte_status_id == 1:
                sale.dte_type_id = dte_type_id  # Usar el dte_type_id que viene del frontend
                print(f"[DEBUG] Actualizando dte_type_id a: {dte_type_id} (1=Boleta, 2=Factura)")
            else:
                sale.dte_type_id = 2  # Sin DTE
                print(f"[DEBUG] Sin DTE, estableciendo dte_type_id = 2")
            
            sale.updated_date = datetime.now()
            db.commit()
            db.refresh(sale)  # Refrescar para asegurar que tenemos el valor actualizado
            print(f"[DEBUG] dte_status_id guardado en BD: {sale.dte_status_id}")
            print(f"[DEBUG] dte_type_id guardado en BD: {sale.dte_type_id}")
            print(f"[DEBUG] dte_type_id después de refresh: {sale.dte_type_id}")

        # Retornar éxito después de aceptar el pago
        return {
            "status": "success",
            "message": "Payment accepted successfully."
        }

@sales.get("/send_dte")
def send_dte(db: Session = Depends(get_db)):
    """
    Procesa todas las ventas con status_id en [2, 4, 5], folio = 0/null/vacío y dte_status_id = 1:
    - Genera DTE, envía WhatsApp y actualiza folio
    """
    try:
        from sqlalchemy import or_
        
        # Priorizar pedidos nuevos; el cron se dispara seguido y SimpleFactura limita ~2 req/s
        import time

        sales = (
            db.query(SaleModel)
            .filter(SaleModel.status_id.in_([2, 4, 5]))
            .filter(SaleModel.dte_status_id == 1)
            .filter(SaleModel.dte_type_id.in_([1, 2, 33, 39]))
            .filter(or_(
                SaleModel.folio == 0,
                SaleModel.folio.is_(None),
                SaleModel.folio == ""
            ))
            .order_by(SaleModel.id.desc())
            .limit(2)
            .all()
        )
        
        print(f"[SEND_DTE] Ventas a procesar en esta corrida (máx 2, más recientes primero): {len(sales)}")
        
        if not sales:
            return {
                "status": "info",
                "message": "No hay ventas con status_id en [2,4,5], dte_status_id=1 y sin folio para procesar",
                "processed": 0,
                "success": 0,
                "errors": 0,
                "skipped": 0,
                "details": []
            }
        
        processed_count = 0
        success_count = 0
        error_count = 0
        skipped_count = 0
        details = []
        
        whatsapp = WhatsappClass(db)
        
        for idx, sale in enumerate(sales):
            try:
                if idx > 0:
                    time.sleep(1.2)  # evitar 429 quota SimpleFactura (máx 2/s)

                processed_count += 1
                print(f"[SEND_DTE] Procesando venta {sale.id}: status_id={sale.status_id}, dte_status_id={sale.dte_status_id}, dte_type_id={sale.dte_type_id}, folio={sale.folio}")
                print(f"[SEND_DTE] Venta {sale.id} requiere DTE (dte_status_id=1). dte_type_id={sale.dte_type_id}")
                
                # Generar el DTE
                print(f"[SEND_DTE] Generando DTE para venta {sale.id}...")
                print(f"[SEND_DTE] dte_type_id en venta: {sale.dte_type_id} (1=Boleta, 2=Factura)")
                
                dte_response = DteClass(db).generate_dte(sale.id)
                
                print(f"[SEND_DTE] Respuesta de generate_dte para venta {sale.id}: {dte_response} (tipo: {type(dte_response)})")

                if dte_response and dte_response > 0:  # Si se generó el DTE y retornó un folio
                    # Actualizar el folio en la venta
                    sale.folio = dte_response
                    sale.sii_status = "PENDING"
                    sale.updated_date = datetime.now()
                    db.commit()
                    db.refresh(sale)
                    print(f"[SEND_DTE] ✅ DTE generado exitosamente para venta {sale.id} con folio: {dte_response}")
                    
                    # Obtener datos del cliente
                    customer = db.query(CustomerModel).filter(CustomerModel.id == sale.customer_id).first()
                    if not customer:
                        error_count += 1
                        details.append({
                            "sale_id": sale.id,
                            "status": "error",
                            "message": f"Cliente no encontrado para la venta {sale.id}"
                        })
                        continue
                    
                    if not customer.phone:
                        error_count += 1
                        details.append({
                            "sale_id": sale.id,
                            "status": "error",
                            "message": f"El cliente {customer.id} no tiene teléfono registrado para la venta {sale.id}"
                        })
                        continue
                    
                    # Determinar tipo de DTE
                    dte_type = "Boleta Electrónica" if sale.dte_type_id in (1, 39) else "Factura Electrónica"
                    
                    # Formatear fecha
                    date_formatted = sale.added_date.strftime("%d-%m-%Y")
                    
                    # Enviar WhatsApp del DTE
                    whatsapp.send_dte(
                        customer_phone=customer.phone,
                        dte_type=dte_type,
                        folio=sale.folio,
                        date=date_formatted,
                        amount=int(sale.total),
                        dynamic_value=sale.folio,  # Usar el folio como valor dinámico
                        sale_id=sale.id
                    )
                    
                    print(f"[WHATSAPP] Mensaje DTE enviado al cliente {customer.phone} para venta {sale.id}")
                    
                    success_count += 1
                    details.append({
                        "sale_id": sale.id,
                        "status": "success",
                        "message": f"DTE generado y enviado por WhatsApp al cliente {customer.phone}",
                        "folio": sale.folio
                    })
                else:
                    # Si generate_dte retornó 0, significa que falló
                    print(f"[ERROR] ❌ generate_dte retornó 0 o None para venta {sale.id}. Respuesta: {dte_response}")
                    error_count += 1
                    details.append({
                        "sale_id": sale.id,
                        "status": "error",
                        "message": f"No se pudo generar el DTE para la venta {sale.id}. Respuesta: {dte_response}"
                    })
                    continue
                    
            except Exception as e:
                error_count += 1
                print(f"[ERROR] Error procesando venta {sale.id}: {str(e)}")
                import traceback
                print(f"[ERROR] Traceback: {traceback.format_exc()}")
                details.append({
                    "sale_id": sale.id,
                    "status": "error",
                    "message": f"Error al procesar venta {sale.id}: {str(e)}"
                })
        
        return {
            "status": "success",
            "message": f"Procesadas {processed_count} ventas. Exitosas: {success_count}, Errores: {error_count}, Omitidas: {skipped_count}",
            "processed": processed_count,
            "success": success_count,
            "errors": error_count,
            "skipped": skipped_count,
            "details": details
        }
        
    except Exception as e:
        print(f"[ERROR] Error en send_dte: {str(e)}")
        import traceback
        print(f"[ERROR] Traceback: {traceback.format_exc()}")
        return {
            "status": "error",
            "message": f"Error al procesar DTEs: {str(e)}"
        }

@sales.get("/reject_sale_payment/{id}/{status_id}")
def reject_sale_payment(id: int, status_id:int, session_user: UserLogin = Depends(get_current_active_user), db: Session = Depends(get_db)):
    SaleClass(db).change_status(id, status_id)

    # Enviar alerta de pago rechazado por WhatsApp
    try:
        # Obtener datos de la venta y cliente
        sale = db.query(SaleModel).filter(SaleModel.id == id).first()
        if sale:
            customer = db.query(CustomerModel).filter(CustomerModel.id == sale.customer_id).first()
            if customer and customer.phone:
                whatsapp = WhatsappClass(db)
                whatsapp.send_rejected_payment_alert(
                    customer_phone=customer.phone,
                    id=sale.id
                )
                print(f"[WHATSAPP] Alerta de pago rechazado enviada al cliente {customer.phone}")
            else:
                print("[WHATSAPP] Cliente no encontrado o sin teléfono")
    except Exception as e:
        print(f"[WHATSAPP] Error enviando alerta de pago rechazado: {str(e)}")

    return {"message": "Payment rejected successfully"}

@sales.get("/reverse/{orderId}")
def reverse_sale(orderId: int, session_user: UserLogin = Depends(get_current_active_user), db: Session = Depends(get_db)):
    """
    Endpoint para revertir una venta.
    Devuelve todos los productos al inventario y rechaza la venta.
    """
    try:
        # Revertir movimientos de inventario
        reverse_response = SaleClass(db).reverse(orderId)
        
        # Cambiar el status de la venta a rechazado (status_id = 3)
        change_status_result = SaleClass(db).change_status(orderId, 3)
        
        # Verificar si hubo error al cambiar status
        if isinstance(change_status_result, dict) and change_status_result.get("status") == "error":
            return {"message": {"status": "error", "message": change_status_result.get("message", "Error al cambiar estado de la venta")}}
        
        return {"message": {"status": "success", "message": "Venta revertida exitosamente. Productos devueltos al inventario."}}
    except Exception as e:
        print(f"[ERROR] Error al revertir venta {orderId}: {str(e)}")
        return {"message": {"status": "error", "message": f"Error al revertir la venta: {str(e)}"}}
        
@sales.get("/delivered_order/{id}")
def delivered_order(
    id: int,
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    result = SaleClass(db).delivered_order(id)
    if isinstance(result, dict) and result.get("status") == "error":
        raise HTTPException(status_code=400, detail=result.get("message", "Error marking order as delivered"))
    return {"message": result}


@sales.get("/delivered_sale/{id}")
def delivered_sale(
    id: int,
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """Legacy alias for ``/delivered_order/{id}``."""
    result = SaleClass(db).delivered_order(id)
    if isinstance(result, dict) and result.get("status") == "error":
        raise HTTPException(status_code=400, detail=result.get("message", "Error marking order as delivered"))
    return {"message": result.get("message", "Order marked as delivered") if isinstance(result, dict) else result}

@sales.post("/store")
def store(
    form_data: StoreSale = Depends(StoreSale.as_form),
    payment_support: UploadFile = File(None),
    db: Session = Depends(get_db)
):
    if form_data.rol_id != 2 and payment_support is not None:
        timestamp = datetime.now().strftime("%Y_%m_%d_%H_%M_%S")
        unique_id = uuid.uuid4().hex[:8]
        # Manejar archivos con múltiples puntos (ej: imagen.android.jpg)
        extension = payment_support.filename.rsplit('.', 1)[-1].lower() if '.' in payment_support.filename else ''
        filename = f"payment_{timestamp}_{unique_id}.{extension}"
        FileClass(db).upload(payment_support, filename)
        response = SaleClass(db).store(form_data, filename)
    else:
        filename = None
        response = SaleClass(db).store(form_data)

    return {"message": response}


@sales.post("/upload_payment/{sale_id}")
def upload_payment(
    sale_id: int,
    payment_support: UploadFile = File(...),
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    Sube el comprobante de pago para una venta existente.
    """
    try:
        # Verificar que la venta existe
        sale = db.query(SaleModel).filter(SaleModel.id == sale_id).first()
        if not sale:
            raise HTTPException(status_code=404, detail="Venta no encontrada")
        
        # Generar nombre único para el archivo
        timestamp = datetime.now().strftime("%Y_%m_%d_%H_%M_%S")
        unique_id = uuid.uuid4().hex[:8]
        # Manejar archivos con múltiples puntos (ej: imagen.android.jpg)
        extension = payment_support.filename.rsplit('.', 1)[-1].lower() if '.' in payment_support.filename else ''
        filename = f"payment_{timestamp}_{unique_id}.{extension}"
        
        # Subir archivo
        FileClass(db).upload(payment_support, filename)
        
        # Actualizar la venta con el nombre del archivo
        sale.payment_support = filename
        sale.updated_date = datetime.now()
        db.commit()
        
        return {"message": {"status": "success", "filename": filename, "message": "Comprobante de pago subido exitosamente"}}
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al subir comprobante: {str(e)}")


@sales.delete("/delete_payment/{sale_id}")
def delete_payment(
    sale_id: int,
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    Elimina el comprobante de pago de una venta existente.
    """
    try:
        # Verificar que la venta existe
        sale = db.query(SaleModel).filter(SaleModel.id == sale_id).first()
        if not sale:
            raise HTTPException(status_code=404, detail="Venta no encontrada")
        
        # Verificar si tiene comprobante de pago
        if not sale.payment_support:
            raise HTTPException(status_code=404, detail="La venta no tiene comprobante de pago")
        
        # Eliminar el archivo físico
        FileClass(db).delete(sale.payment_support)
        
        # Actualizar la venta eliminando la referencia al archivo
        sale.payment_support = None
        sale.updated_date = datetime.now()
        db.commit()
        
        return {"message": {"status": "success", "message": "Comprobante de pago eliminado exitosamente"}}
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al eliminar comprobante: {str(e)}")


@sales.get("/check_inventory/{product_id}/{quantity}")
def check_inventory(product_id: int, quantity: int, db: Session = Depends(get_db)):
    response = SaleClass(db).check_product_inventory(product_id, quantity)

    return response
    
@sales.post("/report")
def sales_report(
    filter_data: SalesReportFilter,
    db: Session = Depends(get_db)
):
    """
    Endpoint para generar reporte de ventas por producto.
    
    Muestra por cada producto:
    - Cantidad vendida
    - Ingresos (actual, potencial público/privado)
    - Costos (basado en unit_cost de inventory_movements)
    - Ganancias (actual vs potencial)
    - Márgenes de ganancia
    
    Filtros opcionales:
    - date_from: Fecha inicio (YYYY-MM-DD)
    - date_to: Fecha fin (YYYY-MM-DD).
    """
    data = SaleClass(db).get_sales_report(
        start_date=filter_data.date_from,
        end_date=filter_data.date_to
    )

    return {"message": data}

@sales.get("/top_customers")
def top_customers(
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    Endpoint que muestra los 10 clientes que más han comprado, ordenados de mayor a menor.
    Retorna el cliente y su cantidad de compras.
    """
    data = SaleClass(db).get_top_customers(limit=10)
    
    return {
        "status": "success",
        "message": data
    }

@sales.get("/credit_pdf/{sale_id}")
def download_credit_pdf(
    sale_id: int,
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    return SaleClass(db).download_credit_pdf(sale_id)


@sales.post("/resend_credit/{sale_id}")
def resend_credit_sale(
    sale_id: int,
    payload: CreditSaleResendRequest,
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    try:
        data = SaleClass(db).resend_credit(sale_id, payload.phone, payload.email)
    except Exception as resend_error:
        print(f"[RESEND_CREDIT] sale {sale_id}: {resend_error}")
        raise HTTPException(status_code=400, detail="No se pudo reenviar el presupuesto. Inténtalo de nuevo.")
    if data.get("status") == "error":
        raise HTTPException(status_code=400, detail=data.get("message") or "No se pudo reenviar el presupuesto")
    return {"message": data}


@sales.post("/resend_dte/{sale_id}")
def resend_sale_dte(
    sale_id: int,
    payload: DteResendRequest,
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    try:
        data = SaleClass(db).resend_dte(sale_id, payload.phone, payload.email)
    except Exception as resend_error:
        print(f"[RESEND_DTE] sale {sale_id}: {resend_error}")
        raise HTTPException(status_code=400, detail="No se pudo reenviar la boleta o factura. Inténtalo de nuevo.")
    if data.get("status") == "error":
        raise HTTPException(status_code=400, detail=data.get("message") or "No se pudo reenviar la boleta o factura")
    return {"message": data}


@sales.delete("/delete/{sale_id}")
def delete_sale(
    sale_id: int,
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    Elimina una venta y sus productos asociados.
    Solo se pueden eliminar ventas que no tengan DTE generado (sin folio).
    """
    data = SaleClass(db).delete(sale_id)
    
    if data.get("status") == "error":
        raise HTTPException(status_code=400, detail=data["message"])
    
    return {"message": data}

@sales.get("/report")
def sales_report(
    desde: Optional[str] = Query(None, description="Fecha de inicio (YYYY-MM-DD)"),
    hasta: Optional[str] = Query(None, description="Fecha de fin (YYYY-MM-DD)"),
    status_id: Optional[int] = Query(None, description="Estado de la venta"),
    customer: Optional[str] = Query(None, description="Razón social o RUT"),
    product: Optional[str] = Query(None, description="Nombre o código de producto"),
    product_id: Optional[int] = Query(None, description="ID del producto"),
    customer_id: Optional[int] = Query(None, description="ID del cliente"),
    category_id: Optional[int] = Query(None, description="ID de la categoría"),
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """Informe de ventas por producto."""
    try:
        desde_date, hasta_date = _validate_report_dates(desde, hasta)
        report = SaleClass(db).get_sales_report(
            desde=desde_date,
            hasta=hasta_date,
            status_id=status_id,
            customer=customer,
            product=product,
            product_id=product_id,
            customer_id=customer_id,
            category_id=category_id,
        )
        return _report_response(report)
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Error en sales_report: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail=f"Error al generar el informe de ventas: {str(e)}"
        )


@sales.get("/reports/sales")
def sales_list_report(
    desde: Optional[str] = Query(None),
    hasta: Optional[str] = Query(None),
    status_id: Optional[int] = Query(None),
    customer: Optional[str] = Query(None),
    product: Optional[str] = Query(None),
    product_id: Optional[int] = Query(None),
    customer_id: Optional[int] = Query(None),
    document: Optional[str] = Query(None),
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    try:
        desde_date, hasta_date = _validate_report_dates(desde, hasta)
        report = SaleClass(db).get_sales_list_report(
            desde=desde_date,
            hasta=hasta_date,
            status_id=status_id,
            customer=customer,
            product=product,
            product_id=product_id,
            customer_id=customer_id,
            document=document,
        )
        return _report_response(report)
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Error en sales_list_report: {str(e)}")
        raise HTTPException(status_code=500, detail="Error al generar el informe de ventas")


@sales.get("/reports/products")
def sales_products_report(
    desde: Optional[str] = Query(None),
    hasta: Optional[str] = Query(None),
    status_id: Optional[int] = Query(None),
    customer: Optional[str] = Query(None),
    product: Optional[str] = Query(None),
    product_id: Optional[int] = Query(None),
    customer_id: Optional[int] = Query(None),
    category_id: Optional[int] = Query(None),
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    try:
        desde_date, hasta_date = _validate_report_dates(desde, hasta)
        report = SaleClass(db).get_sales_report(
            desde=desde_date,
            hasta=hasta_date,
            status_id=status_id,
            customer=customer,
            product=product,
            product_id=product_id,
            customer_id=customer_id,
            category_id=category_id,
        )
        return _report_response(report)
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Error en sales_products_report: {str(e)}")
        raise HTTPException(status_code=500, detail="Error al generar el informe por producto")


@sales.get("/reports/customers")
def sales_customers_report(
    desde: Optional[str] = Query(None),
    hasta: Optional[str] = Query(None),
    status_id: Optional[int] = Query(None),
    customer: Optional[str] = Query(None),
    product: Optional[str] = Query(None),
    customer_id: Optional[int] = Query(None),
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    try:
        desde_date, hasta_date = _validate_report_dates(desde, hasta)
        report = SaleClass(db).get_customers_sales_report(
            desde=desde_date,
            hasta=hasta_date,
            status_id=status_id,
            customer=customer,
            product=product,
            customer_id=customer_id,
        )
        return _report_response(report)
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Error en sales_customers_report: {str(e)}")
        raise HTTPException(status_code=500, detail="Error al generar el informe de clientes")


@sales.get("/reports/time")
def sales_time_report(
    desde: Optional[str] = Query(None),
    hasta: Optional[str] = Query(None),
    status_id: Optional[int] = Query(None),
    customer: Optional[str] = Query(None),
    product: Optional[str] = Query(None),
    product_id: Optional[int] = Query(None),
    customer_id: Optional[int] = Query(None),
    group_by: Optional[str] = Query("day"),
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    try:
        desde_date, hasta_date = _validate_report_dates(desde, hasta)
        report = SaleClass(db).get_sales_time_report(
            desde=desde_date,
            hasta=hasta_date,
            status_id=status_id,
            customer=customer,
            product=product,
            group_by=group_by,
            product_id=product_id,
            customer_id=customer_id,
        )
        return _report_response(report)
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Error en sales_time_report: {str(e)}")
        raise HTTPException(status_code=500, detail="Error al generar el informe de tiempo de venta")


@sales.get("/last_product_line/{product_id}")
def last_product_line_for_inventory_form(
    product_id: int,
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """
    Última línea de venta procesada (``sales_products`` + movimiento) para precargar costo/precios
    en formularios de inventario según el último despacho, no el primero.
    """
    data = SaleClass(db).last_sales_product_snapshot_for_product(product_id)
    return {"message": data}