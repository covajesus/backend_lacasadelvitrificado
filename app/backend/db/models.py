from app.backend.db.database import Base
from sqlalchemy import Column, Integer, String, DateTime, Date, ForeignKey, Float, Boolean, Text, Numeric
from datetime import datetime

class AccountTypeModel(Base):
    __tablename__ = 'account_types'

    id = Column(Integer, primary_key=True)
    account_type = Column(String(255))
    added_date = Column(DateTime())
    updated_date = Column(DateTime())

class SettingModel(Base):
    __tablename__ = 'settings'

    id = Column(Integer, primary_key=True)
    tax_value = Column(String(255))
    identification_number = Column(String(255))
    account_type = Column(String(255))
    account_number = Column(String(255))
    account_name = Column(String(255))
    account_email = Column(String(255))
    bank = Column(String(255))
    delivery_cost = Column(Integer)
    simplefactura_token = Column(Text())
    shop_address = Column(String(255))
    payment_card_url = Column(String(255))
    prepaid_discount = Column(Integer)
    maximum_profit_discount_percent = Column(Integer, default=100)
    phone = Column(String(255))
    updated_date = Column(DateTime())

class ShoppingModel(Base):
    __tablename__ = 'shoppings'

    id = Column(Integer, primary_key=True)
    supplier_id = Column(Integer)
    prepaid_status_id = Column(Integer)
    status_id = Column(Integer)
    shopping_type_id = Column(Integer, default=1)
    currency_id = Column(Integer)
    shopping_number = Column(Integer)
    email = Column(String(255))
    supplier_phone = Column(String(50))
    second_email = Column(String(255))
    third_email = Column(String(255))
    customs_company_email = Column(String(255))
    total = Column(Float)
    commission = Column(Float)
    maritime_freight = Column(Float)
    merchandise_insurance = Column(Float)
    manifest_opening = Column(Float)
    deconsolidation = Column(Float)
    land_freight = Column(Float)
    provision_funds = Column(Float)
    port_charges = Column(Float)
    tax_explosive_product = Column(Float)
    honoraries = Column(Float)
    physical_assessment_expenses = Column(Float)
    administrative_expenses = Column(Float)
    folder_processing = Column(Float)
    valija_expenses = Column(Float)
    wire_transfer_amount = Column(Float)
    wire_transfer_date = Column(Date)
    exchange_rate = Column(Integer)
    extra_expenses = Column(Integer)
    euro_value = Column(Integer)
    payment_support = Column(String(255))
    customs_company_support = Column(String(255))
    maritime_freight_dollar = Column(Float)
    merchandise_insurance_dollar = Column(Float)
    manifest_opening_dollar = Column(Float)
    deconsolidation_dollar = Column(Float)
    land_freight_dollar = Column(Float)
    provision_funds_dollar = Column(Float)
    port_charges_dollar = Column(Float)
    honoraries_dollar = Column(Float)
    physical_assessment_expenses_dollar = Column(Float)
    administrative_expenses_dollar = Column(Float)
    folder_processing_dollar = Column(Float)
    valija_expenses_dollar = Column(Float)
    tax_explosive_product_dollar = Column(Float)
    added_date = Column(DateTime())
    updated_date = Column(DateTime())

class ShoppingProductModel(Base):
    __tablename__ = 'shoppings_products'

    id = Column(Integer, primary_key=True)
    shopping_id = Column(Integer)
    product_id = Column(Integer)
    unit_measure_id = Column(Integer)
    quantity = Column(Integer)
    quantity_to_buy = Column(Float)
    original_unit_cost = Column(Float)
    discount_percentage = Column(Float)
    final_unit_cost = Column(Float)
    total_amount = Column(Float)
    added_date = Column(DateTime())
    updated_date = Column(DateTime())

class CurrencyModel(Base):
    __tablename__ = 'currencies'

    currency_id = Column(Integer, primary_key=True, autoincrement=True)
    currency = Column(String(50), nullable=False)
    currency_symbol = Column(String(10), nullable=False)


