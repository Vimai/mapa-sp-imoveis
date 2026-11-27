"""Download das camadas do GeoSampa (WFS da Prefeitura de SP) para data/geo/.

Camadas:
- geoportal:lote_cidadao      ~1,7 milhão de lotes -> guardamos 1 ponto por lote
- geoportal:quadra_fiscal     ~64 mil quadras      -> 1 ponto por setor+quadra
- geoportal:distrito_municipal (96) e geoportal:subprefeitura (32) -> polígonos

Os lotes e quadras são baixados por setor fiscal (310 requisições), com cache em
data/geo/cache/, então dá para interromper e retomar.

Uso:
    uv run python -m itbi.geosampa
"""

from __future__ import annotations

import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import geopandas as gpd
import pandas as pd
import requests
import truststore

from itbi.config import GEO_DIR

truststore.inject_into_ssl()

WFS = "https://wfs.geosampa.prefeitura.sp.gov.br/geoserver/ows"
HEADERS = {"User-Agent": "Mozilla/5.0 (mapa-sp-imoveis)"}
CRS_GEOSAMPA = 31983  # SIRGAS 2000 / UTM 23S
CACHE = GEO_DIR / "cache"
LOTES = GEO_DIR / "lotes.parquet"
QUADRAS = GEO_DIR / "quadras.parquet"
DISTRITOS = GEO_DIR / "distritos.parquet"
SUBPREFEITURAS = GEO_DIR / "subprefeituras.parquet"

SETORES = [f"{s:03d}" for s in range(1, 311) if s != 92]  # não existe o setor 092
PAGINA = 20_000


def normalizar_logradouro(s: pd.Series) -> pd.Series:
    """'Av. Brigadeiro  Luís Antônio' -> 'AV BRIGADEIRO LUIS ANTONIO' (vetorizado)."""
    t = (
        s.astype("string")
        .str.normalize("NFKD")
        .str.encode("ascii", "ignore")
        .str.decode("ascii")
        .str.upper()
        .str.replace(r"[^A-Z0-9]+", " ", regex=True)
        .str.strip()
    )
    return t.replace("", pd.NA).astype("string")


def _get_features(typename: str, props: str, cql: str | None = None) -> gpd.GeoDataFrame:
    """GetFeature paginado; devolve GeoDataFrame no CRS do GeoSampa."""
    partes, inicio = [], 0
    while True:
        params = {
            "service": "WFS", "version": "2.0.0", "request": "GetFeature",
            "typeNames": typename, "outputFormat": "application/json", "propertyName": props,
            "count": PAGINA, "startIndex": inicio, "sortBy": "cd_identificador" if "lote" in typename
            or "quadra" in typename else None,
        }
        if cql:
            params["CQL_FILTER"] = cql
        for tentativa in range(4):
            try:
                r = requests.get(WFS, params={k: v for k, v in params.items() if v is not None},
                                 headers=HEADERS, timeout=300)
                r.raise_for_status()
                js = r.json()
                break
            except (requests.RequestException, ValueError):
                if tentativa == 3:
                    raise
                time.sleep(5 * (tentativa + 1))
        feats = js.get("features", [])
        if feats:
            partes.append(gpd.GeoDataFrame.from_features(feats, crs=CRS_GEOSAMPA))
        if len(feats) < PAGINA:
            break
        inicio += PAGINA
    if not partes:
        return gpd.GeoDataFrame(geometry=[], crs=CRS_GEOSAMPA)
    return pd.concat(partes, ignore_index=True)


def _ponto_wgs84(gdf: gpd.GeoDataFrame) -> pd.DataFrame:
    """Ponto interno (representative_point) em UTM e em lat/lon."""
    pts = gdf.geometry.representative_point()
    ll = gpd.GeoSeries(pts, crs=CRS_GEOSAMPA).to_crs(4326)
    return pd.DataFrame({"x": pts.x, "y": pts.y, "lon": ll.x, "lat": ll.y}, index=gdf.index)


