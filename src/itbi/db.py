"""Consultas DuckDB sobre as transações (data/processed/final; se ainda não houver, transacoes).

Os filtros de negócio ficam aqui, como opções, para o app e os relatórios:
- apenas_compra_venda   (padrão: True)
- incluir_na_planta     (padrão: True; use False em médias/relatórios por região)
- incluir_outliers      (padrão: False)

Uso (relatório rápido no terminal):
    uv run python -m itbi.db resumo --por tipo_imovel --anos 2025
    uv run python -m itbi.db resumo --por distrito --anos 2022-2025 --sem-planta --top 20
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass

import duckdb
import pandas as pd

from itbi.clean import TRANSACOES_DIR
from itbi.geocode import FINAL_DIR

AGRUPAVEIS = {
    "ano", "mes_ref", "tipo_imovel", "bairro", "setor", "natureza_descricao", "cep",
    "distrito", "subprefeitura", "regiao", "geo_precisao",
}


@dataclass
class Filtros:
    anos: list[int] | None = None
    apenas_compra_venda: bool = True
    incluir_na_planta: bool = True
    incluir_outliers: bool = False
    tipos: list[str] | None = None
    distritos: list[str] | None = None
    meses: list[int] | None = None  # mês de referência (pagamento do ITBI)
    valor_min: float | None = None
    valor_max: float | None = None

    def where(self) -> tuple[str, list]:
        cond, params = ["true"], []

        def em(coluna: str, valores: list | None) -> None:
            if valores:
                cond.append(f"{coluna} in ({', '.join('?' * len(valores))})")
                params.extend(valores)

        em("ano", self.anos)
        em("mes_ref", self.meses)
        em("tipo_imovel", self.tipos)
        em("distrito", self.distritos)
        if self.apenas_compra_venda:
            cond.append("compra_venda")
        if not self.incluir_na_planta:
            cond.append("not na_planta")
        if not self.incluir_outliers:
            cond.append("not outlier")
        if self.valor_min is not None:
            cond.append("valor_transacao >= ?")
            params.append(self.valor_min)
        if self.valor_max is not None:
            cond.append("valor_transacao <= ?")
            params.append(self.valor_max)
        return " and ".join(cond), params


def conectar() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    base = FINAL_DIR if any(FINAL_DIR.glob("ano=*/dados.parquet")) else TRANSACOES_DIR
    padrao = (base / "*" / "dados.parquet").as_posix()
    con.execute(
        f"create view transacoes as select * from read_parquet('{padrao}', hive_partitioning=true)"
    )
    return con


def transacoes(con: duckdb.DuckDBPyConnection, f: Filtros, limite: int | None = None) -> pd.DataFrame:
    where, params = f.where()
    sql = f"select * from transacoes where {where}"
    if limite:
        sql += f" limit {int(limite)}"
    return con.execute(sql, params).df()


def resumo(con: duckdb.DuckDBPyConnection, por: str, f: Filtros, minimo: int = 1) -> pd.DataFrame:
    if por not in AGRUPAVEIS:
        raise ValueError(f"--por deve ser um de {sorted(AGRUPAVEIS)}")
    where, params = f.where()
    sql = f"""
        select {por},
               count(*)                         as vendas,
               median(valor_transacao)          as valor_mediano,
               median(preco_m2)                 as preco_m2_mediano,
               count(preco_m2)                  as vendas_com_m2,
               avg(na_planta::int)              as pct_na_planta
        from transacoes where {where}
        group by {por} having count(*) >= ?
        order by {por if por in ("ano", "mes_ref") else "vendas desc"}
    """
    return con.execute(sql, params + [minimo]).df()


def main(argv: list[str] | None = None) -> int:
    from itbi.download import parse_anos

    ap = argparse.ArgumentParser(description="Relatórios rápidos das transações.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("resumo", help="agrega por uma coluna")
    r.add_argument("--por", default="tipo_imovel", choices=sorted(AGRUPAVEIS))
    r.add_argument("--anos", default=None)
    r.add_argument("--sem-planta", action="store_true", help="exclui vendas na planta")
    r.add_argument("--com-outliers", action="store_true", help="inclui outliers")
    r.add_argument("--todas-naturezas", action="store_true", help="não só compra e venda")
    r.add_argument("--minimo", type=int, default=1, help="mínimo de vendas por grupo")
    r.add_argument("--top", type=int, default=30)
    args = ap.parse_args(argv)

    con = conectar()
    anos = parse_anos(args.anos, []) if args.anos else None
    f = Filtros(
        anos=anos,
        apenas_compra_venda=not args.todas_naturezas,
        incluir_na_planta=not args.sem_planta,
        incluir_outliers=args.com_outliers,
    )
    df = resumo(con, args.por, f, args.minimo).head(args.top)

    def reais(v: float) -> str:
        return "-" if pd.isna(v) else f"R$ {v:,.0f}".replace(",", ".")

    df["valor_mediano"] = df["valor_mediano"].map(reais)
    df["preco_m2_mediano"] = df["preco_m2_mediano"].map(reais)
    df["pct_na_planta"] = df["pct_na_planta"].map("{:.0%}".format)
    print(df.to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
