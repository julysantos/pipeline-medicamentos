import time
import hashlib
import argparse
from random import uniform
import requests
import json
from pathlib import Path
from zipfile import ZipFile
from datetime import date, datetime, timezone
from dataclasses import dataclass, asdict
from exceptions import TamanhoDivergenteError

URL_BASE = 'https://dados.anvisa.gov.br/dados/'
REQUEST_TIMEOUT = (15, 60)

ERROS_HTTP = {429, 500, 502, 503, 504}
ERROS_PARA_RETENTATIVA = (
    TamanhoDivergenteError,
    requests.ConnectionError, 
    requests.Timeout,
    requests.exceptions.ChunkedEncodingError,
)

@dataclass(frozen=True)
class Fonte:
    nome: str
    url: str
    particao: str
    competencia: date | None = None

    @property
    def rotulo(self) -> str:
        if self.competencia is None:
            return self.nome
        return f"{self.nome} {self.competencia:%Y%m}"
    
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
    competencia: date | None = None

    
FONTES = [
    Fonte("cmed", URL_BASE + "TA_PRECO_MEDICAMENTO.csv", "data_download"),
    Fonte("registro", URL_BASE + "DADOS_ABERTOS_MEDICAMENTOS.csv", "data_download"),
    Fonte("fp_hipertensao", "https://demas-dados-abertos.s3.amazonaws.com/csv/sntpbh.csv.zip", "data_download"),
]


def competencia(texto: str) -> date:
    try:
        resultado = datetime.strptime(texto, "%Y%m").date()
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Competência inválida: {texto!r}. Use AAAAMM, por exemplo 202610."
        ) from exc

    if resultado.strftime("%Y%m") != texto:
        raise argparse.ArgumentTypeError(
            f"Competência inválida: {texto!r}. Use AAAAMM, por exemplo 202610."
        )
    return resultado


def _destino_padrao() -> Path:
    return Path(__file__).resolve().parents[3] / "dados"


def montar_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Baixa bases públicas de medicamentos.")
    parser.add_argument(
        "--fontes",
        nargs="+",
        choices=[fonte.nome for fonte in FONTES] + ["sngpc"],
        default=[fonte.nome for fonte in FONTES],
        help="Fontes para baixar (padrão: todas, exceto sngpc).",
    )
    parser.add_argument(
        "--inicio",
        type=competencia,
        help="Primeira competência do SNGPC, no formato AAAAMM.",
    )
    parser.add_argument(
        "--fim",
        type=competencia,
        default=None,
        help="Última competência do SNGPC, no formato AAAAMM (padrão: --inicio).",
    )
    parser.add_argument(
        "--destino",
        type=Path,
        default=None,
        help="Diretório de destino (padrão: <raiz do repositório>/dados).",
    )
    return parser


def _pasta_destino(fonte: Fonte, destino: Path) -> Path:
    if fonte.particao == 'competencia':
        pasta = destino / fonte.nome / f"competencia={fonte.competencia.strftime('%Y%m')}"
    else:
        pasta = destino / fonte.nome / f"data_download={date.today().isoformat()}"
    return pasta

def _extrair_zip(caminho: Path) -> list[str]:
    with ZipFile(caminho, mode="r") as zf:
        pasta = caminho.parent
        zf.extractall(pasta)
        namelist = zf.namelist()
    return namelist

def baixar_stream(fonte: Fonte, destino: Path) -> Download:
    pasta = _pasta_destino(fonte, destino)
    pasta.mkdir(parents=True, exist_ok=True)
    
    fonte_url = fonte.url
    fonte_nome = fonte.nome
    rotulo = fonte.rotulo
    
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
            mib = 1024 * 1024
            tamanho_marco = 100 * mib
            proximo_marco = tamanho_marco
            total_mib = (
                round(int(c_len) / mib)
                if c_len is not None and r.headers.get("Content-Encoding") is None
                else None
            )
            for chunk in r.iter_content(chunk_size=1024*1024):
                arquivo.write(chunk)
                hash_.update(chunk)
                tamanho += len(chunk)
                while tamanho >= proximo_marco:
                    baixado_mib = proximo_marco // mib
                    progresso = (
                        f"{baixado_mib} de {total_mib} MiB baixados"
                        if total_mib is not None
                        else f"{baixado_mib} MiB baixados"
                    )
                    print(
                        f"[{rotulo}] {progresso}",
                        flush=True,
                    )
                    proximo_marco += tamanho_marco
        if c_len is not None and r.headers.get("Content-Encoding") is None and tamanho != int(c_len):
            raise TamanhoDivergenteError(esperado=int(c_len), recebido=tamanho)
        parcial.replace(caminho)
        sha256 = hash_.hexdigest()
        
    return Download(
        fonte_nome,
        fonte_url,
        caminho,
        tamanho,
        sha256,
        etag,
        last_modified,
        baixado_em,
        competencia=fonte.competencia,
    )

