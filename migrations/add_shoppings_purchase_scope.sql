-- Tipo de compra: 1 internacional, 2 nacional
ALTER TABLE shoppings
  ADD COLUMN IF NOT EXISTS shopping_type_id INT NOT NULL DEFAULT 1 AFTER status_id;
