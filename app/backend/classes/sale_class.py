import re
from decimal import Decimal, ROUND_HALF_UP

from app.backend.db.models import SaleModel, CustomerModel, SaleProductModel, ProductModel, InventoryModel, UnitMeasureModel, SupplierModel, CategoryModel, LotItemModel, LotModel, InventoryMovementModel, UnitFeatureModel, SettingModel, UserModel, BudgetModel, BudgetProductModel, SampleRequestModel, UnitSaleRequestModel, UnitSaleRequestItemModel, InternalUseRequestModel, InternalUseRequestItemModel
from app.backend.classes.inventory_stock import (
    fifo_lots_available,
    stock_sum_for_product,
    average_unit_cost_for_product,
    sale_acceptance_unit_cost_from_movements,
    FIFO_LOT_CONSUMPTION_REASON_PREFIX,
)
from datetime import datetime
from zoneinfo import ZoneInfo
from sqlalchemy import func, or_, and_
from app.backend.classes.whatsapp_class import WhatsappClass
from app.backend.services.promotions.promotion_pricing_service import PromotionPricingService
from app.backend.core.constants import SaleStatus
from fastapi import HTTPException
from fastapi.responses import Response


def _inventory_movement_added_at():
    """
    Fecha/hora para ``inventories_movements.added_date`` en flujos de venta y reversa.
    Usa **Chile** (America/Santiago); naive para columnas DateTime sin TZ en BD.
    Antes mezclaban ``utcnow()`` (venta) y ``now()`` (reversa) y la hora se veía mal.
    """
    return datetime.now(ZoneInfo("America/Santiago")).replace(tzinfo=None)


class Product:
    def __init__(self, id, quantity):
        self.id = id
        self.quantity = quantity

class ProductInput:
    def __init__(self, product):
        self.cart = [product]


