from itbi.download import extrair_links, parse_anos

HTML = """
<ul>
  <li><strong>2026 (<a href="https://x/itbi/GUIAS%20DE%20ITBI%20PAGAS%20%2826112026%29.xlsx">Excel/xlsx</a>)
      (<a href="https://x/itbi/GUIAS%20DE%20ITBI%20PAGAS%20%2826112026%29%20ODS.ods">ODS</a>)</strong></li>
  <li><strong>2025 (<a href="https://x/itbi/GUIAS DE ITBI PAGAS %2828012026%29 XLS.xlsx">Excel/xlsx</a>)
      (<a href="https://x/itbi/GUIAS DE ITBI PAGAS %2828012026%29 ODS.ods">ODS</a>)</strong></li>
  <li><strong>2021 (<a href="https://x/itbi/GUIAS_DE_ITBI_PAGAS_(2021).xlsx">Excel/xlsx</a>)</strong></li>
  <li>Texto qualquer sem ano</li>
  <li>2020 só ODS (<a href="https://x/a.ods">ODS</a>)</li>
</ul>
"""


def test_extrair_links_usa_ano_do_texto():
    arqs = {a.ano: a.url for a in extrair_links(HTML)}
    assert sorted(arqs) == [2021, 2025, 2026]
    assert arqs[2025] == "https://x/itbi/GUIAS%20DE%20ITBI%20PAGAS%20%2828012026%29%20XLS.xlsx"
    assert arqs[2026].endswith("%2826112026%29.xlsx")  # sem dupla codificação
    assert arqs[2021].endswith("(2021).xlsx")


def test_parse_anos():
    disp = [2023, 2024, 2025]
    assert parse_anos("2025", disp) == [2025]
    assert parse_anos("2019-2021", disp) == [2019, 2020, 2021]
    assert parse_anos("2025, 2023", disp) == [2023, 2025]
    assert parse_anos("todos", disp) == disp
