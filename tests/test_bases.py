from dataclasses import replace

import pytest

import bases


@pytest.fixture(autouse=True)
def rede_safenet(monkeypatch):
    def bloquear_rede(*args, **kwargs):
        raise AssertionError("teste tentou acessar a rede")

    monkeypatch.setattr(bases.requests, "get", bloquear_rede)
    monkeypatch.setattr(bases.requests, "head", bloquear_rede)
    monkeypatch.setattr(bases.time, "sleep", lambda segundos: None)


def test_parser_define_destino_padrao_e_aceita_override(tmp_path):
    parser = bases.montar_parser()

    assert parser.parse_args([]).destino is None
    assert parser.parse_args(["--destino", str(tmp_path)]).destino == tmp_path
    ajuda = " ".join(parser.format_help().split())
    assert "padrão: <raiz do repositório>/dados)." in ajuda


def test_destino_padrao_aponta_para_dados_na_raiz_do_repositorio():
    assert bases._destino_padrao() == bases.Path(__file__).resolve().parents[1] / "dados"


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("202610", bases.date(2026, 10, 1)),
        ("201401", bases.date(2014, 1, 1)),
        ("202612", bases.date(2026, 12, 1)),
    ],
)
def test_competencia_valida(texto, esperado):
    assert bases.competencia(texto) == esperado


@pytest.mark.parametrize("texto", ["202613", "202600", "20261", "2026-10", "invalido"])
def test_competencia_invalida(texto):
    with pytest.raises(bases.argparse.ArgumentTypeError):
        bases.competencia(texto)


def test_fontes_sngpc_inclui_todos_os_meses_e_troca_de_ano():
    fontes = bases.fontes_sngpc(bases.date(2026, 11, 1), bases.date(2027, 2, 1))

    assert [fonte.competencia for fonte in fontes] == [
        bases.date(2026, 11, 1),
        bases.date(2026, 12, 1),
        bases.date(2027, 1, 1),
        bases.date(2027, 2, 1),
    ]
    assert fontes[0].url.endswith("EDA_Industrializados_202611.csv")
    assert all(fonte.particao == "competencia" for fonte in fontes)


@pytest.mark.parametrize(
    ("ultimo", "etag_atual", "arquivo_existe", "esperado"),
    [
        (None, "v1", False, True),
        ({"etag": None, "caminho": "dados/base.csv"}, "v1", True, True),
        ({"etag": "v1", "caminho": "dados/base.csv"}, None, True, True),
        ({"etag": "v1", "caminho": "dados/base.csv"}, "v2", True, True),
        ({"etag": "v1", "caminho": "dados/base.csv"}, "v1", False, True),
        ({"etag": "v1", "caminho": "dados/base.csv"}, "v1", True, False),
    ],
)
def test_precisa_baixar_confere_etag_e_arquivo(
    tmp_path, ultimo, etag_atual, arquivo_existe, esperado
):
    fonte = bases.Fonte("cmed", "https://exemplo/base.csv", "data_download")
    caminho = tmp_path / "base.csv"
    if arquivo_existe:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.touch()

    registro = ultimo
    if registro is not None:
        registro = {**registro, "caminho": "base.csv"}

    assert bases.precisa_baixar(fonte, registro, etag_atual, tmp_path) is esperado


def test_ultimo_download_retorna_registro_mais_recente_da_fonte_e_competencia(
    tmp_path, monkeypatch
):
    manifesto = tmp_path / "_manifesto"
    manifesto.mkdir(parents=True)
    mais_novo = {
        "fonte": "sngpc",
        "competencia": "2026-10-01",
        "baixado_em": "2026-12-14T12:00:00+00:00",
        "etag": "atual",
    }
    mais_antigo = {
        "fonte": "sngpc",
        "competencia": "2026-10-01",
        "baixado_em": "2026-12-13T12:00:00+00:00",
        "etag": "antiga",
    }
    outros = [
        {
            "fonte": "cmed",
            "competencia": None,
            "baixado_em": "2026-12-15T12:00:00+00:00",
            "etag": "outra fonte",
        },
        {
            "fonte": "sngpc",
            "competencia": "2026-11-01",
            "baixado_em": "2026-12-16T12:00:00+00:00",
            "etag": "outro mês",
        },
    ]
    arquivo_novo = manifesto / "01_novo.json"
    arquivo_antigo = manifesto / "02_antigo.json"
    arquivo_novo.write_text(bases.json.dumps(mais_novo), encoding="utf-8")
    arquivo_antigo.write_text(bases.json.dumps(mais_antigo), encoding="utf-8")
    for indice, registro in enumerate(outros):
        (manifesto / f"outro_{indice}.json").write_text(
            bases.json.dumps(registro), encoding="utf-8"
        )
    (manifesto / "03_incompleto.json.part").write_text(
        bases.json.dumps(
            {
                **mais_novo,
                "baixado_em": "2026-12-17T12:00:00+00:00",
                "etag": "parcial",
            }
        ),
        encoding="utf-8",
    )

    glob_original = type(manifesto).glob

    def glob_em_ordem_nao_cronologica(pasta, padrao):
        if pasta == manifesto and padrao == "*.json":
            demais_arquivos = (
                arquivo
                for arquivo in glob_original(pasta, padrao)
                if arquivo not in {arquivo_novo, arquivo_antigo}
            )
            return iter([arquivo_novo, arquivo_antigo, *demais_arquivos])
        return glob_original(pasta, padrao)

    monkeypatch.setattr(type(manifesto), "glob", glob_em_ordem_nao_cronologica)

    resultado = bases.ultimo_download("sngpc", tmp_path, bases.date(2026, 10, 1))

    assert resultado["etag"] == "atual"


