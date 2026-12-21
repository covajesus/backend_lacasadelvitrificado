from datetime import datetime
from types import SimpleNamespace

from sqlalchemy import func, or_

from app.backend.classes.inventory_class import InventoryClass
from app.backend.classes.kardex_class import KardexClass
from app.backend.classes.sale_class import SaleClass
from app.backend.core.constants import SaleStatus
from app.backend.db.models import (
    CustomerModel,
    CustomerProductDiscountModel,
    InventoryModel,
    LotItemModel,
    ProductModel,
    SaleModel,
    SaleProductModel,
)
from app.backend.mcp.config import WRITE_ROLES
from app.backend.mcp import reports
from app.backend.schemas import CartItem, StoreSale
from app.backend.classes.inventory_stock import stock_sum_for_product

STATUS_LABELS = {
    1: "En Revisión de Pago",
    2: "En Proceso",
    3: "Anulada",
    4: "Entregada",
    6: "A crédito",
}


def _require_write(user):
    if int(user.rol_id or 0) not in WRITE_ROLES:
        raise PermissionError("Tu usuario tiene acceso de solo lectura.")


def _require_confirm(arguments: dict):
    if arguments.get("confirm") is not True:
        raise ValueError("Confirma la operación con el usuario y vuelve a llamar con confirm=true.")


def _product(db, product_id: int) -> ProductModel:
    product = db.query(ProductModel).filter(ProductModel.id == int(product_id)).first()
    if not product:
        raise ValueError(f"No existe el producto {product_id}.")
    return product


def _prices_for_product(db, product_id: int) -> dict:
    row = (
        db.query(
            func.max(LotItemModel.public_sale_price).label("public_sale_price"),
            func.round(func.avg(LotItemModel.private_sale_price)).label("private_sale_price"),
        )
        .filter(LotItemModel.product_id == product_id)
        .first()
    )
    return {
        "public_sale_price": float(row.public_sale_price or 0) if row else 0,
        "private_sale_price": float(row.private_sale_price or 0) if row else 0,
    }


def list_products(db, user, arguments):
    search = str(arguments.get("search") or "").strip()
    limit = max(1, min(int(arguments.get("limit") or 50), 200))
    query = db.query(ProductModel)
    if search:
        like = f"%{search}%"
        query = query.filter(or_(ProductModel.product.ilike(like), ProductModel.code.ilike(like)))
    rows = []
    for product in query.order_by(ProductModel.product).limit(limit).all():
        prices = _prices_for_product(db, product.id)
        rows.append({
            "product_id": product.id,
            "code": product.code,
            "product": product.product,
            "category_id": product.category_id,
            "stock": stock_sum_for_product(db, product.id),
            **prices,
        })
    return {"count": len(rows), "products": rows}


def update_product_prices(db, user, arguments):
    _require_write(user)
    _require_confirm(arguments)
    product = _product(db, arguments.get("product_id"))
    public_price = arguments.get("public_sale_price")
    private_price = arguments.get("private_sale_price")
    if public_price is None and private_price is None:
        raise ValueError("Indica public_sale_price, private_sale_price o ambos.")
    if public_price is not None and float(public_price) < 0:
        raise ValueError("El precio público no puede ser negativo.")
    if private_price is not None and float(private_price) < 0:
        raise ValueError("El precio privado no puede ser negativo.")

    items = db.query(LotItemModel).filter(LotItemModel.product_id == product.id).all()
    if not items:
        raise ValueError("El producto no tiene lotes con precio. Registra primero una entrada de inventario.")

    before = _prices_for_product(db, product.id)
    now = datetime.now()
    for item in items:
        if public_price is not None:
            item.public_sale_price = float(public_price)
        if private_price is not None:
            item.private_sale_price = float(private_price)
        item.updated_date = now
    db.commit()
    return {
        "status": "success",
        "product_id": product.id,
        "product": product.product,
        "previous_prices": before,
        "prices": _prices_for_product(db, product.id),
        "updated_lot_items": len(items),
    }


def list_customers(db, user, arguments):
    search = str(arguments.get("search") or "").strip()
    limit = max(1, min(int(arguments.get("limit") or 50), 200))
    query = db.query(CustomerModel)
    if search:
        like = f"%{search}%"
        query = query.filter(
            or_(
                CustomerModel.social_reason.ilike(like),
                CustomerModel.identification_number.ilike(like),
            )
        )
    rows = [
        {
            "customer_id": customer.id,
            "social_reason": customer.social_reason,
            "identification_number": customer.identification_number,
            "phone": customer.phone,
            "email": customer.email,
            "address": customer.address,
        }
        for customer in query.order_by(CustomerModel.social_reason).limit(limit).all()
    ]
    return {"count": len(rows), "customers": rows}


