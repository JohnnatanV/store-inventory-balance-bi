-- ============================================================                                               
-- 02_kpi_views.sql                                                                                           
-- Vistas analíticas listas para Metabase                                                                     
-- ============================================================                                               
                                                                                                              
-- Vista 1: Detalle diario completo (ideal para series de tiempo y filtros cruzados)                          
CREATE OR REPLACE VIEW inventory_bi.vw_executive_daily AS                                                     
SELECT                                                                                                        
    f.date_id,                                                                                                
    d.week_number,                                                                                            
    d.day_of_week,                                                                                            
    d.is_weekend,                                                                                             
    d.month_name,                                                                                             
    d.year_month,                                                                                             
    f.store_id,                                                                                               
    s.store_name,                                                                                             
    s.store_type,                                                                                             
    f.sku_id,                                                                                                 
    p.product_name,                                                                                           
    p.category,                                                                                               
    p.supplier_name,                                                                                          
    f.unit_cost,                                                                                              
    f.unit_price,                                                                                             
    f.opening_stock,                                                                                          
    f.units_received,                                                                                         
    f.units_sold,                                                                                             
    f.lost_sales_units,                                                                                       
    f.closing_stock,                                                                                          
    f.expired_units,                                                                                          
    f.stockout_flag,                                                                                          
    f.needs_reorder_flag,                                                                                     
    f.days_since_last_sale,                                                                                   
    f.reorder_point,                                                                                          
    f.revenue,                                                                                                
    f.cogs,                                                                                                   
    f.gross_profit,                                                                                           
    f.inventory_value_at_cost,                                                                                
    f.lost_revenue,                                                                                           
    f.expired_cost,                                                                                           
    f.balance_discrepancy_units                                                                               
FROM inventory_bi.fact_inventory_daily f                                                                      
JOIN inventory_bi.dim_date d    ON f.date_id = d.date_id                                                      
JOIN inventory_bi.dim_store s   ON f.store_id = s.store_id                                                    
JOIN inventory_bi.dim_product p ON f.sku_id = p.sku_id;                                                       
                                                                                                              
-- Vista 2: Scorecard ejecutivo por tienda                                                                    
CREATE OR REPLACE VIEW inventory_bi.vw_store_kpi_summary AS                                                   
WITH daily_inv AS (                                                                                           
    SELECT                                                                                                    
        store_id,                                                                                             
        date_id,                                                                                              
        SUM(inventory_value_at_cost) AS total_daily_inv_value                                                 
    FROM inventory_bi.fact_inventory_daily                                                                    
    GROUP BY store_id, date_id                                                                                
),                                                                                                            
avg_inv AS (                                                                                                  
    SELECT                                                                                                    
        store_id,                                                                                             
        ROUND(AVG(total_daily_inv_value), 2) AS avg_daily_inventory_value                                     
    FROM daily_inv                                                                                            
    GROUP BY store_id                                                                                         
)                                                                                                             
SELECT                                                                                                        
    s.store_id,                                                                                               
    s.store_name,                                                                                             
    s.store_type,                                                                                             
    SUM(f.units_sold)                                                    AS total_units_sold,                 
    ROUND(SUM(f.revenue), 2)                                             AS total_revenue,                    
    ROUND(SUM(f.gross_profit), 2)                                        AS total_gross_profit,               
    ROUND(SUM(f.gross_profit) / NULLIF(SUM(f.revenue), 0) * 100, 2)      AS gross_margin_pct,                 
    SUM(f.lost_sales_units)                                              AS total_lost_units,                 
    ROUND(SUM(f.lost_revenue), 2)                                        AS total_lost_revenue,               
    SUM(f.expired_units)                                                 AS total_expired_units,              
    ROUND(SUM(f.expired_cost), 2)                                        AS total_expired_cost,               
    ROUND(AVG(CASE WHEN f.stockout_flag THEN 100.0 ELSE 0.0 END), 2)     AS stockout_rate_pct,                
    a.avg_daily_inventory_value,                                                                              
    ROUND(SUM(f.cogs) / NULLIF(a.avg_daily_inventory_value, 0), 2)       AS inventory_turnover_91d            
FROM inventory_bi.fact_inventory_daily f                                                                      
JOIN inventory_bi.dim_store s ON f.store_id = s.store_id                                                      
JOIN avg_inv a                ON f.store_id = a.store_id                                                      
GROUP BY s.store_id, s.store_name, s.store_type, a.avg_daily_inventory_value                                  
ORDER BY total_revenue DESC;                                                                                  
                                                                                                              
-- Vista 3: Matriz accionable de riesgo por Tienda + SKU (último día + acumulados 91d)                        
CREATE OR REPLACE VIEW inventory_bi.vw_sku_risk_snapshot AS                                                   
WITH latest_date AS (                                                                                         
    SELECT MAX(date_id) AS max_date FROM inventory_bi.fact_inventory_daily                                    
),                                                                                                            
agg_91d AS (                                                                                                  
    SELECT                                                                                                    
        store_id,                                                                                             
        sku_id,                                                                                               
        SUM(units_sold)       AS sold_91d,                                                                    
        ROUND(SUM(revenue), 2) AS revenue_91d,                                                                
        SUM(lost_sales_units) AS lost_units_91d,                                                              
        ROUND(SUM(lost_revenue), 2) AS lost_revenue_91d,                                                      
        SUM(expired_units)    AS expired_units_91d,                                                           
        ROUND(SUM(expired_cost), 2) AS expired_cost_91d,                                                      
        SUM(CASE WHEN stockout_flag THEN 1 ELSE 0 END) AS stockout_days_91d                                   
    FROM inventory_bi.fact_inventory_daily                                                                    
    GROUP BY store_id, sku_id                                                                                 
)
SELECT
    f.date_id AS snapshot_date,
    f.store_id,
    s.store_name,
    s.store_type,
    f.sku_id,
    p.product_name,
    p.category,
    p.supplier_name,
    f.closing_stock,
    f.reorder_point,
    f.inventory_value_at_cost,
    f.days_since_last_sale,
    a.sold_91d,
    a.revenue_91d,
    a.lost_units_91d,
    a.lost_revenue_91d,
    a.expired_units_91d,
    a.expired_cost_91d,
    a.stockout_days_91d,
    CASE
        WHEN f.closing_stock = 0			 THEN 'Critical Stockout'
        WHEN f.closing_stock <= f.reorder_point      THEN 'Reorder Now'
        WHEN f.days_since_last_sale >= 30            THEN 'Slow Mover / Overstock'
        WHEN a.expired_units_91d >= 10		 THEN 'High Expiry Risk'
        ELSE 'Healthy'
    END AS inventory_status
FROM inventory_bi.fact_inventory_daily f
JOIN latest_date ld           ON f.date_id = ld.max_date
JOIN inventory_bi.dim_store s ON f.store_id = s.store_id
JOIN inventory_bi.dim_product p ON f.sku_id = p.sku_id
JOIN agg_91d a		  ON f.store_id = a.store_id AND f.sku_id = a.sku_id;