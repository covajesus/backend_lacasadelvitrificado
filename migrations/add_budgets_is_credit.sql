-- Presupuesto marcado A crédito: al aceptar, el pedido descuenta inventario y queda en status 6.
ALTER TABLE budgets
  ADD COLUMN is_credit TINYINT(1) NOT NULL DEFAULT 0
  COMMENT '1 = al aceptar el presupuesto el pedido pasa a A crédito'
  AFTER status_id;
