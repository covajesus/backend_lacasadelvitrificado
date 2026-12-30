"""Ejecuta todas las migraciones del proyecto en orden (idempotente)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

MIGRATIONS = [
    'run_add_maximum_profit_discount.py',
    'run_add_promotion_discount_mode.py',
    'run_add_promotion_audience.py',
    'run_add_sales_coupon_code.py',
    'run_add_advertising_campaigns.py',
    'run_add_advertising_promotion_id.py',
    'run_add_budgets_is_credit.py',
    'run_add_currencies.py',
]


def main() -> None:
    root = Path(__file__).resolve().parent
    for name in MIGRATIONS:
        script = root / name
        print(f'--- {name} ---')
        result = subprocess.run([sys.executable, str(script)], check=False)
        if result.returncode != 0:
            raise SystemExit(result.returncode)
    print('Todas las migraciones completadas.')


if __name__ == '__main__':
    main()
