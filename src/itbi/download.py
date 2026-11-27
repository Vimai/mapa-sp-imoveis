"""Fase 1: lê a página da Prefeitura, encontra os links .xlsx por ano e baixa para data/raw/.

Uso:
    uv run python -m itbi.download --listar
    uv run python -m itbi.download --anos 2025
    uv run python -m itbi.download --anos 2019-2026
    uv run python -m itbi.download --anos todos
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import requests
import truststore
from bs4 import BeautifulSoup
from requests.utils import requote_uri

from itbi.config import ITBI_PAGE_URL, RAW_DIR

# A máquina pode ter inspeção de HTTPS (antivírus/proxy): usa o repositório de
# certificados do sistema operacional em vez do bundle do certifi.
truststore.inject_into_ssl()

HEADERS = {"User-Agent": "Mozilla/5.0 (mapa-sp-imoveis)"}
MANIFEST = RAW_DIR / "manifest.json"
TIMEOUT = 60
CHUNK = 1024 * 256


@dataclass(frozen=True)
class Arquivo:
    ano: int
    url: str

    @property
    def destino(self) -> Path:
        return RAW_DIR / f"itbi_{self.ano}.xlsx"


def extrair_links(html: str) -> list[Arquivo]:
    """Extrai (ano, url do .xlsx) da página.

    Cada ano é um <li> cujo texto começa com o ano, seguido do link "Excel/xlsx".
    O ano vem do texto e não do nome do arquivo, porque o nome muda a cada
    atualização (ex.: "GUIAS DE ITBI PAGAS (28012026) XLS.xlsx" é o de 2025).
    """
    soup = BeautifulSoup(html, "html.parser")
    arquivos: dict[int, Arquivo] = {}
    for li in soup.find_all("li"):
        m = re.match(r"\s*(\d{4})\b", li.get_text())
        if not m:
            continue
        link = li.find("a", href=re.compile(r"\.xlsx$", re.IGNORECASE))
        if link is None:
            continue
        ano = int(m.group(1))
        arquivos.setdefault(ano, Arquivo(ano, requote_uri(link["href"].strip())))
    return sorted(arquivos.values(), key=lambda a: a.ano)


def parse_anos(spec: str, disponiveis: list[int]) -> list[int]:
    """'2025' | '2019-2026' | '2019,2021,2025' | 'todos' -> lista de anos."""
    spec = spec.strip().lower()
    if spec in ("todos", "all"):
        return sorted(disponiveis)
    anos: set[int] = set()
    for parte in spec.split(","):
        parte = parte.strip()
        if "-" in parte:
            ini, fim = (int(x) for x in parte.split("-", 1))
            anos.update(range(min(ini, fim), max(ini, fim) + 1))
        elif parte:
            anos.add(int(parte))
    return sorted(anos)


def _ler_manifest() -> dict:
    if MANIFEST.exists():
        return json.loads(MANIFEST.read_text(encoding="utf-8"))
    return {}


def _salvar_manifest(manifest: dict) -> None:
    MANIFEST.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")


def _precisa_baixar(arq: Arquivo, manifest: dict, sessao: requests.Session) -> tuple[bool, str]:
    info = manifest.get(str(arq.ano))
    if not arq.destino.exists() or info is None:
        return True, "novo"
    if info.get("url") != arq.url:
        return True, "arquivo atualizado na página (URL mudou)"
    try:
        head = sessao.head(arq.url, headers=HEADERS, timeout=TIMEOUT, allow_redirects=True)
        tamanho = int(head.headers.get("Content-Length", -1))
    except requests.RequestException:
        tamanho = -1
    if tamanho > 0 and tamanho != arq.destino.stat().st_size:
        return True, "tamanho mudou"
    return False, "já atualizado"


def baixar(arq: Arquivo, sessao: requests.Session) -> int:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    tmp = arq.destino.with_suffix(".xlsx.part")
    with sessao.get(arq.url, headers=HEADERS, timeout=TIMEOUT, stream=True) as r:
        r.raise_for_status()
        total = int(r.headers.get("Content-Length", 0))
        baixado = 0
        proximo_aviso = 0.1
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(CHUNK):
                f.write(chunk)
                baixado += len(chunk)
                if total and baixado / total >= proximo_aviso:
                    print(f"  {baixado / 1e6:6.1f} / {total / 1e6:.1f} MB", flush=True)
                    proximo_aviso += 0.1
    tmp.replace(arq.destino)
    return baixado


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Baixa as planilhas de ITBI da Prefeitura de SP.")
    ap.add_argument("--anos", default=None, help="'2025', '2019-2026', '2019,2025' ou 'todos'")
    ap.add_argument("--listar", action="store_true", help="só lista os arquivos disponíveis")
    ap.add_argument("--forcar", action="store_true", help="baixa mesmo se já existir")
    args = ap.parse_args(argv)

    sessao = requests.Session()
    print(f"Lendo {ITBI_PAGE_URL}")
    pagina = sessao.get(ITBI_PAGE_URL, headers=HEADERS, timeout=TIMEOUT)
    pagina.raise_for_status()
    arquivos = extrair_links(pagina.text)
    if not arquivos:
        print("Nenhum link .xlsx encontrado: a página pode ter mudado de layout.", file=sys.stderr)
        return 1

    if args.listar or args.anos is None:
        for a in arquivos:
            local = "baixado" if a.destino.exists() else ""
            print(f"{a.ano}  {local:8}  {a.url}")
        if args.anos is None and not args.listar:
            print("\nUse --anos para baixar (ex.: --anos 2025).")
        return 0

    por_ano = {a.ano: a for a in arquivos}
    pedidos = parse_anos(args.anos, list(por_ano))
    faltando = [a for a in pedidos if a not in por_ano]
    if faltando:
        print(f"Anos não disponíveis na página: {faltando}", file=sys.stderr)

    manifest = _ler_manifest()
    for ano in pedidos:
        arq = por_ano.get(ano)
        if arq is None:
            continue
        baixar_agora, motivo = (True, "forçado") if args.forcar else _precisa_baixar(
            arq, manifest, sessao
        )
        if not baixar_agora:
            print(f"{ano}: {motivo}, pulando")
            continue
        print(f"{ano}: baixando ({motivo})")
        tamanho = baixar(arq, sessao)
        manifest[str(ano)] = {
            "url": arq.url,
            "arquivo": arq.destino.name,
            "bytes": tamanho,
            "baixado_em": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        _salvar_manifest(manifest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