def baixar_setor(setor: str) -> tuple[str, int, int]:
    arq_lotes = CACHE / f"lotes_{setor}.parquet"
    arq_quadras = CACHE / f"quadras_{setor}.parquet"
    if arq_lotes.exists() and arq_quadras.exists():
        return setor, -1, -1

    cql = f"cd_setor_fiscal='{setor}'"
    lotes = _get_features(
        "geoportal:lote_cidadao",
        "cd_setor_fiscal,cd_quadra_fiscal,cd_lote,cd_condominio,cd_digito_sql,tx_situ_lote,"
        "nm_logradouro_completo,cd_numero_porta,ge_poligono",
        cql,
    )
    if len(lotes):
        df = pd.DataFrame({
            "setor": lotes["cd_setor_fiscal"].astype("string"),
            "quadra": lotes["cd_quadra_fiscal"].astype("string"),
            "lote": lotes["cd_lote"].astype("string"),
            "condominio": lotes["cd_condominio"].astype("string"),
            "situacao": lotes["tx_situ_lote"].astype("string"),
            "logradouro": lotes["nm_logradouro_completo"].astype("string"),
            "numero": pd.to_numeric(lotes["cd_numero_porta"], errors="coerce").astype("Int64"),
            "area_poligono_m2": lotes.geometry.area.round(1),
        }).join(_ponto_wgs84(lotes))
    else:
        df = pd.DataFrame()
    df.to_parquet(arq_lotes, index=False)

    quadras = _get_features(
        "geoportal:quadra_fiscal", "cd_setor_fiscal,cd_quadra_fiscal,ge_poligono", cql
    )
    if len(quadras):
        # Uma quadra pode ter várias subquadras: une antes de tirar o ponto.
        quadras = quadras.dissolve(by=["cd_setor_fiscal", "cd_quadra_fiscal"]).reset_index()
        dq = pd.DataFrame({
            "setor": quadras["cd_setor_fiscal"].astype("string"),
            "quadra": quadras["cd_quadra_fiscal"].astype("string"),
        }).join(_ponto_wgs84(quadras))
    else:
        dq = pd.DataFrame()
    dq.to_parquet(arq_quadras, index=False)
    return setor, len(df), len(dq)


def baixar_regioes() -> None:
    dist = _get_features(
        "geoportal:distrito_municipal",
        "cd_distrito_municipal,nm_distrito_municipal,cd_identificador_subprefeitura,"
        "nm_regiao_05,ge_poligono",
    )
    sub = _get_features(
        "geoportal:subprefeitura",
        "cd_identificador_subprefeitura,cd_subprefeitura,nm_subprefeitura,ge_poligono",
    )
    dist = dist.merge(
        sub[["cd_identificador_subprefeitura", "nm_subprefeitura"]],
        on="cd_identificador_subprefeitura", how="left",
    )
    dist = dist.rename(columns={
        "cd_distrito_municipal": "distrito_codigo", "nm_distrito_municipal": "distrito",
        "nm_subprefeitura": "subprefeitura", "nm_regiao_05": "regiao",
    })[["distrito_codigo", "distrito", "subprefeitura", "regiao", "geometry"]]
    sub = sub.rename(columns={"cd_subprefeitura": "subprefeitura_codigo",
                              "nm_subprefeitura": "subprefeitura"})[
        ["subprefeitura_codigo", "subprefeitura", "geometry"]]
    dist.to_parquet(DISTRITOS, index=False)
    sub.to_parquet(SUBPREFEITURAS, index=False)


def _com_regiao(df: pd.DataFrame, dist: gpd.GeoDataFrame) -> pd.DataFrame:
    pts = gpd.GeoDataFrame(df, geometry=gpd.points_from_xy(df["x"], df["y"]), crs=CRS_GEOSAMPA)
    j = gpd.sjoin(pts, dist[["distrito", "subprefeitura", "regiao", "geometry"]],
                  how="left", predicate="within")
    j = j[~j.index.duplicated(keep="first")]
    return pd.DataFrame(j.drop(columns=["geometry", "index_right"]))


def consolidar() -> None:
    """Junta o cache por setor em lotes.parquet e quadras.parquet, com distrito/subprefeitura."""
    dist = gpd.read_parquet(DISTRITOS)
    lotes = pd.concat([pd.read_parquet(p) for p in sorted(CACHE.glob("lotes_*.parquet"))],
                      ignore_index=True)
    quadras = pd.concat([pd.read_parquet(p) for p in sorted(CACHE.glob("quadras_*.parquet"))],
                        ignore_index=True)
    lotes["logradouro_norm"] = normalizar_logradouro(lotes["logradouro"])
    _com_regiao(lotes, dist).to_parquet(LOTES, index=False)
    _com_regiao(quadras, dist).to_parquet(QUADRAS, index=False)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Baixa as camadas do GeoSampa.")
    ap.add_argument("--setores", default=None, help="ex.: 004,171 (padrão: todos)")
    ap.add_argument("--threads", type=int, default=3)
    args = ap.parse_args(argv)

    CACHE.mkdir(parents=True, exist_ok=True)
    print("Distritos e subprefeituras...")
    baixar_regioes()

    setores = args.setores.split(",") if args.setores else SETORES
    t0, feitos, total_lotes = time.perf_counter(), 0, 0
    with ThreadPoolExecutor(max_workers=args.threads) as ex:
        futuros = {ex.submit(baixar_setor, s): s for s in setores}
        for fut in as_completed(futuros):
            _, n_lotes, _ = fut.result()
            feitos += 1
            if n_lotes >= 0:
                total_lotes += n_lotes
            if feitos % 10 == 0 or feitos == len(setores):
                print(f"  {feitos}/{len(setores)} setores ({total_lotes:,} lotes novos, "
                      f"{time.perf_counter() - t0:.0f}s)", flush=True)

    print("Consolidando...")
    consolidar()
    n = len(pd.read_parquet(LOTES, columns=["setor"]))
    print(f"OK: {n:,} lotes em {LOTES}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
