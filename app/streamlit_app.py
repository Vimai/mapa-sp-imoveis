"""Mapa SP Imóveis: transações de ITBI no mapa, estilo portal imobiliário.

Rodar:  uv run streamlit run app/streamlit_app.py
"""

from __future__ import annotations

import itertools
import json
from dataclasses import asdict, replace

import folium
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from folium.plugins import FastMarkerCluster, HeatMap
from streamlit_folium import st_folium

from itbi import regioes as rg
from itbi.db import Filtros, conectar
from itbi.mapa import (
    CALLBACK_JS,
    CLUSTER_JS,
    COR_SEM_M2,
    CORES,
    POPUP_CSS,
    montar_pontos,
    nome_proprio,
)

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


def afastar_rotulos(ys: list[float], dist: float) -> list[float]:
    """Desloca verticalmente rótulos de fim de linha para não se sobreporem."""
    ordem = sorted(range(len(ys)), key=lambda i: ys[i])
    out = list(ys)
    for a, b in itertools.pairwise(ordem):
        if out[b] - out[a] < dist:
            out[b] = out[a] + dist
    return out


@st.cache_data
def meses_por_ano() -> dict[int, int]:
    return dict(con().execute(
        "select ano, count(distinct mes_ref) from transacoes group by ano").fetchall())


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


@st.cache_data
def geometrias(nivel: str):
    return rg.geometrias(nivel)


@st.cache_data
def agregado(filtros_json: str, nivel: str) -> pd.DataFrame:
    return rg.agregado(con(), Filtros(**json.loads(filtros_json)), nivel)


@st.cache_data
def serie(filtros_json: str, nivel: str, regioes: tuple[str, ...], periodo: str) -> pd.DataFrame:
    return rg.serie(con(), Filtros(**json.loads(filtros_json)), nivel, list(regioes), periodo)


@st.cache_data(show_spinner="Calculando o mapa de calor...")
def pontos_calor(filtros_json: str) -> list:
    return rg.pontos_calor(con(), Filtros(**json.loads(filtros_json)))


def mapa_base(zoom: int = 11) -> folium.Map:
    m = folium.Map(location=CENTRO_SP, zoom_start=zoom, tiles=None, prefer_canvas=True,
                   control_scale=True)
    folium.TileLayer("OpenStreetMap", name="OpenStreetMap (detalhado)", show=False).add_to(m)
    folium.TileLayer("Esri.WorldGrayCanvas", name="Mapa cinza", max_native_zoom=16,
                     max_zoom=19, show=True).add_to(m)
    return m


def legenda_html(titulo: str, itens: list[tuple[str, str]], nota: str = "") -> str:
    spans = "".join(
        f"<span class='lg'><i style='background:{cor}'></i>{txt}</span>" for cor, txt in itens
    )
    nota_html = f"<div style='font-size:12px;opacity:.75'>{nota}</div>" if nota else ""
    return (
        "<style>.lg{display:inline-flex;align-items:center;gap:6px;margin:0 14px 4px 0;"
        "font-size:13px}.lg i{width:12px;height:12px;border-radius:50%;display:inline-block;"
        "border:1px solid rgba(0,0,0,.15)}</style>"
        f"<div><b style='font-size:13px;margin-right:10px'>{titulo}</b>{spans}</div>{nota_html}"
    )


def fmt_metrica(metrica: str, v: float | None) -> str:
    if v is None or pd.isna(v):
        return "–"
    return num(int(v)) if metrica == "vendas" else brl(v)


# ---------------------------------------------------------------- filtros (barra lateral)
op = opcoes()
with st.sidebar:
    st.header("Filtros")
    anos = st.multiselect("Ano (pagamento do ITBI)", op["anos"], default=op["anos"][-1:])
    meses = st.multiselect("Meses", list(range(1, 13)), format_func=lambda m: MESES[m - 1],
                           placeholder="Todos")
    tipos = st.multiselect("Tipo de imóvel", op["tipos"], placeholder="Todos")
    distritos = st.multiselect("Distrito", op["distritos"], placeholder="Todos",
                               format_func=nome_proprio)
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

