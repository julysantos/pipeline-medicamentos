import hashlib
import requests
import json
from pathlib import Path
from datetime import date
from zipfile import ZipFile
from datetime import datetime, timezone
from dataclasses import dataclass, asdict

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
    
@dataclass(frozen=True)
class Download:
    fonte: str
    url: str
    caminho: Path
    bytes: int
    sha256: str
    etag: str | None
    last_modified: str | None
    baixado_em: datetime

    
FONTES = [
    Fonte("cmed", URL_BASE + "TA_PRECO_MEDICAMENTO.csv", "data_download"),
    Fonte("registro", URL_BASE + "DADOS_ABERTOS_MEDICAMENTOS.csv", "data_download"),
    Fonte("fp_hipertensao", "https://demas-dados-abertos.s3.amazonaws.com/csv/sntpbh.csv.zip", "data_download"),
]

def pasta_destino(fonte: Fonte) -> Path:
    if fonte.particao == 'competencia':
        pasta = DESTINO / fonte.nome / f"competencia={fonte.competencia.strftime('%Y%m')}"
    else:
        pasta = DESTINO / fonte.nome / f"data_download={date.today().isoformat()}"    
    return pasta

def extrair_zip(caminho: Path) -> list[str]:
    with ZipFile(caminho, mode="r") as zf:
        pasta = caminho.parent
        zf.extractall(pasta)
        namelist = zf.namelist()
    return namelist

def baixar_stream(fonte: Fonte) -> Download:
    pasta = pasta_destino(fonte)
    pasta.mkdir(parents=True, exist_ok=True)
    
    fonte_url = fonte.url
    nome = fonte_url.rsplit("/", 1)[-1]
    caminho = pasta / nome
    parcial = caminho.with_name(caminho.name + ".part")
    baixado_em = datetime.now(timezone.utc)
    with requests.get(url=fonte_url, timeout=REQUEST_TIMEOUT, stream=True) as r:
        r.raise_for_status()
        etag = r.headers.get("ETag")
        last_modified = r.headers.get("Last-Modified")
        c_len = int(r.headers.get("Content-Length"))
        
        with parcial.open("wb") as arquivo:
            hash_ = hashlib.sha256()
            tamanho = 0
            for chunk in r.iter_content(chunk_size=1024*1024):
                arquivo.write(chunk)
                hash_.update(chunk)
                tamanho += len(chunk)
        
        if tamanho != c_len is not None and r.headers.get("Content-Encoding") is None:
            raise ValueError(f"O tamanho dos dados não coincide. Valor de bytes: {tamanho} | Valor de Content-Length: {c_len}")  
        parcial.replace(caminho)
        sha256 = hash_.hexdigest()
        
    return Download(nome, fonte_url, caminho, tamanho, sha256, etag, last_modified, baixado_em)

def registrar(download: Download, extraidos: list[str]):
    registro = asdict(download)
    
    registro["caminho"] = download.caminho.relative_to(RAIZ).as_posix()
    registro["baixado_em"] = download.baixado_em.isoformat()
    registro["extraidos"] = extraidos
    
    manifesto = DESTINO / "manifesto.jsonl"
    
    with manifesto.open("a", encoding="utf-8") as f:
        f.write(json.dumps(registro, ensure_ascii=False) + "/n")

def main():
    erros = []
    for fonte in FONTES:
        try:
            caminho, sha256 = baixar_stream(fonte)
            if caminho.suffix == ".zip":
                extrair_zip(caminho)
            print(f"[{fonte.nome}] ok: {caminho} | sha256={sha256[:12]}" )
        except Exception as e:
            erros.append(fonte.nome)
            print(f"{fonte.nome}: {e}")
    if erros:
        print(f"\nConfira os erros e rode de novo para tentar: {' '.join(map(str, erros))}")
    print(f"\nArquivos em: {DESTINO}")

if __name__ ==  "__main__":
    main()