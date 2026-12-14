import pytest

import bases


@pytest.fixture(autouse=True)
def rede_safenet(monkeypatch, tmp_path):
    def bloquear_rede(*args, **kwargs):
        raise AssertionError("teste tentou acessar a rede")

    monkeypatch.setattr(bases.requests, "get", bloquear_rede)
    monkeypatch.setattr(bases.requests, "head", bloquear_rede)
    monkeypatch.setattr(bases.time, "sleep", lambda segundos: None)
    monkeypatch.setattr(bases, "RAIZ", tmp_path)
    monkeypatch.setattr(bases, "DESTINO", tmp_path / "dados")
    monkeypatch.setattr(bases, "MANIFESTO", tmp_path / "manifesto.jsonl")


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
    caminho = tmp_path / "dados" / "base.csv"
    if arquivo_existe:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.touch()

    assert bases.precisa_baixar(fonte, ultimo, etag_atual) is esperado


def test_ultimo_download_retorna_registro_mais_recente_da_fonte_e_competencia(
    tmp_path,
):
    registros = [
        {"fonte": "sngpc", "competencia": "2026-10-01", "etag": "antiga"},
        {"fonte": "cmed", "competencia": None, "etag": "outra fonte"},
        {"fonte": "sngpc", "competencia": "2026-10-01", "etag": "atual"},
        {"fonte": "sngpc", "competencia": "2026-11-01", "etag": "outro mês"},
    ]
    bases.MANIFESTO.write_text(
        "\n".join(bases.json.dumps(registro) for registro in registros) + "\n",
        encoding="utf-8",
    )

    resultado = bases.ultimo_download("sngpc", bases.date(2026, 10, 1))

    assert resultado["etag"] == "atual"


def test_ultimo_download_sem_manifesto_retorna_none():
    assert bases.ultimo_download("cmed") is None


def test_ultimo_download_ignora_linhas_em_branco():
    bases.MANIFESTO.write_text(
        '\n{"fonte": "cmed", "competencia": null, "etag": "v1"}\n',
        encoding="utf-8",
    )

    assert bases.ultimo_download("cmed")["etag"] == "v1"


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


def test_baixar_stream_grava_arquivo_e_calcula_sha256(monkeypatch):
    conteudo = b"dados simulados"
    resposta = RespostaFalsa(conteudo, tamanho=len(conteudo))
    chamadas = []

    def get_falso(**kwargs):
        chamadas.append(kwargs)
        return resposta

    monkeypatch.setattr(bases.requests, "get", get_falso)
    fonte = bases.Fonte("cmed", "https://exemplo/base.csv", "data_download")

    download = bases.baixar_stream(fonte)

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


def test_baixar_stream_falha_quando_content_length_nao_confere(monkeypatch):
    resposta = RespostaFalsa(b"dados", tamanho=100)
    monkeypatch.setattr(bases.requests, "get", lambda **kwargs: resposta)
    fonte = bases.Fonte("cmed", "https://exemplo/base.csv", "data_download")

    with pytest.raises(bases.TamanhoDivergenteError) as erro:
        bases.baixar_stream(fonte)

    assert erro.value.esperado == 100
    assert erro.value.recebido == len(b"dados")


def test_fixture_bloqueia_get_e_head():
    with pytest.raises(AssertionError, match="teste tentou acessar a rede"):
        bases.requests.get("https://exemplo/")
    with pytest.raises(AssertionError, match="teste tentou acessar a rede"):
        bases.requests.head("https://exemplo/")


def test_main_retorna_zero_quando_nao_ha_atualizacao(monkeypatch):
    fonte = bases.Fonte("cmed", "https://exemplo/base.csv", "data_download")
    monkeypatch.setattr(bases, "FONTES", [fonte])
    monkeypatch.setattr(bases, "_get_etag", lambda url: '"v1"')
    monkeypatch.setattr(bases, "precisa_baixar", lambda *args: False)

    assert bases.main(["--fontes", "cmed"]) == 0


def test_main_retorna_um_quando_uma_fonte_falha(monkeypatch):
    fonte = bases.Fonte("cmed", "https://exemplo/base.csv", "data_download")
    monkeypatch.setattr(bases, "FONTES", [fonte])

    def falha_etag(url):
        raise ValueError("falha simulada")

    monkeypatch.setattr(bases, "_get_etag", falha_etag)

    assert bases.main(["--fontes", "cmed"]) == 1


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