aba_mapa, aba_regioes, aba_evolucao, aba_tabela = st.tabs(
    ["Mapa de vendas", "Regiões", "Evolução", "Tabela"]
)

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

        m = mapa_base()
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
            bordas = [None, *p.cortes, None]
            itens = []
            for i, cor in enumerate(CORES):
                lo, hi = bordas[i], bordas[i + 1]
                txt = (f"até {brl(hi)}" if lo is None else
                       f"acima de {brl(lo)}" if hi is None else f"{brl(lo)} – {brl(hi)}")
                itens.append((cor, txt))
            itens.append((COR_SEM_M2, "sem R$/m² (na planta, terreno)"))
            st.markdown(legenda_html(
                "R$/m² mediano do local", itens,
                "Bolinhas maiores = mais vendas no mesmo prédio/lote. Clique numa bolinha para "
                "ver as vendas."), unsafe_allow_html=True)

# ---------------------------------------------------------------- regiões
with aba_regioes:
    # O mapa de regiões mostra a cidade toda: ignora o filtro de distrito.
    fr = replace(filtros, distritos=None)
    frj = json.dumps(asdict(fr), sort_keys=True)
    c1, c2, c3 = st.columns(3)
    nivel = c1.radio("Nível", ["distrito", "subprefeitura"], horizontal=True,
                     format_func=str.capitalize)
    metrica = c2.selectbox("Cor por", list(rg.METRICAS), format_func=rg.METRICAS.get)
    calor = c3.toggle("Mapa de calor das vendas", value=False,
                      help="Densidade de vendas (até 150 mil pontos), por cima das regiões.")

    MIN_VENDAS = 30
    ag = agregado(frj, nivel)
    base_n = ag["vendas_m2"] if metrica == "preco_m2" else ag["vendas"]
    valores = ag[metrica].where(base_n >= MIN_VENDAS)
    limites = rg.cortes(valores)
    valor_por_regiao = dict(zip(ag["regiao_nome"], valores, strict=True))
    dados = ag.set_index("regiao_nome")

    def texto(nome: str, col: str, fmt) -> str:
        if nome in dados.index and col in dados and not pd.isna(dados.at[nome, col]):
            return fmt(dados.at[nome, col])
        return "–"

    geo = geometrias(nivel).copy()
    geo["cor"] = geo["regiao_nome"].map(lambda n: rg.cor_classe(valor_por_regiao.get(n), limites))
    geo["nome"] = geo["regiao_nome"].map(nome_proprio)
    geo["t_vendas"] = geo["regiao_nome"].map(lambda n: texto(n, "vendas", lambda v: num(int(v))))
    geo["t_valor"] = geo["regiao_nome"].map(lambda n: texto(n, "valor", brl))
    geo["t_m2"] = geo["regiao_nome"].map(lambda n: texto(n, "preco_m2", brl))
    campos = ["nome", "t_vendas", "t_valor", "t_m2"]
    rotulos = ["", "Vendas", "Valor mediano", "R$/m² mediano"]
    if "variacao_m2" in ag:
        geo["t_var"] = geo["regiao_nome"].map(
            lambda n: texto(n, "variacao_m2", lambda v: f"{v:+.1%}".replace(".", ",")))
        campos.append("t_var")
        rotulos.append("R$/m² vs ano anterior")

    col_mapa, col_rank = st.columns([5, 4])
    with col_mapa:
        m = mapa_base(zoom=10)
        folium.GeoJson(
            geo.to_json(), name=nivel.capitalize(),
            # Com o mapa de calor ligado, só o contorno das regiões (senão é azul sobre azul).
            style_function=lambda ft: {"fillColor": ft["properties"]["cor"],
                                       "fillOpacity": 0.0 if calor else 0.75,
                                       "color": "#52514e", "weight": 1.2 if calor else 0.8},
            highlight_function=lambda ft: {"weight": 2.5, "color": "#0b0b0b", "fillOpacity": 0.85},
            tooltip=folium.GeoJsonTooltip(fields=campos, aliases=rotulos, sticky=True),
        ).add_to(m)
        if calor:
            HeatMap(
                pontos_calor(frj), name="Mapa de calor", radius=9, blur=12, min_opacity=0.25,
                gradient={0.2: "#cde2fb", 0.45: "#86b6ef", 0.65: "#3987e5", 0.85: "#1c5cab",
                          1.0: "#0d366b"},
            ).add_to(m)
        folium.LayerControl(position="topright").add_to(m)
        st_folium(m, height=620, use_container_width=True, returned_objects=[],
                  key=f"regioes_{nivel}")

        if limites:
            bordas = [None, *limites, None]
            itens = []
            for i, lo in enumerate(bordas[:-1]):
                hi = bordas[i + 1]
                txt = (f"até {fmt_metrica(metrica, hi)}" if lo is None else
                       f"{fmt_metrica(metrica, lo)} ou mais" if hi is None else
                       f"{fmt_metrica(metrica, lo)} – {fmt_metrica(metrica, hi)}")
                itens.append((rg.CORES_COROPLETICO[i], txt))
            itens.append((rg.COR_SEM_DADOS, f"menos de {MIN_VENDAS} vendas"))
            nota = "Passe o mouse sobre uma região para ver os números."
            if metrica == "preco_m2":
                nota += " R$/m² só considera imóveis prontos (vendas na planta não têm área)."
            if calor:
                st.caption("Mapa de calor: regiões mais escuras concentram mais vendas. Desligue "
                           "para ver as cores por região.")
            else:
                st.markdown(legenda_html(rg.METRICAS[metrica], itens, nota),
                            unsafe_allow_html=True)

    with col_rank:
        st.markdown("**Ranking por R$/m² mediano**")
        rank = ag.assign(nome=ag["regiao_nome"].map(nome_proprio))
        rank["preco_m2"] = rank["preco_m2"].round(0)
        rank["valor"] = rank["valor"].round(0)
        cols = {"nome": nivel.capitalize(), "preco_m2": "R$/m²", "vendas": "Vendas"}
        if "variacao_m2" in rank:
            cols["variacao_m2"] = "Var. ano"
            rank["variacao_m2"] = (rank["variacao_m2"] * 100).round(1)
        st.dataframe(
            rank[list(cols)].rename(columns=cols), hide_index=True, height=620, width="stretch",
            column_config={
                nivel.capitalize(): st.column_config.TextColumn(width="medium"),
                "R$/m²": st.column_config.NumberColumn(format="localized", width="small"),
                "Valor mediano": st.column_config.NumberColumn(format="localized", width="small"),
                "Vendas": st.column_config.NumberColumn(format="localized", width="small"),
                "Var. ano": st.column_config.NumberColumn(
                    format="%+.1f%%", width="small",
                    help="Variação do R$/m² mediano contra o ano anterior"),
            },
        )
        if "variacao_m2" not in rank:
            st.caption("Selecione um único ano para ver a variação contra o ano anterior.")

