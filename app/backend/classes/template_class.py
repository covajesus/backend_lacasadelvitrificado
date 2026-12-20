from app.backend.schemas import ShoppingCreateInput
import pdfkit
from io import BytesIO
from app.backend.db.models import (
    SupplierModel,
    ProductModel,
    CategoryModel,
    UnitFeatureModel,
    ShoppingProductModel,
    SettingModel,
    ShoppingModel,
    BudgetModel,
    BudgetProductModel,
    CustomerModel,
    SaleModel,
    SaleProductModel,
    CommuneModel,
    UnitMeasureModel,
    WhatsAppMessageModel,
)
from datetime import datetime, timedelta
from pathlib import Path
import base64
import html
import math

QUOTE_COMPANY_NAME_1 = "VITRIFICADOS CHILE COMPAÑIA"
QUOTE_COMPANY_NAME_2 = "LIMITADA"
QUOTE_COMPANY_GIRO_1 = "VENTA AL POR MENOR DE ARTICULOS DE FERRETERIA Y"
QUOTE_COMPANY_GIRO_2 = "MATERIALES DE CONSTRUCCION"
QUOTE_COMPANY_RUT = "77.176.777-K"
QUOTE_COMPANY_ADDRESS = "Santiago"
QUOTE_COMPANY_COMMUNE = "Santiago"
QUOTE_COMPANY_EMAIL = "info@vitrificadoschile.com"
QUOTE_COMPANY_PHONE = "+56 944283565"
QUOTE_COMPANY_BRAND = "Vitrificados Chile"
QUOTE_BANK_NAME = "Banco de Chile"
QUOTE_ACCOUNT_TYPE = "Cuenta Corriente"
QUOTE_ACCOUNT_NUMBER = "4081383109"
QUOTE_ACCOUNT_NAME = "VITRIFICADOSCHILE COMPAÑÍA LIMITADA"
QUOTE_ACCOUNT_EMAIL = "info@vitrificadoschile.com"
QUOTE_ACCOUNT_RUT = "77.176.777-K"
QUOTE_VALIDITY_DAYS = 10
QUOTE_LOGO_URL = "https://api.lacasadelvitrificado.com/public/assets/logo-bergerseidle.png"
QUOTE_PDF_OPTIONS = {
    "page-size": "Letter",
    "margin-top": "6mm",
    "margin-bottom": "6mm",
    "margin-left": "6mm",
    "margin-right": "6mm",
    "encoding": "UTF-8",
    "enable-local-file-access": "",
    "disable-smart-shrinking": "",
    "print-media-type": "",
}