def test_ultimo_download_sem_manifesto_retorna_none(tmp_path):
    assert bases.ultimo_download("cmed", tmp_path) is None


def test_ultimo_download_aceita_espacos_em_arquivo_json(tmp_path):
    manifesto = tmp_path / "_manifesto"
    manifesto.mkdir(parents=True)
    (manifesto / "registro.json").write_text(
        '\n{"fonte": "cmed", "competencia": null, "etag": "v1", '
        '"baixado_em": "2026-12-14T12:00:00+00:00"}\n',
        encoding="utf-8",
    )

    assert bases.ultimo_download("cmed", tmp_path)["etag"] == "v1"


@pytest.mark.parametrize(
    ("fonte", "competencia", "nome_esperado"),
    [
        ("cmed", None, "cmed_20261215T112233123456Z.json"),
        ("sngpc", bases.date(2026, 10, 1), "sngpc_202610_20261215T112233123456Z.json"),
    ],
)
def test_registrar_cria_arquivo_json_atomico(
    tmp_path, fonte, competencia, nome_esperado
):
    download = bases.Download(
        fonte=fonte,
        url="https://exemplo/base.csv",
        caminho=tmp_path / "base.csv",
        bytes=5,
        sha256="abc123",
        etag='"v1"',
        last_modified=None,
        baixado_em=bases.datetime(
            2026, 12, 15, 11, 22, 33, 123456, tzinfo=bases.timezone.utc
        ),
        competencia=competencia,
    )

    bases.registrar(download, ["base.csv"], tmp_path)
    segundo_download = replace(
        download,
        baixado_em=download.baixado_em.replace(microsecond=123457),
    )
    bases.registrar(segundo_download, ["base.csv"], tmp_path)

    manifesto = tmp_path / "_manifesto"
    arquivos = list(manifesto.glob("*.json"))
    assert len(arquivos) == 2
    arquivo = next(arquivo for arquivo in arquivos if arquivo.name == nome_esperado)
    assert all(":" not in arquivo.name for arquivo in arquivos)
    assert not list(manifesto.glob("*.part"))
    registro = bases.json.loads(arquivo.read_text(encoding="utf-8"))
    assert registro["caminho"] == "base.csv"
    assert registro["extraidos"] == ["base.csv"]
    assert registro["baixado_em"] == "2026-12-15T11:22:33.123456+00:00"


def test_retry_repete_erro_transitorio_sem_esperar():
    chamadas = []

    def falha_duas_vezes():
        chamadas.append(True)
        if len(chamadas) < 3:
            raise bases.requests.Timeout("temporário")
        return "ok"

    assert bases.retry(falha_duas_vezes) == "ok"
    assert len(chamadas) == 3


def test_retry_nao_repete_erro_nao_transitorio():
    chamadas = []

    def falha():
        chamadas.append(True)
        raise ValueError("erro definitivo")

    with pytest.raises(ValueError, match="erro definitivo"):
        bases.retry(falha)

    assert len(chamadas) == 1


def test_retry_propaga_erro_transitorio_apos_esgotar_tentativas():
    chamadas = []

    def falha():
        chamadas.append(True)
        raise bases.requests.Timeout("temporário")

    with pytest.raises(bases.requests.Timeout):
        bases.retry(falha, tentativas=2)

    assert len(chamadas) == 2


class RespostaFalsa:
    def __init__(self, conteudo, tamanho=None):
        self.conteudo = conteudo
        self.headers = {
            "ETag": '"etag-teste"',
            "Last-Modified": "Mon, 14 Dec 2026 00:00:00 GMT",
        }
        if tamanho is not None:
            self.headers["Content-Length"] = str(tamanho)

    def __enter__(self):
        return self

    def __exit__(self, tipo, valor, traceback):
        return False

    def raise_for_status(self):
        return None

    def iter_content(self, chunk_size):
        yield self.conteudo[:3]
        yield self.conteudo[3:]