class SaleClass:
    def __init__(self, db):
        self.db = db

    def _quantity_per_package(self, product_id):
        """Unidades de inventario por paquete (``unit_features``). Puede ser decimal (5.5). Sin fila → 1."""
        q = (
            self.db.query(UnitFeatureModel.quantity_per_package)
            .filter(UnitFeatureModel.product_id == product_id)
            .scalar()
        )
        if q is None:
            return 1.0
        try:
            n = float(q)
        except (TypeError, ValueError):
            return 1.0
        return n if n > 0 else 1.0

    def _order_qty_to_base_units(self, product_id, order_qty):
        """Cantidad del pedido (p. ej. paquetes) × ``quantity_per_package`` → unidades de inventario/movimiento."""
        if order_qty is None:
            return 0
        # Paquetes enteros × qpp (puede ser 5.5) → redondear a unidades base enteras
        return int(round(float(order_qty) * self._quantity_per_package(product_id)))

    def _packages_from_base_units(self, product_id, base_units):
        """
        Convierte unidades base a paquetes usando SOLO ``unit_features.quantity_per_package``.
        Devuelve string para ``reason`` (p. ej. ``1``, ``1.2``).
        """
        try:
            bu = float(base_units or 0)
        except (TypeError, ValueError):
            bu = 0.0
        if bu <= 0:
            return "0"
        qpp = self._quantity_per_package(product_id)
        if qpp <= 1:
            n = bu
        else:
            n = bu / float(qpp)
        txt = f"{n:.4f}".rstrip("0").rstrip(".")
        return txt if txt else "0"

    def _sale_reason_for_consolidated_exit(self, product_id, effective_qty, sale_id, reason_prefix="Venta"):
        """Un solo ``reason`` con el total vendido (base + paquetes)."""
        base = int(effective_qty or 0)
        pkgo = self._packages_from_base_units(product_id, base)
        return f"{reason_prefix}|sale_id={sale_id}|base={base}|pkgo={pkgo}"

    def _fifo_allocations(self, product_id, base_qty):
        """Asignación FIFO por lote sin crear movimientos."""
        remaining = int(base_qty)
        allocations = []
        for lot_item, _lot, inv_id, lot_balance in fifo_lots_available(self.db, product_id):
            if remaining <= 0:
                break
            take = min(remaining, int(lot_balance))
            if take <= 0:
                continue
            allocations.append((lot_item, inv_id, take))
            remaining -= take
        return allocations, remaining

    def _create_consolidated_sale_inventory_exit(
        self,
        sale_id,
        product_id,
        effective_qty,
        movement_unit_cost,
        reason_prefix="Venta",
    ):
        """
        Un movimiento ``Venta`` con el total (p. ej. -40 L / 4 paquetes).
        Si la venta cruza varios lotes, los descuentos por lote van en filas
        ``Consumo FIFO|...`` (ocultas en kardex/movimientos; no duplican stock).
        """
        if effective_qty <= 0:
            return None, "Cantidad inválida para salida de inventario."

        inventory = (
            self.db.query(InventoryModel)
            .filter(InventoryModel.product_id == product_id)
            .first()
        )
        if not inventory:
            return None, f"No se encontró inventario para el producto ID {product_id}"

        allocations, remaining = self._fifo_allocations(product_id, effective_qty)
        if remaining > 0:
            return None, (
                f"Stock insuficiente en lotes para el producto ID {product_id}. "
                f"Faltan {remaining} unidad(es) de inventario."
            )

        reason = self._sale_reason_for_consolidated_exit(
            product_id, effective_qty, sale_id, reason_prefix
        )
        lot_item_id = allocations[0][0].id if len(allocations) == 1 else None

        main_movement = InventoryMovementModel(
            inventory_id=inventory.id,
            lot_item_id=lot_item_id,
            movement_type_id=2,
            quantity=int(effective_qty) * -1,
            unit_cost=movement_unit_cost,
            reason=reason,
            added_date=_inventory_movement_added_at(),
        )
        self.db.add(main_movement)
        self.db.flush()

        if len(allocations) > 1:
            for lot_item, inv_id, take in allocations:
                fifo_mov = InventoryMovementModel(
                    inventory_id=inv_id,
                    lot_item_id=lot_item.id,
                    movement_type_id=4,
                    quantity=int(take) * -1,
                    unit_cost=0,
                    reason=(
                        f"{FIFO_LOT_CONSUMPTION_REASON_PREFIX}"
                        f"sale_id={sale_id}|product_id={product_id}|lot_item_id={lot_item.id}"
                    ),
                    added_date=_inventory_movement_added_at(),
                )
                self.db.add(fifo_mov)
            self.db.flush()

        return main_movement, None

    def _reverse_fifo_lot_consumptions(self, sale_id, product_id):
        """Revierte los cortes FIFO por lote de una venta."""
        pattern = f"{FIFO_LOT_CONSUMPTION_REASON_PREFIX}sale_id={sale_id}|product_id={product_id}|%"
        fifo_moves = (
            self.db.query(InventoryMovementModel)
            .filter(InventoryMovementModel.reason.like(pattern))
            .all()
        )
        for fifo_mov in fifo_moves:
            restore_qty = abs(int(fifo_mov.quantity or 0))
            if restore_qty <= 0:
                continue
            self.db.add(
                InventoryMovementModel(
                    inventory_id=fifo_mov.inventory_id,
                    lot_item_id=fifo_mov.lot_item_id,
                    movement_type_id=3,
                    quantity=restore_qty,
                    unit_cost=0,
                    reason=f"Reversa {FIFO_LOT_CONSUMPTION_REASON_PREFIX}sale_id={sale_id}|product_id={product_id}",
                    added_date=_inventory_movement_added_at(),
                )
            )

    def _sale_movement_reverse_base_units(self, sale_id, sales_product, inventory_movement):
        """
        Unidades base a devolver al revertir una venta.
        Prioriza ``base=`` en ``reason`` (unidades descontadas en esa línea de movimiento).
        Si solo hay ``pkgo=`` y hay una sola línea de venta por producto, convierte
        paquetes pedidos × unidades por paquete (misma regla que ``change_status``).
        """
        reason = inventory_movement.reason or ""
        m = re.search(r"base=(\d+)", reason)
        if m:
            return int(m.group(1))
        mov_abs = abs(int(inventory_movement.quantity))
        n = (
            self.db.query(func.count(SaleProductModel.id))
            .filter(
                SaleProductModel.sale_id == sale_id,
                SaleProductModel.product_id == sales_product.product_id,
            )
            .scalar()
            or 1
        )
        mp = re.search(r"pkgo=(\d+)", reason)
        if mp is not None and int(n) == 1:
            return self._order_qty_to_base_units(sales_product.product_id, int(mp.group(1)))
        return mov_abs

    def check_product_inventory(self, product_id: int, quantity: int):
        product_input = ProductInput(Product(product_id, quantity))
        status, insufficient = SaleClass(self.db).validate_inventory_existence(product_input)
        if status == 1:
            return {"status": "ok", "message": "Stock suficiente"}
        else:
            return {"status": "error", "message": f"Stock insuficiente para: {insufficient}"}

    def _exclude_sample_sales(self, query):
        """Oculta pedidos internos de muestras ($0), rechazados sin NC y ventas unitarias eliminadas."""
        sample_sale_ids = (
            self.db.query(SampleRequestModel.sale_id)
            .filter(SampleRequestModel.sale_id.isnot(None))
        )
        active_unit_sale_ids = (
            self.db.query(UnitSaleRequestModel.sale_id)
            .filter(UnitSaleRequestModel.sale_id.isnot(None))
        )
        return query.filter(
            or_(
                SaleModel.status_id != 3,
                and_(SaleModel.credit_note_folio.isnot(None), SaleModel.credit_note_folio != 0),
            ),
            SaleModel.total > 0,
            ~or_(
                SaleModel.id.in_(sample_sale_ids),
                SaleModel.delivery_address.like("[MUESTRA #%"),
                and_(
                    SaleModel.delivery_address.like("[VENTA UNITARIA #%"),
                    ~SaleModel.id.in_(active_unit_sale_ids),
                ),
                and_(
                    SaleModel.delivery_address.like("[USO INTERNO #%"),
                    ~SaleModel.id.in_(
                        self.db.query(InternalUseRequestModel.sale_id).filter(
                            InternalUseRequestModel.sale_id.isnot(None)
                        )
                    ),
                ),
            ),
        )

    def _unit_sale_totals_for_sale_id(self, sale_id):
        """Totales desde líneas de venta unitaria (precio manual), si el pedido proviene de una."""
        request = (
            self.db.query(UnitSaleRequestModel)
            .filter(UnitSaleRequestModel.sale_id == sale_id)
            .first()
        )
        if not request:
            return None

        items = (
            self.db.query(UnitSaleRequestItemModel)
            .filter(UnitSaleRequestItemModel.unit_sale_request_id == request.id)
            .all()
        )
        if not items:
            return None

        subtotal = sum(Decimal(str(item.line_total or 0)) for item in items)
        tax = (subtotal * Decimal("0.19")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        total = subtotal + tax
        return int(subtotal), int(tax), int(total)

    def _unit_sale_items_for_sale_id(self, sale_id):
        request = (
            self.db.query(UnitSaleRequestModel)
            .filter(UnitSaleRequestModel.sale_id == sale_id)
            .first()
        )
        if not request:
            return None

        items = (
            self.db.query(UnitSaleRequestItemModel)
            .filter(UnitSaleRequestItemModel.unit_sale_request_id == request.id)
            .order_by(UnitSaleRequestItemModel.id)
            .all()
        )
        return items or None

    def _internal_use_totals_for_sale_id(self, sale_id):
        request = (
            self.db.query(InternalUseRequestModel)
            .filter(InternalUseRequestModel.sale_id == sale_id)
            .first()
        )
        if not request:
            return None

        items = (
            self.db.query(InternalUseRequestItemModel)
            .filter(InternalUseRequestItemModel.internal_use_request_id == request.id)
            .all()
        )
        if not items:
            return None

        subtotal = sum(Decimal(str(item.line_total or 0)) for item in items)
        tax = Decimal("0")
        total = subtotal
        return int(subtotal), int(tax), int(total)

    def _internal_use_items_for_sale_id(self, sale_id):
        request = (
            self.db.query(InternalUseRequestModel)
            .filter(InternalUseRequestModel.sale_id == sale_id)
            .first()
        )
        if not request:
            return None
        return (
            self.db.query(InternalUseRequestItemModel)
            .filter(InternalUseRequestItemModel.internal_use_request_id == request.id)
            .order_by(InternalUseRequestItemModel.id)
            .all()
        )

    def _resolve_sale_totals(self, sale_id, subtotal, tax, total):
        unit_totals = self._unit_sale_totals_for_sale_id(sale_id)
        if unit_totals:
            return unit_totals
        internal_totals = self._internal_use_totals_for_sale_id(sale_id)
        if internal_totals:
            return internal_totals
        return subtotal, tax, total

    def get_all(
        self,
        rol_id=None,
        rut=None,
        page=0,
        items_per_page=10,
        identification_number=None,
        social_reason=None,
        delivery_address=None,
        status_id=None,
    ):
        customer = self.db.query(CustomerModel).filter(CustomerModel.identification_number == rut).first()
        
        try:
            if rol_id == 1 or rol_id == 2:
                query = (
                    self.db.query(
                        SaleModel.id,
                        SaleModel.subtotal,
                        SaleModel.tax,
                        SaleModel.shipping_cost,
                        SaleModel.total,
                        SaleModel.status_id,
                        SaleModel.added_date,
                        SaleModel.delivery_address,
                        SaleModel.folio,
                        SaleModel.dte_type_id,
                        SaleModel.sii_status,
                        SaleModel.credit_note_folio,
                        SaleModel.credit_note_sii_status,
                        CustomerModel.social_reason.label("customer_name"),
                        CustomerModel.identification_number.label("customer_rut"),
                        CustomerModel.phone.label("customer_phone"),
                        CustomerModel.email.label("customer_email"),
                    )
                    .join(CustomerModel, CustomerModel.id == SaleModel.customer_id, isouter=True)
                    .order_by(SaleModel.id.desc())
                )
                query = self._exclude_sample_sales(query)
            else:
                query = (
                    self.db.query(
                        SaleModel.id,
                        SaleModel.subtotal,
                        SaleModel.shipping_cost,
                        SaleModel.tax,
                        SaleModel.total,
                        SaleModel.status_id,
                        SaleModel.added_date,
                        SaleModel.delivery_address,
                        SaleModel.folio,
                        SaleModel.dte_type_id,
                        SaleModel.sii_status,
                        SaleModel.credit_note_folio,
                        SaleModel.credit_note_sii_status,
                        CustomerModel.social_reason.label("customer_name"),
                        CustomerModel.identification_number.label("customer_rut"),
                        CustomerModel.phone.label("customer_phone"),
                        CustomerModel.email.label("customer_email"),
                    )
                    .join(CustomerModel, CustomerModel.id == SaleModel.customer_id, isouter=True)
                    .filter(SaleModel.customer_id == customer.id if customer else None)
                    .order_by(SaleModel.id.desc())
                )
                query = self._exclude_sample_sales(query)

            if identification_number and str(identification_number).strip():
                query = query.filter(
                    CustomerModel.identification_number.ilike(
                        f"%{str(identification_number).strip()}%"
                    )
                )

            if social_reason and str(social_reason).strip():
                query = query.filter(
                    CustomerModel.social_reason.ilike(f"%{str(social_reason).strip()}%")
                )

            if delivery_address and str(delivery_address).strip():
                query = query.filter(
                    SaleModel.delivery_address.ilike(f"%{str(delivery_address).strip()}%")
                )

            if status_id:
                query = query.filter(SaleModel.status_id == int(status_id))

            if page > 0:
                total_items = query.count()
                total_pages = max((total_items + items_per_page - 1) // items_per_page, 1)

                if page < 1 or page > total_pages:
                    return {
                        "status": "error",
                        "message": "Invalid page number",
                        "total_items": total_items,
                        "total_pages": total_pages,
                        "current_page": page,
                        "items_per_page": items_per_page,
                        "data": [],
                    }

                data = query.offset((page - 1) * items_per_page).limit(items_per_page).all()

                if not data:
                    return {
                        "status": "success",
                        "message": "No data found",
                        "total_items": total_items,
                        "total_pages": total_pages,
                        "current_page": page,
                        "items_per_page": items_per_page,
                        "data": [],
                    }

                serialized_data = []
                for sale in data:
                    subtotal, tax, total = self._resolve_sale_totals(
                        sale.id, sale.subtotal, sale.tax, sale.total
                    )
                    serialized_data.append({
                        "id": sale.id,
                        "subtotal": subtotal,
                        "shipping_cost": sale.shipping_cost,
                        "tax": tax,
                        "total": total,
                        "status_id": sale.status_id,
                        "added_date": sale.added_date.strftime("%Y-%m-%d %H:%M:%S"),
                        "customer_name": sale.customer_name,
                        "customer_rut": sale.customer_rut,
                        "customer_phone": sale.customer_phone or "",
                        "customer_email": sale.customer_email or "",
                        "delivery_address": sale.delivery_address or "",
                        "folio": sale.folio or 0,
                        "dte_type_id": sale.dte_type_id,
                        "sii_status": sale.sii_status,
                        "credit_note_folio": sale.credit_note_folio or 0,
                        "credit_note_sii_status": sale.credit_note_sii_status,
                        "budget_id": self.credit_quote_document_number(sale.id) if int(sale.status_id or 0) == SaleStatus.CREDIT else None,
                    })

                return {
                    "status": "success",
                    "total_items": total_items,
                    "total_pages": total_pages,
                    "current_page": page,
                    "items_per_page": items_per_page,
                    "data": serialized_data
                }

            else:
                data = query.all()

                serialized_data = []
                for sale in data:
                    subtotal, tax, total = self._resolve_sale_totals(
                        sale.id, sale.subtotal, sale.tax, sale.total
                    )
                    serialized_data.append({
                        "id": sale.id,
                        "subtotal": subtotal,
                        "shipping_cost": sale.shipping_cost,
                        "tax": tax,
                        "total": total,
                        "status_id": sale.status_id,
                        "added_date": sale.added_date.strftime("%Y-%m-%d %H:%M:%S"),
                        "customer_name": sale.customer_name,
                        "customer_rut": sale.customer_rut,
                        "customer_phone": sale.customer_phone or "",
                        "customer_email": sale.customer_email or "",
                        "delivery_address": sale.delivery_address or "",
                        "folio": sale.folio or 0,
                        "dte_type_id": sale.dte_type_id,
                        "sii_status": sale.sii_status,
                        "credit_note_folio": sale.credit_note_folio or 0,
                        "credit_note_sii_status": sale.credit_note_sii_status,
                        "budget_id": self.credit_quote_document_number(sale.id) if int(sale.status_id or 0) == SaleStatus.CREDIT else None,
                    })

                return serialized_data

        except Exception as e:
            error_message = str(e)
            return {"status": "error", "message": error_message}

    def validate_inventory_existence(self, sale_inputs):
        insufficient_products = []

        for item in sale_inputs.cart:
            total_stock = stock_sum_for_product(self.db, item.id)
            needed_base = self._order_qty_to_base_units(item.id, item.quantity)
            
            # Obtener información del producto y stock mínimo
            product_info = (
                self.db.query(
                    ProductModel.product.label("product_name"),
                    InventoryModel.minimum_stock
                )
                .join(InventoryModel, InventoryModel.product_id == ProductModel.id)
                .filter(ProductModel.id == item.id)
                .first()
            )
            
            if not product_info:
                insufficient_products.append(f"Producto {item.id} no encontrado")
                continue
            
            product_name, minimum_stock = product_info
            minimum_stock = int(minimum_stock or 0)
            
            # Verificar si hay suficiente stock (inventario en unidades base)
            if total_stock < needed_base:
                insufficient_products.append(
                    f"{product_name} (disponible: {total_stock}, solicitado: {item.quantity} pedido(s) = {needed_base} u.)"
                )
                continue
            
            # Verificar si después de la venta quedaría por debajo del stock mínimo
            remaining_stock = total_stock - needed_base
            if remaining_stock < minimum_stock:
                insufficient_products.append(f"{product_name} (quedaría {remaining_stock}, mínimo requerido: {minimum_stock})")
                continue
            
            print(f"[+] Stock validation passed for {product_name}: {total_stock} available, {needed_base} base units requested")

        if insufficient_products:
            return 0, insufficient_products  # Hay productos con stock insuficiente

        return 1, []  # Todo OK

    def get_shipping_cost(self):
        """Obtiene el costo de envío desde la tabla settings"""
        try:
            setting = self.db.query(SettingModel).first()
            if setting and setting.delivery_cost:
                return float(setting.delivery_cost)
            return 0.0
        except Exception as e:
            print(f"[!] Error obteniendo shipping_cost desde settings: {str(e)}")
            return 0.0

    def calculate_kardex_based_total(self, cart_items):
        """Calcula el subtotal según costo medio desde ``inventories_movements`` (roles 1 y 2)."""
        try:
            subtotal = 0
            
            for item in cart_items:
                unit_cost = average_unit_cost_for_product(self.db, item.id)
                if not unit_cost:
                    unit_cost = item.public_sale_price
                
                base_qty = self._order_qty_to_base_units(item.id, item.quantity)
                item_subtotal = base_qty * unit_cost
                subtotal += item_subtotal
                
                print(f"[+] Producto {item.id}: {base_qty} u. base (pedido {item.quantity}) x {unit_cost} = {item_subtotal}")
            
            # Calcular impuestos solo sobre el subtotal (sin shipping)
            tax_rate = 0.19
            tax = subtotal * tax_rate
            total = subtotal + tax
            
            print(f"[+] Subtotal (costo desde movimientos): {subtotal}, Tax: {tax}, Total: {total}")
            
            return subtotal, tax, total
            
        except Exception as e:
            print(f"[!] Error calculando total basado en kardex: {str(e)}")
            # En caso de error, devolver valores por defecto
            return 0, 0, 0

    def store(self, sale_inputs, photo_path = None):
        try:
            # Validate cart items before processing
            if not hasattr(sale_inputs, 'cart') or not sale_inputs.cart:
                return {
                    "status": "error",
                    "message": "Cart is empty or invalid"
                }
            
            # Filter out any None or invalid cart items
            valid_cart_items = []
            for item in sale_inputs.cart:
                if item is None:
                    continue
                if not hasattr(item, 'id') or not hasattr(item, 'quantity'):
                    continue
                if item.id is None or item.quantity is None:
                    continue
                if item.id <= 0 or item.quantity <= 0:
                    continue
                valid_cart_items.append(item)
            
            if not valid_cart_items:
                return {
                    "status": "error",
                    "message": "No valid items in cart"
                }
            
            # Update the cart with only valid items
            sale_inputs.cart = valid_cart_items
            
            status, failed_products = self.validate_inventory_existence(sale_inputs)

            if status == 0:
                return {
                    "status": "error",
                    "message": f"Stock insuficiente para los productos: {', '.join(failed_products)}"
                }

            customer_data = (
                self.db.query(CustomerModel)
                .filter(CustomerModel.identification_number == sale_inputs.customer_rut)
                .first()
            )
            # Admin (1/2) con cliente real → pedido en revisión de pago.
            # Admin sin cliente (checkout tienda interno) → cliente genérico entregado.
            admin_for_customer = False
            if sale_inputs.rol_id == 1 or sale_inputs.rol_id == 2:
                if customer_data and customer_data.id:
                    customer_id = customer_data.id
                    status_id = 1
                    admin_for_customer = True
                else:
                    customer_id = 1
                    status_id = 4
            else:
                if not customer_data:
                    customer_id = 0
                else:
                    customer_id = customer_data.id
                status_id = 1  # Pendiente / revisión de pago (hasta aceptar en ERP; status 2 descuenta stock)

            # Obtener shipping_cost desde settings
            shipping_cost = self.get_shipping_cost()
            
            # Si shipping_method_id == 1, shipping_cost = 0
            if sale_inputs.shipping_method_id == 1:
                shipping_cost = 0
            else:
                # Solo obtener shipping_cost si shipping_method_id == 2
                shipping_cost = self.get_shipping_cost()

            if sale_inputs.rol_id not in (1, 2) and getattr(sale_inputs, 'coupon_code', None):
                pricing_service = PromotionPricingService(self.db)
                coupon_items = []
                for item in sale_inputs.cart:
                    unit_price = float(item.public_sale_price or 0)
                    coupon_items.append({
                        'product_id': item.id,
                        'quantity': item.quantity,
                        'unit_price': unit_price,
                        'public_sale_price': unit_price,
                    })
                coupon_validation = pricing_service.validate_coupon(
                    sale_inputs.coupon_code,
                    [item.id for item in sale_inputs.cart],
                    sum(row['unit_price'] * row['quantity'] for row in coupon_items),
                    items=coupon_items,
                    customer_rut=sale_inputs.customer_rut,
                )
                if coupon_validation.get('status') != 'success':
                    return coupon_validation
            
            # Kardex solo para venta interna admin; pedido admin→cliente usa precios del carrito
            if (sale_inputs.rol_id == 1 or sale_inputs.rol_id == 2) and not admin_for_customer:
                subtotal, tax, total = self.calculate_kardex_based_total(sale_inputs.cart)
            else:
                subtotal = sale_inputs.subtotal
                tax = sale_inputs.tax
                total = sale_inputs.total
            
            # Recalcular tax sobre (subtotal + shipping_cost) solo si shipping_method_id == 2
            if sale_inputs.shipping_method_id == 2 and shipping_cost > 0:
                tax_rate = 0.19  # 19% de impuesto
                tax = (subtotal + shipping_cost) * tax_rate
                total = subtotal + shipping_cost + tax
            else:
                # Si shipping_method_id == 1, calcular IVA solo sobre subtotal
                if sale_inputs.shipping_method_id == 1:
                    tax_rate = 0.19  # 19% de impuesto
                    tax = subtotal * tax_rate
                    total = subtotal + tax
                else:
                    # Mantener el cálculo original para otros casos
                    total = subtotal + tax

            coupon_code = None
            if sale_inputs.rol_id not in (1, 2) and getattr(sale_inputs, 'coupon_code', None):
                coupon_code = (sale_inputs.coupon_code or '').strip().upper() or None

            is_credit = (
                int(getattr(sale_inputs, "is_credit", 0) or 0) == 1
                and admin_for_customer
                and status_id == SaleStatus.PAYMENT_REVIEW
            )
            requested_dte_status_id = getattr(sale_inputs, "dte_status_id", None)
            if requested_dte_status_id is None and is_credit:
                requested_dte_status_id = 1
  
            new_sale = SaleModel(
                customer_id=customer_id,
                shipping_method_id=sale_inputs.shipping_method_id,
                dte_type_id=sale_inputs.document_type_id,
                dte_status_id=requested_dte_status_id,
                status_id=status_id,
                subtotal=subtotal,
                tax=tax,
                shipping_cost=shipping_cost,
                total=total,
                payment_support=photo_path,
                delivery_address=sale_inputs.delivery_address,
                coupon_code=coupon_code,
                added_date=datetime.now()
            )
            self.db.add(new_sale)
            self.db.flush()
            self.db.commit()
            self.db.refresh(new_sale)

            # Guardar productos del carrito sin procesar inventario (solo para referencia)
            # El procesamiento de inventario se hará al aceptar el pago
            for item in sale_inputs.cart:
                # Determinar precio según el rol
                if (sale_inputs.rol_id == 1 or sale_inputs.rol_id == 2) and not admin_for_customer:
                    # Venta interna admin: costo del kardex
                    price = average_unit_cost_for_product(self.db, item.id)
                else:
                    price = item.public_sale_price or item.private_sale_price or 0
                
                # Crear registro de producto vendido sin procesar inventario aún
                sale_product = SaleProductModel(
                    sale_id=new_sale.id,
                    product_id=item.id,
                    inventory_movement_id=None,  # Se asignará al aceptar el pago
                    inventory_id=None,  # Se asignará al aceptar el pago
                    lot_item_id=None,  # Se asignará al aceptar el pago
                    quantity=item.quantity,
                    price=price
                )
                self.db.add(sale_product)

            if status_id in (SaleStatus.IN_PROCESS, SaleStatus.DELIVERED):
                # Admin (precio privado / kardex) y uso interno no registran usos de promoción
                if sale_inputs.rol_id not in (1, 2):
                    PromotionPricingService(self.db).record_sale_promotion_usages(new_sale.id)

            self.db.commit()

            # Alerta WhatsApp al admin solo con envío a domicilio (no retiro en tienda).
            if int(sale_inputs.shipping_method_id or 1) != 1:
                try:
                    customer = self.db.query(CustomerModel).filter(CustomerModel.id == customer_id).first()
                    if customer:
                        customer_name = customer.social_reason or f"Cliente {customer.identification_number}"
                    else:
                        customer_name = f"Cliente {sale_inputs.customer_rut}"

                    whatsapp = WhatsappClass(self.db)
                    whatsapp.send_new_order_alert(customer_name=customer_name)
                    print(f"[WHATSAPP ALERT] Alerta enviada para nueva orden {new_sale.id}")
                except Exception as e:
                    print(f"[WHATSAPP ALERT] Error enviando alerta: {str(e)}")
            else:
                print(
                    f"[WHATSAPP ALERT] Omitida para orden {new_sale.id} "
                    "(retiro en tienda / shipping_method_id=1)"
                )

            if is_credit:
                credit_result = self.mark_as_credit(new_sale.id)
                if credit_result.get("status") == "error":
                    return {
                        "status": "error",
                        "message": credit_result.get("message")
                        or "No se pudo pasar el pedido a A crédito.",
                        "sale_id": new_sale.id,
                    }
                try:
                    WhatsappClass(self.db).review_credit_sale(new_sale.id)
                except Exception as whatsapp_error:
                    print(
                        f"[WHATSAPP] Error al enviar revisión de presupuesto "
                        f"del pedido a crédito {new_sale.id}: {whatsapp_error}"
                    )

            return {"status": "Venta registrada exitosamente.", "sale_id": new_sale.id}

        except Exception as e:
            self.db.rollback()
            raise e

    def reverse(self, sale_id):
        sales_products = self.db.query(SaleProductModel).filter(SaleProductModel.sale_id == sale_id).all()

        try:
            PromotionPricingService(self.db).remove_sale_promotion_usages(sale_id)

            for sales_product in sales_products:
                # Obtener el movimiento de inventario original
                inventory_movement = self.db.query(InventoryMovementModel).filter(
                    InventoryMovementModel.id == sales_product.inventory_movement_id
                ).first()

                if inventory_movement:
                    reverse_quantity = abs(int(inventory_movement.quantity or 0))
                    if reverse_quantity <= 0:
                        reverse_quantity = self._sale_movement_reverse_base_units(
                            sale_id, sales_product, inventory_movement
                        )

                    return_uc = sale_acceptance_unit_cost_from_movements(self.db, sales_product.product_id)

                    reverse_movement = InventoryMovementModel(
                        inventory_id=inventory_movement.inventory_id,
                        lot_item_id=inventory_movement.lot_item_id,
                        movement_type_id=1,
                        quantity=reverse_quantity,
                        unit_cost=return_uc,
                        reason="Reversa de venta",
                        added_date=_inventory_movement_added_at(),
                    )
                    self.db.add(reverse_movement)
                    self._reverse_fifo_lot_consumptions(sale_id, sales_product.product_id)
                    self.db.commit()

                    print(f"[REVERSE] Movimiento reverso creado para producto {sales_product.product_id}: {reverse_quantity}")

            self.db.commit()
            return "Inventory reversed successfully"
        except Exception as e:
            self.db.rollback()
            print(f"[REVERSE] Error: {str(e)}")
            return f"Error trying to reverse inventory: {str(e)}"

    def rollback_payment_acceptance(self, sale_id, clear_folio: bool = True):
        """
        Si se aceptó el pago pero falló el DTE: devolver inventario y dejar la venta
        otra vez en revisión de pago (status_id=1) para reintentar.
        """
        reverse_result = self.reverse(sale_id)
        sale = self.db.query(SaleModel).filter(SaleModel.id == sale_id).first()
        if not sale:
            return {"status": "error", "message": "Sale not found", "reverse": reverse_result}

        # Permitir reprocesar inventario en un nuevo intento de aceptación
        self.db.query(SaleProductModel).filter(SaleProductModel.sale_id == sale_id).update(
            {
                SaleProductModel.inventory_movement_id: None,
                SaleProductModel.inventory_id: None,
                SaleProductModel.lot_item_id: None,
            },
            synchronize_session=False,
        )

        sale.status_id = 1
        if clear_folio:
            sale.folio = 0
            sale.sii_status = None
        sale.updated_date = datetime.now()
        self.db.commit()
        return {"status": "success", "message": "Payment acceptance rolled back", "reverse": reverse_result}
        
    def get(self, id):
        try:
            data_query = self.db.query(
                SaleModel.id,
                SaleModel.subtotal,
                SaleModel.tax,
                SaleModel.shipping_cost,
                SaleModel.total,
                SaleModel.status_id,
                SaleModel.dte_type_id,
                SaleModel.shipping_method_id,
                SaleModel.payment_support,
                SaleModel.delivery_address,
                SaleModel.added_date,
                CustomerModel.social_reason
            ).join(CustomerModel, CustomerModel.id == SaleModel.customer_id, isouter=True).filter(SaleModel.id == id).first()

            if data_query:
                subtotal, tax, total = self._resolve_sale_totals(
                    data_query.id,
                    data_query.subtotal,
                    data_query.tax,
                    data_query.total,
                )
                sale_data = {
                    "id": data_query.id,
                    "subtotal": subtotal,
                    "tax": tax,
                    "total": total,
                    "shipping_cost": data_query.shipping_cost,
                    "status_id": data_query.status_id,
                    "dte_type_id": data_query.dte_type_id,
                    "shipping_method_id": data_query.shipping_method_id,
                    "payment_support": data_query.payment_support,
                    "delivery_address": data_query.delivery_address,
                    "added_date": data_query.added_date.strftime("%d-%m-%Y %H:%M:%S"),
                    "social_reason": data_query.social_reason
                }

                return {"sale_data": sale_data}

            else:
                return {"error": "No se encontraron datos para el campo especificado."}
            
        except Exception as e:
            return {"error": str(e)}
        
    
    def details(self, id):
        try:
            pricing_service = PromotionPricingService(self.db)
            # Solo usos realmente registrados en ESTA venta (no promos activas actuales)
            sale_usages = pricing_service.get_sale_promotion_usages_by_product(id)

            data_query = self.db.query(
                SaleProductModel.id,
                SaleProductModel.product_id,
                SaleProductModel.quantity,
                SaleProductModel.price,
                SaleModel.customer_id,
                SaleModel.subtotal,
                SaleModel.shipping_cost,
                SaleModel.tax,
                SaleModel.total,
                SaleModel.status_id,
                SaleModel.dte_type_id,
                SaleModel.credit_note_folio,
                SaleModel.shipping_method_id,
                SaleModel.payment_support,
                SaleModel.delivery_address,
                SaleModel.added_date,
                ProductModel.product,
                ProductModel.short_description,
                CustomerModel.social_reason.label("customer_name")
            ).join(SaleModel, SaleModel.id == SaleProductModel.sale_id, isouter=True).join(ProductModel, ProductModel.id == SaleProductModel.product_id, isouter=True).join(CustomerModel, CustomerModel.id == SaleModel.customer_id, isouter=True).filter(SaleModel.id == id).all()

            if not data_query:
                return {"error": "No se encontraron datos para el campo especificado."}

            customer_id = data_query[0].customer_id
            customer_discounts = {}
            if customer_id:
                from app.backend.db.models import CustomerProductDiscountModel
                for row in (
                    self.db.query(CustomerProductDiscountModel)
                    .filter(CustomerProductDiscountModel.customer_id == int(customer_id))
                    .all()
                ):
                    customer_discounts[int(row.product_id)] = float(row.discount_percentage or 0)
            
            unit_sale_items = self._unit_sale_items_for_sale_id(id)
            unit_sale_queues = {}
            if unit_sale_items:
                for us_item in unit_sale_items:
                    unit_sale_queues.setdefault(us_item.product_id, []).append(us_item)

            internal_use_items = self._internal_use_items_for_sale_id(id)
            internal_use_queues = {}
            if internal_use_items:
                for iu_item in internal_use_items:
                    internal_use_queues.setdefault(iu_item.product_id, []).append(iu_item)

            sale_data = []
            resolved_subtotal = None
            resolved_tax = None
            resolved_total = None
            is_unit_sale_order = bool(unit_sale_items)
            is_internal_use_order = bool(internal_use_items)

            for data in data_query:
                if resolved_subtotal is None:
                    resolved_subtotal, resolved_tax, resolved_total = self._resolve_sale_totals(
                        id,
                        data.subtotal,
                        data.tax,
                        data.total,
                    )

                us_item = None
                if unit_sale_items:
                    queue = unit_sale_queues.get(data.product_id)
                    if queue:
                        us_item = queue.pop(0)

                iu_item = None
                if internal_use_items:
                    queue = internal_use_queues.get(data.product_id)
                    if queue:
                        iu_item = queue.pop(0)

                qty_item = us_item or iu_item

                # Precio cobrado a ESTE cliente (ya incluye descuento/promo del momento de la venta)
                charged = float(data.price or 0)

                sale_details = {
                    "id": data.id,
                    "product_id": data.product_id,
                    "quantity": data.quantity,
                    "price": charged,
                    "customer_unit_price": charged,
                    "is_unit_sale_order": is_unit_sale_order,
                    "is_internal_use_order": is_internal_use_order,
                    "is_unit_sale": us_item is not None,
                    "is_internal_use": iu_item is not None,
                    "unit_measure": (qty_item.unit_measure or "") if qty_item else None,
                    "unit_quantity": float(qty_item.unit_quantity) if qty_item and qty_item.unit_quantity is not None else None,
                    "unit_price": float(getattr(qty_item, "unit_price", None) or getattr(qty_item, "unit_cost", None) or 0) if qty_item else None,
                    "line_total": float(qty_item.line_total) if qty_item and qty_item.line_total is not None else None,
                    "subtotal": resolved_subtotal,
                    "tax": resolved_tax,
                    "shipping_cost": data.shipping_cost,
                    "total": resolved_total,
                    "status_id": data.status_id,
                    "dte_type_id": data.dte_type_id,
                    "credit_note_folio": data.credit_note_folio or 0,
                    "shipping_method_id": data.shipping_method_id,
                    "payment_support": data.payment_support,
                    "delivery_address": data.delivery_address,
                    "added_date": data.added_date.strftime("%d-%m-%Y %H:%M:%S"),
                    "product": data.product,
                    "short_description": data.short_description or "",
                    "customer_name": data.customer_name
                }

                if data.product_id and not is_internal_use_order:
                    usage = sale_usages.get(int(data.product_id))
                    cust_disc = customer_discounts.get(int(data.product_id), 0.0)
                    list_price = float(pricing_service.get_product_public_price(int(data.product_id)) or 0)

                    # Promo aplicada en esta venta
                    if usage:
                        promo_price = float(usage["promotional_price"] or 0)
                        original = float(usage["original_price"] or 0)
                        if promo_price > 0 and abs(charged - promo_price) <= 1:
                            sale_details["has_product_promotion"] = True
                            sale_details["promotion_discount_percent"] = usage["discount_percent"]
                            sale_details["public_sale_price_original"] = original
                            sale_details["public_sale_price"] = promo_price

                    # Descuento particular del cliente (precio cobrado < lista)
                    if cust_disc > 0:
                        sale_details["has_customer_discount"] = True
                        sale_details["customer_discount_percent"] = cust_disc
                        if list_price > 0 and list_price > charged + 1:
                            sale_details["public_sale_price_original"] = sale_details.get(
                                "public_sale_price_original", list_price
                            )
                    elif list_price > 0 and list_price > charged + 1 and not sale_details.get("has_product_promotion"):
                        # Precio especial distinto a lista aunque no haya % en tabla
                        sale_details["public_sale_price_original"] = list_price

                sale_data.append(sale_details)

            return {"sale_data": sale_data}
            
        except Exception as e:
            return {"error": str(e)}
        

    def change_status(self, id, status_id):
        try:
            # Bloquear la venta para evitar procesamiento concurrente
            existing_sale = (
                self.db.query(SaleModel)
                .filter(SaleModel.id == id)
                .with_for_update(nowait=True)
                .one_or_none()
            )
        except Exception as lock_error:
            # Si falla el bloqueo, la venta está siendo procesada por otro proceso
            error_msg = str(lock_error).lower()
            if "lock" in error_msg or "wait" in error_msg or "timeout" in error_msg:
                raise Exception("La venta está siendo procesada por otro proceso. Por favor, intente nuevamente en unos segundos.")
            # Re-lanzar el error si no es de bloqueo
            raise

        if not existing_sale:
            return "No data found"

        # Verificar si la venta ya está en el estado deseado
        if existing_sale.status_id == status_id:
            return "Sale already in this status"

        try:
            # Si se acepta el pago (status_id = 2) o se marca A crédito (6), procesar productos
            if status_id in (SaleStatus.IN_PROCESS, SaleStatus.CREDIT):
                # Primero verificar TODOS los productos de la venta para debugging
                all_sale_products = (
                    self.db.query(SaleProductModel)
                    .filter(SaleProductModel.sale_id == id)
                    .all()
                )
                print(f"[CHANGE_STATUS] Venta ID: {id}, Total de productos en la venta: {len(all_sale_products)}")
                for sp in all_sale_products:
                    print(f"[CHANGE_STATUS] Producto ID: {sp.product_id}, Cantidad: {sp.quantity}, inventory_movement_id: {sp.inventory_movement_id}")
                
                # Ahora verificar si hay productos de la venta que aún no se han procesado
                sale_products_unprocessed = (
                    self.db.query(SaleProductModel)
                    .filter(SaleProductModel.sale_id == id)
                    .filter(SaleProductModel.inventory_movement_id.is_(None))
                    .all()
                )

                print(f"[CHANGE_STATUS] Venta ID: {id}, Productos sin procesar encontrados: {len(sale_products_unprocessed)}")
                for sp in sale_products_unprocessed:
                    print(f"[CHANGE_STATUS] Producto sin procesar - ID: {sp.product_id}, Cantidad: {sp.quantity}, inventory_movement_id: {sp.inventory_movement_id}")

                # Si hay productos sin procesar, validar stock ANTES de procesar
                if sale_products_unprocessed:
                    # Validar que todos los productos tengan stock disponible antes de procesar
                    for sale_product in sale_products_unprocessed:
                        product_id = sale_product.product_id
                        quantity = sale_product.quantity
                        
                        if quantity <= 0:
                            continue

                        needed_base = self._order_qty_to_base_units(product_id, quantity)
                        if needed_base <= 0:
                            continue
                        
                        total_stock = stock_sum_for_product(self.db, product_id)
                        
                        if total_stock < needed_base:
                            error_msg = (
                                f"Stock insuficiente para el producto ID {product_id}. "
                                f"Disponible: {total_stock}, solicitado: {quantity} pedido(s) = {needed_base} u. inventario"
                            )
                            print(f"[CHANGE_STATUS] ERROR: {error_msg}")
                            return {"status": "error", "message": error_msg}
                        
                        # Verificar que exista inventario para el producto
                        inventory = (
                            self.db.query(InventoryModel)
                            .filter(InventoryModel.product_id == product_id)
                            .first()
                        )
                        
                        if not inventory:
                            error_msg = f"No se encontró inventario para el producto ID {product_id}"
                            print(f"[CHANGE_STATUS] ERROR: {error_msg}")
                            return {"status": "error", "message": error_msg}
                    
                    # Si todas las validaciones pasan, procesar productos
                    print(f"[CHANGE_STATUS] Procesando {len(sale_products_unprocessed)} productos sin procesar")
                    for sale_product in sale_products_unprocessed:
                        product_id = sale_product.product_id
                        quantity = sale_product.quantity
                        packages_ordered = int(quantity)
                        product_price = sale_product.price

                        if quantity <= 0:
                            continue

                        effective_qty = self._order_qty_to_base_units(product_id, quantity)
                        if effective_qty <= 0:
                            continue

                        price_per_package = int(product_price or 0)
                        movement_unit_cost = sale_acceptance_unit_cost_from_movements(self.db, product_id)

                        main_movement, exit_error = self._create_consolidated_sale_inventory_exit(
                            existing_sale.id,
                            product_id,
                            effective_qty,
                            movement_unit_cost,
                            reason_prefix="Venta",
                        )
                        if exit_error:
                            print(f"[CHANGE_STATUS] ERROR: {exit_error}")
                            return {"status": "error", "message": exit_error}

                        inventory = (
                            self.db.query(InventoryModel)
                            .filter(InventoryModel.id == main_movement.inventory_id)
                            .first()
                        )

                        sale_product.inventory_movement_id = main_movement.id
                        sale_product.inventory_id = inventory.id if inventory else None
                        sale_product.lot_item_id = main_movement.lot_item_id
                        sale_product.quantity = packages_ordered
                        sale_product.price = price_per_package
                        self.db.flush()
                        print(
                            f"[CHANGE_STATUS] Salida consolidada: sale_id={existing_sale.id}, "
                            f"product_id={product_id}, quantity={main_movement.quantity}, "
                            f"reason={main_movement.reason}"
                        )

                # Si no hay productos sin procesar, buscar presupuesto aceptado del mismo cliente
                if not sale_products_unprocessed:
                    budget = (
                        self.db.query(BudgetModel)
                        .filter(BudgetModel.customer_id == existing_sale.customer_id)
                        .filter(BudgetModel.status_id == 1)
                        .filter(BudgetModel.total == existing_sale.total)
                        .order_by(BudgetModel.updated_date.desc())
                        .first()
                    )

                    if budget:
                        # Obtener productos del presupuesto
                        products = (
                            self.db.query(BudgetProductModel)
                            .filter(BudgetProductModel.budget_id == budget.id)
                            .all()
                        )

                        if products:
                            # Validar stock disponible para todos los productos
                            for product in products:
                                quantity = product.quantity if product.quantity else 0
                                if quantity <= 0:
                                    continue

                                product_id = product.product_id
                                needed_base = self._order_qty_to_base_units(product_id, quantity)
                                if needed_base <= 0:
                                    continue
                                
                                total_stock = stock_sum_for_product(self.db, product_id)
                                
                                if total_stock < needed_base:
                                    return {"status": "error", "message": "Uno de los productos solicitados no tiene la cantidad disponible"}

                            # Procesar productos
                            for product in products:
                                quantity = product.quantity if product.quantity else 0
                                if quantity <= 0:
                                    continue

                                product_id = product.product_id
                                packages_ordered = int(quantity)
                                effective_qty = self._order_qty_to_base_units(product_id, quantity)
                                if effective_qty <= 0:
                                    continue

                                line_total = float(product.total or 0)
                                price_per_package = (
                                    int(round(line_total / packages_ordered))
                                    if packages_ordered > 0
                                    else int(product.total or 0)
                                )

                                movement_uc_budget = sale_acceptance_unit_cost_from_movements(self.db, product_id)

                                main_movement, exit_error = self._create_consolidated_sale_inventory_exit(
                                    existing_sale.id,
                                    product_id,
                                    effective_qty,
                                    movement_uc_budget,
                                    reason_prefix="Venta desde presupuesto",
                                )
                                if exit_error:
                                    error_msg = exit_error
                                    print(f"[CHANGE_STATUS] ERROR: {error_msg}")
                                    return {"status": "error", "message": error_msg}

                                inventory = (
                                    self.db.query(InventoryModel)
                                    .filter(InventoryModel.id == main_movement.inventory_id)
                                    .first()
                                )

                                sale_product = SaleProductModel(
                                    sale_id=existing_sale.id,
                                    product_id=product_id,
                                    inventory_movement_id=main_movement.id,
                                    inventory_id=inventory.id if inventory else None,
                                    lot_item_id=main_movement.lot_item_id,
                                    quantity=packages_ordered,
                                    price=price_per_package,
                                )
                                self.db.add(sale_product)
                                self.db.flush()

                PromotionPricingService(self.db).record_sale_promotion_usages(id)

            existing_sale.status_id = status_id
            existing_sale.updated_date = datetime.utcnow()

            self.db.commit()
            self.db.refresh(existing_sale)
            print(f"[CHANGE_STATUS] Venta {id} actualizada exitosamente. Status cambiado a {status_id}")
            return "Sale updated successfully"
        except Exception as e:
            self.db.rollback()
            error_message = str(e)
            # Si es un error de bloqueo, lanzar excepción para que el router lo maneje
            if "could not obtain lock" in error_message.lower() or "lock" in error_message.lower() or "deadlock" in error_message.lower():
                raise Exception(f"La venta está siendo procesada por otro proceso. Error: {error_message}")
            return {"status": "error", "message": error_message}

    def mark_as_credit(self, sale_id: int):
        """Pasa la venta a A crédito y descuenta inventario de inmediato."""
        change_result = self.change_status(sale_id, SaleStatus.CREDIT)
        if change_result == "Sale already in this status":
            return {"status": "success", "message": "La venta ya está a crédito"}
        if change_result == "No data found":
            return {"status": "error", "message": "Venta no encontrada"}
        if isinstance(change_result, dict) and change_result.get("status") == "error":
            return change_result
        if change_result == "Sale updated successfully":
            return {"status": "success", "message": "Pedido marcado a crédito"}
        return {"status": "error", "message": str(change_result)}

    def _sale_has_folio(self, sale) -> bool:
        try:
            return int(sale.folio or 0) > 0
        except (TypeError, ValueError):
            return False

    def issue_sale_dte(self, sale_id: int):
        """Emite boleta o factura si la venta está marcada Con DTE y aún no tiene folio."""
        sale = self.db.query(SaleModel).filter(SaleModel.id == sale_id).first()
        if not sale:
            return {"status": "error", "message": "Venta no encontrada"}

        if int(sale.dte_status_id or 0) != 1:
            return {"status": "success", "skipped": True, "folio": sale.folio or 0}

        if self._sale_has_folio(sale):
            return {"status": "success", "folio": int(sale.folio), "skipped": True}

        from app.backend.classes.dte_class import DteClass

        folio = DteClass(self.db).generate_dte(sale.id)
        if not folio or int(folio) <= 0:
            return {
                "status": "error",
                "message": "No se pudo generar la boleta o factura.",
            }

        sale.folio = int(folio)
        sale.sii_status = "PENDING"
        sale.updated_date = datetime.now()
        self.db.commit()
        self.db.refresh(sale)

        try:
            customer = (
                self.db.query(CustomerModel)
                .filter(CustomerModel.id == sale.customer_id)
                .first()
            )
            if customer and customer.phone:
                dte_type = (
                    "Boleta Electrónica"
                    if sale.dte_type_id in (1, 39)
                    else "Factura Electrónica"
                )
                date_formatted = (
                    sale.added_date.strftime("%d-%m-%Y") if sale.added_date else ""
                )
                WhatsappClass(self.db).send_dte(
                    customer_phone=customer.phone,
                    dte_type=dte_type,
                    folio=sale.folio,
                    date=date_formatted,
                    amount=int(sale.total or 0),
                    dynamic_value=sale.folio,
                    sale_id=sale.id,
                )
        except Exception as whatsapp_error:
            print(f"[ISSUE_DTE] WhatsApp DTE error for sale {sale.id}: {whatsapp_error}")

        return {"status": "success", "folio": int(sale.folio)}

    def delivered_order(self, order_id: int):
        """
        Mark sale/order as delivered (``status_id`` = ``SaleStatus.DELIVERED``)
        and notify the customer via WhatsApp when a phone number exists.
        Credit orders emit boleta/factura before moving to delivered.
        """
        sale = self.db.query(SaleModel).filter(SaleModel.id == order_id).first()
        if not sale:
            return {"status": "error", "message": "Order not found"}

        from_credit = int(sale.status_id or 0) == SaleStatus.CREDIT
        issued_folio = None
        if from_credit:
            dte_result = self.issue_sale_dte(order_id)
            if dte_result.get("status") == "error":
                return dte_result
            issued_folio = dte_result.get("folio")

        change_result = self.change_status(order_id, SaleStatus.DELIVERED)

        if isinstance(change_result, dict) and change_result.get("status") == "error":
            return change_result
        if change_result == "No data found":
            return {"status": "error", "message": "Order not found"}
        if change_result == "Sale already in this status":
            return {"status": "success", "message": "Order already marked as delivered"}

        try:
            sale = self.db.query(SaleModel).filter(SaleModel.id == order_id).first()
            if sale:
                customer = (
                    self.db.query(CustomerModel)
                    .filter(CustomerModel.id == sale.customer_id)
                    .first()
                )
                if customer and customer.phone:
                    WhatsappClass(self.db).send_delivered_order(
                        customer_phone=customer.phone,
                        order_id=sale.id,
                        sale_id=sale.id,
                    )
                    print(
                        f"[DELIVERED_ORDER] WhatsApp alert sent to customer {customer.phone} "
                        f"for order {order_id}"
                    )
                else:
                    print("[DELIVERED_ORDER] Customer not found or missing phone; WhatsApp skipped")
        except Exception as e:
            print(f"[DELIVERED_ORDER] WhatsApp error for order {order_id}: {e}")

        if from_credit and issued_folio:
            return {
                "status": "success",
                "message": "Order marked as delivered",
                "folio": issued_folio,
            }
        return {"status": "success", "message": "Order marked as delivered"}

    def get_sales_report(self, start_date=None, end_date=None):
        try:
            from datetime import datetime, date
            
            # Si no se proporcionan fechas, usar el mes actual por defecto
            if not start_date or not start_date.strip():
                today = date.today()
                start_date = today.replace(day=1).strftime("%Y-%m-%d")  # Primer día del mes actual
            
            if not end_date or not end_date.strip():
                today = date.today()
                end_date = today.strftime("%Y-%m-%d")  # Último día del mes actual (hoy)
            
            # unit_cost: costo registrado en el movimiento de venta (inventories_movements)
            individual_sales_query = (
                self.db.query(
                    ProductModel.id.label("product_id"),
                    ProductModel.product.label("product_name"),
                    ProductModel.code.label("product_code"),
                    ProductModel.unit_measure_id,
                    UnitMeasureModel.unit_measure,
                    UnitFeatureModel.quantity_per_package,
                    SaleProductModel.quantity,
                    SaleProductModel.price.label("sale_price"),
                    LotItemModel.public_sale_price,
                    LotItemModel.private_sale_price,
                    func.coalesce(InventoryMovementModel.unit_cost, 0).label("unit_cost"),
                    LotItemModel.id.label("lot_item_id"),
                    LotModel.lot_number,
                    LotModel.arrival_date,
                    SaleModel.added_date,
                    UserModel.rol_id.label("user_rol_id")
                )
                .join(SaleProductModel, SaleProductModel.product_id == ProductModel.id)
                .join(SaleModel, SaleModel.id == SaleProductModel.sale_id)
                .join(InventoryMovementModel, InventoryMovementModel.id == SaleProductModel.inventory_movement_id, isouter=True)
                .join(LotItemModel, LotItemModel.id == SaleProductModel.lot_item_id, isouter=True)
                .join(LotModel, LotModel.id == LotItemModel.lot_id, isouter=True)
                .join(UnitMeasureModel, UnitMeasureModel.id == ProductModel.unit_measure_id, isouter=True)
                .join(UnitFeatureModel, UnitFeatureModel.product_id == ProductModel.id, isouter=True)
                .join(CustomerModel, CustomerModel.id == SaleModel.customer_id, isouter=True)
                .join(UserModel, UserModel.rut == CustomerModel.identification_number, isouter=True)
                .filter(SaleModel.status_id.in_([2, 4]))  # Incluir ventas aceptadas (2) y entregadas (4)
            )
            
            # Aplicar filtros de fecha
            try:
                start_datetime = datetime.strptime(start_date, "%Y-%m-%d")
                individual_sales_query = individual_sales_query.filter(SaleModel.added_date >= start_datetime)
            except ValueError:
                return {"status": "error", "message": "Formato de fecha inválido para start_date. Use YYYY-MM-DD"}
            
            try:
                end_datetime = datetime.strptime(end_date, "%Y-%m-%d")
                end_datetime = end_datetime.replace(hour=23, minute=59, second=59)
                individual_sales_query = individual_sales_query.filter(SaleModel.added_date <= end_datetime)
            except ValueError:
                return {"status": "error", "message": "Formato de fecha inválido para end_date. Use YYYY-MM-DD"}
            
            individual_sales = individual_sales_query.all()
            
            # Incluir información de filtro en el mensaje de respuesta
            filter_info = ""
            if start_date and end_date:
                filter_info = f" (período: {start_date} a {end_date})"
            elif start_date:
                filter_info = f" (desde: {start_date})"
            elif end_date:
                filter_info = f" (hasta: {end_date})"
            
            if not individual_sales:
                return {
                    "status": "success",
                    "message": f"No se encontraron ventas{filter_info}",
                    "period": {"start_date": start_date, "end_date": end_date},
                    "data": []
                }
            
            # Agrupar por producto y lote
            products_data = {}
            
            for sale in individual_sales:
                product_id = sale.product_id
                lot_item_id = sale.lot_item_id
                
                if product_id not in products_data:
                    # Calcular la cantidad total representada en la unidad de medida
                    quantity_per_package = float(sale.quantity_per_package) if sale.quantity_per_package else 1.0
                    unit_measure_name = sale.unit_measure if sale.unit_measure else "unidades"
                    
                    # Calcular precios por unidad de medida (no por paquete)
                    # Los precios en BD están por paquete, los convertimos a por unidad de medida
                    public_price_per_unit = float(sale.public_sale_price) / quantity_per_package if sale.public_sale_price and quantity_per_package > 0 else 0
                    private_price_per_unit = float(sale.private_sale_price) / quantity_per_package if sale.private_sale_price and quantity_per_package > 0 else 0
                    
                    products_data[product_id] = {
                        "product_id": product_id,
                        "product_name": sale.product_name,
                        "product_code": sale.product_code,
                        "unit_measure": unit_measure_name,
                        "quantity_per_package": quantity_per_package,
                        "total_quantity": 0,
                        "total_unit_measure_quantity": 0,  # Nueva: cantidad total en unidad de medida
                        "public_sales": {"quantity": 0, "revenue": 0, "count": 0, "unit_measure_quantity": 0},
                        "private_sales": {"quantity": 0, "revenue": 0, "count": 0, "unit_measure_quantity": 0},
                        "total_revenue": 0,
                        "total_cost": 0,
                        "prices": {
                            "public_price_per_package": float(sale.public_sale_price) if sale.public_sale_price else 0,
                            "private_price_per_package": float(sale.private_sale_price) if sale.private_sale_price else 0,
                            "public_price_per_unit": public_price_per_unit,
                            "private_price_per_unit": private_price_per_unit,
                            "average_unit_cost_per_unit": 0
                        }
                    }
                
                
                # Calcular valores
                quantity = sale.quantity
                quantity_per_package = products_data[product_id]["quantity_per_package"]
                unit_measure_quantity = quantity * quantity_per_package  # Cantidad en unidad de medida
                
                # IMPORTANTE: El unit_cost en BD está por PAQUETE, lo convertimos a por unidad
                cost_per_package = sale.unit_cost if sale.unit_cost is not None else 0  # Costo por paquete
                cost_per_unit = cost_per_package / quantity_per_package if quantity_per_package > 0 and cost_per_package > 0 else 0  # Costo por unidad
                
                # Los precios de venta están por paquete, los convertimos a por unidad de medida
                unit_measure_sale_price = sale.sale_price / quantity_per_package if quantity_per_package > 0 else sale.sale_price
                
                # Calcular revenue y cost basado en la cantidad real en unidad de medida
                revenue = unit_measure_quantity * unit_measure_sale_price  # Revenue por cantidad real
                cost = unit_measure_quantity * cost_per_unit         # Cost por cantidad real
                
                # Actualizar totales del producto
                products_data[product_id]["total_quantity"] += quantity
                products_data[product_id]["total_unit_measure_quantity"] += unit_measure_quantity
                products_data[product_id]["total_revenue"] += revenue
                products_data[product_id]["total_cost"] += cost
                
                
                # Determinar tipo de venta basado en el rol_id del usuario
                # rol_id 5 = venta pública, rol_id 1 o 2 = venta privada
                # Si no existe usuario o rol_id es None, por defecto es pública
                if sale.user_rol_id == 5:
                    price_type = 'public'
                elif sale.user_rol_id in [1, 2]:
                    price_type = 'private'
                else:  # rol_id None, 0 u otros = venta pública por defecto
                    price_type = 'public'
                
                # Clasificar por tipo de precio (producto)
                if price_type == 'public':
                    products_data[product_id]["public_sales"]["quantity"] += quantity
                    products_data[product_id]["public_sales"]["unit_measure_quantity"] += unit_measure_quantity
                    products_data[product_id]["public_sales"]["revenue"] += revenue
                    products_data[product_id]["public_sales"]["count"] += 1
                else:  # private o otros
                    products_data[product_id]["private_sales"]["quantity"] += quantity
                    products_data[product_id]["private_sales"]["unit_measure_quantity"] += unit_measure_quantity
                    products_data[product_id]["private_sales"]["revenue"] += revenue
                    products_data[product_id]["private_sales"]["count"] += 1
            
            # Formatear datos para respuesta
            formatted_data = []
            total_revenue = 0
            total_cost = 0
            total_profit = 0
            
            for product_data in products_data.values():
                # Calcular costo unitario promedio POR UNIDAD DE MEDIDA
                avg_unit_cost_per_unit = product_data["total_cost"] / product_data["total_unit_measure_quantity"] if product_data["total_unit_measure_quantity"] > 0 else 0
                product_data["prices"]["average_unit_cost_per_unit"] = round(avg_unit_cost_per_unit, 2)
                
                # Calcular ganancias
                actual_profit = product_data["total_revenue"] - product_data["total_cost"]
                
                # Calcular porcentajes de ventas por tipo
                total_qty = product_data["total_quantity"]
                public_percent = (product_data["public_sales"]["quantity"] / total_qty * 100) if total_qty > 0 else 0
                private_percent = (product_data["private_sales"]["quantity"] / total_qty * 100) if total_qty > 0 else 0
                
                product_summary = {
                    "product_id": product_data["product_id"],
                    "product_name": product_data["product_name"],
                    "product_code": product_data["product_code"],
                    "unit_measure": product_data["unit_measure"],
                    "quantity_per_package": product_data["quantity_per_package"],
                    "quantity_sold": product_data["total_quantity"],
                    "unit_measure_quantity_sold": round(product_data["total_unit_measure_quantity"], 2),
                    "prices": product_data["prices"],
                    "sales_breakdown": {
                        "public_sales": {
                            "quantity": product_data["public_sales"]["quantity"],
                            "unit_measure_quantity": round(product_data["public_sales"]["unit_measure_quantity"], 2),
                            "percentage": round(public_percent, 1),
                            "revenue": round(product_data["public_sales"]["revenue"], 2),
                            "transactions": product_data["public_sales"]["count"]
                        },
                        "private_sales": {
                            "quantity": product_data["private_sales"]["quantity"],
                            "unit_measure_quantity": round(product_data["private_sales"]["unit_measure_quantity"], 2),
                            "percentage": round(private_percent, 1),
                            "revenue": round(product_data["private_sales"]["revenue"], 2),
                            "transactions": product_data["private_sales"]["count"]
                        }
                    },
                    "totals": {
                        "total_revenue": round(product_data["total_revenue"], 2),
                        "total_cost": round(product_data["total_cost"], 2),
                        "total_profit": round(actual_profit, 2),
                        "profit_margin_percent": round((actual_profit / product_data["total_revenue"] * 100), 2) if product_data["total_revenue"] > 0 else 0
                    }
                }
                
                formatted_data.append(product_summary)
                
                # Sumar totales generales
                total_revenue += product_data["total_revenue"]
                total_cost += product_data["total_cost"]
                total_profit += actual_profit
            
            # Ordenar por cantidad vendida
            formatted_data.sort(key=lambda x: x["quantity_sold"], reverse=True)
            
            # Resumen general
            summary = {
                "total_products": len(formatted_data),
                "total_revenue": round(total_revenue, 2),
                "total_cost": round(total_cost, 2),
                "total_profit": round(total_profit, 2),
                "overall_margin_percent": round((total_profit / total_revenue * 100), 2) if total_revenue > 0 else 0
            }
            
            return {
                "status": "success",
                "message": f"Reporte generado para {len(formatted_data)} productos",
                "period": {"start_date": start_date, "end_date": end_date},
                "summary": summary,
                "data": formatted_data
            }
            
        except Exception as e:
            return {"status": "error", "message": f"Error al generar reporte: {str(e)}"}
    
    def delete(self, sale_id: int):
        try:
            # Buscar la venta
            sale = self.db.query(SaleModel).filter(SaleModel.id == sale_id).first()
            
            if not sale:
                return {"status": "error", "message": "Venta no encontrada"}
            
            # Verificar si la venta tiene un DTE generado (folio)
            if sale.folio:
                return {"status": "error", "message": "No se puede eliminar una venta con DTE generado"}

            has_inventory_movements = (
                self.db.query(SaleProductModel)
                .filter(SaleProductModel.sale_id == sale_id)
                .filter(SaleProductModel.inventory_movement_id.isnot(None))
                .first()
                is not None
            )
            if int(sale.status_id or 0) == SaleStatus.CREDIT or has_inventory_movements:
                reverse_result = self.reverse(sale_id)
                if isinstance(reverse_result, str) and reverse_result.startswith("Error"):
                    return {
                        "status": "error",
                        "message": reverse_result or "No se pudieron devolver los productos al inventario",
                    }
            
            # Buscar todos los productos de la venta
            sale_products = (
                self.db.query(SaleProductModel)
                .filter(SaleProductModel.sale_id == sale_id)
                .all()
            )
            
            # Eliminar cada producto de la venta
            for sale_product in sale_products:
                self.db.delete(sale_product)
            
            # Eliminar la venta
            self.db.delete(sale)
            
            # Confirmar cambios
            self.db.commit()
            
            return {"status": "success", "message": "Venta eliminada correctamente"}
            
        except Exception as e:
            self.db.rollback()
            return {"status": "error", "message": f"Error al eliminar la venta: {str(e)}"}

    def download_credit_pdf(self, sale_id: int):
        """Devuelve el PDF del presupuesto de un pedido a crédito."""
        sale = self.db.query(SaleModel).filter(SaleModel.id == sale_id).first()
        if not sale:
            raise HTTPException(status_code=404, detail="Pedido no encontrado")
        if int(sale.status_id or 0) != SaleStatus.CREDIT:
            raise HTTPException(status_code=400, detail="Solo se puede descargar el presupuesto de un pedido a crédito")

        from app.backend.classes.template_class import TemplateClass

        template = TemplateClass(self.db)
        html_pdf = template.generate_credit_sale_pdf_html(sale_id)
        if not (html_pdf or "").strip():
            raise HTTPException(status_code=400, detail="No se pudo generar el presupuesto")

        try:
            pdf_bytes = template.html_to_pdf_bytes(html_pdf, quote_layout=True)
        except Exception as pdf_error:
            print(f"[CREDIT_PDF] PDF error sale {sale_id}: {pdf_error}")
            raise HTTPException(status_code=500, detail="No se pudo generar el PDF del presupuesto")

        if not pdf_bytes or pdf_bytes[:4] != b"%PDF":
            raise HTTPException(status_code=500, detail="No se pudo generar el PDF del presupuesto")

        document_number = self.credit_quote_document_number(sale_id)
        filename = f"presupuesto_{document_number}.pdf"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f"attachment; filename={filename}",
                "Content-Type": "application/pdf",
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "X-Quote-Id": str(document_number),
                "Access-Control-Expose-Headers": "Content-Disposition, X-Quote-Id",
            },
        )

    def credit_quote_document_number(self, sale_id: int) -> int:
        """ID del presupuesto asociado al pedido a crédito, o el ID del pedido si no hay presupuesto."""
        try:
            from app.backend.classes.template_class import TemplateClass

            budget_id = TemplateClass(self.db).budget_id_for_credit_sale(sale_id)
            if budget_id:
                return int(budget_id)
        except Exception as lookup_error:
            print(f"[CREDIT_PDF] budget lookup sale {sale_id}: {lookup_error}")
        return int(sale_id)

    def resend_credit(self, sale_id: int, phone: str = None, email: str = None):
        """Reenvía el presupuesto de un pedido a crédito por WhatsApp y/o correo."""
        sale = self.db.query(SaleModel).filter(SaleModel.id == sale_id).first()
        if not sale:
            return {"status": "error", "message": "Pedido no encontrado"}
        if int(sale.status_id or 0) != SaleStatus.CREDIT:
            return {"status": "error", "message": "Solo se pueden reenviar pedidos a crédito"}

        phone_value = (phone or "").strip()
        email_value = (email or "").strip()
        if phone_value in ("+569", "569", "+56"):
            phone_value = ""
        if not phone_value and not email_value:
            return {"status": "error", "message": "Debe indicar un celular o un correo"}
        if phone_value:
            phone_digits = re.sub(r"\D", "", phone_value)
            if phone_digits.startswith("9") and len(phone_digits) == 9:
                phone_digits = "56" + phone_digits
            if not re.fullmatch(r"569\d{8}", phone_digits):
                return {"status": "error", "message": "El celular debe tener el formato +569 y 8 dígitos"}
            phone_value = phone_digits
        if email_value and not re.fullmatch(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", email_value):
            return {"status": "error", "message": "El correo no es válido"}

        from app.backend.classes.template_class import TemplateClass
        from app.backend.classes.email_class import EmailClass

        try:
            template = TemplateClass(self.db)
            pdf_bytes = None
            try:
                html_pdf = template.generate_credit_sale_pdf_html(sale_id)
                if (html_pdf or "").strip():
                    pdf_bytes = template.html_to_pdf_bytes(html_pdf, quote_layout=True)
            except Exception as pdf_error:
                print(f"[RESEND_CREDIT] PDF error sale {sale_id}: {pdf_error}")

            customer = (
                self.db.query(CustomerModel)
                .filter(CustomerModel.id == sale.customer_id)
                .first()
            )
            customer_name = (customer.social_reason if customer else None) or "Cliente"
            document_number = self.credit_quote_document_number(sale_id)
            pdf_filename = f"presupuesto_{document_number}.pdf"
            products = (
                self.db.query(ProductModel.product, SaleProductModel.quantity)
                .join(SaleProductModel, SaleProductModel.product_id == ProductModel.id)
                .filter(SaleProductModel.sale_id == sale_id)
                .all()
            )
            products_text = ", ".join(
                f"{(item.product or 'Producto')} x {int(float(item.quantity or 0))}" for item in products
            ) or "Sin productos"
            total_formatted = f"{int(float(sale.total or 0)):,}".replace(",", ".")
            caption = (
                f"Presupuesto pedido a crédito #{sale_id} de {customer_name}. "
                f"Productos: {products_text}. Total: ${total_formatted}."
            )

            results = {"whatsapp": None, "email": None}
            errors = []

            if phone_value:
                whatsapp = WhatsappClass(self.db)
                wa_response = whatsapp.resend_credit_quote(sale_id, phone_value, pdf_bytes=pdf_bytes)
                if wa_response is not None and getattr(wa_response, "status_code", 0) == 200:
                    wa_result = {"status": "success", "message": "WhatsApp enviado"}
                else:
                    wa_result = {
                        "status": "error",
                        "message": getattr(wa_response, "error_message", None) or "No se pudo enviar el WhatsApp",
                    }
                results["whatsapp"] = wa_result
                if wa_result.get("status") != "success":
                    errors.append(wa_result.get("message") or "Error al enviar WhatsApp")

            if email_value:
                if "@" not in email_value:
                    errors.append("El correo no es válido")
                    results["email"] = {"status": "error", "message": "El correo no es válido"}
                else:
                    body_html = template.render_quote_email_html(
                        customer_name=customer_name,
                        document_number=document_number,
                        total=sale.total or 0,
                        pdf_filename=pdf_filename,
                    )
                    email_client = EmailClass(
                        "bergerseidle@vitrificadoschile.com",
                        "La Casa del Vitrificado",
                        "bhva zicx wfub duxg",
                    )
                    email_result = email_client.send_email(
                        receiver_email=email_value,
                        subject=f"Presupuesto #{document_number} — La Casa del Vitrificado",
                        message=body_html,
                        pdf_bytes=pdf_bytes,
                        pdf_filename=pdf_filename,
                        inline_logo_bytes=template.quote_logo_bytes(),
                    )
                    if "correctamente" in (email_result or "").lower():
                        results["email"] = {"status": "success", "message": "Correo enviado"}
                    else:
                        results["email"] = {"status": "error", "message": email_result or "Error al enviar el correo"}
                        errors.append(results["email"]["message"])

            if errors and not (
                (results["whatsapp"] and results["whatsapp"].get("status") == "success")
                or (results["email"] and results["email"].get("status") == "success")
            ):
                return {"status": "error", "message": " ".join(errors), "results": results}

            sent = []
            if results["whatsapp"] and results["whatsapp"].get("status") == "success":
                sent.append("WhatsApp")
            if results["email"] and results["email"].get("status") == "success":
                sent.append("correo")
            message = f"Presupuesto reenviado por {' y '.join(sent)}."
            if errors:
                message += " " + " ".join(errors)
            return {"status": "success", "message": message, "results": results}
        except Exception as resend_error:
            print(f"[RESEND_CREDIT] sale {sale_id}: {resend_error}")
            try:
                from app.backend.classes.error_log_class import ErrorLogClass

                ErrorLogClass.log(
                    message=str(resend_error) or "No se pudo reenviar el presupuesto",
                    level="error",
                    source="sales.resend_credit",
                    method="POST",
                    path=f"/sales/resend_credit/{sale_id}",
                    detail=f"sale_id={sale_id}",
                    exc=resend_error,
                )
            except Exception:
                pass
            return {"status": "error", "message": "No se pudo reenviar el presupuesto. Inténtalo de nuevo."}

    def resend_dte(self, sale_id: int, phone: str = None, email: str = None):
        """Reenvía la boleta o factura de un pedido en proceso o entregado."""
        sale = self.db.query(SaleModel).filter(SaleModel.id == sale_id).first()
        if not sale:
            return {"status": "error", "message": "Pedido no encontrado"}
        if int(sale.status_id or 0) not in (SaleStatus.IN_PROCESS, SaleStatus.DELIVERED):
            return {"status": "error", "message": "Solo se puede reenviar la boleta o factura de pedidos en proceso o entregados"}
        if not self._sale_has_folio(sale):
            return {"status": "error", "message": "Este pedido aún no tiene boleta o factura emitida"}
        if (sale.sii_status or "").upper() == "REJECTED":
            return {"status": "error", "message": "La boleta o factura fue rechazada por el SII"}

        phone_value = (phone or "").strip()
        email_value = (email or "").strip()
        if phone_value in ("+569", "569", "+56"):
            phone_value = ""
        if not phone_value and not email_value:
            return {"status": "error", "message": "Debe indicar un celular o un correo"}
        if phone_value:
            phone_digits = re.sub(r"\D", "", phone_value)
            if phone_digits.startswith("9") and len(phone_digits) == 9:
                phone_digits = "56" + phone_digits
            if not re.fullmatch(r"569\d{8}", phone_digits):
                return {"status": "error", "message": "El celular debe tener el formato +569 y 8 dígitos"}
            phone_value = phone_digits
        if email_value and not re.fullmatch(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", email_value):
            return {"status": "error", "message": "El correo no es válido"}

        from app.backend.classes.dte_class import DteClass
        from app.backend.classes.template_class import TemplateClass
        from app.backend.classes.email_class import EmailClass

        try:
            customer = (
                self.db.query(CustomerModel)
                .filter(CustomerModel.id == sale.customer_id)
                .first()
            )
            customer_name = (customer.social_reason if customer else None) or "Cliente"
            is_boleta = sale.dte_type_id in (1, 39)
            document_label = "Boleta electrónica" if is_boleta else "Factura electrónica"
            short_label = "boleta" if is_boleta else "factura"
            results = {"whatsapp": None, "email": None}
            errors = []

            if phone_value:
                wa_response = WhatsappClass(self.db).resend_dte(sale, phone_value)
                if wa_response is not None and getattr(wa_response, "status_code", 0) == 200:
                    wa_result = {"status": "success", "message": "WhatsApp enviado"}
                else:
                    wa_result = {
                        "status": "error",
                        "message": getattr(wa_response, "error_message", None) or "No se pudo enviar el WhatsApp",
                    }
                results["whatsapp"] = wa_result
                if wa_result.get("status") != "success":
                    errors.append(wa_result.get("message") or "Error al enviar WhatsApp")

            if email_value:
                pdf_bytes, pdf_info = DteClass(self.db).get_sale_pdf_bytes(sale)
                if not pdf_bytes:
                    results["email"] = {"status": "error", "message": pdf_info or "No se pudo obtener el PDF del documento"}
                    errors.append(results["email"]["message"])
                else:
                    template = TemplateClass(self.db)
                    body_html = template.render_dte_email_html(
                        customer_name=customer_name,
                        document_label=document_label,
                        folio=sale.folio,
                        total=sale.total or 0,
                        pdf_filename=pdf_info,
                    )
                    email_client = EmailClass(
                        "bergerseidle@vitrificadoschile.com",
                        "La Casa del Vitrificado",
                        "bhva zicx wfub duxg",
                    )
                    email_result = email_client.send_email(
                        receiver_email=email_value,
                        subject=f"{document_label} N° {sale.folio} — La Casa del Vitrificado",
                        message=body_html,
                        pdf_bytes=pdf_bytes,
                        pdf_filename=pdf_info,
                        inline_logo_bytes=template.quote_logo_bytes(),
                    )
                    if "correctamente" in (email_result or "").lower():
                        results["email"] = {"status": "success", "message": "Correo enviado"}
                    else:
                        results["email"] = {"status": "error", "message": email_result or "Error al enviar el correo"}
                        errors.append(results["email"]["message"])

            if errors and not (
                (results["whatsapp"] and results["whatsapp"].get("status") == "success")
                or (results["email"] and results["email"].get("status") == "success")
            ):
                return {"status": "error", "message": " ".join(errors), "results": results}

            sent = []
            if results["whatsapp"] and results["whatsapp"].get("status") == "success":
                sent.append("WhatsApp")
            if results["email"] and results["email"].get("status") == "success":
                sent.append("correo")
            message = f"{document_label} reenviada por {' y '.join(sent)}."
            if errors:
                message += " " + " ".join(errors)
            return {"status": "success", "message": message, "results": results, "document": short_label}
        except Exception as resend_error:
            print(f"[RESEND_DTE] sale {sale_id}: {resend_error}")
            try:
                from app.backend.classes.error_log_class import ErrorLogClass

                ErrorLogClass.log(
                    message=str(resend_error) or "No se pudo reenviar la boleta o factura",
                    level="error",
                    source="sales.resend_dte",
                    method="POST",
                    path=f"/sales/resend_dte/{sale_id}",
                    detail=f"sale_id={sale_id}",
                    exc=resend_error,
                )
            except Exception:
                pass
            return {"status": "error", "message": "No se pudo reenviar la boleta o factura. Inténtalo de nuevo."}

    def _normalize_report_datetime(self, value, end_of_day=False):
        if value is None or value == "":
            return None
        if isinstance(value, str):
            value = datetime.strptime(value.strip()[:10], "%Y-%m-%d")
        if end_of_day and isinstance(value, datetime):
            return value.replace(hour=23, minute=59, second=59)
        return value

    def _report_sales_query(
        self,
        desde=None,
        hasta=None,
        status_id=None,
        customer=None,
        product=None,
        product_id=None,
        customer_id=None,
        category_id=None,
        document=None,
    ):
        query = self.db.query(SaleModel)
        desde_dt = self._normalize_report_datetime(desde)
        hasta_dt = self._normalize_report_datetime(hasta, end_of_day=True)

        if desde_dt:
            query = query.filter(SaleModel.added_date >= desde_dt)
        if hasta_dt:
            query = query.filter(SaleModel.added_date <= hasta_dt)
        query = query.filter(SaleModel.status_id == SaleStatus.DELIVERED)
        if customer_id not in (None, "", 0):
            query = query.filter(SaleModel.customer_id == int(customer_id))

        document_term = str(document or "").strip()
        if document_term:
            if document_term.isdigit():
                document_number = int(document_term)
                query = query.filter(or_(SaleModel.id == document_number, SaleModel.folio == document_number))
            else:
                query = query.filter(SaleModel.id == -1)

        customer_term = (customer or "").strip()
        if customer_term and customer_id in (None, "", 0):
            like = f"%{customer_term}%"
            query = query.join(CustomerModel, CustomerModel.id == SaleModel.customer_id).filter(
                or_(
                    CustomerModel.social_reason.ilike(like),
                    CustomerModel.identification_number.ilike(like),
                )
            )

        selected_product_id = None
        if product_id not in (None, "", 0):
            selected_product_id = int(product_id)

        selected_category_id = None
        if category_id not in (None, "", 0):
            selected_category_id = int(category_id)

        product_term = (product or "").strip()
        if selected_product_id or selected_category_id or product_term:
            query = query.join(SaleProductModel, SaleProductModel.sale_id == SaleModel.id).join(
                ProductModel, ProductModel.id == SaleProductModel.product_id
            )
            if selected_product_id:
                query = query.filter(ProductModel.id == selected_product_id)
            elif product_term:
                like = f"%{product_term}%"
                query = query.filter(
                    or_(
                        ProductModel.product.ilike(like),
                        ProductModel.code.ilike(like),
                    )
                )
            if selected_category_id:
                query = query.filter(ProductModel.category_id == selected_category_id)
            query = query.distinct()

        return query

    def _report_period_payload(self, desde=None, hasta=None):
        desde_dt = self._normalize_report_datetime(desde)
        hasta_dt = self._normalize_report_datetime(hasta)
        return {
            "date_from": desde_dt.strftime("%Y-%m-%d") if desde_dt else None,
            "date_to": hasta_dt.strftime("%Y-%m-%d") if hasta_dt else None,
        }

    def _empty_report_totals(self):
        return {"subtotal": 0, "tax": 0, "total": 0}

    def get_top_customers(self, limit=10):
        """
        Obtiene los clientes que más han comprado, ordenados de mayor a menor.
        
        Args:
            limit: Número de clientes a retornar (default: 10)
        
        Returns:
            Lista de diccionarios con información del cliente y cantidad de compras
        """
        try:
            # Contar ventas por cliente, hacer JOIN con CustomerModel y ordenar por cantidad descendente
            top_customers = (
                self.db.query(
                    CustomerModel.id,
                    CustomerModel.social_reason,
                    CustomerModel.identification_number,
                    CustomerModel.phone,
                    CustomerModel.email,
                    func.count(SaleModel.id).label('total_purchases')
                )
                .join(SaleModel, CustomerModel.id == SaleModel.customer_id)
                .group_by(
                    CustomerModel.id,
                    CustomerModel.social_reason,
                    CustomerModel.identification_number,
                    CustomerModel.phone,
                    CustomerModel.email
                )
                .order_by(func.count(SaleModel.id).desc())
                .limit(limit)
                .all()
            )
            
            # Formatear los resultados
            result = []
            for customer in top_customers:
                result.append({
                    "customer_id": customer.id,
                    "social_reason": customer.social_reason,
                    "identification_number": customer.identification_number,
                    "phone": customer.phone,
                    "email": customer.email,
                    "total_purchases": customer.total_purchases
                })
            
            return result
            
        except Exception as e:
            print(f"[ERROR] Error al obtener top clientes: {str(e)}")
            import traceback
            print(f"[ERROR] Traceback: {traceback.format_exc()}")
            return []

    def get_sales_report(self, desde=None, hasta=None, status_id=None, customer=None, product=None, product_id=None, customer_id=None, category_id=None):
        """Product sales report with optional date, status, customer and product filters."""
        try:
            sales_query = self._report_sales_query(
                desde, hasta, status_id, customer, product, product_id, customer_id, category_id
            )
            sale_ids = [sale.id for sale in sales_query.all()]
            period = self._report_period_payload(desde, hasta)

            if not sale_ids:
                return {
                    "status": "success",
                    "products": [],
                    "totals": self._empty_report_totals(),
                    "summary": {
                        "total_sales": 0,
                        **period,
                    }
                }

            products_query = (
                self.db.query(
                    SaleProductModel.product_id,
                    ProductModel.product.label("product_name"),
                    ProductModel.code.label("product_code"),
                    ProductModel.unit_measure_id,
                    UnitMeasureModel.unit_measure.label("unit_measure_name"),
                    func.sum(SaleProductModel.quantity).label("total_quantity"),
                    func.sum(SaleProductModel.quantity * SaleProductModel.price).label("total_amount")
                )
                .join(ProductModel, ProductModel.id == SaleProductModel.product_id)
                .join(UnitMeasureModel, UnitMeasureModel.id == ProductModel.unit_measure_id, isouter=True)
                .filter(SaleProductModel.sale_id.in_(sale_ids))
            )

            selected_product_id = int(product_id) if product_id not in (None, "", 0) else None
            selected_category_id = int(category_id) if category_id not in (None, "", 0) else None
            product_term = (product or "").strip()
            if selected_product_id:
                products_query = products_query.filter(ProductModel.id == selected_product_id)
            elif product_term:
                like = f"%{product_term}%"
                products_query = products_query.filter(
                    or_(
                        ProductModel.product.ilike(like),
                        ProductModel.code.ilike(like),
                    )
                )
            if selected_category_id:
                products_query = products_query.filter(ProductModel.category_id == selected_category_id)

            products_report = (
                products_query
                .group_by(
                    SaleProductModel.product_id,
                    ProductModel.product,
                    ProductModel.code,
                    ProductModel.unit_measure_id,
                    UnitMeasureModel.unit_measure
                )
                .order_by(func.sum(SaleProductModel.quantity * SaleProductModel.price).desc())
                .all()
            )

            totals_result = (
                self.db.query(
                    func.sum(SaleModel.subtotal).label("total_subtotal"),
                    func.sum(SaleModel.tax).label("total_tax"),
                    func.sum(SaleModel.total).label("total_total")
                )
                .filter(SaleModel.id.in_(sale_ids))
                .first()
            )

            products_data = []
            for product_row in products_report:
                unit_feature = (
                    self.db.query(UnitFeatureModel)
                    .filter(UnitFeatureModel.product_id == product_row.product_id)
                    .first()
                )

                quantity_per_package = 1
                if unit_feature and unit_feature.quantity_per_package:
                    quantity_per_package = unit_feature.quantity_per_package

                total_quantity_packages = int(product_row.total_quantity)
                total_quantity_real = total_quantity_packages * quantity_per_package

                products_data.append({
                    "product_id": product_row.product_id,
                    "product_name": product_row.product_name,
                    "product_code": product_row.product_code,
                    "unit_measure_id": product_row.unit_measure_id,
                    "unit_measure_name": product_row.unit_measure_name or "N/A",
                    "quantity_per_package": quantity_per_package,
                    "total_quantity_packages": total_quantity_packages,
                    "total_quantity_real": total_quantity_real,
                    "total_amount": float(product_row.total_amount) if product_row.total_amount else 0
                })

            return {
                "status": "success",
                "products": products_data,
                "totals": {
                    "subtotal": float(totals_result.total_subtotal) if totals_result and totals_result.total_subtotal else 0,
                    "tax": float(totals_result.total_tax) if totals_result and totals_result.total_tax else 0,
                    "total": float(totals_result.total_total) if totals_result and totals_result.total_total else 0
                },
                "summary": {
                    "total_sales": len(sale_ids),
                    **period,
                }
            }

        except Exception as e:
            print(f"[ERROR] Error al generar informe de ventas: {str(e)}")
            import traceback
            print(f"[ERROR] Traceback: {traceback.format_exc()}")
            return {
                "status": "error",
                "message": str(e),
                "products": [],
                "totals": self._empty_report_totals(),
                "summary": {
                    "total_sales": 0,
                    "date_from": None,
                    "date_to": None
                }
            }

    def get_sales_list_report(self, desde=None, hasta=None, status_id=None, customer=None, product=None, product_id=None, customer_id=None, document=None):
        """Sales listing report with totals and optional filters."""
        try:
            sale_ids = [
                sale.id
                for sale in self._report_sales_query(
                    desde, hasta, status_id, customer, product, product_id, customer_id, None, document
                ).all()
            ]
            period = self._report_period_payload(desde, hasta)

            if not sale_ids:
                return {
                    "status": "success",
                    "sales": [],
                    "totals": self._empty_report_totals(),
                    "summary": {"total_sales": 0, **period},
                }

            rows = (
                self.db.query(SaleModel, CustomerModel)
                .outerjoin(CustomerModel, CustomerModel.id == SaleModel.customer_id)
                .filter(SaleModel.id.in_(sale_ids))
                .order_by(SaleModel.added_date.desc(), SaleModel.id.desc())
                .all()
            )

            sales_data = []
            subtotal = 0
            tax = 0
            total = 0
            for sale, customer_row in rows:
                sale_subtotal = float(sale.subtotal or 0)
                sale_tax = float(sale.tax or 0)
                sale_total = float(sale.total or 0)
                subtotal += sale_subtotal
                tax += sale_tax
                total += sale_total
                sales_data.append({
                    "sale_id": sale.id,
                    "added_date": sale.added_date.strftime("%Y-%m-%d %H:%M:%S") if sale.added_date else None,
                    "customer_id": sale.customer_id,
                    "social_reason": customer_row.social_reason if customer_row else None,
                    "identification_number": customer_row.identification_number if customer_row else None,
                    "status_id": sale.status_id,
                    "dte_type_id": sale.dte_type_id,
                    "folio": sale.folio or 0,
                    "subtotal": sale_subtotal,
                    "tax": sale_tax,
                    "total": sale_total,
                })

            return {
                "status": "success",
                "sales": sales_data,
                "totals": {"subtotal": subtotal, "tax": tax, "total": total},
                "summary": {"total_sales": len(sales_data), **period},
            }
        except Exception as e:
            print(f"[ERROR] Error al generar informe de listado de ventas: {str(e)}")
            return {
                "status": "error",
                "message": str(e),
                "sales": [],
                "totals": self._empty_report_totals(),
                "summary": {"total_sales": 0, "date_from": None, "date_to": None},
            }

    def get_customers_sales_report(self, desde=None, hasta=None, status_id=None, customer=None, product=None, customer_id=None):
        """Customer sales report with purchase counts, amounts and optional filters."""
        try:
            sale_ids = [
                sale.id
                for sale in self._report_sales_query(
                    desde, hasta, status_id, customer, product, None, customer_id
                ).all()
            ]
            period = self._report_period_payload(desde, hasta)

            if not sale_ids:
                return {
                    "status": "success",
                    "customers": [],
                    "totals": self._empty_report_totals(),
                    "summary": {"total_sales": 0, "total_customers": 0, **period},
                }

            rows = (
                self.db.query(
                    CustomerModel.id,
                    CustomerModel.social_reason,
                    CustomerModel.identification_number,
                    CustomerModel.phone,
                    CustomerModel.email,
                    func.count(SaleModel.id).label("total_purchases"),
                    func.sum(SaleModel.subtotal).label("total_subtotal"),
                    func.sum(SaleModel.tax).label("total_tax"),
                    func.sum(SaleModel.total).label("total_amount"),
                    func.max(SaleModel.added_date).label("last_purchase"),
                )
                .join(SaleModel, CustomerModel.id == SaleModel.customer_id)
                .filter(SaleModel.id.in_(sale_ids))
                .group_by(
                    CustomerModel.id,
                    CustomerModel.social_reason,
                    CustomerModel.identification_number,
                    CustomerModel.phone,
                    CustomerModel.email,
                )
                .order_by(func.sum(SaleModel.total).desc())
                .all()
            )

            customers_data = []
            subtotal = 0
            tax = 0
            total = 0
            total_sales = 0
            for row in rows:
                row_subtotal = float(row.total_subtotal or 0)
                row_tax = float(row.total_tax or 0)
                row_total = float(row.total_amount or 0)
                purchases = int(row.total_purchases or 0)
                subtotal += row_subtotal
                tax += row_tax
                total += row_total
                total_sales += purchases
                customers_data.append({
                    "customer_id": row.id,
                    "social_reason": row.social_reason,
                    "identification_number": row.identification_number,
                    "phone": row.phone,
                    "email": row.email,
                    "total_purchases": purchases,
                    "subtotal": row_subtotal,
                    "tax": row_tax,
                    "total": row_total,
                    "average_ticket": round(row_total / purchases, 2) if purchases else 0,
                    "last_purchase": row.last_purchase.strftime("%Y-%m-%d") if row.last_purchase else None,
                })

            return {
                "status": "success",
                "customers": customers_data,
                "totals": {"subtotal": subtotal, "tax": tax, "total": total},
                "summary": {
                    "total_sales": total_sales,
                    "total_customers": len(customers_data),
                    **period,
                },
            }
        except Exception as e:
            print(f"[ERROR] Error al generar informe de clientes: {str(e)}")
            return {
                "status": "error",
                "message": str(e),
                "customers": [],
                "totals": self._empty_report_totals(),
                "summary": {"total_sales": 0, "total_customers": 0, "date_from": None, "date_to": None},
            }

    def _report_datetime(self, value):
        if value is None or value == "":
            return None
        if isinstance(value, datetime):
            return value
        if hasattr(value, "year") and hasattr(value, "month") and hasattr(value, "day") and not hasattr(value, "hour"):
            return datetime(value.year, value.month, value.day)
        if isinstance(value, str):
            return datetime.strptime(value.strip()[:19], "%Y-%m-%d %H:%M:%S") if " " in value.strip() else datetime.strptime(value.strip()[:10], "%Y-%m-%d")
        return None

    def _average_or_none(self, values):
        if not values:
            return None
        return round(sum(values) / len(values), 1)

    def get_sales_time_report(self, desde=None, hasta=None, status_id=None, customer=None, product=None, group_by="day", product_id=None, customer_id=None):
        """Average sell-through time by product."""
        try:
            sale_ids = [
                sale.id
                for sale in self._report_sales_query(
                    desde, hasta, status_id, customer, product, product_id, customer_id
                ).all()
            ]
            period = self._report_period_payload(desde, hasta)

            if not sale_ids:
                return {
                    "status": "success",
                    "lines": [],
                    "totals": self._empty_report_totals(),
                    "summary": {
                        "total_sales": 0,
                        "total_products": 0,
                        "avg_days_between_sales": None,
                        "avg_days_to_sell": None,
                        **period,
                    },
                }

            rows = (
                self.db.query(
                    SaleModel,
                    SaleProductModel,
                    ProductModel,
                    UnitMeasureModel,
                    LotModel,
                )
                .join(SaleProductModel, SaleProductModel.sale_id == SaleModel.id)
                .join(ProductModel, ProductModel.id == SaleProductModel.product_id)
                .outerjoin(UnitMeasureModel, UnitMeasureModel.id == ProductModel.unit_measure_id)
                .outerjoin(LotItemModel, LotItemModel.id == SaleProductModel.lot_item_id)
                .outerjoin(LotModel, LotModel.id == LotItemModel.lot_id)
                .filter(SaleModel.id.in_(sale_ids))
                .order_by(ProductModel.product.asc(), SaleModel.added_date.asc(), SaleModel.id.asc())
                .all()
            )
            quantity_by_product = {
                feature.product_id: float(feature.quantity_per_package)
                for feature in self.db.query(UnitFeatureModel).all()
                if feature.quantity_per_package
            }

            selected_product_id = int(product_id) if product_id not in (None, "", 0) else None
            product_term = (product or "").strip().lower()
            grouped = {}
            sale_totals = {}

            for sale, sale_product, product_row, unit_measure, lot_row in rows:
                if selected_product_id and product_row.id != selected_product_id:
                    continue
                if product_term and not selected_product_id:
                    product_name = (product_row.product or "").lower()
                    product_code = (product_row.code or "").lower()
                    if product_term not in product_name and product_term not in product_code:
                        continue

                quantity_packages = float(sale_product.quantity or 0)
                quantity_per_package = quantity_by_product.get(product_row.id, 1)
                quantity_real = quantity_packages * quantity_per_package
                line_amount = float(sale_product.quantity or 0) * float(sale_product.price or 0)
                sale_dt = self._report_datetime(sale.added_date)
                arrival_dt = self._report_datetime(lot_row.arrival_date) if lot_row else None

                bucket = grouped.setdefault(product_row.id, {
                    "product_id": product_row.id,
                    "product_name": product_row.product,
                    "product_code": product_row.code,
                    "unit_measure_name": unit_measure.unit_measure if unit_measure else "N/A",
                    "sale_ids": set(),
                    "sale_datetimes": [],
                    "days_to_sell": [],
                    "total_quantity_real": 0,
                    "total_amount": 0,
                    "last_sale": None,
                })
                bucket["sale_ids"].add(sale.id)
                if sale_dt:
                    bucket["sale_datetimes"].append(sale_dt)
                    if bucket["last_sale"] is None or sale_dt > bucket["last_sale"]:
                        bucket["last_sale"] = sale_dt
                    if arrival_dt:
                        days_to_sell = (sale_dt - arrival_dt).total_seconds() / 86400
                        if days_to_sell >= 0:
                            bucket["days_to_sell"].append(days_to_sell)
                bucket["total_quantity_real"] += quantity_real
                bucket["total_amount"] += line_amount
                sale_totals[sale.id] = {
                    "subtotal": float(sale.subtotal or 0),
                    "tax": float(sale.tax or 0),
                    "total": float(sale.total or 0),
                }

            lines = []
            between_values = []
            sell_values = []
            for bucket in grouped.values():
                unique_sales = sorted(set(bucket["sale_datetimes"]))
                intervals = [
                    (unique_sales[index] - unique_sales[index - 1]).total_seconds() / 86400
                    for index in range(1, len(unique_sales))
                ]
                avg_between = self._average_or_none(intervals)
                avg_to_sell = self._average_or_none(bucket["days_to_sell"])
                if avg_between is not None:
                    between_values.append(avg_between)
                if avg_to_sell is not None:
                    sell_values.append(avg_to_sell)
                lines.append({
                    "product_id": bucket["product_id"],
                    "product_name": bucket["product_name"],
                    "product_code": bucket["product_code"],
                    "unit_measure_name": bucket["unit_measure_name"],
                    "total_sales": len(bucket["sale_ids"]),
                    "total_quantity_real": bucket["total_quantity_real"],
                    "avg_days_between_sales": avg_between,
                    "avg_days_to_sell": avg_to_sell,
                    "last_sale": bucket["last_sale"].strftime("%Y-%m-%d") if bucket["last_sale"] else None,
                    "total_amount": bucket["total_amount"],
                })

            lines.sort(key=lambda item: (
                item["avg_days_between_sales"] is None,
                item["avg_days_between_sales"] if item["avg_days_between_sales"] is not None else 0,
                item["product_name"] or "",
            ))

            totals = {
                "subtotal": sum(item["subtotal"] for item in sale_totals.values()),
                "tax": sum(item["tax"] for item in sale_totals.values()),
                "total": sum(item["total"] for item in sale_totals.values()),
            }
            return {
                "status": "success",
                "lines": lines,
                "totals": totals,
                "summary": {
                    "total_sales": len(sale_totals),
                    "total_products": len(lines),
                    "avg_days_between_sales": self._average_or_none(between_values),
                    "avg_days_to_sell": self._average_or_none(sell_values),
                    **period,
                },
            }
        except Exception as e:
            print(f"[ERROR] Error al generar informe por tiempo de venta: {str(e)}")
            return {
                "status": "error",
                "message": str(e),
                "lines": [],
                "totals": self._empty_report_totals(),
                "summary": {
                    "total_sales": 0,
                    "total_products": 0,
                    "avg_days_between_sales": None,
                    "avg_days_to_sell": None,
                    "date_from": None,
                    "date_to": None,
                },
            }

    def last_sales_product_snapshot_for_product(self, product_id: int):
        """
        Última fila de ``sales_products`` del producto (por fecha de la venta y luego id de línea),
        solo líneas ya ligadas a movimiento de inventario (venta procesada). Sirve para costo/precios
        del último despacho, no del primero.
        """
        try:
            pid = int(product_id)
            if pid < 1:
                return {"status": "error", "found": False, "message": "product_id inválido"}

            base = (
                self.db.query(
                    SaleProductModel,
                    SaleModel,
                    InventoryMovementModel,
                    LotItemModel,
                )
                .join(SaleModel, SaleModel.id == SaleProductModel.sale_id)
                .join(
                    InventoryMovementModel,
                    InventoryMovementModel.id == SaleProductModel.inventory_movement_id,
                    isouter=True,
                )
                .join(LotItemModel, LotItemModel.id == SaleProductModel.lot_item_id, isouter=True)
                .filter(SaleProductModel.product_id == pid)
                .filter(SaleProductModel.inventory_movement_id.isnot(None))
            )

            row = (
                base.filter(SaleModel.status_id.in_([2, 4]))
                .order_by(
                    SaleModel.added_date.desc(),
                    SaleModel.id.desc(),
                    SaleProductModel.id.desc(),
                )
                .first()
            )
            if row is None:
                row = base.order_by(
                    SaleModel.added_date.desc(),
                    SaleModel.id.desc(),
                    SaleProductModel.id.desc(),
                ).first()

            if row is None:
                return {"status": "success", "found": False}

            sp, sale, mov, lot_item = row
            unit_cost = None
            if mov is not None and mov.unit_cost is not None:
                unit_cost = int(mov.unit_cost)

            public_sale_price = None
            private_sale_price = None
            if lot_item is not None:
                if lot_item.public_sale_price is not None:
                    public_sale_price = float(lot_item.public_sale_price)
                if lot_item.private_sale_price is not None:
                    private_sale_price = float(lot_item.private_sale_price)

            sale_added = sale.added_date.isoformat() if getattr(sale, "added_date", None) else None

            return {
                "status": "success",
                "found": True,
                "sale_id": sale.id,
                "sale_product_id": sp.id,
                "sale_added_date": sale_added,
                "unit_cost": unit_cost,
                "public_sale_price": public_sale_price,
                "private_sale_price": private_sale_price,
                "line_price": int(sp.price) if sp.price is not None else None,
            }
        except Exception as e:
            print(f"[ERROR] last_sales_product_snapshot_for_product: {e}")
            import traceback

            print(traceback.format_exc())
            return {"status": "error", "found": False, "message": str(e)}