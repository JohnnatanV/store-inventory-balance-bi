from pathlib import Path
import polars as pl

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_PATH = PROJECT_ROOT / "data" / "raw" / "store_inventory_balance_50k_messy-v2.csv"
OUT_PARQUET = PROJECT_ROOT / "data" / "processed" / "inventory_clean.parquet"
OUT_CSV = PROJECT_ROOT / "data" / "processed" / "inventory_clean.csv"

NULL_TOKENS = {"", "-", "N/A", "NULL", "n/a", "null", "None"}

STORE_CATALOG = pl.DataFrame(
    {
        "store_id": ["STR-01", "STR-02", "STR-03", "STR-04", "STR-05"],
        "store_name_clean": [
            "Downtown Metro",
            "Midtown Plaza",
            "Tech Park Hub",
            "Westside Suburb",
            "Oakridge Retail Park",
        ],
        "store_type_clean": ["Urban", "Urban", "Urban", "Suburban", "Suburban"],
    }
)

CATEGORY_MAP = {
    "bevs": "Beverages",
    "beverages": "Beverages",
    "dairy & eggs": "Dairy & Eggs",
    "dairy and eggs": "Dairy & Eggs",
    "dairy/eggs": "Dairy & Eggs",
    "fresh produce": "Fresh Produce",
    "produce": "Fresh Produce",
    "household & personal": "Household & Personal Care",
    "household & personal care": "Household & Personal Care",
    "household and personal care": "Household & Personal Care",
    "pantry & dry goods": "Pantry & Dry Goods",
    "pantry & drygoods": "Pantry & Dry Goods",
    "pantry/dry goods": "Pantry & Dry Goods",
    "snacks & confectionary": "Snacks & Confectionery",
    "snacks & confectionery": "Snacks & Confectionery",
    "snacks and confectionery": "Snacks & Confectionery",
}

TRUE_TOKENS = {"1", "true", "y", "yes"}
FALSE_TOKENS = {"0", "false", "n", "no"}


def normalize_nulls(df: pl.DataFrame) -> pl.DataFrame:
    """Limpia espacios y convierte placeholders ('-', 'N/A', 'NULL', '') en null real."""
    return df.with_columns(
        [
            pl.when(pl.col(c).str.strip_chars().is_in(NULL_TOKENS))
            .then(None)
            .otherwise(pl.col(c).str.strip_chars())
            .alias(c)
    for c in df.columns
    ]
    )


def normalize_ids_and_dates(df: pl.DataFrame) -> pl.DataFrame: 
    """Estandariza store_id, sku_id, parsea los 4 formatos de fecha y unifica calendario.""" 
    parsed_date = pl.coalesce(
        pl.col("date").str.to_date("%Y-%m-%d", strict=False),
        pl.col("date").str.to_date("%Y/%m/%d", strict=False),
        pl.col("date").str.to_date("%b %d, %Y", strict=False),
    pl.col("date").str.to_date("%d-%b-%Y", strict=False),
    )
    return df.with_columns( 
            parsed_date.alias("date"),
        pl.col("store_id").str.to_uppercase().str.replace(r"^STR(\d+)$", "STR-${1}").alias("store_id"),
        pl.col("sku_id").str.to_uppercase().str.replace(r"^SKU(\d+)$", "SKU-${1}").alias("sku_id"),
    ).with_columns(
        pl.col("week_number").cast(pl.Int64),
            pl.col("date").dt.strftime("%A").alias("day_of_week"),
            (pl.col("date").dt.weekday() >= 6).alias("is_weekend"),
    )


def clean_numerics_and_booleans(df: pl.DataFrame) -> pl.DataFrame: 
    """Quita símbolos de moneda ('$','USD '), castea tipos numéricos y booleanos."""
    money_cols = ["unit_cost", "unit_price", "inventory_value_at_cost", "lost_revenue"]
    int_cols = [ 
    "opening_stock", 
        "units_received",
        "units_sold", 
        "lost_sales_units",
        "closing_stock",                                                                                      
        "expired_units",
        "days_since_last_sale",
        "reorder_point",
    ]
    return df.with_columns(
        [
            pl.col(c).str.replace_all(r"(?i)\$|USD|,|\s", "").cast(pl.Float64).alias(c)
            for c in money_cols
        ]
        + [pl.col(c).cast(pl.Int64).alias(c) for c in int_cols]
        + [                                                                                                   
        pl.when(pl.col("stockout_flag").str.to_lowercase().is_in(TRUE_TOKENS))
            .then(True)
            .when(pl.col("stockout_flag").str.to_lowercase().is_in(FALSE_TOKENS))
            .then(False)
            .otherwise(None)
            .alias("stockout_flag")
        ]
    )