def test_baixar_stream_grava_arquivo_e_calcula_sha256(monkeypatch, tmp_path):
    conteudo = b"dados simulados"
    resposta = RespostaFalsa(conteudo, tamanho=len(conteudo))
    chamadas = []

    def get_falso(**kwargs):
        chamadas.append(kwargs)
        return resposta

    monkeypatch.setattr(bases.requests, "get", get_falso)
    fonte = bases.Fonte("cmed", "https://exemplo/base.csv", "data_download")

    download = bases.baixar_stream(fonte, tmp_path)

    assert download.caminho.read_bytes() == conteudo
    assert download.bytes == len(conteudo)
    assert download.sha256 == bases.hashlib.sha256(conteudo).hexdigest()
    assert download.etag == '"etag-teste"'
    assert download.last_modified == "Mon, 14 Dec 2026 00:00:00 GMT"
    assert not download.caminho.with_name(download.caminho.name + ".part").exists()
    assert chamadas == [
        {
            "url": fonte.url,
            "timeout": bases.REQUEST_TIMEOUT,
            "stream": True,
        }
    ]


def test_baixar_stream_falha_quando_content_length_nao_confere(
    monkeypatch, tmp_path
):
    resposta = RespostaFalsa(b"dados", tamanho=100)
    monkeypatch.setattr(bases.requests, "get", lambda **kwargs: resposta)
    fonte = bases.Fonte("cmed", "https://exemplo/base.csv", "data_download")

    with pytest.raises(bases.TamanhoDivergenteError) as erro:
        bases.baixar_stream(fonte, tmp_path)

    assert erro.value.esperado == 100
    assert erro.value.recebido == len(b"dados")


def test_fixture_bloqueia_get_e_head():
    with pytest.raises(AssertionError, match="teste tentou acessar a rede"):
        bases.requests.get("https://exemplo/")
    with pytest.raises(AssertionError, match="teste tentou acessar a rede"):
        bases.requests.head("https://exemplo/")


def test_main_retorna_zero_quando_nao_ha_atualizacao(monkeypatch, tmp_path):
    fonte = bases.Fonte("cmed", "https://exemplo/base.csv", "data_download")
    destinos = []
    monkeypatch.setattr(bases, "FONTES", [fonte])
    monkeypatch.setattr(bases, "_get_etag", lambda url: '"v1"')

    def sem_atualizacao(fonte, ultimo, etag, destino):
        destinos.append(destino)
        return False

    monkeypatch.setattr(bases, "precisa_baixar", sem_atualizacao)
    monkeypatch.delattr(bases, "__file__")

    assert bases.main(["--fontes", "cmed", "--destino", str(tmp_path)]) == 0
    assert destinos == [tmp_path]


def test_main_resolve_destino_padrao_quando_nao_informado(monkeypatch, tmp_path):
    fonte = bases.Fonte("cmed", "https://exemplo/base.csv", "data_download")
    destino_padrao = tmp_path / "dados"
    destinos = []
    monkeypatch.setattr(bases, "FONTES", [fonte])
    monkeypatch.setattr(bases, "_destino_padrao", lambda: destino_padrao)
    monkeypatch.setattr(bases, "_get_etag", lambda url: '"v1"')

    def sem_atualizacao(fonte, ultimo, etag, destino):
        destinos.append(destino)
        return False

    monkeypatch.setattr(bases, "precisa_baixar", sem_atualizacao)

    assert bases.main(["--fontes", "cmed"]) == 0
    assert destinos == [destino_padrao]


def test_main_retorna_um_quando_uma_fonte_falha(monkeypatch, tmp_path):
    fonte = bases.Fonte("cmed", "https://exemplo/base.csv", "data_download")
    monkeypatch.setattr(bases, "FONTES", [fonte])

    def falha_etag(url):
        raise ValueError("falha simulada")

    monkeypatch.setattr(bases, "_get_etag", falha_etag)

    assert bases.main(["--fontes", "cmed", "--destino", str(tmp_path)]) == 1


@pytest.mark.parametrize(
    "argumentos",
    [
        ["--fonte-inexistente"],
        ["--fontes", "sngpc"],
        ["--fontes", "sngpc", "--inicio", "202610", "--fim", "202609"],
    ],
)
def test_main_rejeita_argumentos_invalidos(argumentos):
    with pytest.raises(SystemExit) as erro:
        bases.main(argumentos)

    assert erro.value.code == 2