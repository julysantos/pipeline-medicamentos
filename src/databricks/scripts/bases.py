from dataclasses import dataclass
import requests
from pathlib import Path
from datetime import date
from zipfile import ZipFile

RAIZ = Path(__file__).resolve().parents[3]

URL_BASE = 'https://dados.anvisa.gov.br/dados/'
REQUEST_TIMEOUT = 30
DESTINO = RAIZ / 'dados'

@dataclass(frozen=True)
class Fonte:
    nome: str
    url: str
    particao: str
    competencia: date | None = None
    
FONTES = [
    Fonte("cmed", URL_BASE + "TA_PRECO_MEDICAMENTO.csv", "data_download"),
    Fonte("registro", URL_BASE + "DADOS_ABERTOS_MEDICAMENTOS.csv", "data_download"),
    Fonte("fp_hipertensao", "https://demas-dados-abertos.s3.amazonaws.com/csv/sntpbh.csv.zip", "data_download"),
]

def pasta_destino(fonte: Fonte) -> Path:
    if fonte.particao == 'competencia':
        pasta = DESTINO / fonte.nome / f"competencia={fonte.competencia.strftime("%Y%m")}"
    else:
        pasta = DESTINO / fonte.nome / f"data_download={date.today().isoformat()}"    
    return pasta

def extrair_zip(caminho: Path) -> list[Path]:
    with ZipFile(caminho, mode="r") as zf:
        pasta = caminho.parent
        zf.extractall(pasta)
        namelist = zf.namelist()
    return namelist
    
def baixar(fonte: Fonte) -> Path:
    resposta = requests.get(url=fonte.url, timeout=REQUEST_TIMEOUT)
    resposta.raise_for_status()
    
    pasta = pasta_destino(fonte)
    pasta.mkdir(parents=True, exist_ok=True)
    
    nome = fonte.url.rsplit("/", 1)[-1]
    caminho = pasta / nome
    caminho.write_bytes(resposta.content)
    return caminho

def main():
    erros = []
    for fonte in FONTES:
        try:
            caminho = baixar(fonte)
            if caminho.suffix == ".zip":
                extrair_zip(caminho)
            print(f"[{fonte.nome}] ok: {caminho}")
        except Exception as e:
            erros.append(fonte.nome)
            print(f"{fonte.nome}: {e}")
    if erros:
        print(f"\nConfira os erros e rode de novo para tentar: {' '.join(map(str, erros))}")
    print(f"\nArquivos em: {DESTINO}")

if __name__ ==  "__main__":
    main()