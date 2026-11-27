import duckdb
import pandas as pd

from itbi import geocode
from itbi.geosampa import normalizar_logradouro


def test_normalizar_logradouro():
    s = pd.Series(["Av. Brigadeiro  Luís Antônio", " R ALEXANDRE LEVI ", None, ""])
    assert normalizar_logradouro(s).tolist()[:2] == ["AV BRIGADEIRO LUIS ANTONIO", "R ALEXANDRE LEVI"]
    assert normalizar_logradouro(s).isna().tolist()[2:] == [True, True]


def _refs(tmp_path, monkeypatch):
    lotes = pd.DataFrame({
        "setor": ["004"] * 5, "quadra": ["048"] * 5,
        "lote": ["0006", "0000", "0000", "0000", "0010"],
        "condominio": ["00", "01", "02", "03", "00"],
        "logradouro_norm": ["R LUIS GAMA", "R ALEXANDRE LEVI", "R ALEXANDRE LEVI", "R TIBIRI",
                            "R LUIS GAMA"],
        "numero": pd.array([663, 202, 100, None, 701], dtype="Int64"),
        "lat": [-23.1, -23.2, -23.3, -23.4, -23.7], "lon": [-46.1, -46.2, -46.3, -46.4, -46.7],
        "distrito": ["CAMBUCI"] * 5, "subprefeitura": ["SE"] * 5, "regiao": ["Centro"] * 5,
    })
    quadras = pd.DataFrame({
        "setor": ["004", "004"], "quadra": ["048", "049"],
        "lat": [-23.5, -23.6], "lon": [-46.5, -46.6],
        "distrito": ["CAMBUCI"] * 2, "subprefeitura": ["SE"] * 2, "regiao": ["Centro"] * 2,
    })
    lotes.to_parquet(tmp_path / "lotes.parquet")
    quadras.to_parquet(tmp_path / "quadras.parquet")
    monkeypatch.setattr(geocode, "LOTES", tmp_path / "lotes.parquet")
    monkeypatch.setattr(geocode, "QUADRAS", tmp_path / "quadras.parquet")


def test_geocodificar_ordem_de_precisao(tmp_path, monkeypatch):
    _refs(tmp_path, monkeypatch)
    con = duckdb.connect()
    geocode.preparar_referencias(con)
    t = pd.DataFrame({
        "setor": ["004", "004", "004", "004", "999", "004", "004", "004"],
        "quadra": ["048", "048", "048", "050", "001", "048", "048", "048"],
        "lote": ["0006", "0031", "0099", "0001", "0001", "0030", "0077", "0078"],
        "logradouro": ["R LUIS GAMA", "R Alexandre Levi", "R INEXISTENTE", "X", "Y",
                       "R TIBIRI", "R LUIS GAMA", "R LUIS GAMA"],
        "numero": pd.array([663, 202, 1, 1, 1, 99999, 690, 600], dtype="Int64"),
    })
    out = geocode.geocodificar(con, t)
    assert out["geo_precisao"].tolist() == [
        "lote", "endereco", "quadra", "setor", "nao_localizado",
        "endereco_aprox",  # único condomínio da R TIBIRI na quadra (sem número)
        "endereco_aprox",  # R LUIS GAMA 690 -> lote 701 (dif 11)
        "quadra",          # R LUIS GAMA 600 -> mais próximo 663 (dif 63 > 30)
    ]
    assert out.loc[5, "lat"] == -23.4
    assert out.loc[6, "lat"] == -23.7
    assert out.loc[1, "lat"] == -23.2  # apto do condomínio 01 (R ALEXANDRE LEVI 202)
    assert out.loc[2, "lat"] == -23.5  # centro da quadra 048
    assert out.loc[3, "lat"] == -23.55  # média das quadras do setor 004
    assert out.loc[0, "distrito"] == "CAMBUCI"
    assert pd.isna(out.loc[4, "lat"])
