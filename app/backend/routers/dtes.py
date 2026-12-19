from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.backend.db.database import get_db
from app.backend.classes.dte_class import DteClass
from app.backend.auth.auth_user import get_current_active_user
from app.backend.schemas import UserLogin, DteSiiStatusRequest, CreditNoteConfirmRequest

dtes = APIRouter(
    prefix="/dtes",
    tags=["DTEs"]
)

@dtes.get("/sync_sii_status")
def sync_sii_status(db: Session = Depends(get_db)):
    """
    Cron: consulta SimpleFactura y actualiza el estado SII de DTEs pendientes.
    """
    return DteClass(db).sync_pending_sii_statuses()


@dtes.post("/sii_status")
def refresh_sales_sii_status(
    payload: DteSiiStatusRequest,
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """
    Consulta SimpleFactura y devuelve el estado SII actual de los pedidos de la página.
    """
    return {"message": DteClass(db).refresh_sales_sii_statuses(payload.sale_ids, session_user)}


@dtes.get("/sii_status/sale/{sale_id}")
def get_sale_sii_status(
    sale_id: int,
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """
    Consulta SimpleFactura y devuelve el estado SII de un pedido.
    """
    return {"message": DteClass(db).get_sale_sii_status(sale_id, session_user)}


@dtes.get("/download/credit_note/sale/{sale_id}")
def download_credit_note_by_sale(
    sale_id: int,
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """
    Descarga el PDF de la nota de crédito del pedido, solo si el SII está en EPR.
    """
    return DteClass(db).download_credit_note_by_sale(sale_id, session_user)


@dtes.get("/download/sale/{sale_id}")
def download_dte_by_sale(
    sale_id: int,
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """
    Descarga el PDF de la boleta o factura del pedido, solo si el SII está en EPR.
    """
    return DteClass(db).download_by_sale(sale_id, session_user)


@dtes.get("/download/{folio}")
def download_dte(
    folio: int,
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """
    Descarga el PDF del DTE por folio, solo si el SII está en EPR.
    """
    return DteClass(db).download(folio, session_user)


@dtes.get("/credit_note/sale/{sale_id}")
def preview_credit_note(
    sale_id: int,
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """
    Previsualiza la nota de crédito: pedido, total y productos a devolver.
    """
    return {"message": DteClass(db).preview_credit_note(sale_id, session_user)}


@dtes.post("/credit_note/sale/{sale_id}")
def generate_credit_note(
    sale_id: int,
    payload: CreditNoteConfirmRequest,
    session_user: UserLogin = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """
    Emite la nota de crédito en SimpleFactura y devuelve los productos al inventario.
    """
    if not payload.confirm:
        raise HTTPException(status_code=400, detail="Debe confirmar la generación de la nota de crédito")
    action = (payload.action or "return").strip().lower()
    if action == "exchange":
        return {
            "message": DteClass(db).generate_exchange(
                sale_id, payload.products, session_user, payload.shipping_method_id
            )
        }
    return {"message": DteClass(db).generate_credit_note(sale_id, session_user)}
