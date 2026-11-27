"""Fase 4: localiza cada transação no mapa a partir do SQL e do endereço.

Entrada: data/processed/transacoes/ano=AAAA/dados.parquet  (itbi.clean)
         data/geo/lotes.parquet, data/geo/quadras.parquet   (itbi.geosampa)
Saída:   data/processed/final/ano=AAAA/dados.parquet

Ordem de tentativa (coluna `geo_precisao`):
  1. lote      - SQL exato (setor+quadra+lote) num lote fiscal não condominial
  2. endereco  - mesmo setor+quadra e mesmo logradouro+número (condomínios: o SQL da
                 unidade não existe na camada de lotes, só o polígono do prédio)
  3. endereco_aprox - mesmo setor+quadra+logradouro e: único condomínio dessa rua na
                 quadra (polígonos de condomínio muitas vezes vêm sem número; e na venda
                 na planta o lote antigo já virou condomínio), ou lote com o número mais
                 próximo (até 30 de diferença)
  4. quadra    - ponto da quadra fiscal (setor+quadra), precisão ~100 m
  5. setor     - média das quadras do setor, precisão ~1 km
  6. nao_localizado

Uso:
    uv run python -m itbi.geocode
    uv run python -m itbi.geocode --anos 2025
"""

from __future__ import annotations

import argparse
import sys
import time

import duckdb
import pandas as pd

from itbi.clean import TRANSACOES_DIR
from itbi.config import PROCESSED_DIR
from itbi.geosampa import LOTES, QUADRAS, normalizar_logradouro

FINAL_DIR = PROCESSED_DIR / "final"
PRECISOES = ["lote", "endereco", "endereco_aprox", "quadra", "setor", "nao_localizado"]
NUMERO_DESCONHECIDO = 99999  # o IPTU usa 99999 quando o imóvel não tem número
DIF_MAX_NUMERO = 30


def preparar_referencias(con: duckdb.DuckDBPyConnection) -> None:
    """Cria as tabelas de busca (uma linha por chave) a partir de lotes e quadras."""
    con.execute(f"create or replace table lotes as select * from read_parquet('{LOTES.as_posix()}')")
    con.execute(f"create or replace table quadras as select * from read_parquet('{QUADRAS.as_posix()}')")
    con.execute("""
        create or replace table ref_lote as
        select setor, quadra, lote,
               any_value(lat) lat, any_value(lon) lon,
               any_value(distrito) distrito, any_value(subprefeitura) subprefeitura,
               any_value(regiao) regiao
        from lotes where condominio = '00' and lote <> '0000'
        group by all
    """)
    # Vários lotes podem ter o mesmo endereço: prefere o condomínio, depois o menor lote.
    con.execute("""
        create or replace table ref_endereco as
        select setor, quadra, logradouro_norm, numero,
               arg_min(lat, ordem) lat, arg_min(lon, ordem) lon,
               arg_min(distrito, ordem) distrito, arg_min(subprefeitura, ordem) subprefeitura,
               arg_min(regiao, ordem) regiao
        from (select *, (case when condominio <> '00' then '0' else '1' end) || lote as ordem
              from lotes where logradouro_norm is not null and numero is not null)
        group by setor, quadra, logradouro_norm, numero
    """)
    con.execute("""
        create or replace table ref_condominio_rua as
        select setor, quadra, logradouro_norm,
               any_value(lat) lat, any_value(lon) lon, any_value(distrito) distrito,
               any_value(subprefeitura) subprefeitura, any_value(regiao) regiao
        from lotes where condominio <> '00' and logradouro_norm is not null
        group by setor, quadra, logradouro_norm
        having count(*) = 1
    """)
    con.execute("""
        create or replace table ref_numerado as
        select setor, quadra, logradouro_norm, numero, lat, lon, distrito, subprefeitura, regiao
        from lotes
        where logradouro_norm is not null and numero is not null and numero <> 99999
    """)
    con.execute("""
        create or replace table ref_quadra as
        select setor, quadra, any_value(lat) lat, any_value(lon) lon,
               any_value(distrito) distrito, any_value(subprefeitura) subprefeitura,
               any_value(regiao) regiao
        from quadras group by setor, quadra
    """)
    con.execute("""
        create or replace table ref_setor as
        select setor, avg(lat) lat, avg(lon) lon,
               mode(distrito) distrito, mode(subprefeitura) subprefeitura, mode(regiao) regiao
        from quadras group by setor
    """)


