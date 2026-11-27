"""Mapa SP Imóveis: transações de ITBI no mapa, estilo portal imobiliário.

Rodar:  uv run streamlit run app/streamlit_app.py
"""

from __future__ import annotations

import json
from dataclasses import asdict

import folium
import pandas as pd
import streamlit as st
from folium.plugins import FastMarkerCluster
from streamlit_folium import st_folium

from itbi.db import Filtros, conectar
from itbi.mapa import CALLBACK_JS, CLUSTER_JS, COR_SEM_M2, CORES, POPUP_CSS, montar_pontos

st.set_page_config(page_title="Mapa SP Imóveis", page_icon="🏠", layout="wide")

MESES = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]
CENTRO_SP = (-23.56, -46.64)
FAIXAS_VALOR = [0, 100_000, 200_000, 300_000, 400_000, 500_000, 750_000, 1_000_000,
                1_500_000, 2_000_000, 3_000_000, 5_000_000, 10_000_000, None]


def num(v: int) -> str:
    return f"{v:,}".replace(",", ".")


def brl(v: float | None) -> str:
    if v is None or pd.isna(v):
        return "–"
    return f"R$ {v:,.0f}".replace(",", ".")


@st.cache_resource
def con():
    return conectar()


@st.cache_data
def opcoes() -> dict:
    c = con()
    return {
        "anos": [r[0] for r in c.execute("select distinct ano from transacoes order by 1").fetchall()],
        "tipos": [r[0] for r in c.execute(
            "select tipo_imovel from transacoes where compra_venda group by 1 order by count(*) desc"
        ).fetchall()],
        "distritos": [r[0] for r in c.execute(
            "select distinct distrito from transacoes where distrito is not null order by 1"
        ).fetchall()],
    }


@st.cache_data(show_spinner="Montando o mapa...")
def pontos(filtros_json: str, max_locais: int):
    return montar_pontos(con(), Filtros(**json.loads(filtros_json)), max_locais)


@st.cache_data
def indicadores(filtros_json: str) -> dict:
    f = Filtros(**json.loads(filtros_json))
    where, params = f.where()
    r = con().execute(f"""
        select count(*) n, median(valor_transacao) valor, median(preco_m2) m2,
               avg(na_planta::int) planta
        from transacoes where {where}
    """, params).fetchone()
    return {"n": r[0], "valor": r[1], "m2": r[2], "planta": r[3]}


@st.cache_data
def tabela(filtros_json: str, limite: int) -> pd.DataFrame:
    f = Filtros(**json.loads(filtros_json))
    where, params = f.where()
    return con().execute(f"""
        select data_transacao as "Data", valor_transacao as "Valor (R$)",
               round(preco_m2) as "R$/m²", area_construida_m2 as "Área (m²)",
               tipo_imovel as "Tipo", logradouro as "Logradouro", numero as "Nº",
               complemento as "Complemento", distrito as "Distrito",
               na_planta as "Na planta", natureza_descricao as "Natureza",
               tipo_financiamento as "Financiamento", sql_formatado as "SQL",
               geo_precisao as "Localização"
        from transacoes where {where}
        order by data_transacao desc nulls last limit {int(limite)}
    """, params).df()


# ---------------------------------------------------------------- filtros (barra lateral)
op = opcoes()
with st.sidebar:
    st.header("Filtros")
    anos = st.multiselect("Ano (pagamento do ITBI)", op["anos"], default=op["anos"][-1:])
    meses = st.multiselect("Meses", list(range(1, 13)), format_func=lambda m: MESES[m - 1],
                           placeholder="Todos")
    tipos = st.multiselect("Tipo de imóvel", op["tipos"], placeholder="Todos")
    distritos = st.multiselect("Distrito", op["distritos"], placeholder="Todos",
                               format_func=str.title)
    vmin, vmax = st.select_slider(
        "Valor da transação", options=FAIXAS_VALOR, value=(FAIXAS_VALOR[0], FAIXAS_VALOR[-1]),
        format_func=lambda v: "sem limite" if v is None else brl(v),
    )
    st.divider()
    incluir_planta = st.checkbox(
        "Incluir vendas na planta", value=True,
        help="Lançamentos registrados no SQL do terreno do empreendimento: têm valor, mas não "
             "R$/m². Desmarque para médias que comparem só imóveis prontos.",
    )
    incluir_outliers = st.checkbox("Incluir valores fora da curva", value=False)
    so_cv = st.checkbox("Só compra e venda", value=True,
                        help="Desmarque para ver também dação, arrematação, permuta etc.")
    max_locais = st.slider("Máximo de locais no mapa", 2_000, 40_000, 15_000, step=1_000,
                           help="Locais com venda mais recente primeiro. Mais pontos = mapa "
                                "mais lento.")

