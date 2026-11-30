from pathlib import Path

import duckdb
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

PROJECT_ROOT = Path(__file__).resolve().parent
PARQUET_PATH = PROJECT_ROOT / "data" / "processed" / "inventory_clean.parquet"

st.set_page_config(
    page_title="Store Inventory Balance | BI Dashboard",
    page_icon="📦",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Estilo limpio para tarjetas KPI
st.markdown(
    """
    <style>
    .block-container { padding-top: 1.5rem; padding-bottom: 2rem; }
    div[data-testid="stMetric"] {
        background-color: rgba(128, 128, 128, 0.08);
        border: 1px solid rgba(128, 128, 128, 0.18);
        border-radius: 10px;
        padding: 14px 16px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_data(show_spinner="Cargando dataset limpio...")
def load_clean_data() -> pd.DataFrame:
    if not PARQUET_PATH.exists():
        # Fallback automático si el archivo procesado no existe en el entorno
        from src.clean_data import main as run_etl

        run_etl()

    con = duckdb.connect()
    query = f"""
        SELECT
            CAST(date AS DATE) AS date_id,
            week_number,
            day_of_week,
            is_weekend,
            store_id,
            store_name,
            store_type,
            sku_id,
            product_name,
            category,
            supplier_name,
            unit_cost,
            unit_price,
            opening_stock,
            units_received,
            units_sold,
            lost_sales_units,
            closing_stock,
            expired_units,
            stockout_flag,
            days_since_last_sale,
            reorder_point,
            inventory_value_at_cost,
            lost_revenue,
            ROUND(units_sold * unit_price, 2) AS revenue,
            ROUND(units_sold * unit_cost, 2) AS cogs,
            ROUND(units_sold * (unit_price - unit_cost), 2) AS gross_profit,
            ROUND(expired_units * unit_cost, 2) AS expired_cost,
            (closing_stock <= reorder_point) AS needs_reorder_flag
        FROM read_parquet('{PARQUET_PATH.as_posix()}')
    """
    df = con.sql(query).df()
    df["date_id"] = pd.to_datetime(df["date_id"]).dt.date
    return df


@st.cache_data(show_spinner=False)
def compute_views(df_filtered: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Ejecuta las agregaciones BI equivalentes a las vistas SQL de PostgreSQL usando DuckDB."""
    con = duckdb.connect()
    con.register("fact_daily", df_filtered)

    kpis = con.sql(
        """
        SELECT
            COALESCE(SUM(units_sold), 0) AS total_units_sold,
            COALESCE(ROUND(SUM(revenue), 2), 0) AS total_revenue,
            COALESCE(ROUND(SUM(gross_profit), 2), 0) AS total_gross_profit,
            COALESCE(ROUND(SUM(gross_profit) / NULLIF(SUM(revenue), 0) * 100, 2), 0) AS gross_margin_pct,
            COALESCE(SUM(lost_sales_units), 0) AS total_lost_units,
            COALESCE(ROUND(SUM(lost_revenue), 2), 0) AS total_lost_revenue,
            COALESCE(SUM(expired_units), 0) AS total_expired_units,
            COALESCE(ROUND(SUM(expired_cost), 2), 0) AS total_expired_cost,
            COALESCE(ROUND(AVG(CASE WHEN stockout_flag THEN 100.0 ELSE 0.0 END), 2), 0) AS stockout_rate_pct
        FROM fact_daily
        """
    ).df()

    weekly = con.sql(
        """
        SELECT
            week_number,
            MIN(date_id) AS week_start,
            ROUND(SUM(revenue), 2) AS revenue,
            ROUND(SUM(lost_revenue), 2) AS lost_revenue,
            ROUND(SUM(expired_cost), 2) AS expired_cost,
            ROUND(AVG(CASE WHEN stockout_flag THEN 100.0 ELSE 0.0 END), 2) AS stockout_rate_pct
        FROM fact_daily
        GROUP BY week_number
        ORDER BY week_number
        """
    ).df()

    store_summary = con.sql(
        """
        WITH daily_inv AS (
            SELECT store_id, date_id, SUM(inventory_value_at_cost) AS total_daily_inv_value
            FROM fact_daily
            GROUP BY store_id, date_id
        ),
        avg_inv AS (
            SELECT store_id, ROUND(AVG(total_daily_inv_value), 2) AS avg_daily_inventory_value
            FROM daily_inv
            GROUP BY store_id
        )
        SELECT
            f.store_id,
            f.store_name,
            f.store_type,
            SUM(f.units_sold) AS total_units_sold,
            ROUND(SUM(f.revenue), 2) AS total_revenue,
            ROUND(SUM(f.gross_profit), 2) AS total_gross_profit,
            ROUND(SUM(f.gross_profit) / NULLIF(SUM(f.revenue), 0) * 100, 2) AS gross_margin_pct,
            SUM(f.lost_sales_units) AS total_lost_units,
            ROUND(SUM(f.lost_revenue), 2) AS total_lost_revenue,
            SUM(f.expired_units) AS total_expired_units,
            ROUND(SUM(f.expired_cost), 2) AS total_expired_cost,
            ROUND(AVG(CASE WHEN f.stockout_flag THEN 100.0 ELSE 0.0 END), 2) AS stockout_rate_pct,
            a.avg_daily_inventory_value,
            ROUND(SUM(f.cogs) / NULLIF(a.avg_daily_inventory_value, 0), 2) AS inventory_turnover
        FROM fact_daily f
        JOIN avg_inv a ON f.store_id = a.store_id
        GROUP BY f.store_id, f.store_name, f.store_type, a.avg_daily_inventory_value
        ORDER BY total_revenue DESC
        """
    ).df()

    category_summary = con.sql(
        """
        SELECT
            category,
            ROUND(SUM(revenue), 2) AS revenue,
            ROUND(SUM(lost_revenue), 2) AS lost_revenue,
            ROUND(SUM(expired_cost), 2) AS expired_cost,
            SUM(expired_units) AS expired_units,
            ROUND(AVG(CASE WHEN stockout_flag THEN 100.0 ELSE 0.0 END), 2) AS stockout_rate_pct
        FROM fact_daily
        GROUP BY category
        ORDER BY lost_revenue DESC
        """
    ).df()

    sku_snapshot = con.sql(
        """
        WITH latest_date AS (
            SELECT MAX(date_id) AS max_date FROM fact_daily
        ),
        agg_period AS (
            SELECT
                store_id,
                sku_id,
                SUM(units_sold) AS sold_period,
                ROUND(SUM(revenue), 2) AS revenue_period,
                SUM(lost_sales_units) AS lost_units_period,
                ROUND(SUM(lost_revenue), 2) AS lost_revenue_period,
                SUM(expired_units) AS expired_units_period,
                ROUND(SUM(expired_cost), 2) AS expired_cost_period,
                SUM(CASE WHEN stockout_flag THEN 1 ELSE 0 END) AS stockout_days
            FROM fact_daily
            GROUP BY store_id, sku_id
        )
        SELECT
            f.date_id AS snapshot_date,
            f.store_id,
            f.store_name,
            f.store_type,
            f.sku_id,
            f.product_name,
            f.category,
            f.supplier_name,
            f.closing_stock,
            f.reorder_point,
            f.inventory_value_at_cost,
            f.days_since_last_sale,
            a.sold_period,
            a.revenue_period,
            a.lost_units_period,
            a.lost_revenue_period,
            a.expired_units_period,
            a.expired_cost_period,
            a.stockout_days,
            CASE
                WHEN f.closing_stock = 0                THEN 'Critical Stockout'
                WHEN f.closing_stock <= f.reorder_point THEN 'Reorder Now'
                WHEN f.days_since_last_sale >= 30       THEN 'Slow Mover / Overstock'
                WHEN a.expired_units_period >= 10       THEN 'High Expiry Risk'
                ELSE 'Healthy'
            END AS inventory_status
        FROM fact_daily f
        JOIN latest_date ld ON f.date_id = ld.max_date
        JOIN agg_period a   ON f.store_id = a.store_id AND f.sku_id = a.sku_id
        ORDER BY a.lost_revenue_period DESC, f.inventory_value_at_cost DESC
        """
    ).df()

    status_summary = con.sql(
        """
        SELECT
            inventory_status,
            COUNT(*) AS sku_store_count,
            ROUND(SUM(inventory_value_at_cost), 2) AS capital_at_risk,
            ROUND(SUM(lost_revenue_period), 2) AS lost_revenue
        FROM sku_snapshot
        GROUP BY inventory_status
        ORDER BY capital_at_risk DESC
        """
    ).df()

    return {
        "kpis": kpis,
        "weekly": weekly,
        "store_summary": store_summary,
        "category_summary": category_summary,
        "sku_snapshot": sku_snapshot,
        "status_summary": status_summary,
    }


def main() -> None:
    df = load_clean_data()

    # ── Sidebar: Filtros interactivos ──────────────────────────────────────────
    st.sidebar.header("Filtros del Dashboard")

    min_date, max_date = df["date_id"].min(), df["date_id"].max()
    date_range = st.sidebar.date_input(
        "Rango de fechas",
        value=(min_date, max_date),
        min_value=min_date,
        max_value=max_date,
    )
    if isinstance(date_range, tuple) and len(date_range) == 2:
        start_date, end_date = date_range
    else:
        start_date, end_date = min_date, max_date

    store_types = sorted(df["store_type"].unique().tolist())
    all_stores = sorted(df["store_name"].unique().tolist())
    categories = sorted(df["category"].unique().tolist())

    # Inicializar estado de checklists
    for t in store_types:
        st.session_state.setdefault(f"chk_type_{t}", True)
    for s_name in all_stores:
        st.session_state.setdefault(f"chk_store_{s_name}", True)
    for cat in categories:
        st.session_state.setdefault(f"chk_cat_{cat}", True)

    def _set_group(prefix: str, items: list[str], state: bool) -> None:
        for item in items:
            st.session_state[f"{prefix}{item}"] = state

    st.sidebar.markdown("**Tipo de tienda**")
    t_cols = st.sidebar.columns(len(store_types))
    sel_types = [
        t for idx, t in enumerate(store_types) if t_cols[idx].checkbox(t, key=f"chk_type_{t}")
    ]

    available_stores = sorted(
        df[df["store_type"].isin(sel_types)]["store_name"].unique().tolist()
    )
    with st.sidebar.expander(f"Tiendas ({sum(st.session_state[f'chk_store_{s}'] for s in available_stores)}/{len(available_stores)})", expanded=True):
        b1, b2 = st.columns(2)
        b1.button("Todas", key="btn_stores_all", on_click=_set_group, args=("chk_store_", available_stores, True), width="stretch")
        b2.button("Ninguna", key="btn_stores_none", on_click=_set_group, args=("chk_store_", available_stores, False), width="stretch")
        sel_stores = [s_name for s_name in available_stores if st.checkbox(s_name, key=f"chk_store_{s_name}")]

    with st.sidebar.expander(f"Categorías ({sum(st.session_state[f'chk_cat_{c}'] for c in categories)}/{len(categories)})", expanded=True):
        c_b1, c_b2 = st.columns(2)
        c_b1.button("Todas", key="btn_cats_all", on_click=_set_group, args=("chk_cat_", categories, True), width="stretch")
        c_b2.button("Ninguna", key="btn_cats_none", on_click=_set_group, args=("chk_cat_", categories, False), width="stretch")
        sel_categories = [cat for cat in categories if st.checkbox(cat, key=f"chk_cat_{cat}")]

    df_filtered = df[
        (df["date_id"] >= start_date)
        & (df["date_id"] <= end_date)
        & (df["store_type"].isin(sel_types))
        & (df["store_name"].isin(sel_stores))
        & (df["category"].isin(sel_categories))
    ]

    st.sidebar.divider()
    st.sidebar.caption(
        f"**Registros activos:** {len(df_filtered):,} / {len(df):,}\n\n"
        f"**Periodo:** {start_date} → {end_date}\n\n"
        "**Stack:** Python · Polars · DuckDB · Plotly · Streamlit"
    )

    # ── Encabezado ─────────────────────────────────────────────────────────────
    st.title("Store Inventory Balance — Executive KPI Dashboard")
    st.caption(
        "Análisis interactivo de balance de inventario, quiebres de stock (stockouts), "
        "merma por vencimiento y capital inmovilizado (5 tiendas · 110 SKUs · 13 semanas)."
    )

    if df_filtered.empty:
        st.warning("No hay datos para la combinación de filtros seleccionada. Ajusta los filtros en la barra lateral.")
        st.stop()

    views = compute_views(df_filtered)
    k = views["kpis"].iloc[0]

    # ── Fila 1: 4 Tarjetas KPI ─────────────────────────────────────────────────
    c1, c2, c3, c4 = st.columns(4)
    c1.metric(
        "Total Revenue",
        f"${k['total_revenue']:,.2f}",
        f"{int(k['total_units_sold']):,} uds vendidas",
        delta_color="off",
    )
    c2.metric(
        "Gross Margin %",
        f"{k['gross_margin_pct']:.2f}%",
        f"Utilidad: ${k['total_gross_profit']:,.2f}",
        delta_color="off",
    )
    c3.metric(
        "Lost Revenue (Stockouts)",
        f"${k['total_lost_revenue']:,.2f}",
        f"{int(k['total_lost_units']):,} uds · Stockout {k['stockout_rate_pct']:.2f}%",
        delta_color="off",
    )
    c4.metric(
        "Expired Cost (Merma)",
        f"${k['total_expired_cost']:,.2f}",
        f"{int(k['total_expired_units']):,} uds vencidas",
        delta_color="off",
    )

    st.divider()

    # ── Fila 2: Tendencia semanal + Desequilibrio Urbano vs. Suburbano ─────────
    col_left, col_right = st.columns(2)

    with col_left:
        st.subheader("Tendencia Semanal: Revenue vs. Lost Revenue")
        w = views["weekly"]
        fig_week = make_subplots(specs=[[{"secondary_y": True}]])
        fig_week.add_trace(
            go.Bar(
                x=w["week_number"],
                y=w["revenue"],
                name="Revenue ($)",
                marker_color="#2E86AB",
                opacity=0.85,
                hovertemplate="Semana %{x}<br>Revenue: $%{y:,.2f}<extra></extra>",
            ),
            secondary_y=False,
        )
        fig_week.add_trace(
            go.Scatter(
                x=w["week_number"],
                y=w["lost_revenue"],
                name="Lost Revenue ($)",
                mode="lines+markers",
                line=dict(color="#E63946", width=3),
                hovertemplate="Semana %{x}<br>Lost Revenue: $%{y:,.2f}<extra></extra>",
            ),
            secondary_y=True,
        )
        fig_week.update_layout(
            height=380,
            margin=dict(l=10, r=10, t=20, b=10),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            xaxis_title="Semana del periodo",
        )
        fig_week.update_yaxes(title_text="Revenue ($)", secondary_y=False)
        fig_week.update_yaxes(title_text="Lost Revenue ($)", secondary_y=True)
        st.plotly_chart(fig_week, width="stretch")

    with col_right:
        st.subheader("Desequilibrio Urbano vs. Suburbano por Tienda")
        s = views["store_summary"]
        metric_choice = st.radio(
            "Métrica a comparar:",
            ["Lost Revenue ($)", "Expired Cost ($)", "Rotación de Inventario (x)"],
            horizontal=True,
            label_visibility="collapsed",
        )
        metric_map = {
            "Lost Revenue ($)": ("total_lost_revenue", "Lost Revenue ($)"),
            "Expired Cost ($)": ("total_expired_cost", "Expired Cost ($)"),
            "Rotación de Inventario (x)": ("inventory_turnover", "Rotación (COGS / Inv. Promedio)"),
        }
        col_m, label_m = metric_map[metric_choice]
        fig_store = px.bar(
            s.sort_values(col_m, ascending=True),
            x=col_m,
            y="store_name",
            color="store_type",
            orientation="h",
            text_auto=".2s",
            color_discrete_map={"Urban": "#2E86AB", "Suburban": "#F4A261"},
            labels={col_m: label_m, "store_name": "", "store_type": "Tipo"},
        )
        fig_store.update_layout(
            height=340,
            margin=dict(l=10, r=10, t=10, b=10),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )
        st.plotly_chart(fig_store, width="stretch")

    # Scorecard compacto por tienda
    with st.expander("Ver Scorecard completo por tienda (métricas clave)", expanded=False):
        st.dataframe(
            views["store_summary"],
            width="stretch",
            hide_index=True,
            column_config={
                "total_revenue": st.column_config.NumberColumn("Revenue", format="$%.2f"),
                "total_gross_profit": st.column_config.NumberColumn("Gross Profit", format="$%.2f"),
                "gross_margin_pct": st.column_config.NumberColumn("Margen %", format="%.2f%%"),
                "total_lost_revenue": st.column_config.NumberColumn("Lost Revenue", format="$%.2f"),
                "total_expired_cost": st.column_config.NumberColumn("Expired Cost", format="$%.2f"),
                "stockout_rate_pct": st.column_config.NumberColumn("Stockout %", format="%.2f%%"),
                "avg_daily_inventory_value": st.column_config.NumberColumn("Inv. Promedio Diario", format="$%.2f"),
                "inventory_turnover": st.column_config.NumberColumn("Rotación", format="%.2fx"),
            },
        )

    st.divider()

    # ── Fila 3: Categorías + Capital en Riesgo ─────────────────────────────────
    col_cat, col_risk = st.columns(2)

    with col_cat:
        st.subheader("Impacto Económico por Categoría")
        cat_df = views["category_summary"]
        cat_metric = st.radio(
            "Ver categoría por:",
            ["Lost Revenue ($)", "Expired Cost ($)"],
            horizontal=True,
            label_visibility="collapsed",
        )
        c_col = "lost_revenue" if cat_metric == "Lost Revenue ($)" else "expired_cost"
        c_color = "#E63946" if c_col == "lost_revenue" else "#E9C46A"
        fig_cat = px.bar(
            cat_df.sort_values(c_col, ascending=True),
            x=c_col,
            y="category",
            orientation="h",
            text_auto=",.0f",
            color_discrete_sequence=[c_color],
            labels={c_col: cat_metric, "category": ""},
        )
        fig_cat.update_layout(height=340, margin=dict(l=10, r=10, t=10, b=10))
        st.plotly_chart(fig_cat, width="stretch")

    with col_risk:
        st.subheader("Capital Inmovilizado por Estado (Último Día)")
        st_df = views["status_summary"]
        color_status = {
            "Slow Mover / Overstock": "#F4A261",
            "Healthy": "#2A9D8F",
            "Reorder Now": "#E9C46A",
            "High Expiry Risk": "#9B5DE5",
            "Critical Stockout": "#E63946",
        }
        donut_df = st_df[st_df["capital_at_risk"] > 0].copy()
        total_capital = donut_df["capital_at_risk"].sum()
        stockout_row = st_df[st_df["inventory_status"] == "Critical Stockout"]
        stockout_skus = int(stockout_row["sku_store_count"].sum()) if not stockout_row.empty else 0

        fig_status = px.pie(
            donut_df,
            values="capital_at_risk",
            names="inventory_status",
            hole=0.56,
            color="inventory_status",
            color_discrete_map=color_status,
            custom_data=["sku_store_count"],
        )
        fig_status.update_traces(
            textposition="outside",
            texttemplate="%{percent:.1%}",
            hovertemplate="<b>%{label}</b><br>Capital: $%{value:,.2f} (%{percent})<br>Referencias tienda-SKU: %{customdata[0]}<extra></extra>",
        )
        fig_status.update_layout(
            height=360,
            margin=dict(l=10, r=10, t=20, b=10),
            legend=dict(orientation="h", yanchor="top", y=-0.05, xanchor="center", x=0.5),
            annotations=[
                dict(
                    text=f"Capital Total<br><b>${total_capital:,.0f}</b>",
                    x=0.5,
                    y=0.5,
                    font_size=15,
                    showarrow=False,
                )
            ],
        )
        st.plotly_chart(fig_status, width="stretch")
        st.caption(
            f"Nota: **{stockout_skus}** referencias en *Critical Stockout* tienen stock de cierre = 0 ($0 inmovilizado)."
        )

    st.divider()

    # ── Fila 4: Tabla Accionable + Descarga CSV ────────────────────────────────
    st.subheader("Matriz Accionable por Tienda y SKU (Foto Final + Acumulado del Periodo)")

    snap = views["sku_snapshot"]
    f1, f2, f3 = st.columns([2, 2, 1])
    statuses = ["Todos"] + sorted(snap["inventory_status"].unique().tolist())
    sel_status = f1.selectbox("Filtrar por estado de inventario", statuses)
    search_txt = f2.text_input("Buscar por SKU o nombre de producto", placeholder="Ej. SKU-049 o Water...")
    top_n = f3.number_input("Filas a mostrar", min_value=10, max_value=550, value=25, step=25)

    snap_view = snap.copy()
    if sel_status != "Todos":
        snap_view = snap_view[snap_view["inventory_status"] == sel_status]
    if search_txt.strip():
        mask = snap_view["sku_id"].str.contains(search_txt, case=False, na=False) | snap_view[
            "product_name"
        ].str.contains(search_txt, case=False, na=False)
        snap_view = snap_view[mask]

    cols_show = [
        "store_name",
        "store_type",
        "sku_id",
        "product_name",
        "category",
        "inventory_status",
        "closing_stock",
        "reorder_point",
        "days_since_last_sale",
        "lost_revenue_period",
        "expired_cost_period",
        "inventory_value_at_cost",
    ]
    st.dataframe(
        snap_view[cols_show].head(int(top_n)),
        width="stretch",
        hide_index=True,
        column_config={
            "store_name": "Tienda",
            "store_type": "Tipo",
            "sku_id": "SKU",
            "product_name": "Producto",
            "category": "Categoría",
            "inventory_status": "Estado",
            "closing_stock": st.column_config.NumberColumn("Stock Cierre", format="%d"),
            "reorder_point": st.column_config.NumberColumn("Punto Reorden", format="%d"),
            "days_since_last_sale": st.column_config.NumberColumn("Días sin Venta", format="%d"),
            "lost_revenue_period": st.column_config.NumberColumn("Lost Revenue", format="$%.2f"),
            "expired_cost_period": st.column_config.NumberColumn("Expired Cost", format="$%.2f"),
            "inventory_value_at_cost": st.column_config.NumberColumn("Capital Inv.", format="$%.2f"),
        },
    )

    csv_bytes = snap_view[cols_show].to_csv(index=False).encode("utf-8")
    st.download_button(
        label=f"Descargar tabla filtrada ({len(snap_view):,} filas en CSV)",
        data=csv_bytes,
        file_name="inventory_risk_snapshot_filtered.csv",
        mime="text/csv",
    )

    # ── Resumen Ejecutivo ──────────────────────────────────────────────────────
    with st.expander("Hallazgos Ejecutivos y Recomendaciones de Negocio", expanded=False):
        st.markdown(
            """
            * **Desequilibrio Urbano vs. Suburbano:** Las 3 tiendas urbanas generan el **78.2%** de los ingresos y rotan **2x más rápido**, pero concentran el **98.6%** de los ingresos perdidos por stockout (`$518k`). Las 2 suburbanas retienen el mismo capital diario en inventario y concentran el **74.6%** del costo de merma por vencimiento.
            * **Categorías críticas:** `Beverages`, `Fresh Produce` y `Dairy & Eggs` explican el **83.8%** de las ventas perdidas; los perecederos (`Fresh Produce` + `Dairy & Eggs`) acumulan el **91.9%** de las unidades vencidas.
            * **Acción inmediata:** Liquidar o transferir los **54 Slow Movers** (`$36.3k` = 53.6% del capital de cierre) y elevar `reorder_point` en tiendas urbanas para capturar parte de los `$525.6k` perdidos.
            """
        )


if __name__ == "__main__":
    main()