def standardize_dimensions_and_deduplicate(df: pl.DataFrame) -> pl.DataFrame:
    """Normaliza tiendas/categorías, imputa atributos maestros y deduplica por clave primaria."""             
    df = (
        df.join(STORE_CATALOG, on="store_id", how="left")
        .with_columns(
            pl.col("store_name_clean").alias("store_name"),
            pl.col("store_type_clean").alias("store_type"),
            pl.col("category").str.to_lowercase().replace(CATEGORY_MAP).alias("category"),
        )
        .drop(["store_name_clean", "store_type_clean"])                                                       
    )

    # Deduplicar conservando la fila con MENOS nulos para cada (date, store_id, sku_id)                       
    df = (
        df.with_columns(pl.sum_horizontal(pl.all().is_null()).alias("_null_count"))
        .sort(["date", "store_id", "sku_id", "_null_count"])
        .unique(subset=["date", "store_id", "sku_id"], keep="first")
        .drop("_null_count")
    )

# Imputar atributos fijos por SKU (category, supplier_name) y por tienda+SKU (reorder_point)
    df = df.with_columns(
        pl.col("category").fill_null(pl.col("category").drop_nulls().mode().first().over("sku_id")),          
        pl.col("supplier_name").fill_null(pl.col("supplier_name").drop_nulls().mode().first().over("sku_id")),
        pl.col("reorder_point").fill_null(
            pl.col("reorder_point").drop_nulls().mode().first().over(["store_id", "sku_id"])
        ),
    )
    return df


def repair_inventory_balance_and_kpis(df: pl.DataFrame) -> pl.DataFrame:
    """Usa la ecuación de balance de inventario para reparar negativos/nulos y recalcula KPIs."""             
    # 1. Reparar units_received nulo despejando de la ecuación (si lo demás es válido)
    df = df.with_columns(
        pl.when(
            pl.col("units_received").is_null()
            & (pl.col("units_sold") >= 0)
            & (pl.col("closing_stock") >= 0)
            & pl.col("expired_units").is_not_null()
        )
        .then(
            (pl.col("closing_stock") - pl.col("opening_stock") + pl.col("units_sold") +                       
            pl.col("expired_units")).clip(lower_bound=0)                                                      
        )                                                                                                     
        .otherwise(pl.col("units_received").fill_null(0))                                                     
        .alias("units_received")                                                                              
    )                                                                                                         
                                                                                                                
    # 2. Reparar expired_units nulo despejando de la ecuación                                                 
    df = df.with_columns(                                                                                     
        pl.when(                                                                                              
            pl.col("expired_units").is_null()                                                                 
            & (pl.col("units_sold") >= 0)                                                                     
            & (pl.col("closing_stock") >= 0)                                                                  
        )                                                                                                     
        .then(                                                                                                
            (pl.col("opening_stock") + pl.col("units_received") - pl.col("units_sold") -                      
            pl.col("closing_stock")).clip(lower_bound=0)                                                      
        )                                                                                                     
        .otherwise(pl.col("expired_units").fill_null(0))                                                      
        .alias("expired_units")                                                                               
    )                                                                                                         
                                                                                                                
    # 3. Reparar units_sold negativo despejando de la ecuación                                                
    df = df.with_columns(                                                                                     
        pl.when(pl.col("units_sold") < 0)                                                                     
        .then(                                                                                                
            (pl.col("opening_stock") + pl.col("units_received") - pl.col("closing_stock") -                   
            pl.col("expired_units")).clip(lower_bound=0)                                                      
        )                                                                                                     
        .otherwise(pl.col("units_sold"))                                                                      
        .alias("units_sold")                                                                                  
    )                                                                                                         
                                                                                                                
    # 4. Reparar closing_stock negativo despejando de la ecuación                                             
    df = df.with_columns(                                                                                     
        pl.when(pl.col("closing_stock") < 0)                                                                  
        .then(                                                                                                
            (pl.col("opening_stock") + pl.col("units_received") - pl.col("units_sold") -                      
            pl.col("expired_units")).clip(lower_bound=0)                                                      
        )                                                                                                     
        .otherwise(pl.col("closing_stock"))                                                                   
        .alias("closing_stock")                                                                               
    )                                                                                                         
                                                                                                                
    # 5. Reparar days_since_last_sale (-1 o nulo) usando ventas del día o ventana temporal                    
    df = df.sort(["store_id", "sku_id", "date"]).with_columns(                                                
        pl.when(pl.col("units_sold") > 0)                                                                     
        .then(0)                                                                                              
        .when(pl.col("days_since_last_sale").is_null() | (pl.col("days_since_last_sale") < 0))                
        .then(None)                                                                                           
        .otherwise(pl.col("days_since_last_sale"))                                                            
        .alias("days_since_last_sale")                                                                        
    )                                                                                                         
    # Si quedó algún nulo en días sin venta, reconstruir desde el último día válido + 1                       
    df = df.with_columns(                                                                                     
        pl.when(pl.col("days_since_last_sale").is_not_null())                                                 
        .then(pl.col("days_since_last_sale"))                                                                 
        .otherwise(                                                                                           
            pl.col("days_since_last_sale").forward_fill().over(["store_id", "sku_id"]) + 1                    
        )                                                                                                     
        .fill_null(0)                                                                                         
        .alias("days_since_last_sale")                                                                        
    )                                                                                                         
                                                                                                                
    # 6. Recalcular KPIs financieros derivados (elimina nulos y garantiza coherencia)                         
    df = df.with_columns(                                                                                     
        (pl.col("closing_stock") * pl.col("unit_cost")).round(2).alias("inventory_value_at_cost"),            
        (pl.col("lost_sales_units") * pl.col("unit_price")).round(2).alias("lost_revenue"),                   
    )                                                                                                         
    return df                                                                                                 
                                                                                                                
                                                                                                                