class TemplateClass:
    def __init__(self, db):
        self.db = db
    
    def truncate_text(self, text, max_length=35):
        """Trunca el texto a la longitud mÃ¡xima especificada y agrega '...'"""
        if len(text) <= max_length:
            return text
        return text[:max_length] + "..."
    
    def format_number(self, value):
        """Formatea números para mostrar enteros sin decimales cuando es necesario"""
        if value == int(value):
            return str(int(value))
        else:
            return f"{value:.2f}"
    
    def format_currency(self, value):
        """Formatea números como moneda con separador de miles (punto)"""
        try:
            # Convertir a float si no lo es
            num = float(value)
            # Redondear a 2 decimales para evitar problemas de precisión de punto flotante
            num = round(num, 2)
            # Si es entero, mostrar sin decimales
            if num == int(num):
                return f"{int(num):,}".replace(',', '.')
            else:
                # Si tiene decimales, mostrar con 2 decimales
                return f"{num:,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.')
        except (ValueError, TypeError):
            return "0"

    def calculate_shopping_totals(self, data: ShoppingCreateInput, shopping_id: int):
        """Calcula todos los totales necesarios para el template"""
        total_kg = 0.0
        total_lts = 0.0
        total_und = 0.0
        total_shipping_kg = 0.0
        total_without_discount = 0.0
        products_info = []

        # Obtener información del shopping para verificar si hay prepago
        shopping = self.db.query(ShoppingModel).filter(ShoppingModel.id == shopping_id).first()
        if shopping.prepaid_status_id == 1:
            has_prepaid = True
        else:
            has_prepaid = False

        # Obtener porcentaje de descuento desde settings
        settings = self.db.query(SettingModel).first()
        prepaid_discount_percentage = float(settings.prepaid_discount) if settings and settings.prepaid_discount and has_prepaid else 0.0

        for item in data.products:
            # Obtener datos del producto
            product_data = self.db.query(ProductModel).filter(ProductModel.id == item.product_id).first()
            unit_feature = self.db.query(UnitFeatureModel).filter(UnitFeatureModel.product_id == item.product_id).first()
            shopping_product = self.db.query(ShoppingProductModel).filter(
                ShoppingProductModel.shopping_id == shopping_id, 
                ShoppingProductModel.product_id == item.product_id
            ).first()

            if not shopping_product:
                continue

            # Calcular totales por unidad de medida usando los mismos datos que el template
            # Usar item.quantity_to_buy del request
            if item.unit_measure_id == 1:  # Kilogramos
                total_kg += float(item.quantity_to_buy)
            elif item.unit_measure_id == 2:  # Litros
                total_lts += float(item.quantity_to_buy)
            elif item.unit_measure_id == 3:  # Unidades
                total_und += float(item.quantity_to_buy)

            # Calcular peso total para envío usando los datos del request
            if unit_feature:
                weight_per_unit = float(unit_feature.weight_per_unit) if unit_feature.weight_per_unit else 0.0
                product_total_weight = weight_per_unit * float(item.quantity)
                total_shipping_kg += product_total_weight
                
                # Para cï¿½lculo de pallets
                weight_per_pallet = float(unit_feature.weight_per_pallet) if unit_feature.weight_per_pallet else 1000.0
                products_info.append({
                    'name': product_data.product if product_data else 'Unknown',
                    'total_weight': product_total_weight,
                    'weight_per_pallet': weight_per_pallet
                })

            # Calcular total sin descuento usando los mismos datos que el template
            # Usar item.final_unit_cost e item.quantity_to_buy del request
            if item.final_unit_cost and item.quantity_to_buy:
                product_amount = float(item.quantity_to_buy) * float(item.final_unit_cost)
                total_without_discount += product_amount

        # Calcular pallets usando el algoritmo correcto
        calculated_pallets = self.calculate_real_mixed_pallets(products_info)
        total_pallets = len(calculated_pallets)

        # Calcular total con descuento si hay prepago
        total_with_discount = None
        if has_prepaid:
            total_with_discount = total_without_discount * (1 - prepaid_discount_percentage / 100)

        return {
            'total_kg': total_kg,
            'total_lts': total_lts,
            'total_und': total_und,
            'total_shipping_kg': total_shipping_kg,
            'total_pallets': total_pallets,
            'total_without_discount': total_without_discount,
            'has_prepaid': has_prepaid,
            'prepaid_discount_percentage': prepaid_discount_percentage,
            'total_with_discount': total_with_discount
        }

    def calculate_real_mixed_pallets(self, products_info):
        """Algoritmo correcto para pallets mixtos - permite compartir pallets"""
        remaining = [{"name": p["name"], "weight": p["total_weight"], "capacity": p["weight_per_pallet"]} for p in products_info]
        pallets = []
        
        while any(p["weight"] > 0 for p in remaining):
            # Nuevo pallet
            active = [p for p in remaining if p["weight"] > 0]
            if not active:
                break
            
            # Capacidad del pallet = Mï¿½XIMA de productos activos (sincronizado con frontend)
            pallet_capacity = max(p["capacity"] for p in active)
            pallet_weight = 0
            pallet_contents = []
            
            # Llenar pallet con productos disponibles
            for product in remaining:
                if product["weight"] > 0 and pallet_weight < pallet_capacity:
                    # Cuï¿½nto puede agregar de este producto
                    space_available = pallet_capacity - pallet_weight
                    can_add = min(product["weight"], space_available)
                    
                    if can_add > 0:
                        pallet_weight += can_add
                        product["weight"] -= can_add
                        pallet_contents.append(f"{product['name']}: {can_add}kg")
            
            pallets.append({
                "total_weight": pallet_weight,
                "capacity": pallet_capacity,
                "contents": pallet_contents
            })
        
        return pallets

    def generate_shopping_html_for_own_company(self, data: ShoppingCreateInput, id) -> str:
        logo_url = "file:/var/www/api.lacasadelvitrificado.com/public/assets/logo.png"
        vitrificado_logo_url = "file:/var/www/api.lacasadelvitrificado.com/public/assets/vitrificado-logo.png"
        shopping_number = str(data.shopping_number)
        date = datetime.utcnow().strftime("%Y-%m-%d")

        # Función auxiliar para generar la cabecera completa
        def get_page_header():
            return f"""
        <div class="header">
            <img src="{vitrificado_logo_url}" class="vitrificado_logo float-left" />
            &ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;
            &ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;
            &ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;
            &ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;
            &ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;            <img src="{logo_url}" class="logo float-right" />
        </div>

        <div class="title">
            <h2>Purchase Order #{shopping_number}</h2>
        </div>

        <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 20px;">
            <div>
                <strong>Vitrificadoschile Compañia Limitada</strong><br>
                Av. Pres. Kennedy 7440 of.901<br>
                7650618 Santiago - Chile
            </div>
            <div style="text-align: right;">
                Date: {date}
            </div>
        </div>
            """

        html = f"""
        <html>
        <head>
        <meta charset="utf-8">
        <style>@page {{ margin: 2cm 1.5cm; size: A4 portrait; }}
            body {{ font-family: Arial, sans-serif; font-size: 12px; line-height: 1.4; margin: 0; padding: 0; }}
            table {{ border-collapse: collapse; width: 100%; margin-top: 20px; page-break-inside: auto; }}
            th, td {{ border: 1px solid #ddd; padding: 8px; text-align: left; word-wrap: break-word; max-width: 150px; }}
            th {{ background-color: #f2f2f2; }} tr {{ page-break-inside: avoid; page-break-after: auto; }}
            .logo {{ width: 200px; }}
            .vitrificado_logo {{ width: 120px; }}
            .header {{
                display: flex;
                justify-content: space-between;
                align-items: center;
                margin-bottom: 20px;
            }}
            .title {{ text-align: center; margin-top: 20px; margin-bottom: 30px; }}
        </style>
        </head>
        <body>
        {get_page_header()}

        <table>
            <thead>
            <tr>
                <th>Pos Item no.</th>
                <th>Description</th>
                <th>Kg/Lts/Un</th>
                <th>Cont</th>
                <th>Price</th>
                <th>Amount</th>
            </tr>
            </thead>
            <tbody>
        """

        # Ordenar productos por category_id
        sorted_products = sorted(data.products, key=lambda p: p.category_id)
        
        # Calcular todos los totales adicionales AL PRINCIPIO
        totals = self.calculate_shopping_totals(data, id)
        
        # Crear función para generar HTML de totales
        def get_totals_html():
            totals_html = f"""
        <div style="margin-top: 20px; font-size: 12px; text-align: right; border-top: 1px solid #ddd; padding-top: 15px;">
            <div style="margin-bottom: 8px;">
                <strong>Total Kilograms:</strong> {self.format_currency(totals['total_kg'])} Kg
            </div>
            <div style="margin-bottom: 8px;">
                <strong>Total Liters:</strong> {self.format_currency(totals['total_lts'])} Lts
            </div>
            <div style="margin-bottom: 8px;">
                <strong>Total Units:</strong> {self.format_currency(totals['total_und'])} Units
            </div>
            <div style="margin-bottom: 8px;">
                <strong>Total Shipping (Kg):</strong> {self.format_currency(totals['total_shipping_kg'])} Kg
            </div>
            <div style="margin-bottom: 8px;">
                <strong>Total Pallets (Units):</strong> {self.format_currency(totals['total_pallets'])} Units
            </div>"""
            
            # Mostrar descuento si hay prepago
            if totals['has_prepaid'] and totals['total_with_discount'] is not None:
                discount_amount = totals['total_without_discount'] - totals['total_with_discount']
                totals_html += f"""
            <div style="margin-bottom: 8px;">
                <strong>Discount:</strong> €. {self.format_currency(discount_amount)}
            </div>"""

            totals_html += f"""
            <div style="margin-bottom: 8px;">
                <strong>Total without Discount:</strong> €. {self.format_currency(totals['total_without_discount'])}
            </div>"""

            # Mostrar total con descuento solo si hay prepago
            if totals['has_prepaid'] and totals['total_with_discount'] is not None:
                totals_html += f"""
            <div style="margin-bottom: 8px;">
                <strong>Total with Discount ({self.format_number(totals['prepaid_discount_percentage'])}%):</strong> €. {self.format_currency(totals['total_with_discount'])}
            </div>"""

            totals_html += "</div>"
            return totals_html
        
        # Calcular total de filas (productos + headers de categoría)
        total_rows = len(sorted_products)
        categories = set(item.category_id for item in sorted_products)
        total_rows += len(categories)  # Agregar filas de categorías
        
        # Decidir si usar paginación
        use_pagination = total_rows > 17
        items_per_page = 17
        current_category_id = None
        row_count = 0
        page_count = 1
        
        # Comenzar primera tabla
        for i, item in enumerate(sorted_products):
            product_data = self.db.query(ProductModel).filter(ProductModel.id == item.product_id).first()
            unit = {1: "Kg", 2: "Lts", 3: "Units"}.get(item.unit_measure_id, "")
            
            # Si es el primer elemento o cambiamos de categoría, agregamos header de categoría
            category_changed = item.category_id != current_category_id
            
            # Si usamos paginación y llegamos al límite de filas, cerrar tabla actual, agregar totales y abrir nueva página
            if use_pagination and row_count >= items_per_page:
                html += """
            </tbody>
        </table>
        """ + get_totals_html() + """
        <div style="page-break-before: always;"></div>
        """ + get_page_header() + """
        <table>
            <thead>
                <tr>
                    <th>Code</th>
                    <th>Product</th>
                    <th>Kg/Lts/Un</th>
                    <th>Cont</th>
                    <th>Unit Cost</th>
                    <th>Amount</th>
                </tr>
            </thead>
            <tbody>
                """
                row_count = 0
                page_count += 1
                current_category_id = None  # Reset para mostrar categoría en nueva página
                category_changed = True  # Forzar mostrar categoría
            
            # Mostrar header de categoría si cambió
            if category_changed:
                category_data = self.db.query(CategoryModel).filter(CategoryModel.id == item.category_id).first()
                html += f"""
                <tr>
                    <td colspan="6" style="background-color: {category_data.color}; font-weight: bold; text-align: center; font-size:20px;">{category_data.category}</td>
                </tr>
                """
                current_category_id = item.category_id
                row_count += 1
            
            # Agregar producto
            html += f"""
            <tr>
                <td>{product_data.code}</td>
                <td>{self.truncate_text(product_data.product)}</td>
                <td>{self.format_number(item.quantity_to_buy)} {unit}</td>
                <td>{self.format_number(item.quantity)}</td>
                <td>€. {self.format_currency(item.final_unit_cost)}</td>
                <td>€. {self.format_currency(float(item.quantity_to_buy) * float(item.final_unit_cost))}</td>
            </tr>
            """
            row_count += 1

        # Cerrar tabla final y agregar totales
        html += f"""
            </tbody>
        </table>
        """ + get_totals_html()

        html += """
        </body>
        </html>
        """

        return html

    def generate_shopping_html_for_customs_company(self, data: ShoppingCreateInput, id) -> str:
        logo_url = "file:/var/www/api.lacasadelvitrificado.com/public/assets/logo.png"
        vitrificado_logo_url = "file:/var/www/api.lacasadelvitrificado.com/public/assets/vitrificado-logo.png"
        shopping_data = self.db.query(ShoppingModel).filter(ShoppingModel.id == id).first()
        shopping_number = str(shopping_data.shopping_number) if shopping_data and shopping_data.shopping_number else str(id)
        date = datetime.utcnow().strftime("%Y-%m-%d")

        # Función auxiliar para generar la cabecera completa
        def get_page_header():
            return f"""
        <div class="header">
            <img src="{vitrificado_logo_url}" class="vitrificado_logo float-left" />
            &ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;
            &ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;
            &ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;
            &ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;
            &ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;            <img src="{logo_url}" class="logo float-right" />
        </div>

        <div class="title">
            <h2>Purchase Order #{shopping_number}</h2>
        </div>

        <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 20px;">
            <div>
                <strong>Vitrificadoschile Compañia Limitada</strong><br>
                Av. Pres. Kennedy 7440 of.901<br>
                7650618 Santiago - Chile
            </div>
            <div style="text-align: right;">
                Date: {date}
            </div>
        </div>
            """

        # Calcular todos los totales adicionales AL PRINCIPIO
        totals = self.calculate_shopping_totals(data, id)
        
        # Crear función para generar HTML de totales
        def get_totals_html():
            totals_html = f"""
        <div style="margin-top: 20px; font-size: 12px; text-align: right; border-top: 1px solid #ddd; padding-top: 15px;">
            <div style="margin-bottom: 8px;">
                <strong>Total Kilograms:</strong> {self.format_currency(totals['total_kg'])} Kg
            </div>
            <div style="margin-bottom: 8px;">
                <strong>Total Liters:</strong> {self.format_currency(totals['total_lts'])} Lts
            </div>
            <div style="margin-bottom: 8px;">
                <strong>Total Units:</strong> {self.format_currency(totals['total_und'])} Units
            </div>
            <div style="margin-bottom: 8px;">
                <strong>Total Shipping (Kg):</strong> {self.format_currency(totals['total_shipping_kg'])} Kg
            </div>
            <div style="margin-bottom: 8px;">
                <strong>Total Pallets (Units):</strong> {self.format_currency(totals['total_pallets'])} Units
            </div>"""
            
            # Mostrar descuento si hay prepago
            if totals['has_prepaid'] and totals['total_with_discount'] is not None:
                discount_amount = totals['total_without_discount'] - totals['total_with_discount']
                totals_html += f"""
            <div style="margin-bottom: 8px;">
                <strong>Discount:</strong> €. {self.format_currency(discount_amount)}
            </div>"""

            totals_html += f"""
            <div style="margin-bottom: 8px;">
                <strong>Total without Discount:</strong> €. {self.format_currency(totals['total_without_discount'])}
            </div>"""

            # Mostrar total con descuento solo si hay prepago
            if totals['has_prepaid'] and totals['total_with_discount'] is not None:
                totals_html += f"""
            <div style="margin-bottom: 8px;">
                <strong>Total with Discount ({self.format_number(totals['prepaid_discount_percentage'])}%):</strong> €. {self.format_currency(totals['total_with_discount'])}
            </div>"""

            totals_html += "</div>"
            return totals_html

        html = f"""
        <html>
            <head>
            <meta charset="utf-8">
            <style>@page {{ margin: 2cm 1.5cm; size: A4 portrait; }}
                body {{ font-family: Arial, sans-serif; font-size: 14px; line-height: 1.4; margin: 0; padding: 0; }}
                table {{ border-collapse: collapse; width: 100%; margin-top: 20px; page-break-inside: auto; }}
                th, td {{ border: 1px solid #ddd; padding: 8px; text-align: left; word-wrap: break-word; max-width: 150px; }}
                th {{ background-color: #f2f2f2; }} tr {{ page-break-inside: avoid; page-break-after: auto; }}
                .logo {{ width: 200px; }}
                .vitrificado_logo {{ width: 120px; }}
                .header {{
                    display: flex;
                    justify-content: space-between;
                    align-items: center;
                    margin-bottom: 20px;
                }}
                .title {{ text-align: center; margin-top: 20px; margin-bottom: 30px; }}
                .page-break {{
                    page-break-before: always;
                    break-before: page;
                }}
            </style>
            </head>
            <body>
            {get_page_header()}

            <table>
                <thead>
                    <tr>
                        <th>Pos Item no.</th>
                        <th>Description</th>
                        <th>Cont</th>
                        <th>Kg/Lts/Un</th>
                        <th>Price</th>
                        <th>Amount</th>
                    </tr>
                    </thead>
                    <tbody>
                """

        # Ordenar productos por category_id
        sorted_products = sorted(data.products, key=lambda p: p.category_id)
        
        # Calcular total de filas (productos + headers de categoría)
        total_rows = len(sorted_products)
        categories = set(item.category_id for item in sorted_products)
        total_rows += len(categories)  # Agregar filas de categorías
        
        # Decidir si usar paginación
        use_pagination = total_rows > 17
        items_per_page = 17
        current_category_id = None
        row_count = 0
        page_count = 1
        
        # Comenzar primera tabla
        for i, item in enumerate(sorted_products):
            product_data = self.db.query(ProductModel).filter(ProductModel.id == item.product_id).first()
            if item.unit_measure_id == 1 or item.unit_measure_id == 2 or item.unit_measure_id == 3:
                unit_features = (
                    self.db.query(UnitFeatureModel)
                    .filter(UnitFeatureModel.product_id == item.product_id)
                    .first()
                )

                if not unit_features:
                    raise ValueError(f"Producto con ID {item.product_id} no tiene configuración en UnitFeatureModel")
                try:
                    quantity_per_package = float(unit_features.quantity_per_package)
                    quantity_per_pallet = float(unit_features.quantity_per_pallet)
                    weight_per_pallet = float(unit_features.weight_per_pallet)
                except ValueError:
                    raise ValueError(f"Error al convertir valores de UnitFeatureModel a float (product_id={item.product_id})")

            unit = {1: "Kg", 2: "Lts", 3: "Units"}.get(item.unit_measure_id, "")
            
            # Si es el primer elemento o cambiamos de categoría, agregamos header de categoría
            category_changed = item.category_id != current_category_id
            
            # Si usamos paginación y llegamos al límite de filas, cerrar tabla actual y abrir nueva página
            if use_pagination and row_count >= items_per_page:
                html += """
            </tbody>
        </table>
        """ + get_totals_html() + """
        <div style="page-break-before: always;"></div>
        """ + get_page_header() + """
        <table>
            <thead>
                <tr>
                    <th>Pos Item no.</th>
                    <th>Description</th>
                    <th>Cont</th>
                    <th>Kg/Lts/Un</th>
                    <th>Price</th>
                    <th>Amount</th>
                </tr>
            </thead>
            <tbody>
                """
                row_count = 0
                page_count += 1
                current_category_id = None  # Reset para mostrar categoría en nueva página
                category_changed = True  # Forzar mostrar categoría
            
            # Mostrar header de categoría si cambió
            if category_changed:
                category_data = self.db.query(CategoryModel).filter(CategoryModel.id == item.category_id).first()
                html += f"""
                <tr>
                    <td colspan="6" style="background-color: {category_data.color}; font-weight: bold; text-align: center; font-size:20px;">{category_data.category}</td>
                </tr>
                """
                current_category_id = item.category_id
                row_count += 1
            
            # Agregar producto
            html += f"""
            <tr>
                <td>{product_data.code}</td>
                <td>{self.truncate_text(product_data.product)}</td>
                <td>{self.format_number(item.quantity_to_buy)} {unit}</td>
                <td>{self.format_number(item.quantity)}</td>
                <td>€. {self.format_currency(item.final_unit_cost)}</td>
                <td>€. {self.format_currency(item.quantity_to_buy * item.final_unit_cost)}</td>
            </tr>
            """
            row_count += 1

        html += f"""
            </tbody>
        </table>
        """ + get_totals_html()

        html += f"""
        <!-- Salto de página -->
        <div class="page-break"></div>

        <!-- Segunda página -->
        <div class="page-break">
            {get_page_header()}

            <table>
                <thead>
                    <tr>
                        <th>Total Weight</th>
                        <th>Pallet Number</th>
                    </tr>
                    </thead>
                    <tbody>
                """
        # Ordenar productos por category_id
        sorted_products = sorted(data.products, key=lambda p: p.category_id)
        current_category_id = None
        total_weight_per_shopping = 0.0
        products_info = []

        for item in sorted_products:
            product_data = self.db.query(ProductModel).filter(ProductModel.id == item.product_id).first()

            unit_feature = self.db.query(UnitFeatureModel).filter(UnitFeatureModel.product_id == item.product_id).first()

            shopping_product = self.db.query(ShoppingProductModel).filter(ShoppingProductModel.shopping_id == id, ShoppingProductModel.product_id == item.product_id).first()

            if item.unit_measure_id == 1 or item.unit_measure_id == 2 or item.unit_measure_id == 3:
                unit_features = (
                    self.db.query(UnitFeatureModel)
                    .filter(UnitFeatureModel.product_id == item.product_id)
                    .first()
                )

                weight_per_unit = float(unit_feature.weight_per_unit) if unit_feature else 0.0
                product_total_weight = weight_per_unit * float(shopping_product.quantity)
                weight_per_pallet = float(unit_feature.weight_per_pallet) if unit_feature else 1000.0

                total_weight_per_shopping += product_total_weight
                
                # Acumular informaciï¿½n de productos para cï¿½lculo correcto de pallets
                products_info.append({
                    'name': product_data.product if product_data else 'Unknown',
                    'total_weight': product_total_weight,
                    'weight_per_pallet': weight_per_pallet
                })

        # Calcular pallets usando el algoritmo correcto
        calculated_pallets = self.calculate_real_mixed_pallets(products_info)
        how_many_pallets = len(calculated_pallets)

        # Usar los totales calculados para mostrar los mismos valores que en la primera página
        html += f"""
                <tr>
                    <td>{self.format_currency(totals['total_shipping_kg'])} Kg</td>
                    <td>{self.format_currency(totals['total_pallets'])}</td>
                </tr>
                """

        html += f"""
            </tbody>
        </table>
        </div>

        </body>
        </html>
        """

        return html
    
    def generate_shopping_html_for_supplier(self, data: ShoppingCreateInput, id) -> str:
        logo_url = "file:/var/www/api.lacasadelvitrificado.com/public/assets/logo.png"
        vitrificado_logo_url = "file:/var/www/api.lacasadelvitrificado.com/public/assets/vitrificado-logo.png"
        shopping_number = str(data.shopping_number)
        date = datetime.utcnow().strftime("%Y-%m-%d")

        # Función auxiliar para generar la cabecera completa
        def get_page_header():
            return f"""
        <div class="header">
            <img src="{vitrificado_logo_url}" class="vitrificado_logo float-left" />
            &ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;
            &ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;
            &ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;
            &ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;
            &ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;&ensp;            <img src="{logo_url}" class="logo float-right" />
        </div>

        <div class="title">
            <h2>Purchase Order #{shopping_number}</h2>
        </div>

        <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 20px;">
            <div>
                <strong>Vitrificadoschile Compañia Limitada</strong><br>
                Av. Pres. Kennedy 7440 of.901<br>
                7650618 Santiago - Chile
            </div>
            <div style="text-align: right;">
                Date: {date}
            </div>
        </div>
            """

        html = f"""
        <html>
        <head>
        <meta charset="utf-8">
        <style>@page {{ margin: 2cm 1.5cm; size: A4 portrait; }}
            body {{ font-family: Arial, sans-serif; font-size: 14px; line-height: 1.4; margin: 0; padding: 0; }}
            table {{ border-collapse: collapse; width: 100%; margin-top: 20px; page-break-inside: auto; }}
            th, td {{ border: 1px solid #ddd; padding: 8px; text-align: left; word-wrap: break-word; max-width: 150px; }}
            th {{ background-color: #f2f2f2; }} tr {{ page-break-inside: avoid; page-break-after: auto; }}
            .logo {{ width: 200px; }}
            .vitrificado_logo {{ width: 120px; }}
            .header {{
                display: flex;
                justify-content: space-between;
                align-items: center;
                margin-bottom: 20px;
            }}
            .title {{ text-align: center; margin-top: 20px; margin-bottom: 30px; }}
        </style>
        </head>
        <body>
        {get_page_header()}

        <table>
            <thead>
            <tr>
                <th>Pos Item no.</th>
                <th>Description</th>
                <th>Kg/Lts/Un</th>
                <th>Cont</th>
            </tr>
            </thead>
            <tbody>
        """

        # Ordenar productos por category_id
        sorted_products = sorted(data.products, key=lambda p: p.category_id)
        
        # Calcular total de filas (productos + headers de categoría)
        total_rows = len(sorted_products)
        categories = set(item.category_id for item in sorted_products)
        total_rows += len(categories)  # Agregar filas de categorías
        
        # Decidir si usar paginación
        use_pagination = total_rows > 22
        items_per_page = 22
        current_category_id = None
        row_count = 0
        page_count = 1
        
        # Comenzar primera tabla
        for i, item in enumerate(sorted_products):
            product_data = self.db.query(ProductModel).filter(ProductModel.id == item.product_id).first()
            unit = {1: "Kg", 2: "Lts", 3: "Units"}.get(item.unit_measure_id, "")
            
            # Si es el primer elemento o cambiamos de categoría, agregamos header de categoría
            category_changed = item.category_id != current_category_id
            
            # Si usamos paginación y llegamos al límite de filas, cerrar tabla actual, agregar totales y abrir nueva página
            if use_pagination and row_count >= items_per_page:
                html += f"""
            </tbody>
        </table>
        <div style='width:100%;'>
            <span style='float:left; font-size:16px; font-style:italic; color:#000; margin-top:50px;'>Continue on the next page</span>
        </div>
        <div style="page-break-before: always;"></div>
        {get_page_header()}
        <table>
            <thead>
                <tr>
                    <th>Pos Item no.</th>
                    <th>Description</th>
                    <th>Kg/Lts/Un</th>
                    <th>Cont</th>
                </tr>
            </thead>
            <tbody>
                """
                row_count = 0
                page_count += 1
                current_category_id = None  # Reset para mostrar categoría en nueva página
                category_changed = True  # Forzar mostrar categoría
            
            # Mostrar header de categoría si cambió
            if category_changed:
                category_data = self.db.query(CategoryModel).filter(CategoryModel.id == item.category_id).first()
                html += f"""
                <tr>
                    <td colspan="4" style="background-color: {category_data.color}; font-weight: bold; text-align: center; font-size:20px;">{category_data.category}</td>
                </tr>
                """
                current_category_id = item.category_id
                row_count += 1
            
            # Agregar producto
            html += f"""
            <tr>
                <td>{product_data.code}</td>
                <td>{self.truncate_text(product_data.product)}</td>
                <td>{self.format_number(item.quantity_to_buy)} {unit}</td>
                <td>{self.format_number(item.quantity)}</td>
            </tr>
            """
            row_count += 1

        html += f"""
            </tbody>
        </table>
        </body>
        </html>
        """

        return html

    def _quote_amount(self, value) -> str:
        try:
            number = int(round(float(value or 0)))
        except (TypeError, ValueError):
            number = 0
        return f"{number:,}".replace(",", ".")

    def _quote_money(self, value) -> str:
        return f"${self._quote_amount(value)}"

    def _customer_commune_name(self, customer) -> str:
        if not customer or not customer.commune_id:
            return "-"
        commune = self.db.query(CommuneModel).filter(CommuneModel.id == customer.commune_id).first()
        return (commune.commune if commune and commune.commune else "-")

    def _quote_logo_path(self):
        candidates = [
            Path("/var/www/api.lacasadelvitrificado.com/public/assets/logo-bergerseidle.png"),
            Path(__file__).resolve().parents[3] / "public" / "assets" / "logo-bergerseidle.png",
            Path(__file__).resolve().parents[4] / "frontend" / "src" / "assets" / "images" / "logo.png",
        ]
        for logo_path in candidates:
            if logo_path.is_file():
                return logo_path
        return None

    def quote_logo_bytes(self):
        logo_path = self._quote_logo_path()
        if logo_path is None:
            return None
        return logo_path.read_bytes()

    def _quote_logo_src(self) -> str:
        logo_path = self._quote_logo_path()
        if logo_path is not None:
            encoded = base64.b64encode(logo_path.read_bytes()).decode("ascii")
            return f"data:image/png;base64,{encoded}"
        return QUOTE_LOGO_URL

    def _quote_setting_value(self, setting, field: str, fallback: str) -> str:
        value = getattr(setting, field, None) if setting is not None else None
        text = str(value).strip() if value is not None else ""
        return text or fallback

    def _quote_bank_details_html(self) -> str:
        setting = None
        if self.db is not None:
            try:
                setting = self.db.query(SettingModel).filter(SettingModel.id == 1).first()
            except Exception:
                setting = None

        bank = html.escape(self._quote_setting_value(setting, "bank", QUOTE_BANK_NAME))
        account_type = html.escape(self._quote_setting_value(setting, "account_type", QUOTE_ACCOUNT_TYPE))
        account_number = html.escape(self._quote_setting_value(setting, "account_number", QUOTE_ACCOUNT_NUMBER))
        account_name = html.escape(self._quote_setting_value(setting, "account_name", QUOTE_ACCOUNT_NAME))
        account_email = html.escape(self._quote_setting_value(setting, "account_email", QUOTE_ACCOUNT_EMAIL))
        account_rut = html.escape(self._quote_setting_value(setting, "identification_number", QUOTE_ACCOUNT_RUT))
        return f"""
            <div class="bank">
                <div class="title">Datos para transferencia</div>
                <div class="row"><span class="lbl">Banco:</span> {bank}</div>
                <div class="row"><span class="lbl">Tipo de cuenta:</span> {account_type}</div>
                <div class="row"><span class="lbl">N° de cuenta:</span> <span class="account">{account_number}</span></div>
                <div class="row"><span class="lbl">Titular:</span> {account_name}</div>
                <div class="row"><span class="lbl">RUT:</span> {account_rut}</div>
                <div class="row"><span class="lbl">Correo:</span> {account_email}</div>
            </div>
        """

    def _quote_product_description(self, product_name, unit_measure) -> str:
        name = (product_name or "—").strip() or "—"
        unit = (unit_measure or "").strip()
        if unit:
            return f"{name} ({unit})"
        return name

    def _render_official_quote_html(
        self,
        *,
        number: str,
        client_name: str,
        document_id: str,
        client_address: str,
        client_commune: str,
        client_giro: str,
        issued_at,
        lines: list,
        subtotal,
        tax,
        total,
        notes: str = "",
        sale_conditions: str = "No Aplica",
    ) -> str:
        issued = issued_at.date() if hasattr(issued_at, "date") else datetime.now().date()
        due = issued + timedelta(days=QUOTE_VALIDITY_DAYS)
        issued_str = issued.strftime("%d-%m-%Y")
        due_str = due.strftime("%d-%m-%Y")

        rows_html = ""
        for line in lines:
            rows_html += f"""
            <tr>
                <td class="qty">{html.escape(str(line.get("quantity") or ""))}</td>
                <td class="desc">{html.escape(str(line.get("description") or "—"))}</td>
                <td class="num">{self._quote_amount(line.get("unit_price") or 0)}</td>
                <td class="num">-0</td>
                <td class="num">0</td>
                <td class="num">{self._quote_amount(line.get("line_total") or 0)}</td>
            </tr>
            """
        empty_rows = max(0, 14 - len(lines))
        for _ in range(empty_rows):
            rows_html += """
            <tr class="empty">
                <td></td><td></td><td></td><td></td><td></td><td></td>
            </tr>
            """

        neto = float(subtotal or 0)
        iva = float(tax or 0)
        total_value = float(total or 0)
        logo_src = self._quote_logo_src()

        return f"""
        <html>
        <head>
        <meta charset="utf-8">
        <style>
            @page {{ margin: 6mm; size: Letter portrait; }}
            html, body {{ background: #fff; color: #111; font-family: Arial, Helvetica, sans-serif; font-size: 11px; margin: 0; padding: 0; width: 100%; }}
            .page {{ width: 100%; }}
            .header {{ width: 100%; border-collapse: collapse; }}
            .header td {{ vertical-align: middle; border: none; padding: 0; }}
            .logo {{ width: 128px; max-width: 128px; height: auto; max-height: 32px; }}
            .company {{ text-align: center; padding-top: 2px; }}
            .company .name {{ font-size: 13px; font-weight: bold; line-height: 1.15; }}
            .company .giro {{ font-size: 8px; font-weight: bold; margin-top: 10px; line-height: 1.3; }}
            .company .contact {{ margin-top: 8px; font-size: 9px; line-height: 1.45; }}
            .company .contact .lbl {{ display: inline-block; min-width: 62px; text-align: right; font-weight: bold; }}
            .rutbox {{ border: 2px solid #ed1717; color: #ed1717; text-align: center; padding: 11px 8px 8px; height: 88px; }}
            .rutbox .rut {{ font-size: 13px; font-weight: bold; }}
            .rutbox .title {{ font-size: 15px; font-weight: bold; margin-top: 10px; }}
            .rutbox .number {{ font-size: 14px; font-weight: bold; margin-top: 8px; }}
            .rutbox .brand {{ font-size: 9px; font-weight: bold; margin-top: 14px; }}
            .receiver {{ width: 100%; border-collapse: collapse; margin-top: 8px; }}
            .receiver th {{ background: #ededed; text-align: left; padding: 5px 8px; border: 1px solid #111; font-size: 11px; }}
            .receiver td.box {{ border: 1px solid #111; border-top: none; padding: 6px 8px 7px; }}
            .split {{ width: 100%; border-collapse: collapse; }}
            .split td {{ border: none; padding: 0; vertical-align: top; width: 50%; }}
            .fields {{ width: auto; border-collapse: collapse; }}
            .fields td {{ border: none; padding: 1px 0; font-size: 10px; vertical-align: top; }}
            .fields .lbl {{ font-weight: bold; width: 100px; white-space: nowrap; padding-right: 6px; }}
            .fields .val {{ white-space: nowrap; }}
            .items {{ width: 100%; border: 1px solid #111; border-collapse: collapse; margin-top: 0; }}
            .items th, .items td {{ border-left: 1px solid #111; border-right: 1px solid #111; padding: 3px 6px; font-size: 10px; }}
            .items th {{ border-bottom: 1px solid #111; font-size: 8px; text-align: center; }}
            .items td {{ border-top: none; border-bottom: none; }}
            .items td.qty, .items td.num {{ text-align: right; font-weight: bold; }}
            .items td.desc {{ font-weight: bold; text-align: left; white-space: nowrap; }}
            .items tr.empty td {{ height: 18px; }}
            .items tbody {{ height: 340px; }}
            .bottom {{ width: 100%; border-collapse: collapse; margin-top: 10px; }}
            .bottom td {{ border: 1px solid #111; vertical-align: top; padding: 8px 10px; }}
            .bottom .terms {{ width: 66%; }}
            .bottom .totals {{ width: 34%; }}
            .bank {{ font-size: 10px; line-height: 1.45; }}
            .bank .title {{ font-weight: bold; margin-bottom: 6px; }}
            .bank .row {{ margin: 2px 0; }}
            .bank .lbl {{ font-weight: bold; }}
            .bank .account {{ font-weight: bold; font-size: 12px; }}
            .tot {{ width: 100%; border-collapse: collapse; }}
            .tot td {{ border: none; padding: 7px 0; font-size: 10px; font-weight: bold; }}
            .tot .op {{ text-align: center; width: 28px; }}
            .tot .val {{ text-align: right; }}
            .footer {{ width: 100%; margin-top: 8px; font-size: 8px; }}
            .footer td {{ border: none; }}
        </style>
        </head>
        <body>
            <div class="page">
            <table class="header">
                <tr>
                    <td style="width: 220px;">
                        <img class="logo" src="{logo_src}" alt="Berger-Seidle" width="128" height="30" />
                    </td>
                    <td class="company">
                        <div class="name">{QUOTE_COMPANY_NAME_1}<br>{QUOTE_COMPANY_NAME_2}</div>
                        <div class="giro">{QUOTE_COMPANY_GIRO_1}<br>{QUOTE_COMPANY_GIRO_2}</div>
                        <div class="contact">
                            <div><span class="lbl">Dirección:</span> {QUOTE_COMPANY_ADDRESS}</div>
                            <div><span class="lbl">Comuna:</span> {QUOTE_COMPANY_COMMUNE}</div>
                            <div><span class="lbl">Correo:</span> {QUOTE_COMPANY_EMAIL}</div>
                            <div><span class="lbl">Teléfono:</span> {QUOTE_COMPANY_PHONE}</div>
                        </div>
                    </td>
                    <td style="width: 190px;">
                        <div class="rutbox">
                            <div class="rut">R.U.T.: {QUOTE_COMPANY_RUT}</div>
                            <div class="title">PRESUPUESTO</div>
                            <div class="number">N.º {html.escape(str(number))}</div>
                            <div class="brand">{QUOTE_COMPANY_BRAND}</div>
                        </div>
                    </td>
                </tr>
            </table>

            <table class="receiver">
                <tr><th>Datos del Receptor</th></tr>
                <tr>
                    <td class="box">
                        <table class="split">
                            <tr>
                                <td>
                                    <table class="fields">
                                        <tr><td class="lbl">Señor(es)</td><td class="val">: {html.escape(client_name or "-")}</td></tr>
                                        <tr><td class="lbl">RUT</td><td class="val">: {html.escape(document_id or "-")}</td></tr>
                                        <tr><td class="lbl">Dirección</td><td class="val">: {html.escape(client_address or "-")}</td></tr>
                                        <tr><td class="lbl">Comuna</td><td class="val">: {html.escape(client_commune or "-")}</td></tr>
                                        <tr><td class="lbl">Giro</td><td class="val">: {html.escape(client_giro or "-")}</td></tr>
                                    </table>
                                </td>
                                <td>
                                    <table class="fields">
                                        <tr><td class="lbl">Fecha Venc.</td><td class="val">: {due_str}</td></tr>
                                        <tr><td class="lbl">Fecha emisión</td><td class="val">: {issued_str}</td></tr>
                                        <tr><td class="lbl">Ciudad</td><td class="val">: {QUOTE_COMPANY_ADDRESS}</td></tr>
                                        <tr><td class="lbl">Forma de Pago</td><td class="val">: Transferencia</td></tr>
                                        <tr><td class="lbl">Condiciones Vta.</td><td class="val">: {html.escape(sale_conditions or "No Aplica")}</td></tr>
                                    </table>
                                </td>
                            </tr>
                        </table>
                    </td>
                </tr>
            </table>

            <table class="items">
                <thead>
                    <tr>
                        <th style="width: 58px;">CANTIDAD</th>
                        <th>DESCRIPCIÓN</th>
                        <th style="width: 72px;">PRECIO UNIT.</th>
                        <th style="width: 62px;">DESCUENTO</th>
                        <th style="width: 58px;">RECARGO</th>
                        <th style="width: 72px;">TOTAL ITEM</th>
                    </tr>
                </thead>
                <tbody>
                    {rows_html}
                </tbody>
            </table>

            <table class="bottom">
                <tr>
                    <td class="terms">{self._quote_bank_details_html()}</td>
                    <td class="totals">
                        <table class="tot">
                            <tr><td>SUBTOTAL</td><td class="op">(=)</td><td class="val">{self._quote_money(neto)}</td></tr>
                            <tr><td>NETO</td><td class="op">(=)</td><td class="val">{self._quote_money(neto)}</td></tr>
                            <tr><td>IVA (19%)</td><td class="op">(+)</td><td class="val">{self._quote_money(iva)}</td></tr>
                            <tr><td>EXENTO</td><td class="op">(+)</td><td class="val">{self._quote_money(0)}</td></tr>
                            <tr><td>TOTAL</td><td class="op">(=)</td><td class="val">{self._quote_money(total_value)}</td></tr>
                        </table>
                    </td>
                </tr>
            </table>

            <table class="footer">
                <tr>
                    <td>Documento generado para Vitrificados Chile</td>
                    <td style="text-align:right;">Página 1 de 1</td>
                </tr>
            </table>
            </div>
        </body>
        </html>
        """

    def generate_budget_pdf_html(
        self,
        budget_id: int,
        document_label: str = "",
        contact_email: str = None,
        delivery_address: str = None,
        sale_conditions: str = None,
    ) -> str:
        """HTML del presupuesto con el formato oficial de Vitrificados Chile."""
        budget = self.db.query(BudgetModel).filter(BudgetModel.id == budget_id).first()
        if not budget:
            return ""

        customer = None
        if budget.customer_id and int(budget.customer_id) != -1:
            customer = (
                self.db.query(CustomerModel)
                .filter(CustomerModel.id == budget.customer_id)
                .first()
            )

        if contact_email and (not customer or not customer.social_reason or int(budget.customer_id or 0) == -1):
            client_name = contact_email
        elif customer and customer.social_reason:
            client_name = customer.social_reason
        else:
            client_name = "-"

        client_address = (
            (customer.address if customer and customer.address else None)
            or (delivery_address if delivery_address and str(delivery_address).strip() else None)
            or (customer.phone if customer and customer.phone else None)
            or "-"
        )

        products = (
            self.db.query(BudgetProductModel, ProductModel.product, UnitMeasureModel.unit_measure)
            .join(ProductModel, ProductModel.id == BudgetProductModel.product_id, isouter=True)
            .join(UnitMeasureModel, UnitMeasureModel.id == ProductModel.unit_measure_id, isouter=True)
            .filter(BudgetProductModel.budget_id == budget_id)
            .all()
        )

        lines = []
        for budget_product, product_name, unit_measure in products:
            qty = float(budget_product.quantity or 0)
            line_total = float(budget_product.total or 0)
            unit_price = (line_total / qty) if qty else 0
            lines.append({
                "quantity": self.format_number(qty) if qty else "0",
                "description": self._quote_product_description(product_name, unit_measure),
                "unit_price": unit_price,
                "line_total": line_total,
            })

        shipping = float(budget.shipping or 0)
        if shipping > 0:
            lines.append({
                "quantity": "1",
                "description": "Despacho",
                "unit_price": shipping,
                "line_total": shipping,
            })

        neto = float(budget.subtotal or 0) + shipping
        return self._render_official_quote_html(
            number=str(budget.id),
            client_name=str(client_name),
            document_id=(customer.identification_number if customer and customer.identification_number else "-"),
            client_address=str(client_address),
            client_commune=self._customer_commune_name(customer),
            client_giro=(customer.activity if customer and customer.activity else "-"),
            issued_at=budget.added_date,
            lines=lines,
            subtotal=neto,
            tax=budget.tax or 0,
            total=budget.total or 0,
            sale_conditions=(
                sale_conditions
                or ("A crédito" if int(getattr(budget, "is_credit", 0) or 0) == 1 else "No Aplica")
            ),
        )

    def budget_id_for_credit_sale(self, sale_id: int):
        """Devuelve el ID del presupuesto que originó el pedido a crédito, si existe."""
        sale = self.db.query(SaleModel).filter(SaleModel.id == sale_id).first()
        if not sale:
            return None

        linked = (
            self.db.query(WhatsAppMessageModel.budget_id)
            .filter(WhatsAppMessageModel.sale_id == sale_id)
            .filter(WhatsAppMessageModel.budget_id.isnot(None))
            .order_by(WhatsAppMessageModel.id.desc())
            .first()
        )
        if linked and linked.budget_id:
            return int(linked.budget_id)

        sale_products = (
            self.db.query(SaleProductModel.product_id, SaleProductModel.quantity)
            .filter(SaleProductModel.sale_id == sale_id)
            .all()
        )
        sale_signature = sorted(
            (int(product_id or 0), int(float(quantity or 0)))
            for product_id, quantity in sale_products
        )
        if not sale_signature:
            return None

        candidates = (
            self.db.query(BudgetModel)
            .filter(BudgetModel.customer_id == sale.customer_id)
            .filter(BudgetModel.status_id == 1)
            .filter(BudgetModel.total == int(sale.total or 0))
            .order_by(BudgetModel.updated_date.desc())
            .all()
        )
        sale_date = sale.added_date
        best_id = None
        best_delta = None
        for budget in candidates:
            budget_products = (
                self.db.query(BudgetProductModel.product_id, BudgetProductModel.quantity)
                .filter(BudgetProductModel.budget_id == budget.id)
                .all()
            )
            budget_signature = sorted(
                (int(product_id or 0), int(float(quantity or 0)))
                for product_id, quantity in budget_products
            )
            if budget_signature != sale_signature:
                continue
            budget_date = budget.updated_date or budget.added_date
            if sale_date and budget_date:
                delta = abs((sale_date - budget_date).total_seconds())
            else:
                delta = 0
            if best_delta is None or delta < best_delta:
                best_delta = delta
                best_id = int(budget.id)
        return best_id

    def generate_credit_sale_pdf_html(self, sale_id: int) -> str:
        """PDF de pedido a crédito con el formato oficial del presupuesto."""
        budget_id = self.budget_id_for_credit_sale(sale_id)
        if budget_id:
            budget_html = self.generate_budget_pdf_html(budget_id, sale_conditions="A crédito")
            if (budget_html or "").strip():
                return budget_html

        sale = self.db.query(SaleModel).filter(SaleModel.id == sale_id).first()
        if not sale:
            return ""

        customer = (
            self.db.query(CustomerModel)
            .filter(CustomerModel.id == sale.customer_id)
            .first()
        )
        client_address = (
            (customer.address if customer and customer.address else None)
            or (sale.delivery_address if sale.delivery_address and str(sale.delivery_address).strip() else None)
            or (customer.phone if customer and customer.phone else None)
            or "-"
        )

        products = (
            self.db.query(SaleProductModel, ProductModel.product, UnitMeasureModel.unit_measure)
            .join(ProductModel, ProductModel.id == SaleProductModel.product_id, isouter=True)
            .join(UnitMeasureModel, UnitMeasureModel.id == ProductModel.unit_measure_id, isouter=True)
            .filter(SaleProductModel.sale_id == sale_id)
            .all()
        )

        lines = []
        for sale_product, product_name, unit_measure in products:
            qty = float(sale_product.quantity or 0)
            unit_price = float(sale_product.price or 0)
            lines.append({
                "quantity": self.format_number(qty) if qty else "0",
                "description": self._quote_product_description(product_name, unit_measure),
                "unit_price": unit_price,
                "line_total": unit_price * qty,
            })

        shipping = float(sale.shipping_cost or 0)
        if shipping > 0:
            lines.append({
                "quantity": "1",
                "description": "Despacho",
                "unit_price": shipping,
                "line_total": shipping,
            })

        neto = float(sale.subtotal or 0) + shipping
        return self._render_official_quote_html(
            number=str(sale.id),
            client_name=(customer.social_reason if customer and customer.social_reason else "-"),
            document_id=(customer.identification_number if customer and customer.identification_number else "-"),
            client_address=str(client_address),
            client_commune=self._customer_commune_name(customer),
            client_giro=(customer.activity if customer and customer.activity else "-"),
            issued_at=sale.added_date,
            lines=lines,
            subtotal=neto,
            tax=sale.tax or 0,
            total=sale.total or 0,
            sale_conditions="A crédito",
        )

    def render_quote_email_html(
        self,
        *,
        customer_name: str,
        document_number,
        total,
        pdf_filename: str,
    ) -> str:
        """Correo HTML del presupuesto, con el PDF adjunto."""
        safe_name = html.escape((customer_name or "Cliente").strip() or "Cliente")
        safe_number = html.escape(str(document_number or ""))
        safe_file = html.escape(pdf_filename or "presupuesto.pdf")
        try:
            total_value = int(round(float(total or 0)))
        except (TypeError, ValueError):
            total_value = 0
        total_text = f"${total_value:,}".replace(",", ".")
        logo_url = "cid:quote-logo" if self.quote_logo_bytes() else "https://lacasadelvitrificado.com/logo-bergerseidle.png"
        company_name = html.escape(f"{QUOTE_COMPANY_NAME_1} {QUOTE_COMPANY_NAME_2}")
        company_email = html.escape(QUOTE_COMPANY_EMAIL)
        company_phone = html.escape(QUOTE_COMPANY_PHONE)
        company_rut = html.escape(QUOTE_COMPANY_RUT)
        company_city = html.escape(QUOTE_COMPANY_ADDRESS)
        return f"""
        <html>
        <head>
          <meta charset="utf-8">
          <meta name="viewport" content="width=device-width, initial-scale=1">
          <title>Presupuesto N.º {safe_number}</title>
        </head>
        <body style="margin:0;padding:0;background:#eef1f4;font-family:Georgia,'Times New Roman',serif;color:#1c2430;">
          <div style="display:none;max-height:0;overflow:hidden;opacity:0;">
            Presupuesto N.º {safe_number} · Total {total_text} · Documento PDF adjunto
          </div>
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#eef1f4;padding:32px 12px;">
            <tr>
              <td align="center">
                <table role="presentation" width="640" cellpadding="0" cellspacing="0" style="max-width:640px;width:100%;background:#ffffff;border:1px solid #d5dbe3;">
                  <tr>
                    <td style="height:6px;background:#0b3a5b;font-size:0;line-height:0;">&nbsp;</td>
                  </tr>
                  <tr>
                    <td style="padding:28px 36px 20px;border-bottom:1px solid #e4e8ee;">
                      <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
                        <tr>
                          <td valign="middle" style="width:58%;">
                            <img src="{logo_url}" alt="Berger-Seidle" width="196" style="display:block;width:196px;max-width:100%;height:auto;" />
                          </td>
                          <td valign="middle" align="right" style="font-family:Arial,Helvetica,sans-serif;font-size:11px;line-height:1.55;color:#5c6773;letter-spacing:0.2px;">
                            {company_name}<br/>
                            R.U.T. {company_rut}<br/>
                            {company_city}
                          </td>
                        </tr>
                      </table>
                    </td>
                  </tr>
                  <tr>
                    <td style="padding:28px 36px 8px;font-family:Arial,Helvetica,sans-serif;">
                      <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
                        <tr>
                          <td style="font-size:11px;letter-spacing:1.6px;text-transform:uppercase;color:#0b3a5b;font-weight:bold;">Documento comercial</td>
                          <td align="right" style="font-size:12px;color:#5c6773;">N.º {safe_number}</td>
                        </tr>
                      </table>
                      <h1 style="margin:14px 0 0;font-family:Georgia,'Times New Roman',serif;font-size:26px;line-height:1.25;font-weight:normal;color:#12263a;">
                        Presupuesto de trabajos y productos
                      </h1>
                    </td>
                  </tr>
                  <tr>
                    <td style="padding:22px 36px 8px;font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:1.7;color:#2c3642;">
                      <p style="margin:0 0 14px;">Estimado/a {safe_name}:</p>
                      <p style="margin:0 0 14px;">
                        Adjuntamos el presupuesto solicitado. El archivo PDF contiene el detalle de los trabajos, productos, valores e IVA correspondientes.
                      </p>
                    </td>
                  </tr>
                  <tr>
                    <td style="padding:8px 36px 10px;">
                      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-top:1px solid #d5dbe3;border-bottom:1px solid #d5dbe3;font-family:Arial,Helvetica,sans-serif;">
                        <tr>
                          <td style="padding:13px 0;font-size:13px;color:#5c6773;border-bottom:1px solid #edf0f4;">Número de presupuesto</td>
                          <td align="right" style="padding:13px 0;font-size:13px;color:#12263a;font-weight:bold;border-bottom:1px solid #edf0f4;">{safe_number}</td>
                        </tr>
                        <tr>
                          <td style="padding:13px 0;font-size:13px;color:#5c6773;border-bottom:1px solid #edf0f4;">Documento adjunto</td>
                          <td align="right" style="padding:13px 0;font-size:13px;color:#12263a;font-weight:bold;border-bottom:1px solid #edf0f4;">{safe_file}</td>
                        </tr>
                        <tr>
                          <td style="padding:14px 0;font-size:13px;color:#5c6773;">Total</td>
                          <td align="right" style="padding:14px 0;font-size:18px;color:#0b3a5b;font-weight:bold;">{total_text}</td>
                        </tr>
                      </table>
                    </td>
                  </tr>
                  <tr>
                    <td style="padding:18px 36px 28px;font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.7;color:#2c3642;">
                      <p style="margin:0 0 16px;">
                        Si desea confirmar el trabajo o requiere alguna aclaración, puede responder este correo o contactarnos al {company_phone}.
                      </p>
                      <p style="margin:0;">Atentamente,</p>
                      <p style="margin:4px 0 0;font-weight:bold;color:#0b3a5b;">Vitrificados Chile</p>
                      <p style="margin:2px 0 0;font-size:13px;color:#5c6773;">Berger-Seidle · La Casa del Vitrificado</p>
                    </td>
                  </tr>
                  <tr>
                    <td style="background:#0b3a5b;padding:16px 36px;font-family:Arial,Helvetica,sans-serif;font-size:11px;line-height:1.6;color:#d7e2ea;">
                      {company_email} &nbsp;·&nbsp; {company_phone} &nbsp;·&nbsp; lacasadelvitrificado.com
                    </td>
                  </tr>
                </table>
              </td>
            </tr>
          </table>
        </body>
        </html>
        """

    def render_dte_email_html(
        self,
        *,
        customer_name: str,
        document_label: str,
        folio,
        total,
        pdf_filename: str,
    ) -> str:
        """Correo HTML de boleta o factura, con el PDF adjunto."""
        safe_name = html.escape((customer_name or "Cliente").strip() or "Cliente")
        safe_label = html.escape((document_label or "Documento").strip() or "Documento")
        safe_folio = html.escape(str(folio or ""))
        safe_file = html.escape(pdf_filename or "documento.pdf")
        try:
            total_value = int(round(float(total or 0)))
        except (TypeError, ValueError):
            total_value = 0
        total_text = f"${total_value:,}".replace(",", ".")
        logo_url = "cid:quote-logo" if self.quote_logo_bytes() else "https://lacasadelvitrificado.com/logo-bergerseidle.png"
        company_name = html.escape(f"{QUOTE_COMPANY_NAME_1} {QUOTE_COMPANY_NAME_2}")
        company_email = html.escape(QUOTE_COMPANY_EMAIL)
        company_phone = html.escape(QUOTE_COMPANY_PHONE)
        company_rut = html.escape(QUOTE_COMPANY_RUT)
        company_city = html.escape(QUOTE_COMPANY_ADDRESS)
        return f"""
        <html>
        <head>
          <meta charset="utf-8">
          <meta name="viewport" content="width=device-width, initial-scale=1">
          <title>{safe_label} N.º {safe_folio}</title>
        </head>
        <body style="margin:0;padding:0;background:#eef1f4;font-family:Georgia,'Times New Roman',serif;color:#1c2430;">
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#eef1f4;padding:32px 12px;">
            <tr>
              <td align="center">
                <table role="presentation" width="640" cellpadding="0" cellspacing="0" style="max-width:640px;width:100%;background:#ffffff;border:1px solid #d5dbe3;">
                  <tr>
                    <td style="height:6px;background:#0b3a5b;font-size:0;line-height:0;">&nbsp;</td>
                  </tr>
                  <tr>
                    <td style="padding:28px 36px 20px;border-bottom:1px solid #e4e8ee;">
                      <img src="{logo_url}" alt="Berger-Seidle" width="196" style="display:block;width:196px;max-width:100%;height:auto;" />
                      <div style="margin-top:12px;font-family:Arial,Helvetica,sans-serif;font-size:11px;line-height:1.55;color:#5c6773;">
                        {company_name}<br/>R.U.T. {company_rut}<br/>{company_city}
                      </div>
                    </td>
                  </tr>
                  <tr>
                    <td style="padding:28px 36px 8px;font-family:Arial,Helvetica,sans-serif;">
                      <div style="font-size:11px;letter-spacing:1.6px;text-transform:uppercase;color:#0b3a5b;font-weight:bold;">Documento tributario</div>
                      <h1 style="margin:14px 0 0;font-family:Georgia,'Times New Roman',serif;font-size:26px;line-height:1.25;font-weight:normal;color:#12263a;">
                        {safe_label} N.º {safe_folio}
                      </h1>
                    </td>
                  </tr>
                  <tr>
                    <td style="padding:22px 36px 8px;font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:1.7;color:#2c3642;">
                      <p style="margin:0 0 14px;">Estimado/a {safe_name}:</p>
                      <p style="margin:0 0 14px;">
                        Adjuntamos su {safe_label.lower()} electrónica. El archivo PDF corresponde al documento emitido por un total de {total_text}.
                      </p>
                      <p style="margin:0;">Archivo adjunto: {safe_file}</p>
                    </td>
                  </tr>
                  <tr>
                    <td style="padding:18px 36px 28px;font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.7;color:#2c3642;">
                      <p style="margin:0 0 16px;">Si necesita alguna aclaración, puede responder este correo o contactarnos al {company_phone}.</p>
                      <p style="margin:0;">Atentamente,</p>
                      <p style="margin:4px 0 0;font-weight:bold;color:#0b3a5b;">Vitrificados Chile</p>
                      <p style="margin:2px 0 0;font-size:13px;color:#5c6773;">Berger-Seidle · La Casa del Vitrificado</p>
                    </td>
                  </tr>
                  <tr>
                    <td style="background:#0b3a5b;padding:16px 36px;font-family:Arial,Helvetica,sans-serif;font-size:11px;line-height:1.6;color:#d7e2ea;">
                      {company_email} &nbsp;·&nbsp; {company_phone} &nbsp;·&nbsp; lacasadelvitrificado.com
                    </td>
                  </tr>
                </table>
              </td>
            </tr>
          </table>
        </body>
        </html>
        """

    def html_to_pdf_bytes(self, html: str, quote_layout: bool = False) -> bytes:
        path_wkhtmltopdf = '/usr/bin/wkhtmltopdf'
        
        config = pdfkit.configuration(
            wkhtmltopdf=path_wkhtmltopdf
        )

        options = dict(QUOTE_PDF_OPTIONS) if quote_layout else {
            'enable-local-file-access': ''
        }

        pdf_bytes = pdfkit.from_string(html, False, configuration=config, options=options)
        return pdf_bytes


    def spanish_generate_email_content_html(self, data: ShoppingCreateInput) -> str:
        logo_url = "https://api.lacasadelvitrificado.com/public/assets/logo.png"
        vitrificado_logo_url = "https://api.lacasadelvitrificado.com/public/assets/vitrificado-logo.png"
        supplier_data = self.db.query(SupplierModel).filter(SupplierModel.id == data.supplier_id).first()

        html = f"""
        <html>
        <head>
        <meta charset="utf-8">
        <style>@page {{ margin: 2cm 1.5cm; size: A4 portrait; }}
            body {{ font-family: Arial, sans-serif; font-size: 14px; line-height: 1.4; margin: 0; padding: 0; }}
            table {{ border-collapse: collapse; width: 100%; margin-top: 20px; page-break-inside: auto; }}
            th, td {{ border: 1px solid #ddd; padding: 8px; text-align: left; word-wrap: break-word; max-width: 150px; }}
            th {{ background-color: #f2f2f2; }} tr {{ page-break-inside: avoid; page-break-after: auto; }}
            .logo {{ width: 200px; }}
            .vitrificado_logo {{ width: 120px; }}
            .header {{
                display: flex;
                justify-content: space-between;
                align-items: center;
                margin-bottom: 20px;
            }}
            .title {{ text-align: center; margin-top: 20px; margin-bottom: 30px; }}
        </style>
        </head>
        <body>
        <div class="header">
            <img src="{vitrificado_logo_url}" class="vitrificado_logo float-left" />
        </div>

        <div style="text-align: justify; font-size: 12px;">
            Estimados,

            Junto con saludarles cordialmente, les informamos que adjunto a este correo encontrarán un nuevo pedido generado desde nuestra plataforma de gestión interna.

            El archivo PDF incluye el detalle completo de los productos requeridos. Agradecemos su confirmación de recepción y quedamos atentos a cualquier comentario o requerimiento adicional.
            <br><br>
            Saludos cordiales,
            <br>
            <h4>Equipo de VitrificadosChile</h4>
        </div>

        </body>
        </html>
        """

        return html
    
    def english_generate_email_content_html(self, data: ShoppingCreateInput) -> str:
        logo_url = "https://api.lacasadelvitrificado.com/public/assets/logo.png"
        vitrificado_logo_url = "https://api.lacasadelvitrificado.com/public/assets/vitrificado-logo.png"
        supplier_data = self.db.query(SupplierModel).filter(SupplierModel.id == data.supplier_id).first()

        html = f"""
        <html>
        <head>
        <meta charset="utf-8">
        <style>@page {{ margin: 2cm 1.5cm; size: A4 portrait; }}
            body {{ font-family: Arial, sans-serif; font-size: 14px; line-height: 1.4; margin: 0; padding: 0; }}
            table {{ border-collapse: collapse; width: 100%; margin-top: 20px; page-break-inside: auto; }}
            th, td {{ border: 1px solid #ddd; padding: 8px; text-align: left; word-wrap: break-word; max-width: 150px; }}
            th {{ background-color: #f2f2f2; }} tr {{ page-break-inside: avoid; page-break-after: auto; }}
            .logo {{ width: 200px; }}
            .vitrificado_logo {{ width: 120px; }}
            .header {{
                display: flex;
                justify-content: space-between;
                align-items: center;
                margin-bottom: 20px;
            }}
            .title {{ text-align: center; margin-top: 20px; margin-bottom: 30px; }}
        </style>
        </head>
        <body>
        <div class="header">
            <img src="{vitrificado_logo_url}" class="vitrificado_logo float-left" />
        </div>

        <div style="text-align: justify; font-size: 12px;">
            Dear Berger-Seidle team,

            We warmly greet you and inform you that attached to this email you will find a new order generated from our internal management platform.

            The PDF file includes the complete details of the requested products. We appreciate your confirmation of receipt and remain attentive to any comments or additional requirements.
            <br><br>
            Best regards,
            <br>
            <h4>The VitrificadosChile Team</h4>
        </div>

        </body>
        </html>
        """

        return html



