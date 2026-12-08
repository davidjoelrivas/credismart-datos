-- Base analítica de CrediSmart: modelo dimensional de tipo constelación.
-- Es independiente de la base operativa. Se recrea completa en cada corrida (carga idempotente en una transacción).

CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS dwh;

-- ---------- Staging: copia fiel de los CSV de origen, todo como texto ----------
DROP TABLE IF EXISTS staging.clientes_raw, staging.prestamos_raw, staging.cuotas_raw, staging.pagos_raw;
CREATE TABLE staging.clientes_raw (id_cliente text, perfil_laboral text, ciclo_ingreso text, rango_ingreso text, zona text, fecha_registro text);
CREATE TABLE staging.prestamos_raw (id_prestamo text, codigo text, id_cliente text, fecha_desembolso text, monto_capital text,
  tasa_mensual_pct text, frecuencia_pago text, num_cuotas text, metodo_interes text, tiene_fiador text, estado text, fecha_cierre text);
CREATE TABLE staging.cuotas_raw (id_prestamo text, numero_cuota text, fecha_vencimiento text, capital text, interes text);
CREATE TABLE staging.pagos_raw (id_pago text, id_prestamo text, fecha_pago text, monto text, metodo text, id_pago_revertido text);

-- ---------- Modelo dimensional ----------
DROP TABLE IF EXISTS dwh.risk_scores, dwh.features_cuota, dwh.fact_pago, dwh.fact_cuota, dwh.dim_prestamo, dwh.dim_cliente,
  dwh.dim_fecha, dwh.rechazos, dwh.calidad CASCADE;

CREATE TABLE dwh.dim_fecha (
  id_fecha        integer PRIMARY KEY,          -- AAAAMMDD
  fecha           date    NOT NULL UNIQUE,
  anio            integer NOT NULL,
  mes             integer NOT NULL,
  dia             integer NOT NULL,
  dia_semana      integer NOT NULL CHECK (dia_semana BETWEEN 1 AND 7),
  quincena        integer NOT NULL CHECK (quincena IN (1, 2)),
  semana_del_mes  integer NOT NULL CHECK (semana_del_mes BETWEEN 1 AND 5),
  es_fin_de_mes   boolean NOT NULL
);

CREATE TABLE dwh.dim_cliente (
  id_cliente      integer PRIMARY KEY,
  perfil_laboral  text    NOT NULL,
  ciclo_ingreso   text    NOT NULL,
  rango_ingreso   text    NOT NULL,
  zona            text    NOT NULL,
  fecha_alta      date    NOT NULL
);

CREATE TABLE dwh.dim_prestamo (
  id_prestamo             integer PRIMARY KEY,
  codigo                  text    NOT NULL,
  id_cliente              integer NOT NULL REFERENCES dwh.dim_cliente (id_cliente),
  fecha_desembolso        date    NOT NULL,
  monto_capital           numeric(12,2) NOT NULL CHECK (monto_capital > 0),
  tasa_mensual_pct        numeric(5,2)  NOT NULL,
  frecuencia_pago         text    NOT NULL CHECK (frecuencia_pago IN ('WEEKLY','BIWEEKLY','MONTHLY')),
  num_cuotas              integer NOT NULL,
  metodo_interes          text    NOT NULL,
  total_a_pagar           numeric(12,2) NOT NULL,
  tiene_fiador            boolean NOT NULL,
  numero_prestamo_cliente integer NOT NULL,
  estado                  text    NOT NULL CHECK (estado IN ('ACTIVE','PAID_OFF','WRITTEN_OFF','CANCELLED')),
  fecha_cierre            date    NULL,
  es_atipico              boolean NOT NULL
);

CREATE TABLE dwh.fact_cuota (
  id_cuota              integer PRIMARY KEY,
  id_prestamo           integer NOT NULL REFERENCES dwh.dim_prestamo (id_prestamo),
  id_cliente            integer NOT NULL REFERENCES dwh.dim_cliente (id_cliente),
  numero_cuota          integer NOT NULL,
  id_fecha_vencimiento  integer NOT NULL REFERENCES dwh.dim_fecha (id_fecha),
  monto_cuota           numeric(12,2) NOT NULL,
  fecha_pago_completo   date    NULL,
  dias_atraso           integer NULL,
  atraso_7d             boolean NULL,
  UNIQUE (id_prestamo, numero_cuota)
);

CREATE TABLE dwh.fact_pago (
  id_pago        integer PRIMARY KEY,
  id_prestamo    integer NOT NULL REFERENCES dwh.dim_prestamo (id_prestamo),
  id_cuota       integer NULL REFERENCES dwh.fact_cuota (id_cuota),
  id_fecha_pago  integer NOT NULL REFERENCES dwh.dim_fecha (id_fecha),
  monto_pagado   numeric(12,2) NOT NULL,
  medio_pago     text    NOT NULL CHECK (medio_pago IN ('CASH','TRANSFER','DEPOSIT')),
  estado_pago    text    NOT NULL CHECK (estado_pago IN ('REGISTRADO','REVERSADO','REVERSO'))
);

-- Nada se elimina en silencio: todo lo descartado queda aquí con su motivo.
CREATE TABLE dwh.rechazos (
  tabla   text NOT NULL,
  llave   text NOT NULL,
  motivo  text NOT NULL,
  detalle text NULL
);

CREATE TABLE dwh.calidad (
  medida  text    NOT NULL,
  tabla   text    NOT NULL,
  valor   numeric NOT NULL,
  detalle text    NULL
);

CREATE TABLE dwh.features_cuota (
  id_cuota                    integer PRIMARY KEY REFERENCES dwh.fact_cuota (id_cuota),
  fecha_corte                 date    NOT NULL,
  periodo                     text    NOT NULL CHECK (periodo IN ('ENTRENAMIENTO','PRUEBA','EN_OBSERVACION','POR_VENCER')),
  atraso_7d                   boolean NULL,
  datos                       jsonb   NOT NULL
);

-- Puntajes publicados para la agenda de cobranza (lo que consume CrediSmart y el tablero).
CREATE TABLE dwh.risk_scores (
  id_cuota        integer NOT NULL REFERENCES dwh.fact_cuota (id_cuota),
  fecha_puntaje   date    NOT NULL,
  probabilidad    numeric(6,4) NOT NULL CHECK (probabilidad BETWEEN 0 AND 1),
  nivel           text    NOT NULL CHECK (nivel IN ('ALTO','MEDIO','BAJO')),
  razones         jsonb   NOT NULL,
  version_modelo  text    NOT NULL,
  PRIMARY KEY (id_cuota, fecha_puntaje, version_modelo)
);

CREATE INDEX ix_fact_cuota_venc ON dwh.fact_cuota (id_fecha_vencimiento);
CREATE INDEX ix_fact_cuota_cliente ON dwh.fact_cuota (id_cliente);
CREATE INDEX ix_fact_pago_prestamo ON dwh.fact_pago (id_prestamo, id_fecha_pago);
