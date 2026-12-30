import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.backend.classes.shopping_class import ShoppingClass
from app.backend.classes.template_class import TemplateClass
from app.backend.db.database import SessionLocal
from app.backend.db.models import ShoppingModel


def flags(html: str) -> dict:
    return {
        "berger": "Berger" in html,
        "berger_logo_file": "/assets/logo.png" in html,
        "purchase_order_en": "Purchase Order" in html,
        "dear_berger": "Dear Berger" in html,
        "orden": "Orden de Compra" in html,
        "estimados": "Estimados" in html,
        "euro": "€" in html,
        "clp": "$" in html,
    }


def main() -> None:
    db = SessionLocal()
    try:
        shoppings = db.query(ShoppingModel).order_by(ShoppingModel.id.desc()).all()
        template = TemplateClass(db)
        shopping_class = ShoppingClass(db)
        for shopping in shoppings:
            data = shopping_class.get_shopping_data(shopping.id)
            docs = {
                "own": template.generate_shopping_html_for_own_company(data, shopping.id),
                "supplier": template.generate_shopping_html_for_supplier(data, shopping.id),
                "customs": template.generate_shopping_html_for_customs_company(data, shopping.id),
                "email": template.spanish_generate_email_content_html(data),
            }
            print(
                f"shopping={shopping.id} type={getattr(shopping, 'shopping_type_id', None)} "
                f"currency_id={getattr(shopping, 'currency_id', None)}"
            )
            for name, html in docs.items():
                print(f"  {name}: {flags(html)}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