class SupplierModel(Base):
    __tablename__ = 'suppliers'

    id = Column(Integer, primary_key=True)
    identification_number = Column(String(255))
    supplier = Column(String(255))
    address = Column(Text())
    supplier_type_id = Column(Integer, default=2)
    currency_id = Column(Integer)
    added_date = Column(DateTime())
    updated_date = Column(DateTime())

class UnitMeasureModel(Base):
    __tablename__ = 'unit_measures'

    id = Column(Integer, primary_key=True)
    unit_measure = Column(String(255))
    added_date = Column(DateTime())
    updated_date = Column(DateTime())

class SaleModel(Base):
    __tablename__ = 'sales'

    id = Column(Integer, primary_key=True)
    customer_id = Column(Integer)
    shipping_method_id = Column(Integer)
    dte_type_id = Column(Integer)
    dte_status_id = Column(Integer)
    status_id = Column(Integer)
    folio = Column(Integer, default=0)
    sii_status = Column(String(20), nullable=True)
    credit_note_folio = Column(Integer, nullable=True)
    credit_note_sii_status = Column(String(20), nullable=True)
    subtotal = Column(Float)
    tax = Column(Float)
    shipping_cost = Column(Float, default=0)
    total = Column(Float)
    payment_support = Column(Text())
    delivery_address = Column(Text())
    coupon_code = Column(String(50), nullable=True)
    added_date = Column(DateTime(), default=datetime.now)
    updated_date = Column(DateTime(), default=datetime.now)

class SaleProductModel(Base):
    __tablename__ = 'sales_products'

    id = Column(Integer, primary_key=True)
    sale_id = Column(Integer)
    product_id = Column(Integer)
    inventory_movement_id = Column(Integer)
    inventory_id = Column(Integer)
    lot_item_id = Column(Integer)
    quantity = Column(Integer)
    price = Column(Integer)

class BudgetModel(Base):
    __tablename__ = 'budgets'

    id = Column(Integer, primary_key=True)
    customer_id = Column(Integer)
    # dte_type_id = Column(Integer)  # Descomentar cuando se agregue la columna en la BD
    status_id = Column(Integer, default=0)
    is_credit = Column(Integer, default=0)
    subtotal = Column(Integer)
    shipping = Column(Integer, default=0)
    tax = Column(Integer)
    total = Column(Integer)
    added_date = Column(DateTime(), default=datetime.now)
    updated_date = Column(DateTime(), default=datetime.now)

class BudgetProductModel(Base):
    __tablename__ = 'budgets_products'

    id = Column(Integer, primary_key=True)
    budget_id = Column(Integer)
    product_id = Column(Integer)
    quantity = Column(Integer)
    total = Column(Integer)
    added_date = Column(DateTime(), default=datetime.now)
    updated_date = Column(DateTime(), default=datetime.now)

class CustomerModel(Base):
    __tablename__ = 'customers'

    id = Column(Integer, primary_key=True)
    region_id = Column(Integer)
    commune_id = Column(Integer)
    identification_number = Column(String(255))
    social_reason = Column(String(255))
    activity = Column(String(255))
    address = Column(String(255))
    phone = Column(String(255))
    email = Column(String(255))
    added_date = Column(DateTime())
    updated_date = Column(DateTime())

class LocationModel(Base):
    __tablename__ = 'locations'

    id = Column(Integer, primary_key=True)
    location = Column(String(255))
    added_date = Column(DateTime())
    updated_date = Column(DateTime())

class CategoryModel(Base):
    __tablename__ = 'categories'

    id = Column(Integer, primary_key=True)
    category = Column(String(255))
    public_name = Column(String(255))
    color = Column(String(255))
    added_date = Column(DateTime())
    updated_date = Column(DateTime())

