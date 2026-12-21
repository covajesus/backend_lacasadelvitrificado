# MCP para ChatGPT — La Casa del Vitrificado

URL del servidor MCP:

```text
https://api.lacasadelvitrificado.com/api/mcp
```

## Conectar en ChatGPT

1. En ChatGPT abre **Plugins**.
2. Pulsa **+** y elige **Add custom MCP server**.
3. Nombre: `La Casa del Vitrificado`.
4. Server URL: `https://api.lacasadelvitrificado.com/api/mcp`.
5. Autenticación: **OAuth**.
6. Crea el plugin e inicia sesión con el correo y la contraseña de un usuario administrador.

Solo los roles administrativos 1, 2 y 6 pueden consultar. Los cambios de precios, ventas e inventario requieren rol 1 o 2 y `confirm: true`.

## Herramientas

| Herramienta | Uso |
|-------------|-----|
| `list_products` | Productos, stock y precios |
| `update_product_prices` | Cambiar precio público y privado |
| `list_customers` | Buscar clientes |
| `set_customer_discount` | Descuento de un cliente por producto |
| `create_sale` | Registrar una venta |
| `get_sale` / `list_sales` | Consultar ventas |
| `update_sale_status` | Aceptar pago, crédito, entregar o anular |
| `get_inventory` | Inventario, kardex y movimientos |
| `adjust_inventory` | Entrada o salida de inventario |
| `sales_report` | Informes de ventas, productos, clientes y tiempo de venta |
| `list_datasets` | Tablas y columnas disponibles |
| `query_data` | Consulta con filtros, agrupaciones y totales |
| `run_readonly_query` | Consulta SQL `SELECT` de solo lectura para informes con uniones |
