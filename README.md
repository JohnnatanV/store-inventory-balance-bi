# Store Inventory Balance — End-to-End Retail BI Analytics

[![Ver Dashboard Interactivo en Vivo](https://img.shields.io/badge/Streamlit-Ver%20Dashboard%20en%20Vivo-FF4B4B?style=for-the-badge&logo=streamlit&logoColor=white)](https://store-inventory-balance-bi.streamlit.app/)

> **Demo interactiva en vivo (sin instalación):** [https://store-inventory-balance-bi.streamlit.app/](https://store-inventory-balance-bi.streamlit.app/)

Análisis integral de balance de inventario para una cadena retail de **5 tiendas (Urbanas y Suburbanas)** y **110 SKUs** durante **13 semanas (91 días: julio–octubre 2026)**.

El proyecto abarca el ciclo completo de **Business Intelligence & Analytics Engineering**: auditoría de datos sucios, limpieza reproducible basada en reglas de negocio, modelado dimensional en **PostgreSQL (Star Schema)**, **Dashboard Ejecutivo en Metabase** y **App Interactiva pública en Streamlit + DuckDB + Plotly**.

---

## Arquitectura del Proyecto

```text
CSV Crudo (50,850 filas)
   │
   ▼  Polars / DuckDB (notebooks/01_eda_data_quality.ipynb + src/clean_data.py)
Capa Silver: inventory_clean.parquet (50,050 filas validadas)
   │
   ▼  Python + SQLAlchemy / psycopg (src/load_postgres.py)
PostgreSQL Staging: inventory_bi.stg_inventory_daily
   │
   ▼  SQL Modelado Dimensional (sql/01_star_schema.sql + sql/02_kpi_views.sql)
Capa Gold: Star Schema (dim_date, dim_store, dim_product, fact_inventory_daily) + Vistas KPI
   │
   ▼  BI & Visualización (Docker)
Metabase: Executive KPI Dashboard (filtros interactivos por tienda, tipo y categoría)
```

**Stack Open Source:** Python (`uv`, `Polars`, `DuckDB`, `Plotly`, `Streamlit`, `SQLAlchemy`, `psycopg`), PostgreSQL 18, DBeaver, Docker Compose y Metabase.

---

## Dashboard Ejecutivo (Metabase)

![Dashboard Ejecutivo — Parte 1](docs/dashboard_overview_p1.png)

![Dashboard Ejecutivo — Parte 2](docs/dashboard_overview_p2.png)

> Reporte completo exportado en PDF: [Executive Overview (PDF)](docs/dashboard_executive_overview.pdf)

---

## Hallazgos Clave de Negocio (91 días)

| KPI Global | Valor |
| :--- | ---: |
| **Ingresos Totales (Revenue)** | **$2,222,210.19** |
| **Utilidad Bruta (Gross Profit / Margen)** | **$958,242.13 (43.12%)** |
| **Ingresos Perdidos por Quiebre (Lost Revenue)** | **$525,574.37** (73,745 unidades) |
| **Costo de Merma por Vencimiento (Expired Cost)** | **$5,633.93** (1,013 unidades) |

### 1. Desequilibrio estructural: Tiendas Urbanas vs. Suburbanas
* **Tiendas Urbanas (`Downtown Metro`, `Midtown Plaza`, `Tech Park Hub`):** generan el **78.2%** de los ingresos (`$1.74M`) y rotan **2x más rápido** (`16.1x–18.3x`), pero sufren tasas de stockout del **8.4%–8.7%**, concentrando el **98.6% de todos los ingresos perdidos (`$518,110`)**.
* **Tiendas Suburbanas (`Westside Suburb`, `Oakridge Retail Park`):** mantienen casi el **mismo capital diario inmovilizado** (`~$18.1k–$18.8k`) que las Urbanas pese a rotar a menos de la mitad (`7.25x–8.43x`), acumulando el **74.6% del costo por vencimiento (`$4,201` / 961 unidades)**.

### 2. Categorías críticas
* **Top 3 en ventas perdidas (83.8% del total):** `Beverages` (`$187.8k`), `Fresh Produce` (`$138.7k`) y `Dairy & Eggs` (`$114.2k`).
* **Doble impacto en perecederos:** `Fresh Produce` y `Dairy & Eggs` concentran simultáneamente el **91.9% de las unidades vencidas (931 de 1,013)** y **$252.9k en ventas perdidas** por mala distribución entre tiendas.

### 3. Capital atrapado en *Slow Movers* (foto de cierre)
* Solo **54 referencias** clasificadas como `Slow Mover / Overstock` (<10% del surtido total de 550 combinaciones tienda-SKU) retienen **`$36,331.50` — el 53.6% de todo el capital en inventario (`$67,752.52`)**.
* Al mismo tiempo, **157** referencias están en `Critical Stockout` (`stock = 0`) y **280** en `Reorder Now`.

---

## Recomendaciones Accionables
1. **Recalibrar `reorder_point` por tipo de tienda:** incrementar stock de seguridad en tiendas **Urbanas** (priorizando `Beverages`, `Fresh Produce` y `Dairy & Eggs`) para recuperar parte de los `$518k` en ventas perdidas.
2. **Reducir lotes de reposición en tiendas Suburbanas:** ajustar frecuencias de compra en perecederos para cortar los `$4.2k` de merma por vencimiento.
3. **Plan de liquidación para los 54 *Slow Movers*:** campañas de descuento o transferencias internas para liberar **`$36.3k`** de capital de trabajo y reinvertirlo en SKUs de alta rotación con quiebre frecuente.

---

## Auditoría de Calidad de Datos y Decisiones de Ingeniería

En [notebooks/01_eda_data_quality.ipynb](notebooks/01_eda_data_quality.ipynb) se detectaron y corrigieron en [src/clean_data.py](src/clean_data.py):

* **Duplicados:** eliminados **800 registros duplicados** (679 exactos + 121 ocultos tras formatos mixtos), conservando la fila más completa por clave primaria `(date, store_id, sku_id)` → panel 100% completo de `50,050` filas (`5 × 110 × 91`).
* **IDs y dimensiones inconsistentes:** normalización de `store_id` (20→5), `sku_id` (432→110), `store_name`, `store_type`, `category` (28→6) y booleanos (`0/1`, `Y/N`, `Yes/No`, `TRUE/FALSE`).
* **Fechas y monedas mixtas:** parseo unificado de 4 formatos de fecha (`0` fallos) y limpieza de prefijos `$`, `USD` y separadores de miles (`,`).
* **Reconstrucción matemática de anomalías:** en lugar de reemplazar por `0` los valores nulos/negativos en `units_sold`, `closing_stock`, `units_received` y `expired_units`, se despejaron usando la ecuación de balance de inventario (`closing = opening + received - sold - expired`), preservando de forma transparente las 65 filas (0.13%) con merma/ajuste real en `balance_discrepancy_units`.
* **Diseño dimensional riguroso:** al detectar variaciones históricas de `unit_cost` (38 SKUs) y `unit_price` (44 SKUs), ambas medidas se ubicaron en `fact_inventory_daily` para garantizar precisión financiera y evitar violaciones de unicidad en `dim_product`.

### Modelo Estrella (PostgreSQL — `inventory_bi`)

![Diagrama ER Modelo Estrella](docs/star_schema_erd.png)

---

## Cómo Reproducir Localmente

```bash
# 1. Instalar dependencias con uv
uv sync

# 2. Ejecutar limpieza y validaciones de calidad (Bronze -> Silver)
uv run python src/clean_data.py

# 3. Cargar capa Staging en PostgreSQL (requiere base bi_db activa)
uv run python src/load_postgres.py

# 4. Crear Modelo Estrella y vistas KPI (Silver -> Gold)
psql -U johnnatan -d bi_db -h localhost -f sql/01_star_schema.sql
psql -U johnnatan -d bi_db -h localhost -f sql/02_kpi_views.sql

# 5. Ejecutar el dashboard interactivo localmente (opcional)
uv run streamlit run app.py
```
