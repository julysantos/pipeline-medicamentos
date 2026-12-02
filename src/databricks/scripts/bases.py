import time
import hashlib
from random import uniform
import requests
import json
from pathlib import Path
from zipfile import ZipFile
from datetime import date, datetime, timezone
from dataclasses import dataclass, asdict

from exceptions import TamanhoDivergenteError

RAIZ = Path(__file__).resolve().parents[3]

URL_BASE = 'https://dados.anvisa.gov.br/dados/'
REQUEST_TIMEOUT = (15, 60)
DESTINO = RAIZ / 'dados'

ERROS_HTTP = {429, 500, 502, 503, 504}
ERROS_PARA_RETENTATIVA = (
    TamanhoDivergenteError,
    requests.ConnectionError, 
    requests.Timeout,
    requests.exceptions.ChunkedEncodingError,
)

MANIFESTO = DESTINO / "manifesto.jsonl"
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

def _pasta_destino(fonte: Fonte) -> Path:
    if fonte.particao == 'competencia':
        pasta = DESTINO / fonte.nome / f"competencia={fonte.competencia.strftime('%Y%m')}"
    else:
        pasta = DESTINO / fonte.nome / f"data_download={date.today().isoformat()}"    
    return pasta

def _extrair_zip(caminho: Path) -> list[str]:
    with ZipFile(caminho, mode="r") as zf:
        pasta = caminho.parent
        zf.extractall(pasta)
        namelist = zf.namelist()
    return namelist

def baixar_stream(fonte: Fonte) -> Download:
    pasta = _pasta_destino(fonte)
    pasta.mkdir(parents=True, exist_ok=True)
    
    fonte_url = fonte.url
    fonte_nome = fonte.nome
    
    nome = fonte_url.rsplit("/", 1)[-1]
    caminho = pasta / nome
    parcial = caminho.with_name(caminho.name + ".part")
    baixado_em = datetime.now(timezone.utc)
    
    with requests.get(url=fonte_url, timeout=REQUEST_TIMEOUT, stream=True) as r:
        r.raise_for_status()
        etag = r.headers.get("ETag")
        last_modified = r.headers.get("Last-Modified")
        c_len = r.headers.get("Content-Length")
        
        with parcial.open("wb") as arquivo:
            hash_ = hashlib.sha256()
            tamanho = 0
            for chunk in r.iter_content(chunk_size=1024*1024):
                arquivo.write(chunk)
                hash_.update(chunk)
                tamanho += len(chunk)
        if c_len is not None and r.headers.get("Content-Encoding") is None and tamanho != int(c_len):
            raise TamanhoDivergenteError(esperado=int(c_len), recebido=tamanho)
        parcial.replace(caminho)
        sha256 = hash_.hexdigest()
        
    return Download(fonte_nome, fonte_url, caminho, tamanho, sha256, etag, last_modified, baixado_em)

def ultimo_download(fonte_nome: str) -> dict | None:
    if not MANIFESTO.exists():
        return None
    
    with MANIFESTO.open("r", encoding="utf-8") as m:
        ultimo = None
        for linha in m:
            linha = linha.strip()
            if not linha:
                continue
            registro = json.loads(linha)
            if registro["fonte"] == fonte_nome:
                ultimo = registro
    
    return ultimo 
 
def _get_etag(url: str) -> str | None:
    r = requests.head(url=url, timeout=REQUEST_TIMEOUT, allow_redirects=True)
    r.raise_for_status()
    etag = r.headers.get("ETag")
    return etag

def precisa_baixar(fonte: Fonte, ultimo: dict | None, etag_atual: str | None) -> bool:
    if ultimo is None:
        print(f"[{fonte.nome}] primeiro download")
        return True
    
    caminho = RAIZ / ultimo["caminho"]
    etag_ultimo = ultimo.get("etag")
    
    if etag_ultimo is None or etag_atual is None:
        print(f"[{fonte.nome}] uma das etags é nula")
        return True
    if etag_ultimo != etag_atual:
        print(f"[{fonte.nome}] última etag baixada {etag_ultimo} x etag atual {etag_atual}: etags são diferentes")
        return True
    if not caminho.exists():
        print(f"[{fonte.nome}] etags são iguais mas arquivo não existe na pasta")
        return True
    return False

def _deve_repetir_requisicao(e: Exception) -> bool:    
    if isinstance(e, ERROS_PARA_RETENTATIVA): return True
    if isinstance(e, requests.HTTPError) and e.response.status_code in ERROS_HTTP: return True
    return False

def retry(func, *args, tentativas: int = 3):
    for t in range(tentativas):
        try:
            return func(*args)
        except Exception as e:
            if not _deve_repetir_requisicao(e):
                raise
            if t == tentativas - 1:
                raise
            else:
                j = uniform(0, 1)
                print(f"[tentativa {t + 1}/{tentativas}] Erro: {e}. Tentando novamente em {2 ** t + j:.2f} segundos...")
                time.sleep(2 ** t + j)

def registrar(download: Download, extraidos: list[str]):
    registro = asdict(download)
    
    registro["caminho"] = download.caminho.relative_to(RAIZ).as_posix()
    registro["baixado_em"] = download.baixado_em.isoformat()
    registro["extraidos"] = extraidos
    
    with MANIFESTO.open("a", encoding="utf-8") as f:
        f.write(json.dumps(registro, ensure_ascii=False) + "\n")

def main():
    erros = []
    for fonte in FONTES:
        try:
            u = ultimo_download(fonte.nome)
            et = retry(_get_etag, fonte.url)
            if not precisa_baixar(fonte, u, et):
                print(f"[{fonte.nome}] sem atualização (ETag {et})")
                continue
            download = retry(baixar_stream, fonte)
            extraidos = []
            if download.caminho.suffix == ".zip":
                extraidos = _extrair_zip(download.caminho)
            registrar(download, extraidos)
            print(f"[{fonte.nome}] ok: {download.caminho} | sha256={download.sha256[:12]}" )
        except Exception as e:
            erros.append(fonte.nome)
            print(f"{fonte.nome}: {e}")
    if erros:
        print(f"\nConfira os erros e rode de novo para tentar: {' '.join(map(str, erros))}")
    print(f"\nArquivos em: {DESTINO}")

if __name__ ==  "__main__":
    main()