filtros = Filtros(
    anos=anos or None, meses=meses or None, tipos=tipos or None, distritos=distritos or None,
    valor_min=float(vmin) if vmin else None, valor_max=float(vmax) if vmax else None,
    incluir_na_planta=incluir_planta, incluir_outliers=incluir_outliers,
    apenas_compra_venda=so_cv,
)
fj = json.dumps(asdict(filtros), sort_keys=True)

# ---------------------------------------------------------------- indicadores
st.title("Mapa SP Imóveis")
ind = indicadores(fj)
c1, c2, c3, c4 = st.columns(4)
c1.metric("Vendas", num(ind["n"]))
c2.metric("Valor mediano", brl(ind["valor"]))
c3.metric("R$/m² mediano", brl(ind["m2"]), help="Só imóveis prontos (vendas na planta não têm "
          "área). A área do IPTU inclui a parte das áreas comuns.")
c4.metric("Na planta", "–" if ind["planta"] is None else f"{ind['planta']:.0%}")

aba_mapa, aba_tabela = st.tabs(["Mapa", "Tabela"])

# ---------------------------------------------------------------- mapa
with aba_mapa:
    if not ind["n"]:
        st.info("Nenhuma venda com esses filtros.")
    else:
        p = pontos(fj, max_locais)
        if p.total_locais > len(p.linhas):
            st.caption(
                f"Mostrando os {num(len(p.linhas))} locais com venda mais recente, de "
                f"{num(p.total_locais)}. Filtre por distrito, período ou tipo para ver todos."
            )

        m = folium.Map(location=CENTRO_SP, zoom_start=11, tiles=None,
                       prefer_canvas=True, control_scale=True)
        folium.TileLayer("OpenStreetMap", name="OpenStreetMap (detalhado)", show=False).add_to(m)
        folium.TileLayer("Esri.WorldGrayCanvas", name="Mapa cinza", max_native_zoom=16,
                         max_zoom=19, show=True).add_to(m)
        m.get_root().header.add_child(folium.Element(POPUP_CSS))
        FastMarkerCluster(
            data=p.linhas, callback=CALLBACK_JS, name="Vendas",
            disableClusteringAtZoom=16, maxClusterRadius=45, chunkedLoading=True,
            showCoverageOnHover=False, icon_create_function=CLUSTER_JS,
        ).add_to(m)
        folium.LayerControl(position="topright").add_to(m)
        if distritos and p.linhas:
            lats = [r[0] for r in p.linhas]
            lons = [r[1] for r in p.linhas]
            m.fit_bounds([[min(lats), min(lons)], [max(lats), max(lons)]])

        st_folium(m, height=680, use_container_width=True, returned_objects=[], key="mapa")

        # legenda (cor = R$/m² mediano do local; tamanho = número de vendas)
        if p.cortes:
            limites = [None, *p.cortes, None]
            itens = []
            for i, cor in enumerate(CORES):
                lo, hi = limites[i], limites[i + 1]
                txt = (f"até {brl(hi)}" if lo is None else
                       f"acima de {brl(lo)}" if hi is None else f"{brl(lo)} – {brl(hi)}")
                itens.append(f"<span class='lg'><i style='background:{cor}'></i>{txt}</span>")
            itens.append(f"<span class='lg'><i style='background:{COR_SEM_M2}'></i>"
                         "sem R$/m² (na planta, terreno)</span>")
            st.markdown(
                "<style>.lg{display:inline-flex;align-items:center;gap:6px;margin:0 14px 4px 0;"
                "font-size:13px}.lg i{width:12px;height:12px;border-radius:50%;"
                "display:inline-block}</style>"
                "<div><b style='font-size:13px;margin-right:10px'>R$/m² mediano do local</b>"
                + "".join(itens) + "</div>"
                "<div style='font-size:12px;color:#52514e'>Bolinhas maiores = mais vendas no "
                "mesmo prédio/lote. Clique numa bolinha para ver as vendas.</div>",
                unsafe_allow_html=True,
            )

# ---------------------------------------------------------------- tabela
with aba_tabela:
    LIMITE = 5_000
    df = tabela(fj, LIMITE)
    st.caption(f"{num(len(df))} vendas mais recentes (máx. {num(LIMITE)}).")
    st.dataframe(
        df, width="stretch", hide_index=True, height=600,
        column_config={
            "Data": st.column_config.DateColumn(format="DD/MM/YYYY"),
            "Valor (R$)": st.column_config.NumberColumn(format="localized"),
            "R$/m²": st.column_config.NumberColumn(format="localized"),
        },
    )
    st.download_button("Baixar CSV", df.to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig"),
                       file_name="vendas_itbi.csv", mime="text/csv")
