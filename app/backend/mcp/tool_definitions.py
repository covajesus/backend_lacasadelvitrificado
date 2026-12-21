CONFIRM = {
    "type": "boolean",
    "description": "Debe ser true después de que el usuario confirme la operación.",
}

READ = {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}
WRITE = {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": False}


def _tool(name, description, properties, required=None, annotations=None):
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties,
            "required": required or [],
            "additionalProperties": False,
        },
        "annotations": annotations or READ,
        "securitySchemes": [
            {"type": "oauth2", "scopes": ["mcp"]},
        ],
        "_meta": {
            "securitySchemes": [
                {"type": "oauth2", "scopes": ["mcp"]},
            ]
        },
    }


TOOLS = [
    _tool(
        "list_products",
        "Lista productos con código, stock actual y precios público y privado.",
        {
            "search": {"type": "string", "description": "Nombre o código del producto."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200},
        },
    ),
    _tool(
        "update_product_prices",
        "Cambia el precio público y/o privado de un producto en todos sus lotes. Requiere confirmación del usuario.",
        {
            "product_id": {"type": "integer"},
            "public_sale_price": {"type": "number", "minimum": 0},
            "private_sale_price": {"type": "number", "minimum": 0},
            "confirm": CONFIRM,
        },
        ["product_id", "confirm"],
        WRITE,
    ),
    _tool(
        "list_customers",
        "Busca clientes por nombre o RUT.",
        {
            "search": {"type": "string"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200},
        },
    ),
    _tool(
        "set_customer_discount",
        "Define el descuento porcentual de un cliente para un producto. Usa 0 para quitarlo. Requiere confirmación.",
        {
            "customer_id": {"type": "integer"},
            "product_id": {"type": "integer"},
            "discount_percentage": {"type": "number", "minimum": 0, "maximum": 100},
            "confirm": CONFIRM,
        },
        ["customer_id", "product_id", "discount_percentage", "confirm"],
        WRITE,
    ),
    _tool(
        "create_sale",
        "Registra una venta para un cliente existente. La cantidad de cada producto está en paquetes. Si no se indica unit_price, usa el precio del producto y el descuento del cliente. Requiere confirmación.",
        {
            "customer_rut": {"type": "string", "description": "RUT del cliente."},
            "items": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "properties": {
                        "product_id": {"type": "integer"},
                        "quantity": {"type": "integer", "minimum": 1},
                        "unit_price": {"type": "number", "minimum": 0},
                    },
                    "required": ["product_id", "quantity"],
                },
            },
            "price_type": {"type": "string", "enum": ["public", "private"]},
            "document_type_id": {"type": "integer", "description": "1 boleta, 2 factura."},
            "shipping_method_id": {"type": "integer", "description": "1 retiro en tienda, 2 despacho."},
            "delivery_address": {"type": "string"},
            "is_credit": {"type": "boolean"},
            "confirm": CONFIRM,
        },
        ["customer_rut", "items", "confirm"],
        WRITE,
    ),
    _tool(
        "get_sale",
        "Obtiene el encabezado y el detalle de productos de una venta.",
        {"sale_id": {"type": "integer"}},
        ["sale_id"],
    ),
    _tool(
        "list_sales",
        "Lista ventas con filtros de estado, fechas y cliente. Estados: 1 revisión de pago, 2 en proceso, 3 anulada, 4 entregada, 6 a crédito.",
        {
            "status_id": {"type": "integer"},
            "date_from": {"type": "string", "description": "YYYY-MM-DD"},
            "date_to": {"type": "string", "description": "YYYY-MM-DD"},
            "customer_id": {"type": "integer"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200},
        },
    ),
    _tool(
        "update_sale_status",
        "Cambia el estado de una venta: accept_payment deja la venta en proceso y descuenta inventario; mark_credit; mark_delivered; cancel. issue_dte indica si debe quedar marcada para emitir documento. Requiere confirmación.",
        {
            "sale_id": {"type": "integer"},
            "action": {
                "type": "string",
                "enum": ["accept_payment", "mark_credit", "mark_delivered", "cancel"],
            },
            "issue_dte": {"type": "boolean"},
            "document_type_id": {"type": "integer"},
            "confirm": CONFIRM,
        },
        ["sale_id", "action", "confirm"],
        WRITE,
    ),
    _tool(
        "get_inventory",
        "Consulta inventario y kardex. Sin product_id devuelve el listado y el resumen. Con product_id devuelve stock, precios y movimientos.",
        {"product_id": {"type": "integer"}},
    ),
    _tool(
        "adjust_inventory",
        "Registra una entrada o salida de inventario para un producto. direction=in suma stock; direction=out resta stock. Requiere confirmación.",
        {
            "product_id": {"type": "integer"},
            "inventory_id": {"type": "integer"},
            "direction": {"type": "string", "enum": ["in", "out"]},
            "quantity": {"type": "number", "exclusiveMinimum": 0},
            "unit_cost": {"type": "number", "minimum": 0},
            "public_sale_price": {"type": "number", "minimum": 0},
            "private_sale_price": {"type": "number", "minimum": 0},
            "lot_number": {"type": "string"},
            "confirm": CONFIRM,
        },
        ["product_id", "direction", "quantity", "confirm"],
        WRITE,
    ),
    _tool(
        "sales_report",
        "Genera uno de los informes de ventas existentes: sales, products, customers o time.",
        {
            "report_type": {"type": "string", "enum": ["sales", "products", "customers", "time"]},
            "date_from": {"type": "string", "description": "YYYY-MM-DD"},
            "date_to": {"type": "string", "description": "YYYY-MM-DD"},
            "status_id": {"type": "integer"},
            "customer_id": {"type": "integer"},
            "product_id": {"type": "integer"},
            "category_id": {"type": "integer"},
            "document": {"type": "string"},
        },
        ["report_type"],
    ),
    _tool(
        "list_datasets",
        "Lista las tablas y columnas disponibles para construir cualquier informe.",
        {},
    ),
    _tool(
        "query_data",
        "Consulta un conjunto de datos con columnas, filtros, agrupación, agregaciones y orden. Sirve para informes personalizados.",
        {
            "dataset": {"type": "string", "description": "Nombre de tabla devuelto por list_datasets."},
            "columns": {"type": "array", "items": {"type": "string"}},
            "filters": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "column": {"type": "string"},
                        "operator": {
                            "type": "string",
                            "enum": ["=", "!=", ">", ">=", "<", "<=", "like", "in", "is_null", "not_null"],
                        },
                        "value": {},
                    },
                    "required": ["column", "operator"],
                },
            },
            "group_by": {"type": "array", "items": {"type": "string"}},
            "aggregations": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "function": {"type": "string", "enum": ["count", "sum", "avg", "min", "max"]},
                        "column": {"type": "string"},
                        "alias": {"type": "string"},
                    },
                    "required": ["function"],
                },
            },
            "order_by": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "column": {"type": "string"},
                        "direction": {"type": "string", "enum": ["asc", "desc"]},
                    },
                    "required": ["column"],
                },
            },
            "limit": {"type": "integer", "minimum": 1, "maximum": 1000},
        },
        ["dataset"],
    ),
    _tool(
        "run_readonly_query",
        "Ejecuta una consulta SQL de solo lectura (SELECT) para informes con uniones entre tablas. No permite modificar datos ni leer usuarios o tokens.",
        {
            "sql": {"type": "string"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 1000},
        },
        ["sql"],
    ),
]