def set_customer_discount(db, user, arguments):
    _require_write(user)
    _require_confirm(arguments)
    customer_id = int(arguments.get("customer_id"))
    product = _product(db, arguments.get("product_id"))
    percentage = float(arguments.get("discount_percentage"))
    if percentage < 0 or percentage > 100:
        raise ValueError("El descuento debe estar entre 0 y 100.")
    customer = db.query(CustomerModel).filter(CustomerModel.id == customer_id).first()
    if not customer:
        raise ValueError("Cliente no encontrado.")
    row = (
        db.query(CustomerProductDiscountModel)
        .filter(
            CustomerProductDiscountModel.customer_id == customer_id,
            CustomerProductDiscountModel.product_id == product.id,
        )
        .first()
    )
    if percentage == 0 and row:
        db.delete(row)
    elif row:
        row.discount_percentage = int(round(percentage))
    elif percentage > 0:
        db.add(CustomerProductDiscountModel(
            customer_id=customer_id,
            product_id=product.id,
            discount_percentage=int(round(percentage)),
        ))
    db.commit()
    return {
        "status": "success",
        "customer_id": customer_id,
        "customer": customer.social_reason,
        "product_id": product.id,
        "product": product.product,
        "discount_percentage": percentage,
    }


def create_sale(db, user, arguments):
    _require_write(user)
    _require_confirm(arguments)
    customer_rut = str(arguments.get("customer_rut") or "").strip()
    customer = (
        db.query(CustomerModel)
        .filter(CustomerModel.identification_number == customer_rut)
        .first()
    )
    if not customer:
        raise ValueError("No se encontró un cliente con ese RUT.")

    items = arguments.get("items") or []
    if not items:
        raise ValueError("La venta debe incluir al menos un producto.")

    cart = []
    subtotal = 0.0
    lines = []
    price_type = str(arguments.get("price_type") or "public").lower()
    for item in items:
        product = _product(db, item.get("product_id"))
        quantity = int(item.get("quantity"))
        if quantity <= 0:
            raise ValueError("La cantidad debe ser mayor que 0.")
        prices = _prices_for_product(db, product.id)
        if item.get("unit_price") is not None:
            unit_price = float(item["unit_price"])
        elif price_type == "private":
            unit_price = prices["private_sale_price"]
        else:
            unit_price = prices["public_sale_price"]
        if unit_price < 0:
            raise ValueError("El precio unitario no puede ser negativo.")
        discount = (
            db.query(CustomerProductDiscountModel)
            .filter(
                CustomerProductDiscountModel.customer_id == customer.id,
                CustomerProductDiscountModel.product_id == product.id,
            )
            .first()
        )
        if item.get("unit_price") is None and discount and discount.discount_percentage:
            unit_price = round(unit_price * (1 - float(discount.discount_percentage) / 100))
        subtotal += unit_price * quantity
        cart.append(CartItem(
            id=product.id,
            quantity=quantity,
            lot_numbers="",
            public_sale_price=int(round(unit_price)),
            private_sale_price=int(round(prices["private_sale_price"])),
        ))
        lines.append({
            "product_id": product.id,
            "product": product.product,
            "quantity": quantity,
            "unit_price": unit_price,
            "line_total": unit_price * quantity,
        })

    shipping_method_id = int(arguments.get("shipping_method_id") or 1)
    tax = round(subtotal * 0.19, 2)
    sale_input = StoreSale(
        rol_id=int(user.rol_id),
        customer_rut=customer.identification_number,
        document_type_id=int(arguments.get("document_type_id") or 2),
        delivery_address=arguments.get("delivery_address") or customer.address,
        subtotal=subtotal,
        tax=tax,
        total=subtotal + tax,
        cart=cart,
        shipping_method_id=shipping_method_id,
        coupon_code=None,
        dte_status_id=arguments.get("dte_status_id"),
        is_credit=1 if arguments.get("is_credit") else 0,
    )
    result = SaleClass(db).store(sale_input)
    if isinstance(result, dict) and result.get("status") == "error":
        raise ValueError(result.get("message") or "No se pudo registrar la venta.")
    sale_id = result.get("sale_id") if isinstance(result, dict) else None
    sale = db.query(SaleModel).filter(SaleModel.id == sale_id).first() if sale_id else None
    return {
        "status": "success",
        "sale_id": sale_id,
        "customer": customer.social_reason,
        "customer_rut": customer.identification_number,
        "sale_status": STATUS_LABELS.get(sale.status_id, sale.status_id) if sale else None,
        "subtotal": float(sale.subtotal or 0) if sale else subtotal,
        "tax": float(sale.tax or 0) if sale else tax,
        "total": float(sale.total or 0) if sale else subtotal + tax,
        "lines": lines,
        "result": result,
    }