class PromotionModel(Base):
    __tablename__ = 'promotions'

    id = Column(Integer, primary_key=True)
    promotion_type_id = Column(Integer, default=1)
    product_id = Column(Integer, nullable=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    discount_percent = Column(Numeric(5, 2), default=0)
    discount_mode = Column(String(20), default='percent')
    discount_amount = Column(Numeric(12, 2), default=0)
    coupon_code = Column(String(50), nullable=True)
    minimum_purchase = Column(Numeric(12, 2), default=0)
    start_date = Column(DateTime(), nullable=True)
    end_date = Column(DateTime(), nullable=True)
    status_id = Column(Integer, default=1)
    audience_type = Column(Integer, default=1)
    added_date = Column(DateTime())
    updated_date = Column(DateTime())

class PromotionCustomerModel(Base):
    __tablename__ = 'promotion_customers'

    id = Column(Integer, primary_key=True)
    promotion_id = Column(Integer)
    customer_id = Column(Integer)
    added_date = Column(DateTime())

class PromotionProductModel(Base):
    __tablename__ = 'promotion_products'

    id = Column(Integer, primary_key=True)
    promotion_id = Column(Integer)
    product_id = Column(Integer)
    original_price = Column(Numeric(12, 2), default=0)
    promotional_price = Column(Numeric(12, 2), default=0)
    discount_amount = Column(Numeric(12, 2), default=0)
    added_date = Column(DateTime())

class PromotionUsageModel(Base):
    __tablename__ = 'promotion_usages'

    id = Column(Integer, primary_key=True)
    promotion_id = Column(Integer)
    promotion_type_id = Column(Integer)
    product_id = Column(Integer, nullable=True)
    sale_id = Column(Integer, nullable=True)
    budget_id = Column(Integer, nullable=True)
    coupon_code = Column(String(50), nullable=True)
    quantity = Column(Integer, default=1)
    original_unit_price = Column(Numeric(12, 2), default=0)
    promotional_unit_price = Column(Numeric(12, 2), default=0)
    discount_amount_per_unit = Column(Numeric(12, 2), default=0)
    total_discount_lost = Column(Numeric(12, 2), default=0)
    applied_date = Column(DateTime())

class LiterFeatureModel(Base):
    __tablename__ = 'liter_features'

    id = Column(Integer, primary_key=True)
    product_id = Column(Integer)
    quantity_per_package = Column(Integer)
    quantity_per_pallet = Column(Integer)
    weight_per_liter = Column(String(255))
    weight_per_pallet = Column(String(255))
    added_date = Column(DateTime())
    updated_date = Column(DateTime())

class PreInventoryStockModel(Base):
    __tablename__ = 'pre_inventory_stocks'

    id = Column(Integer, primary_key=True)
    product_id = Column(Integer)
    shopping_id = Column(Integer)
    lot_number = Column(Integer)
    stock = Column(Integer)
    added_date = Column(DateTime())
    updated_date = Column(DateTime())

class UnitFeatureModel(Base):
    __tablename__ = 'unit_features'

    id = Column(Integer, primary_key=True)
    product_id = Column(Integer)
    quantity_per_package = Column(Float)  # decimal permitido (ej. 5.5 kg/paq)
    quantity_per_pallet = Column(Integer)
    weight_per_unit = Column(String(255))
    weight_per_pallet = Column(String(255))
    sample_size = Column(String(255))
    added_date = Column(DateTime())
    updated_date = Column(DateTime())

class RegionModel(Base):
    __tablename__ = 'regions'

    id = Column(Integer, primary_key=True)
    region = Column(String(255))    
    region_remuneration_code = Column(Integer) 
    added_date = Column(DateTime())
    updated_date = Column(DateTime())

class ProductModel(Base):
    __tablename__ = 'products'

    id = Column(Integer, primary_key=True)
    supplier_id = Column(Integer)
    category_id = Column(Integer)
    unit_measure_id = Column(Integer)
    code = Column(String(255))
    product = Column(String(255))
    original_unit_cost = Column(Text())
    discount_percentage = Column(Text())
    final_unit_cost = Column(Text())
    short_description = Column(Text())
    description = Column(Text())
    photo = Column(Text())
    catalog = Column(Text())
    is_compound = Column(Integer)
    compound_product_id = Column(Integer)
    added_date = Column(DateTime())
    updated_date = Column(DateTime())

class UserModel(Base):
    __tablename__ = 'users'

    id = Column(Integer, primary_key=True)
    rol_id = Column(Integer, ForeignKey('rols.id'))
    rut = Column(String(255))
    full_name = Column(String(255))
    email = Column(String(255))
    phone = Column(Text())
    hashed_password = Column(Text())
    added_date = Column(DateTime())
    updated_date = Column(DateTime())

class RolModel(Base):
    __tablename__ = 'rols'

    id = Column(Integer, primary_key=True)
    rol = Column(String(255))
    added_date = Column(DateTime())
    updated_date = Column(DateTime())

class CommuneModel(Base):
    __tablename__ = 'communes'

    id = Column(Integer, primary_key=True)
    region_id = Column(Integer)
    commune = Column(String(255))
    added_date = Column(DateTime())
    updated_date = Column(DateTime())

class CustomerProductDiscountModel(Base):
    __tablename__ = 'customers_products_discounts'

    id = Column(Integer, primary_key=True)
    customer_id = Column(Integer)
    product_id = Column(Integer)
    discount_percentage = Column(Integer)

class InventoryModel(Base):
    __tablename__ = 'inventories'  # Cambia el nombre si es otro

    id = Column(Integer, primary_key=True, autoincrement=True)
    product_id = Column(Integer)
    location_id = Column(Integer)
    minimum_stock = Column(Integer)
    maximum_stock = Column(Integer)
    last_update = Column(DateTime())
    added_date = Column(DateTime())

class LotModel(Base):
    __tablename__ = 'lots'

    id = Column(Integer, primary_key=True, autoincrement=True)
    supplier_id = Column(Integer)
    lot_number = Column(String(255))
    arrival_date = Column(Date())
    added_date = Column(DateTime())
    updated_date = Column(DateTime())

class LotItemModel(Base):
    __tablename__ = 'lot_items'

    id = Column(Integer, primary_key=True, autoincrement=True)
    lot_id = Column(Integer)
    product_id = Column(Integer)
    public_sale_price = Column(Float)
    private_sale_price = Column(Float)
    added_date = Column(DateTime())
    updated_date = Column(DateTime())

class MovementTypeModel(Base):
    __tablename__ = 'movement_types'

    id = Column(Integer, primary_key=True, autoincrement=True)
    movement_type = Column(String(255))
    added_date = Column(DateTime())
    updated_date = Column(DateTime())

class InventoryMovementModel(Base):
    __tablename__ = 'inventories_movements'

    id = Column(Integer, primary_key=True, autoincrement=True)
    inventory_id = Column(Integer, ForeignKey('inventories.id'))
    lot_item_id = Column(Integer, ForeignKey('lot_items.id'))
    movement_type_id = Column(Integer, ForeignKey('movement_types.id'))
    quantity = Column(Float)  # decimal permitido (ej. 10.36 L)
    unit_cost = Column(Integer)
    reason = Column(Text())
    added_date = Column(DateTime())
    
class InventoryAuditModel(Base):
    __tablename__ = 'inventories_audits'

    id = Column(Integer, primary_key=True, autoincrement=True) 
    user_id = Column(Integer, ForeignKey('users.id'))
    inventory_id = Column(Integer, ForeignKey('inventories.id'))
    previous_stock = Column(Integer)
    new_stock = Column(Integer)
    reason = Column(Text())
    added_date = Column(DateTime(), default=datetime.now)

class SupplierCategoryModel(Base):
    __tablename__ = 'suppliers_categories'

    id = Column(Integer, primary_key=True, autoincrement=True)
    supplier_id = Column(Integer, ForeignKey('suppliers.id'))
    category_id = Column(Integer, ForeignKey('categories.id'))
    added_date = Column(DateTime(), default=datetime.now)
    updated_date = Column(DateTime())

class LogsModel(Base):
    __tablename__ = 'logs'

    id = Column(Integer, primary_key=True, autoincrement=True)
    log = Column(String(255))
    added_date = Column(DateTime(), default=datetime.now)
    updated_date = Column(DateTime(), default=datetime.now)

class EmailLogModel(Base):
    __tablename__ = 'email_logs'

    id = Column(Integer, primary_key=True, autoincrement=True)
    entity_type = Column(String(50), nullable=False)
    entity_id = Column(Integer, nullable=False)
    email_type = Column(String(50), nullable=False)
    recipient = Column(String(255))
    cc = Column(String(500))
    subject = Column(String(255))
    status = Column(String(20), nullable=False)
    error_message = Column(Text())
    trigger_source = Column(String(50))
    added_date = Column(DateTime(), default=datetime.now)
    updated_date = Column(DateTime(), default=datetime.now)

class WhatsAppMessageModel(Base):
    __tablename__ = 'whatsapp_messages'

    id = Column(Integer, primary_key=True, autoincrement=True)
    message_id = Column(String(255), unique=True, index=True)  # ID del mensaje de WhatsApp
    recipient_phone = Column(String(50))  # Teléfono del destinatario
    message_type = Column(String(50))  # template, text, etc.
    template_name = Column(String(255))  # Nombre de la plantilla si aplica
    budget_id = Column(Integer, ForeignKey('budgets.id'), nullable=True)  # ID del presupuesto relacionado
    sale_id = Column(Integer, ForeignKey('sales.id'), nullable=True)  # ID de la venta relacionada
    status = Column(String(50))  # sent, delivered, read, failed
    error_code = Column(String(50))  # Código de error si falla
    error_message = Column(Text())  # Mensaje de error si falla
    sent_date = Column(DateTime(), default=datetime.now)  # Cuando se envió
    delivered_date = Column(DateTime())  # Cuando se entregó
    read_date = Column(DateTime())  # Cuando se leyó
    added_date = Column(DateTime(), default=datetime.now)
    updated_date = Column(DateTime(), default=datetime.now)

class SampleRequestModel(Base):
    __tablename__ = 'sample_requests'

    id = Column(Integer, primary_key=True)
    customer_id = Column(Integer, nullable=True)
    customer_rut = Column(String(255))
    customer_name = Column(String(255))
    notes = Column(Text(), nullable=True)
    sale_id = Column(Integer, nullable=True)
    added_date = Column(DateTime(), default=datetime.now)
    updated_date = Column(DateTime(), default=datetime.now)

class SampleRequestItemModel(Base):
    __tablename__ = 'sample_request_items'

    id = Column(Integer, primary_key=True)
    sample_request_id = Column(Integer)
    product_id = Column(Integer)
    product_name = Column(String(255))
    sample_quantity = Column(Integer)
    sample_size = Column(Numeric(12, 4))
    sample_size_label = Column(String(255))
    total_amount = Column(Numeric(12, 4))
    unit_measure = Column(String(255), nullable=True)
    added_date = Column(DateTime(), default=datetime.now)
    updated_date = Column(DateTime(), default=datetime.now)

class UnitSaleRequestModel(Base):
    __tablename__ = 'unit_sale_requests'

    id = Column(Integer, primary_key=True)
    customer_id = Column(Integer, nullable=True)
    customer_rut = Column(String(255))
    customer_name = Column(String(255))
    notes = Column(Text(), nullable=True)
    sale_id = Column(Integer, nullable=True)
    subtotal = Column(Numeric(12, 2), default=0)
    tax = Column(Numeric(12, 2), default=0)
    total = Column(Numeric(12, 2), default=0)
    added_date = Column(DateTime(), default=datetime.now)
    updated_date = Column(DateTime(), default=datetime.now)

class UnitSaleRequestItemModel(Base):
    __tablename__ = 'unit_sale_request_items'

    id = Column(Integer, primary_key=True)
    unit_sale_request_id = Column(Integer)
    product_id = Column(Integer)
    product_name = Column(String(255))
    unit_quantity = Column(Numeric(12, 4))
    unit_price = Column(Numeric(12, 2))
    line_total = Column(Numeric(12, 2))
    unit_measure = Column(String(255), nullable=True)
    added_date = Column(DateTime(), default=datetime.now)
    updated_date = Column(DateTime(), default=datetime.now)

class InternalUseRequestModel(Base):
    __tablename__ = 'internal_use_requests'

    id = Column(Integer, primary_key=True)
    description = Column(Text(), nullable=False)
    notes = Column(Text(), nullable=True)
    sale_id = Column(Integer, nullable=True)
    subtotal = Column(Numeric(12, 2), default=0)
    tax = Column(Numeric(12, 2), default=0)
    total = Column(Numeric(12, 2), default=0)
    added_date = Column(DateTime(), default=datetime.now)
    updated_date = Column(DateTime(), default=datetime.now)

class InternalUseRequestItemModel(Base):
    __tablename__ = 'internal_use_request_items'

    id = Column(Integer, primary_key=True)
    internal_use_request_id = Column(Integer)
    product_id = Column(Integer)
    product_name = Column(String(255))
    unit_quantity = Column(Numeric(12, 4))
    unit_cost = Column(Numeric(12, 2))
    line_total = Column(Numeric(12, 2))
    unit_measure = Column(String(255), nullable=True)
    added_date = Column(DateTime(), default=datetime.now)
    updated_date = Column(DateTime(), default=datetime.now)


class AdvertisingCampaignModel(Base):
    __tablename__ = 'advertising_campaigns'

    id = Column(Integer, primary_key=True)
    name = Column(String(255), nullable=False)
    promotion_id = Column(Integer, nullable=True)
    message = Column(Text(), nullable=False)
    image_path = Column(String(500), nullable=True)
    audience_type = Column(Integer, default=1)
    status_id = Column(Integer, default=0)
    sent_count = Column(Integer, default=0)
    failed_count = Column(Integer, default=0)
    added_date = Column(DateTime(), default=datetime.now)
    updated_date = Column(DateTime(), default=datetime.now)
    sent_date = Column(DateTime(), nullable=True)


class AdvertisingCampaignCustomerModel(Base):
    __tablename__ = 'advertising_campaign_customers'

    id = Column(Integer, primary_key=True)
    campaign_id = Column(Integer)
    customer_id = Column(Integer)
    added_date = Column(DateTime(), nullable=True)


class AdvertisingCampaignDeliveryModel(Base):
    __tablename__ = 'advertising_campaign_deliveries'

    id = Column(Integer, primary_key=True, autoincrement=True)
    campaign_id = Column(Integer, nullable=False, index=True)
    customer_id = Column(Integer, nullable=False, index=True)
    message_id = Column(String(255), nullable=True, index=True)
    status = Column(String(50), nullable=False, default='pending')
    error_code = Column(String(50), nullable=True)
    error_message = Column(Text(), nullable=True)
    sent_date = Column(DateTime(), nullable=True)
    delivered_date = Column(DateTime(), nullable=True)
    read_date = Column(DateTime(), nullable=True)
    added_date = Column(DateTime(), default=datetime.now)
    updated_date = Column(DateTime(), default=datetime.now)


class CampaignAccessTokenModel(Base):
    """Token corto de acceso a la landing WhatsApp (/wa/t/{token})."""

    __tablename__ = 'campaign_access_tokens'

    id = Column(Integer, primary_key=True, autoincrement=True)
    token = Column(String(32), nullable=False, unique=True, index=True)
    customer_id = Column(Integer, nullable=False, index=True)
    product_id = Column(Integer, nullable=True)
    campaign_id = Column(Integer, nullable=True, index=True)
    expires_at = Column(DateTime(), nullable=False, index=True)
    used_at = Column(DateTime(), nullable=True)
    added_date = Column(DateTime(), default=datetime.now)
    updated_date = Column(DateTime(), default=datetime.now)


class SystemErrorLogModel(Base):
    """Registro persistente de errores de API / dominio para diagnóstico."""

    __tablename__ = 'system_error_logs'

    id = Column(Integer, primary_key=True, autoincrement=True)
    level = Column(String(20), nullable=False, default='error')
    source = Column(String(100), nullable=True)
    method = Column(String(10), nullable=True)
    path = Column(String(500), nullable=True)
    status_code = Column(Integer, nullable=True)
    user_id = Column(Integer, nullable=True)
    shopping_id = Column(Integer, nullable=True)
    product_id = Column(Integer, nullable=True)
    message = Column(Text(), nullable=False)
    detail = Column(Text(), nullable=True)
    request_body = Column(Text(), nullable=True)
    traceback = Column(Text(), nullable=True)
    client_ip = Column(String(64), nullable=True)
    added_date = Column(DateTime(), default=datetime.now)