# ---------------------------------------------------------------- evolução
with aba_evolucao:
    c1, c2, c3 = st.columns([2, 1, 1])
    nivel_ev = c2.radio("Nível da comparação", ["distrito", "subprefeitura"], horizontal=True,
                        format_func=str.capitalize, key="nivel_ev")
    nomes = sorted(geometrias(nivel_ev)["regiao_nome"].dropna().unique().tolist())
    padrao = [d for d in (distritos or []) if d in nomes][: rg.MAX_REGIOES_SERIE]
    escolhidas = c1.multiselect(
        f"Comparar com a cidade (até {rg.MAX_REGIOES_SERIE})", nomes, default=padrao,
        max_selections=rg.MAX_REGIOES_SERIE, format_func=nome_proprio, key=f"ev_{nivel_ev}",
        placeholder="Escolha regiões",
    )
    periodo = c3.radio("Período", ["ano", "mes"], horizontal=True,
                       format_func={"ano": "Anual", "mes": "Mensal"}.get)
    mpa = meses_por_ano()
    ultimo = max(mpa)
    parcial = f" {ultimo} tem só {mpa[ultimo]} meses." if mpa[ultimo] < 12 else ""
    st.caption("Mostra todo o histórico baixado: os filtros de ano, mês e distrito não se "
               "aplicam aqui; os demais (tipo, valor, na planta...) sim. O período é o do "
               f"pagamento do ITBI.{parcial}")

    s_df = serie(fj, nivel_ev, tuple(escolhidas), periodo)
    cores = {"Cidade toda": rg.COR_CIDADE} | dict(zip(escolhidas, rg.CORES_SERIES, strict=False))
    fmt_x = "%Y" if periodo == "ano" else "%m/%Y"

    def grafico(col: str, titulo: str, prefixo: str, series: list[str]) -> go.Figure:
        fig = go.Figure()
        fins = []  # (nome, x, y) do último ponto de cada linha, para os rótulos diretos
        for nome in series:
            d = s_df[s_df["serie"] == nome].sort_values("periodo").dropna(subset=[col])
            if d.empty:
                continue
            rot = "Cidade toda" if nome == "Cidade toda" else nome_proprio(nome)
            if periodo == "ano" and mpa.get(ultimo, 12) < 12 and col == "vendas":
                d = d[d["periodo"].dt.year != ultimo]  # ano incompleto distorce o total
            fig.add_trace(go.Scatter(
                x=d["periodo"], y=d[col], name=rot, mode="lines+markers",
                line={"color": cores[nome], "width": 2,
                      "dash": "dash" if nome == "Cidade toda" else "solid"},
                marker={"size": 8 if periodo == "ano" else 4, "color": cores[nome],
                        "line": {"color": "#fcfcfb", "width": 1.5}},
                hovertemplate=f"{rot}: {prefixo}%{{y:,.0f}}<extra></extra>",
            ))
            if len(d):
                fins.append((rot, d["periodo"].iloc[-1], float(d[col].iloc[-1])))
        if fins:
            topo = max(y for *_, y in fins) or 1
            ys = afastar_rotulos([y for *_, y in fins], dist=topo * 0.06)
            for (rot, x, _), y in zip(fins, ys, strict=True):
                fig.add_annotation(x=x, y=y, text=rot, showarrow=False, xanchor="left",
                                   xshift=8, font={"size": 12, "color": "#0b0b0b"})
        fig.update_layout(
            title={"text": titulo, "font": {"size": 15}}, height=380, separators=",.",
            margin={"l": 10, "r": 130, "t": 50, "b": 10}, hovermode="x unified",
            plot_bgcolor="#fcfcfb", paper_bgcolor="rgba(0,0,0,0)",
            legend={"orientation": "h", "y": -0.18},
            yaxis={"gridcolor": "#e6e5e0", "zeroline": False, "tickprefix": prefixo,
                   "rangemode": "tozero"},
            xaxis={"showgrid": False, "hoverformat": fmt_x},
        )
        return fig

    st.plotly_chart(grafico("preco_m2", "R$/m² mediano", "R$ ", ["Cidade toda", *escolhidas]),
                    width="stretch")
    # Volume: a cidade (~200 mil/ano) achataria as regiões; com regiões escolhidas,
    # mostra só elas (o total da cidade está na tabela abaixo).
    series_vendas = escolhidas or ["Cidade toda"]
    titulo_vendas = "Número de vendas" + (" (regiões escolhidas)" if escolhidas else "")
    st.plotly_chart(grafico("vendas", titulo_vendas, "", series_vendas), width="stretch")
    with st.expander("Ver os números"):
        tab = s_df.pivot_table(index="periodo", columns="serie", values=["preco_m2", "vendas"])
        tab.index = tab.index.strftime(fmt_x)
        tab.columns = [f"{'R$/m²' if m == 'preco_m2' else 'Vendas'} · {nome_proprio(s)}"
                       for m, s in tab.columns]
        st.dataframe(tab.round(0), width="stretch")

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