def get_sale(db, user, arguments):
    sale_id = int(arguments.get("sale_id"))
    sale_class = SaleClass(db)
    header = sale_class.get(sale_id)
    details = sale_class.details(sale_id)
    sale = db.query(SaleModel).filter(SaleModel.id == sale_id).first()
    if not sale:
        raise ValueError("Venta no encontrada.")
    return {
        "sale": header,
        "status": STATUS_LABELS.get(sale.status_id, sale.status_id),
        "details": details,
    }


def list_sales(db, user, arguments):
    limit = max(1, min(int(arguments.get("limit") or 50), 200))
    query = (
        db.query(SaleModel, CustomerModel)
        .outerjoin(CustomerModel, CustomerModel.id == SaleModel.customer_id)
    )
    if arguments.get("status_id") is not None:
        query = query.filter(SaleModel.status_id == int(arguments["status_id"]))
    if arguments.get("date_from"):
        query = query.filter(SaleModel.added_date >= datetime.strptime(arguments["date_from"], "%Y-%m-%d"))
    if arguments.get("date_to"):
        end = datetime.strptime(arguments["date_to"], "%Y-%m-%d").replace(hour=23, minute=59, second=59)
        query = query.filter(SaleModel.added_date <= end)
    if arguments.get("customer_id") is not None:
        query = query.filter(SaleModel.customer_id == int(arguments["customer_id"]))
    rows = []
    for sale, customer in query.order_by(SaleModel.id.desc()).limit(limit).all():
        rows.append({
            "sale_id": sale.id,
            "date": sale.added_date.isoformat(sep=" ") if sale.added_date else None,
            "customer": customer.social_reason if customer else None,
            "identification_number": customer.identification_number if customer else None,
            "status_id": sale.status_id,
            "status": STATUS_LABELS.get(sale.status_id, sale.status_id),
            "folio": sale.folio,
            "subtotal": sale.subtotal,
            "tax": sale.tax,
            "total": sale.total,
        })
    return {"count": len(rows), "sales": rows}


def update_sale_status(db, user, arguments):
    _require_write(user)
    _require_confirm(arguments)
    sale_id = int(arguments.get("sale_id"))
    action = str(arguments.get("action") or "").lower()
    sale_class = SaleClass(db)
    sale = db.query(SaleModel).filter(SaleModel.id == sale_id).first()
    if not sale:
        raise ValueError("Venta no encontrada.")

    if action == "accept_payment":
        result = sale_class.change_status(sale_id, SaleStatus.IN_PROCESS)
        sale.dte_status_id = 1 if arguments.get("issue_dte") else 0
        if arguments.get("issue_dte"):
            sale.dte_type_id = int(arguments.get("document_type_id") or sale.dte_type_id or 2)
        db.commit()
    elif action == "mark_credit":
        result = sale_class.change_status(sale_id, SaleStatus.CREDIT)
    elif action == "mark_delivered":
        result = sale_class.delivered_order(sale_id)
    elif action == "cancel":
        result = sale_class.change_status(sale_id, SaleStatus.REJECTED)
    else:
        raise ValueError("action debe ser accept_payment, mark_credit, mark_delivered o cancel.")

    if isinstance(result, dict) and result.get("status") == "error":
        raise ValueError(result.get("message") or "No se pudo actualizar la venta.")
    db.refresh(sale)
    return {
        "status": "success",
        "sale_id": sale_id,
        "sale_status": STATUS_LABELS.get(sale.status_id, sale.status_id),
        "result": result,
    }


def _inventory_for_product(db, product_id: int, inventory_id=None) -> InventoryModel:
    query = db.query(InventoryModel).filter(InventoryModel.product_id == int(product_id))
    if inventory_id:
        query = query.filter(InventoryModel.id == int(inventory_id))
    inventory = query.order_by(InventoryModel.id.desc()).first()
    if not inventory:
        raise ValueError("El producto no tiene un registro de inventario.")
    return inventory


