-- ============================================================                                               
-- 01_star_schema.sql                                                                                         
-- Modelo Estrella (Capa Gold) en esquema inventory_bi                                                        
-- ============================================================                                               
                                                                                                              
DROP VIEW IF EXISTS inventory_bi.vw_sku_risk_snapshot;                                                        
DROP VIEW IF EXISTS inventory_bi.vw_store_kpi_summary;                                                        
DROP VIEW IF EXISTS inventory_bi.vw_executive_daily;                                                          
                                                                                                              
DROP TABLE IF EXISTS inventory_bi.fact_inventory_daily;                                                       
DROP TABLE IF EXISTS inventory_bi.dim_product;                                                                
DROP TABLE IF EXISTS inventory_bi.dim_store;                                                                  
DROP TABLE IF EXISTS inventory_bi.dim_date;                                                                   
                                                                                                              
-- 1. Dimensión Fecha                                                                                         
CREATE TABLE inventory_bi.dim_date (                                                                          
    date_id      DATE PRIMARY KEY,                                                                            
    week_number  INT NOT NULL,                                                                                
    day_of_week  VARCHAR(15) NOT NULL,                                                                        
    is_weekend   BOOLEAN NOT NULL,                                                                            
    year_num     INT NOT NULL,                                                                                
    month_num    INT NOT NULL,                                                                                
    month_name   VARCHAR(15) NOT NULL,                                                                        
    year_month   CHAR(7) NOT NULL                                                                             
);                                                                                                            
                                                                                                              
INSERT INTO inventory_bi.dim_date                                                                             
SELECT DISTINCT                                                                                               
    CAST(date AS DATE)                          AS date_id,                                                   
    week_number,                                                                                              
    day_of_week,                                                                                              
    is_weekend,                                                                                               
    EXTRACT(YEAR FROM CAST(date AS DATE))::INT  AS year_num,                                                  
    EXTRACT(MONTH FROM CAST(date AS DATE))::INT AS month_num,                                                 
    TRIM(TO_CHAR(CAST(date AS DATE), 'Month'))  AS month_name,                                                
    TO_CHAR(CAST(date AS DATE), 'YYYY-MM')      AS year_month                                                 
FROM inventory_bi.stg_inventory_daily                                                                         
ORDER BY date_id;                                                                                             
                                                                                                              
-- 2. Dimensión Tienda                                                                                        
CREATE TABLE inventory_bi.dim_store (                                                                         
    store_id    VARCHAR(10) PRIMARY KEY,                                                                      
    store_name  VARCHAR(100) NOT NULL,                                                                        
    store_type  VARCHAR(30) NOT NULL                                                                          
);                                                                                                            
                                                                                                              
INSERT INTO inventory_bi.dim_store                                                                            
SELECT DISTINCT                                                                                               
    store_id,                                                                                                 
    store_name,                                                                                               
    store_type                                                                                                
FROM inventory_bi.stg_inventory_daily                                                                         
ORDER BY store_id;                                                                                            
                                                                                                              
-- 3. Dimensión Producto (atributos estáticos por SKU)                                                        
CREATE TABLE inventory_bi.dim_product (                                                                       
    sku_id         VARCHAR(10) PRIMARY KEY,                                                                   
    product_name   VARCHAR(150) NOT NULL,                                                                     
    category       VARCHAR(60) NOT NULL,                                                                      
    supplier_name  VARCHAR(100) NOT NULL                                                                      
);                                                                                                            
                                                                                                              
INSERT INTO inventory_bi.dim_product                                                                          
SELECT DISTINCT                                                                                               
    sku_id,                                                                                                   
    product_name,                                                                                             
    category,                                                                                                 
    supplier_name                                                                                             
FROM inventory_bi.stg_inventory_daily                                                                         
ORDER BY sku_id;                                                                                              
                                                                                                              