def fontes_sngpc(inicio: date, fim: date) -> list[Fonte]:
    atual = date(inicio.year, inicio.month, 1)
    fontes = []

    while atual <= fim:
        url_mes = (
            URL_BASE
            + "SNGPC/Industrializados/EDA_Industrializados_"
            + atual.strftime("%Y%m")
            + ".csv"
        )
        fontes.append(Fonte("sngpc", url_mes, "competencia", competencia=atual))

        if atual.month == 12:
            atual = date(atual.year + 1, 1, 1)
        else:
            atual = date(atual.year, atual.month + 1, 1)

    return fontes

def ultimo_download(fonte_nome: str, destino: Path, competencia: date | None = None) -> dict | None:
    manifesto = destino / "_manifesto"

    if not manifesto.exists():
        return None

    competencia_texto = competencia.isoformat() if competencia is not None else None
    registros = []
    for caminho in manifesto.glob("*.json"):
        with caminho.open("r", encoding="utf-8") as arquivo:
            registro = json.load(arquivo)
        if (
            registro["fonte"] == fonte_nome
            and registro.get("competencia") == competencia_texto
        ):
            registros.append(registro)

    if not registros:
        return None
    return max(
        registros,
        key=lambda registro: datetime.fromisoformat(registro["baixado_em"]),
    )
 
def _get_etag(url: str) -> str | None:
    r = requests.head(url=url, timeout=REQUEST_TIMEOUT, allow_redirects=True)
    r.raise_for_status()
    etag = r.headers.get("ETag")
    return etag

def precisa_baixar(
    fonte: Fonte, ultimo: dict | None, etag_atual: str | None, destino: Path
) -> bool:
    if ultimo is None:
        print(f"[{fonte.rotulo}] primeiro download")
        return True
    
    caminho = destino / ultimo["caminho"]
    etag_ultimo = ultimo.get("etag")
    
    if etag_ultimo is None or etag_atual is None:
        print(f"[{fonte.rotulo}] uma das etags é nula")
        return True
    if etag_ultimo != etag_atual:
        print(f"[{fonte.rotulo}] última etag baixada {etag_ultimo} x etag atual {etag_atual}: etags são diferentes")
        return True
    if not caminho.exists():
        print(f"[{fonte.rotulo}] etags são iguais mas arquivo não existe na pasta")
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

def registrar(download: Download, extraidos: list[str], destino: Path) -> None:
    manifesto = destino / "_manifesto"

    registro = asdict(download)
    
    registro["caminho"] = download.caminho.relative_to(destino).as_posix()
    registro["baixado_em"] = download.baixado_em.isoformat()
    if download.competencia is not None:
        registro["competencia"] = download.competencia.isoformat()
    registro["extraidos"] = extraidos

    competencia_nome = (
        f"_{download.competencia:%Y%m}" if download.competencia is not None else ""
    )
    timestamp = download.baixado_em.astimezone(timezone.utc).strftime(
        "%Y%m%dT%H%M%S%fZ"
    )
    caminho_registro = manifesto / f"{download.fonte}{competencia_nome}_{timestamp}.json"
    parcial = caminho_registro.with_suffix(caminho_registro.suffix + ".part")

    manifesto.mkdir(parents=True, exist_ok=True)
    with parcial.open("w", encoding="utf-8") as arquivo:
        json.dump(registro, arquivo, ensure_ascii=False)
    parcial.replace(caminho_registro)

def main(argv: list[str] | None = None) -> int:
    parser = montar_parser()
    args = parser.parse_args(argv)
    destino = args.destino if args.destino is not None else _destino_padrao()

    fontes = [fonte for fonte in FONTES if fonte.nome in args.fontes]
    if "sngpc" in args.fontes:
        if args.inicio is None:
            parser.error("--inicio é obrigatório quando sngpc é selecionado.")
        fim = args.fim if args.fim is not None else args.inicio
        if fim < args.inicio:
            parser.error("--fim deve ser igual ou posterior a --inicio.")
        fontes.extend(fontes_sngpc(args.inicio, fim))
    elif args.inicio is not None or args.fim is not None:
        print("Aviso: --inicio/--fim foram ignorados porque sngpc não foi selecionado.")

    erros = []
    for fonte in fontes:
        try:
            u = ultimo_download(fonte.nome, destino, fonte.competencia)
            et = retry(_get_etag, fonte.url)
            if not precisa_baixar(fonte, u, et, destino):
                print(f"[{fonte.rotulo}] sem atualização (ETag {et})")
                continue
            download = retry(baixar_stream, fonte, destino)
            extraidos = []
            if download.caminho.suffix == ".zip":
                extraidos = _extrair_zip(download.caminho)
            registrar(download, extraidos, destino)
            print(f"[{fonte.rotulo}] ok: {download.caminho} | sha256={download.sha256[:12]}" )
        except Exception as e:
            if (
                fonte.competencia is not None
                and isinstance(e, requests.HTTPError)
                and e.response is not None
                and e.response.status_code == 404
            ):
                print(f"[{fonte.rotulo}] não publicado")
            else:
                erros.append(fonte.rotulo)
                print(f"[{fonte.rotulo}] {e}")
    if erros:
        print(f"\nConfira os erros e rode de novo para tentar: {' '.join(map(str, erros))}")
    print(f"\nArquivos em: {destino}")
    return 1 if erros else 0

if __name__ == "__main__":
    codigo = main()
    if codigo != 0:
        raise SystemExit(codigo)