def geocodificar(con: duckdb.DuckDBPyConnection, df: pd.DataFrame) -> pd.DataFrame:
    t = df.copy()
    t["_rid"] = range(len(t))
    t["_logr"] = normalizar_logradouro(t["logradouro"])
    con.register("t_in", t[["_rid", "setor", "quadra", "lote", "_logr", "numero"]])
    geo = con.execute(f"""
        with prox as (  -- lote da mesma rua/quadra com o número mais próximo
            select t._rid, arg_min(struct_pack(n.lat, n.lon, n.distrito, n.subprefeitura, n.regiao),
                                   abs(n.numero - t.numero)) as p
            from t_in t join ref_numerado n
              on n.setor = t.setor and n.quadra = t.quadra and n.logradouro_norm = t._logr
            where t.numero is not null and t.numero <> {NUMERO_DESCONHECIDO}
              and abs(n.numero - t.numero) <= {DIF_MAX_NUMERO}
            group by t._rid
        ),
        aprox as (
            select t._rid,
              coalesce(c.lat, x.p.lat) lat, coalesce(c.lon, x.p.lon) lon,
              coalesce(c.distrito, x.p.distrito) distrito,
              coalesce(c.subprefeitura, x.p.subprefeitura) subprefeitura,
              coalesce(c.regiao, x.p.regiao) regiao
            from t_in t
            left join ref_condominio_rua c on c.setor = t.setor and c.quadra = t.quadra
                                           and c.logradouro_norm = t._logr
            left join prox x on x._rid = t._rid
        )
        select t._rid,
          coalesce(l.lat, e.lat, a.lat, q.lat, s.lat) as lat,
          coalesce(l.lon, e.lon, a.lon, q.lon, s.lon) as lon,
          case when l.lat is not null then 'lote'
               when e.lat is not null then 'endereco'
               when a.lat is not null then 'endereco_aprox'
               when q.lat is not null then 'quadra'
               when s.lat is not null then 'setor'
               else 'nao_localizado' end as geo_precisao,
          coalesce(l.distrito, e.distrito, a.distrito, q.distrito, s.distrito) as distrito,
          coalesce(l.subprefeitura, e.subprefeitura, a.subprefeitura, q.subprefeitura,
                   s.subprefeitura) as subprefeitura,
          coalesce(l.regiao, e.regiao, a.regiao, q.regiao, s.regiao) as regiao
        from t_in t
        left join ref_lote l on l.setor = t.setor and l.quadra = t.quadra and l.lote = t.lote
        left join ref_endereco e on e.setor = t.setor and e.quadra = t.quadra
                                 and e.logradouro_norm = t._logr and e.numero = t.numero
        left join aprox a on a._rid = t._rid
        left join ref_quadra q on q.setor = t.setor and q.quadra = t.quadra
        left join ref_setor s on s.setor = t.setor
        order by t._rid
    """).df()
    con.unregister("t_in")
    out = t.drop(columns=["_rid", "_logr"]).reset_index(drop=True)
    for c in ("lat", "lon"):
        out[c] = geo[c].astype("Float64")
    out["geo_precisao"] = pd.Categorical(geo["geo_precisao"], categories=PRECISOES)
    for c in ("distrito", "subprefeitura", "regiao"):
        out[c] = geo[c].astype("string")
    return out


def anos_disponiveis() -> list[int]:
    return sorted(
        int(p.name.split("=")[1])
        for p in TRANSACOES_DIR.glob("ano=*")
        if (p / "dados.parquet").exists()
    )


def main(argv: list[str] | None = None) -> int:
    from itbi.download import parse_anos

    ap = argparse.ArgumentParser(description="Geolocaliza as transações pelo SQL/endereço.")
    ap.add_argument("--anos", default="todos")
    args = ap.parse_args(argv)

    if not LOTES.exists():
        print("Camadas do GeoSampa ausentes. Rode antes: uv run python -m itbi.geosampa")
        return 1
    disp = anos_disponiveis()
    anos = [a for a in parse_anos(args.anos, disp) if a in disp]
    if not anos:
        print("Nada para geolocalizar. Rode antes: uv run python -m itbi.clean")
        return 1

    con = duckdb.connect()
    t0 = time.perf_counter()
    preparar_referencias(con)
    print(f"Referências carregadas ({time.perf_counter() - t0:.1f}s)")

    for ano in anos:
        t0 = time.perf_counter()
        df = pd.read_parquet(TRANSACOES_DIR / f"ano={ano}" / "dados.parquet")
        out = geocodificar(con, df)
        destino = FINAL_DIR / f"ano={ano}"
        destino.mkdir(parents=True, exist_ok=True)
        out.to_parquet(destino / "dados.parquet", index=False)

        cv = out[out["compra_venda"]]
        pct = cv["geo_precisao"].value_counts(normalize=True).reindex(PRECISOES).fillna(0)
        print(f"{ano}: {len(cv):,} compra e venda | " + "  ".join(
            f"{k} {v:.1%}" for k, v in pct.items()) + f" ({time.perf_counter() - t0:.1f}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
