import duckdb
import pandas as pd

from itbi import regioes as rg
from itbi.db import Filtros


def _con():
    df = pd.DataFrame({
        "ano": [2024, 2024, 2025, 2025, 2025, 2025],
        "mes_ref": [1, 2, 1, 1, 2, 2],
        "distrito": ["A", "B", "A", "A", "B", "B"],
        "subprefeitura": ["X"] * 6,
        "valor_transacao": [100.0, 200.0, 150.0, 170.0, 300.0, 320.0],
        "preco_m2": [10.0, 20.0, 15.0, None, 30.0, 32.0],
        "compra_venda": [True] * 6,
        "na_planta": [False, False, False, True, False, False],
        "outlier": [False] * 6,
        "tipo_imovel": ["Apartamento"] * 6,
    })
    con = duckdb.connect()
    con.register("df", df)
    con.execute("create view transacoes as select * from df")
    return con


def test_cor_classe_e_cortes():
    lim = rg.cortes(pd.Series(range(1, 101)))
    assert len(lim) == len(rg.CORES_COROPLETICO) - 1
    assert rg.cor_classe(0, lim) == rg.CORES_COROPLETICO[0]
    assert rg.cor_classe(1000, lim) == rg.CORES_COROPLETICO[-1]
    assert rg.cor_classe(None, lim) == rg.COR_SEM_DADOS


def test_agregado_com_variacao_ano_anterior():
    ag = rg.agregado(_con(), Filtros(anos=[2025]), "distrito").set_index("regiao_nome")
    assert ag.at["A", "vendas"] == 2 and ag.at["B", "vendas"] == 2
    assert ag.at["B", "preco_m2"] == 31.0
    assert ag.at["A", "pct_planta"] == 0.5
    # variação só com >= 30 vendas com R$/m² nos dois anos: aqui fica vazia
    assert "variacao_m2" in ag and ag["variacao_m2"].isna().all()


def test_serie_cidade_e_regioes_ignora_filtro_de_ano():
    s = rg.serie(_con(), Filtros(anos=[2025], distritos=["A"]), "distrito", ["B"], "ano")
    cidade = s[s["serie"] == "Cidade toda"].set_index("periodo")
    assert cidade["vendas"].tolist() == [2, 4]  # 2024 e 2025, apesar do filtro de ano
    b = s[s["serie"] == "B"]
    assert b["vendas"].tolist() == [1, 2]
    assert set(s["serie"]) == {"Cidade toda", "B"}
