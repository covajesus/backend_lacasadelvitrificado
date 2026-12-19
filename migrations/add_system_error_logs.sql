-- Tabla de errores de frontend y backend. Idempotente: no borra registros existentes.
CREATE TABLE IF NOT EXISTS system_error_logs (
  id INT NOT NULL AUTO_INCREMENT,
  level VARCHAR(20) NOT NULL DEFAULT 'error',
  source VARCHAR(100) NULL,
  method VARCHAR(10) NULL,
  path VARCHAR(500) NULL,
  status_code INT NULL,
  user_id INT NULL,
  shopping_id INT NULL,
  product_id INT NULL,
  message TEXT NOT NULL,
  detail TEXT NULL,
  request_body TEXT NULL,
  traceback TEXT NULL,
  client_ip VARCHAR(64) NULL,
  added_date DATETIME NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_system_error_logs_added_date (added_date),
  KEY ix_system_error_logs_source (source),
  KEY ix_system_error_logs_path (path)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
