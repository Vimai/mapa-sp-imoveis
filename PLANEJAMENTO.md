# Mapa SP Imóveis: planejamento

## Objetivo
Um app local em Python que mostra no mapa de São Paulo os imóveis vendidos, no estilo de
um portal imobiliário. Cada venda é uma bolinha. Clicar nela abre um popup com os dados
da transação. O app também mostra médias e estatísticas por região.

## Decisões tomadas
| Tema | Decisão |
|---|---|
| Fonte | Guias de ITBI pagas, Prefeitura de SP ([página](https://prefeitura.sp.gov.br/web/fazenda/w/acesso_a_informacao/31501)) |
| Formato | **.xlsx** (openpyxl é rápido e maduro; ler .ods com odfpy é lento). O .ods não será usado |
| Período | Vários anos (2006 a 2026 disponíveis) |
| Uso | Local, só para o usuário |
| Linguagem | Python |
| Visualização | Imóvel individual (bolinha + popup) **e** agregados por região |

## O que se sabe da fonte
- São 21 arquivos, um por ano (2006 a 2026). Cada .xlsx tem **uma aba por mês**.
- Cada linha é uma DTI (declaração) **paga** naquele mês. O mês da aba é o mês do
  pagamento, não o da transação. A data real da transação está numa coluna.
- O ano corrente é atualizado todo mês e o **nome do arquivo muda** (ex.:
  `GUIAS DE ITBI PAGAS (26112026).xlsx`). Por isso as URLs devem ser lidas da página, não
  fixadas no código.
- Os arquivos de 2019 a 2021 foram corrigidos (descrição da natureza da transação).
- Não entram: imóveis rurais e ITBI pago via PPI.
- A página não tem dicionário de dados. As colunas serão mapeadas a partir dos arquivos
  reais, e devem mudar um pouco entre os anos.

## Volume e consequências
São cerca de 150 a 250 mil transações por ano, ou **3 a 4 milhões de linhas** no total.
- Armazenamento: Parquet particionado por ano, com consultas em **DuckDB**, que é rápido
  e não precisa de servidor.
- Mapa: não dá para desenhar milhões de bolinhas de uma vez. O app filtra antes (período,
  bairro, faixa de valor) e usa **clusters**: as bolinhas se agrupam com o zoom afastado
  e se separam com o zoom aproximado.

## Arquitetura
```
mapa-sp-imoveis/
├── data/
│   ├── raw/            # xlsx baixados (1 por ano)
│   ├── processed/      # parquet limpo e geocodificado, particionado por ano
│   └── geo/            # camadas do GeoSampa: lotes, quadras, distritos
├── src/itbi/
│   ├── download.py     # lê a página, acha os links .xlsx, baixa só o que mudou
│   ├── ingest.py       # xlsx (todas as abas) -> parquet; mapeia colunas por ano
│   ├── clean.py        # tipos, filtros, R$/m², outliers
│   ├── geocode.py      # SQL -> coordenada (GeoSampa) + fallbacks
│   └── db.py           # consultas DuckDB usadas pelo app
├── app/
│   └── streamlit_app.py
├── tests/
├── pyproject.toml
└── PLANEJAMENTO.md
```

**Stack:** pandas, openpyxl, pyarrow, duckdb, geopandas, shapely, requests +
beautifulsoup4, streamlit, folium + streamlit-folium (popup por clique e MarkerCluster),
plotly (gráficos).

## Fases

### Fase 1: download
- Ler a página da Prefeitura, extrair os links .xlsx e associar cada um a um ano.
- Baixar para `data/raw/`, pulando arquivos que já existem com o mesmo tamanho (cache).
- Comando: `python -m itbi.download --anos 2019-2026`.

### Fase 2: ingestão
- Abrir cada arquivo, ler todas as abas mensais e ignorar as abas de legenda ou notas.
- **Mapear colunas por ano**: um dicionário que traduz nomes antigos e novos para um
  esquema único.
- Gravar `data/processed/transacoes/ano=AAAA/*.parquet`.
- Validar contagem de linhas por aba, colunas faltantes e tipos.

### Fase 3: limpeza
- Converter tipos: datas, valores em R$, SQL como texto com zeros à esquerda.
- Filtrar a natureza da transação. O padrão é "Compra e venda", mas o filtro fica
  configurável.
- Calcular **R$/m²** (valor ÷ área construída; para terreno, ÷ área do terreno).
- Marcar outliers sem apagar: valor zero, R$/m² absurdo, e transação abaixo do valor
  venal de referência.

### Fase 4: geolocalização (a parte mais difícil)
O SQL tem o formato setor-quadra-lote-dígito e permite localizar o imóvel sem API externa:
1. **Lote fiscal (GeoSampa):** cruzar setor + quadra + lote com o shapefile de lotes e
   usar o centroide. É o mais preciso.
2. **Condomínios:** cada apartamento tem um SQL próprio que pode não existir na camada de
   lotes. Nesse caso, usar o lote ou condomínio de mesmo setor + quadra + nº de
   condomínio. Precisa ser validado com os dados reais.
3. **Fallback por quadra:** centroide da quadra (setor + quadra). A precisão é de cerca
   de 100 m.
4. **Fallback por endereço/CEP:** Nominatim (1 requisição/s), com cache em disco. Só para
   o que sobrar.
- Gravar a coluna `geo_precisao` (lote | quadra | endereco | nao_localizado) e mostrar
  essa informação no popup.
- Meta: localizar mais de 95% das vendas no nível de lote ou quadra.

### Fase 5: app, mapa estilo imobiliária
- **Barra lateral de filtros:** anos/meses, faixa de valor, faixa de R$/m², área, uso
  (residencial, comercial...), padrão, distrito/bairro.
- **Mapa:** bolinhas coloridas por R$/m² (escala de cores) que se agrupam em clusters
  conforme o zoom.
- **Popup ao clicar:** endereço completo, valor da transação, R$/m², data, área
  construída e de terreno, uso, padrão, valor venal de referência e SQL.
- **Apartamentos no mesmo prédio:** uma bolinha só por lote. O popup lista todas as
  vendas do prédio numa tabela.

### Fase 6: visão agregada
- Mapa coroplético: R$/m² mediano e número de vendas por **distrito** (96) e
  **subprefeitura** (32), com opção por bairro ou por grade hexagonal (H3).
- Mapa de calor da densidade de vendas.
- Gráficos ao lado: evolução mensal do R$/m² mediano e do volume de vendas da região
  selecionada.

### Fase 7: visualizações extras (ideias)
- **Histórico do imóvel:** o mesmo SQL vendido mais de uma vez. Mostra a linha do tempo
  e a valorização entre as vendas.
- **Raio de busca:** clicar num ponto e ver as estatísticas das vendas num raio de X
  metros, como numa avaliação de imóvel.
- **Linha do tempo animada:** um slider de ano/mês que mostra o mapa mudando ao longo do
  tempo.
- **Ranking:** as ruas e os prédios mais caros por R$/m², e os bairros que mais
  valorizaram.
- **Comparador de bairros:** duas ou três regiões lado a lado (R$/m², volume, perfil).
- **Indicador de "venda abaixo do venal":** destaca as transações declaradas abaixo do
  valor de referência.
- **Exportar** a seleção filtrada para CSV ou Excel.

## Riscos
- **Colunas mudam entre anos:** resolvido com o mapeamento por ano e testes.
- **Disponibilidade e formato das camadas do GeoSampa:** precisa ser verificado na
  Fase 4.
- **Desempenho do mapa:** o folium com cluster aguenta cerca de 20 a 50 mil pontos. Se
  ficar lento, migrar a camada de pontos para pydeck (WebGL).
- **Valor declarado:** pode estar subavaliado. Por isso o app mostra a mediana, não a
  média.

## Ordem sugerida
1. Baixar um ano (2025) e inspecionar as colunas.
2. Montar a ingestão e a limpeza desse ano.
3. Fazer a geocodificação desse ano e medir a taxa de sucesso.
4. Fazer o app com bolinhas e popup (o MVP).
5. Expandir para todos os anos, adicionar a visão agregada e depois os extras.
