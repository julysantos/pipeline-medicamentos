"""
Baixa o SINASC (nascidos vivos) do Brasil inteiro, um arquivo Parquet por ano,
usando o PySUS 2.x, e organiza os arquivos em pastas prontas para subir num
Volume do Databricks:

    dados/sinasc/ano=2023/SINASC_2023.parquet
    dados/sinasc/ano=2024/SINASC_2024.parquet

Uso (na raiz do repositório):
    uv run python src/databricks/index.py              # ano padrão (2023)
    uv run python src/databricks/index.py 2023 2024    # vários anos

Por que não usar pysus.ftp.sinasc / pysus.dadosgov.sinasc?
    No PySUS 2.11.7, o filtro por origem compara o caminho do arquivo com
    "public/data/ftp/" usando barras normais. No Windows o caminho vem com
    barras invertidas ("public\\data\\ftp\\..."), então o filtro descarta tudo
    e a função devolve uma lista vazia sem erro. Aqui consultamos o catálogo
    sem filtro de origem e filtramos nós mesmos, com o caminho normalizado.

Por que o arquivo nacional e não um por UF?
    O espelho do FTP no catálogo só vai até 2022. Para 2023 e 2024, o catálogo
    tem o arquivo nacional publicado no dados.gov.br, com as mesmas colunas da
    Declaração de Nascido Vivo. A separação por UF fica para o Spark.
"""
import asyncio
import os
import shutil
import sys
from pathlib import Path, PurePath

RAIZ = Path(__file__).resolve().parents[2]
# Caminho absoluto: com um relativo, o cache muda de lugar conforme a pasta
# de onde o script é chamado.
os.environ.setdefault("PYSUS_CACHEPATH", str(RAIZ / ".pysus_cache"))

from pysus.api.client import PySUS  # noqa: E402  (precisa vir depois do env)

DESTINO = RAIZ / "dados" / "sinasc"
PREFIXO_NACIONAL = "public/data/dadosgov/sinasc/"


async def baixar(pysus: PySUS, ano: int) -> Path:
    arquivos = await pysus.query(dataset="sinasc", year=ano)
    nacionais = [
        f for f in arquivos
        if PurePath(str(f.path)).as_posix().startswith(PREFIXO_NACIONAL)
    ]
    if not nacionais:
        encontrados = [PurePath(str(f.path)).as_posix() for f in arquivos]
        raise RuntimeError(
            f"nenhum arquivo nacional no catálogo; encontrados: {encontrados}"
        )

    remoto = nacionais[0]
    alvo = DESTINO / f"ano={ano}" / PurePath(str(remoto.path)).name
    if alvo.exists():
        print(f"[{ano}] já existe em {alvo}, pulando")
        return alvo

    local = await pysus.download(remoto)
    alvo.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(local.path, alvo)
    print(f"[{ano}] ok: {alvo} ({alvo.stat().st_size / 1e6:.1f} MB)")
    return alvo


async def main(anos: list[int]) -> None:
    falhas = []
    async with PySUS() as pysus:
        for ano in anos:
            try:
                await baixar(pysus, ano)
            except Exception as erro:  # segue para o próximo ano
                falhas.append(ano)
                print(f"[{ano}] falhou: {erro}")

    if falhas:
        print(f"\nRode de novo para tentar: {' '.join(map(str, falhas))}")
    print(f"\nArquivos em: {DESTINO}")


if __name__ == "__main__":
    anos = [int(a) for a in sys.argv[1:]] or [2023]
    asyncio.run(main(anos))