def validate_clean_data(df: pl.DataFrame) -> None:                                                            
    """Checks automáticos de calidad (Data Quality Gates)."""                                                 
    assert df.height > 0, "El dataset limpio está vacío"                                                      
    assert df.select(["date", "store_id", "sku_id"]).n_unique() == df.height, "Quedaron duplicados en la clave primaria"                                                                                                 
    assert df["date"].null_count() == 0, "Hay fechas nulas"                                                   
    assert df["store_id"].n_unique() == 5, f"Tiendas esperadas=5, encontradas={df['store_id'].n_unique()}"    
    assert df["category"].n_unique() == 6, f"Categorías esperadas=6, encontradas={df['category'].n_unique()}" 
                                                                                                                
    # Verificar que no haya nulos en ninguna columna
    nulls = {c: df[c].null_count() for c in df.columns if df[c].null_count() > 0}
    assert not nulls, f"Quedaron columnas con nulos: {nulls}"

    # Verificar no-negativos
    for c in ["opening_stock", "units_received", "units_sold", "closing_stock", "expired_units",
    "days_since_last_sale"]:
        assert df.filter(pl.col(c) < 0).height == 0, f"Quedaron negativos en {c}"

    # Revisar cuántas filas cumplen exactamente la ecuación de balance
    balance_diff = df.filter(
        (pl.col("opening_stock") + pl.col("units_received") - pl.col("units_sold") - pl.col("expired_units")) 
        != pl.col("closing_stock")
    ).height
    print(f"[CHECK] Filas con descuadre de balance tras limpieza: {balance_diff}")


def main() -> None:
    df_raw = pl.read_csv(RAW_PATH, infer_schema_length=0)
    print(f"Filas crudas leídas: {df_raw.height:,}")

    df = (
        df_raw.pipe(normalize_nulls)
        .pipe(normalize_ids_and_dates)
        .pipe(clean_numerics_and_booleans)
        .pipe(standardize_dimensions_and_deduplicate)
        .pipe(repair_inventory_balance_and_kpis)
    )

    validate_clean_data(df)

    OUT_PARQUET.parent.mkdir(parents=True, exist_ok=True)
    df.write_parquet(OUT_PARQUET)
    df.write_csv(OUT_CSV)

    print(f"[OK] Filas limpias guardadas: {df.height:,} (eliminadas {df_raw.height - df.height:,} duplicadas)")
    print(f"[OK] Rango de fechas: {df['date'].min()} -> {df['date'].max()}")
    print(f"[OK] Tiendas: {df['store_id'].n_unique()} | SKUs: {df['sku_id'].n_unique()} | Categorías: "        
    f"{df['category'].n_unique()}")
    print(f"[OK] Salida: {OUT_PARQUET}")


if __name__ == "__main__":
    main()