def get_inventory(db, user, arguments):
    if arguments.get("product_id") is not None:
        product_id = int(arguments["product_id"])
        return {
            "product_id": product_id,
            "stock": stock_sum_for_product(db, product_id),
            "kardex": KardexClass(db).get_by_product_id(product_id),
            "movements": InventoryClass(db).get_movements_by_product_id(product_id),
            "prices": _prices_for_product(db, product_id),
        }
    return {
        "summary": KardexClass(db).get_summary(),
        "inventory": KardexClass(db).get_all(0, 10),
    }


def adjust_inventory(db, user, arguments):
    _require_write(user)
    _require_confirm(arguments)
    product = _product(db, arguments.get("product_id"))
    inventory = _inventory_for_product(db, product.id, arguments.get("inventory_id"))
    direction = str(arguments.get("direction") or "").lower()
    quantity = float(arguments.get("quantity"))
    if quantity <= 0:
        raise ValueError("La cantidad debe ser mayor que 0.")
    before = stock_sum_for_product(db, product.id)

    if direction == "in":
        prices = _prices_for_product(db, product.id)
        payload = SimpleNamespace(
            user_id=int(user.id),
            inventory_id=inventory.id,
            product_id=product.id,
            location_id=int(inventory.location_id or 1),
            stock=quantity,
            public_sale_price=float(arguments.get("public_sale_price") if arguments.get("public_sale_price") is not None else prices["public_sale_price"]),
            private_sale_price=float(arguments.get("private_sale_price") if arguments.get("private_sale_price") is not None else prices["private_sale_price"]),
            unit_cost=int(round(float(arguments.get("unit_cost") or 0))),
            lot_number=str(arguments.get("lot_number") or f"MCP-{datetime.now().strftime('%Y%m%d%H%M%S')}"),
        )
        result = InventoryClass(db).add_adjustment(payload)
    elif direction == "out":
        if quantity > before:
            raise ValueError(f"Stock insuficiente. Disponible: {before}.")
        payload = SimpleNamespace(
            user_id=int(user.id),
            inventory_id=inventory.id,
            product_id=product.id,
            stock=quantity,
        )
        result = InventoryClass(db).remove_adjustment(payload)
    else:
        raise ValueError("direction debe ser in o out.")

    if isinstance(result, dict) and result.get("status") == "error":
        raise ValueError(result.get("message") or "No se pudo ajustar el inventario.")
    return {
        "status": "success",
        "product_id": product.id,
        "product": product.product,
        "inventory_id": inventory.id,
        "stock_before": before,
        "stock_after": stock_sum_for_product(db, product.id),
        "result": result,
    }


def sales_report(db, user, arguments):
    report_type = str(arguments.get("report_type") or "sales")
    sale_class = SaleClass(db)
    kwargs = {
        "desde": arguments.get("date_from"),
        "hasta": arguments.get("date_to"),
        "status_id": arguments.get("status_id"),
        "customer_id": arguments.get("customer_id"),
        "product_id": arguments.get("product_id"),
    }
    if report_type == "sales":
        return sale_class.get_sales_list_report(document=arguments.get("document"), **kwargs)
    if report_type == "products":
        return sale_class.get_sales_report(category_id=arguments.get("category_id"), **kwargs)
    if report_type == "customers":
        kwargs.pop("product_id")
        return sale_class.get_customers_sales_report(**kwargs)
    if report_type == "time":
        return sale_class.get_sales_time_report(**kwargs)
    raise ValueError("report_type debe ser sales, products, customers o time.")


def list_datasets(db, user, arguments):
    return reports.list_datasets()


def query_data(db, user, arguments):
    return reports.query_data(
        db,
        dataset=str(arguments.get("dataset") or ""),
        columns=arguments.get("columns"),
        filters=arguments.get("filters"),
        group_by=arguments.get("group_by"),
        aggregations=arguments.get("aggregations"),
        order_by=arguments.get("order_by"),
        limit=arguments.get("limit") or 200,
    )


def run_readonly_query(db, user, arguments):
    return reports.run_readonly_query(db, str(arguments.get("sql") or ""), arguments.get("limit") or 500)


HANDLERS = {
    "list_products": list_products,
    "update_product_prices": update_product_prices,
    "list_customers": list_customers,
    "set_customer_discount": set_customer_discount,
    "create_sale": create_sale,
    "get_sale": get_sale,
    "list_sales": list_sales,
    "update_sale_status": update_sale_status,
    "get_inventory": get_inventory,
    "adjust_inventory": adjust_inventory,
    "sales_report": sales_report,
    "list_datasets": list_datasets,
    "query_data": query_data,
    "run_readonly_query": run_readonly_query,
}
