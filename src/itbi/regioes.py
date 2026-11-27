"""Fase 6: visão agregada por região (distrito / subprefeitura) e séries no tempo."""

from __future__ import annotations

from dataclasses import replace

import duckdb
import geopandas as gpd
import pandas as pd

from itbi.db import Filtros
from itbi.geosampa import DISTRITOS, SUBPREFEITURAS

NIVEIS = {"distrito": DISTRITOS, "subprefeitura": SUBPREFEITURAS}

# Rampa sequencial azul (7 classes) para o coroplético: o passo mais claro pode
# "sumir" no fundo, o contorno dos polígonos mantém as regiões visíveis.
CORES_COROPLETICO = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"]
COR_SEM_DADOS = "#e6e5e0"
# Linhas: 4 primeiros slots categóricos (ordem fixa) + cidade em cinza tracejado.
CORES_SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"]
COR_CIDADE = "#8a8984"
MAX_REGIOES_SERIE = len(CORES_SERIES)

METRICAS = {
    "preco_m2": "R$/m² mediano",
    "vendas": "Número de vendas",
    "valor": "Valor mediano",
}


def geometrias(nivel: str, tolerancia_m: float = 25) -> gpd.GeoDataFrame:
    """Polígonos em WGS84, simplificados (~25 m) para o mapa carregar leve."""
    g = gpd.read_parquet(NIVEIS[nivel])
    g["geometry"] = g.geometry.simplify(tolerancia_m, preserve_topology=True)
    g = g.to_crs(4326)
    return g[[nivel, "geometry"]].rename(columns={nivel: "regiao_nome"})


def agregado(con: duckdb.DuckDBPyConnection, f: Filtros, nivel: str) -> pd.DataFrame:
    """Uma linha por região. Se houver um único ano filtrado, inclui variação vs ano anterior."""
    where, params = f.where()
    df = con.execute(f"""
        select {nivel} as regiao_nome,
               count(*) vendas,
               median(valor_transacao) valor,
               median(preco_m2) preco_m2,
               count(preco_m2) vendas_m2,
               avg(na_planta::int) pct_planta
        from transacoes where {where} and {nivel} is not null
        group by 1
    """, params).df()

    if f.anos and len(f.anos) == 1:
        anterior = replace(f, anos=[f.anos[0] - 1])
        w2, p2 = anterior.where()
        ant = con.execute(f"""
            select {nivel} as regiao_nome, median(preco_m2) preco_m2_ant, count(preco_m2) n_ant
            from transacoes where {w2} and {nivel} is not null group by 1
        """, p2).df()
        if len(ant):
            df = df.merge(ant, on="regiao_nome", how="left")
            ok = (df["n_ant"] >= 30) & (df["vendas_m2"] >= 30)
            df["variacao_m2"] = (df["preco_m2"] / df["preco_m2_ant"] - 1).where(ok)
            df = df.drop(columns=["preco_m2_ant", "n_ant"])
    return df.sort_values("preco_m2", ascending=False, na_position="last").reset_index(drop=True)


def cortes(valores: pd.Series, n: int = len(CORES_COROPLETICO)) -> list[float]:
    v = valores.dropna()
    if len(v) < n:
        return sorted(v.unique().tolist())[1:]
    return [float(v.quantile(i / n)) for i in range(1, n)]


def cor_classe(valor: float | None, limites: list[float]) -> str:
    if valor is None or pd.isna(valor):
        return COR_SEM_DADOS
    for i, c in enumerate(limites):
        if valor < c:
            return CORES_COROPLETICO[i]
    return CORES_COROPLETICO[min(len(limites), len(CORES_COROPLETICO) - 1)]


def serie(
    con: duckdb.DuckDBPyConnection, f: Filtros, nivel: str, regioes: list[str], periodo: str
) -> pd.DataFrame:
    """Série no tempo (anual ou mensal) da cidade toda + regiões escolhidas.

    Ignora o filtro de ano/mês: a série mostra todo o histórico com os demais filtros.
    """
    base = replace(f, anos=None, meses=None, distritos=None)
    where, params = base.where()
    data = "make_date(ano::int, 1, 1)" if periodo == "ano" else "make_date(ano::int, mes_ref, 1)"
    sel = ", ".join("?" * len(regioes)) if regioes else "null"
    df = con.execute(f"""
        select {data} as periodo,
               case when {nivel} in ({sel}) then {nivel} else 'Cidade toda' end as serie,
               median(preco_m2) preco_m2, count(*) vendas, median(valor_transacao) valor
        from transacoes where {where}
        group by grouping sets ((periodo), (periodo, serie))
        order by periodo
    """, [*regioes, *params]).df()
    # grouping sets: linha só com período = cidade toda; com série = regiões escolhidas
    cidade = df[df["serie"].isna()].assign(serie="Cidade toda")
    regs = df[df["serie"].notna() & (df["serie"] != "Cidade toda")]
    return pd.concat([cidade, regs], ignore_index=True)


def pontos_calor(con: duckdb.DuckDBPyConnection, f: Filtros, limite: int = 150_000) -> list:
    where, params = f.where()
    return con.execute(f"""
        select * from (
            select round(lat, 5) lat, round(lon, 5) lon from transacoes
            where {where} and lat is not null
        ) using sample {int(limite)} rows (reservoir, 42)
    """, params).fetchall()
