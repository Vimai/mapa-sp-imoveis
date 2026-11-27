# Mapa SP Imóveis

Mapa interativo das transações imobiliárias da cidade de São Paulo, a partir das
[Guias de ITBI pagas](https://prefeitura.sp.gov.br/web/fazenda/w/acesso_a_informacao/31501)
publicadas pela Prefeitura.

Veja o planejamento completo em [PLANEJAMENTO.md](PLANEJAMENTO.md).

## Instalação

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -e ".[dev]"
```

## Uso (pipeline)

```bash
python -m itbi.download --anos 2025      # baixa os xlsx para data/raw/
python -m itbi.ingest                    # xlsx -> parquet
python -m itbi.clean                     # limpeza e R$/m²
python -m itbi.geocode                   # SQL -> coordenadas
streamlit run app/streamlit_app.py       # abre o mapa
```

## Estrutura

```
data/raw/         planilhas baixadas (fora do git)
data/processed/   parquet limpo e geocodificado (fora do git)
data/geo/         camadas do GeoSampa (fora do git)
src/itbi/         pipeline de dados
app/              app Streamlit
tests/            testes
```