-- 4. Tabla de Hechos Diaria (grano: fecha + tienda + SKU)                                                    
CREATE TABLE inventory_bi.fact_inventory_daily (                                                              
    date_id                   DATE NOT NULL REFERENCES inventory_bi.dim_date(date_id),                        
    store_id                  VARCHAR(10) NOT NULL REFERENCES inventory_bi.dim_store(store_id),               
    sku_id                    VARCHAR(10) NOT NULL REFERENCES inventory_bi.dim_product(sku_id),               
    unit_cost                 NUMERIC(10, 2) NOT NULL,                                                        
    unit_price                NUMERIC(10, 2) NOT NULL,                                                        
    opening_stock             INT NOT NULL,                                                                   
    units_received            INT NOT NULL,                                                                   
    units_sold                INT NOT NULL,                                                                   
    lost_sales_units          INT NOT NULL,                                                                   
    closing_stock             INT NOT NULL,                                                                   
    expired_units             INT NOT NULL,                                                                   
    stockout_flag             BOOLEAN NOT NULL,                                                               
    days_since_last_sale      INT NOT NULL,                                                                   
    reorder_point             INT NOT NULL,                                                                   
    inventory_value_at_cost   NUMERIC(12, 2) NOT NULL,                                                        
    lost_revenue              NUMERIC(12, 2) NOT NULL,                                                        
    -- Métricas BI enriquecidas                                                                               
    revenue                   NUMERIC(12, 2) NOT NULL,                                                        
    cogs                      NUMERIC(12, 2) NOT NULL,                                                        
    gross_profit              NUMERIC(12, 2) NOT NULL,                                                        
    expired_cost              NUMERIC(12, 2) NOT NULL,                                                        
    balance_discrepancy_units INT NOT NULL,                                                                   
    needs_reorder_flag        BOOLEAN NOT NULL,                                                               
    PRIMARY KEY (date_id, store_id, sku_id)                                                                   
);                                                                                                            
                                                                                                              
INSERT INTO inventory_bi.fact_inventory_daily                                                                 
SELECT                                                                                                        
    CAST(date AS DATE)                                               AS date_id,                              
    store_id,                                                                                                 
    sku_id,                                                                                                   
    ROUND(unit_cost::NUMERIC, 2)                                     AS unit_cost,                            
    ROUND(unit_price::NUMERIC, 2)                                    AS unit_price,                           
    opening_stock,                                                                                            
    units_received,                                                                                           
    units_sold,                                                                                               
    lost_sales_units,                                                                                         
    closing_stock,                                                                                            
    expired_units,                                                                                            
    stockout_flag,                                                                                            
    days_since_last_sale,                                                                                     
    reorder_point,                                                                                            
    ROUND(inventory_value_at_cost::NUMERIC, 2)                       AS inventory_value_at_cost,              
    ROUND(lost_revenue::NUMERIC, 2)                                  AS lost_revenue,                         
    ROUND((units_sold * unit_price)::NUMERIC, 2)                     AS revenue,                              
    ROUND((units_sold * unit_cost)::NUMERIC, 2)                      AS cogs,                                 
    ROUND((units_sold * (unit_price - unit_cost))::NUMERIC, 2)       AS gross_profit,                         
    ROUND((expired_units * unit_cost)::NUMERIC, 2)                   AS expired_cost,                         
    closing_stock - (opening_stock + units_received - units_sold - expired_units) AS                          
    balance_discrepancy_units,                                                                                
    (closing_stock <= reorder_point)                                 AS needs_reorder_flag                    
FROM inventory_bi.stg_inventory_daily;                                                                        
                                                                                                              
-- Índices para acelerar filtros y dashboards en Metabase                                                     
CREATE INDEX idx_fact_store_date ON inventory_bi.fact_inventory_daily (store_id, date_id);                    
CREATE INDEX idx_fact_sku_date   ON inventory_bi.fact_inventory_daily (sku_id, date_id);