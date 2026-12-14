import pytest

from voice.speech_text import clean_for_speech


@pytest.mark.parametrize(
    "raw, spoken",
    [
        ("**Pronto!** Abri o projeto.", "Pronto! Abri o projeto."),
        ("# Título\n- um\n- dois", "Título. um. dois."),
        ("Veja em https://www.exemplo.com/a/b?c=1.", "Veja em exemplo.com."),
        ("Use `pip install x` agora", "Use pip install x agora"),
        ("Fonte de 5 V e 2 A", "Fonte de 5 volts e 2 ampères"),
        ("Custa R$ 10,50", "Custa 10 reais e 50 centavos"),
        ("Subiu 12%", "Subiu 12 por cento"),
        ("Falo 😀 curto", "Falo curto"),
        ('Dito.<painel titulo="x">longo</painel>', "Dito."),
    ],
)
def test_clean_for_speech(raw, spoken):
    assert clean_for_speech(raw) == spoken


def test_plain_sentence_is_untouched():
    assert clean_for_speech("Paramos na escolha da fonte.") == "Paramos na escolha da fonte."


def test_code_block_is_not_read():
    out = clean_for_speech("Assim:\n```python\nimport os\n```\nPronto.")
    assert "import" not in out
    assert out.endswith("Pronto.")


def test_unclosed_code_block_is_not_read():
    assert "import" not in clean_for_speech("Assim:\n```\nimport os\nprint(1)")


def test_unclosed_panel_is_dropped():
    assert clean_for_speech('Dito.<painel titulo="x">texto longo sem fim') == "Dito."


@pytest.mark.parametrize(
    "raw, spoken",
    [
        ("***Muito*** importante", "Muito importante"),
        ("**negrito com _itálico_ dentro**", "negrito com itálico dentro"),
        ("Use _isto_ e *aquilo*", "Use isto e aquilo"),
        ("a variável meu_valor_x fica", "a variável meu_valor_x fica"),
        ("~~errado~~ certo", "errado certo"),
        ("1. Abra\n2. Feche", "Abra. Feche."),
        ("* um\n+ dois", "um. dois."),
        ("> citação", "citação."),
        ("Texto\n\n---\n\nFim", "Texto. Fim"),
        ("| a | b |\n|---|---|\n| 1 | 2 |", "a, b. 1, 2."),
        ("[o guia](https://x.org/guia) é bom", "o guia é bom"),
        ("![foto](http://x.org/a.png)", "foto"),
        ("Dois parágrafos\n\nsegundo", "Dois parágrafos. segundo"),
        ("Linha um\nlinha dois", "Linha um linha dois"),
    ],
)
def test_markdown_edge_cases(raw, spoken):
    assert clean_for_speech(raw) == spoken


@pytest.mark.parametrize(
    "raw, spoken",
    [
        ("Site: https://exemplo.com/x.", "Site: exemplo.com."),
        ("Entre em www.exemplo.com.br/a, ok", "Entre em exemplo.com.br, ok"),
        ("(veja http://docs.python.org/3/)", "(veja docs.python.org)"),
    ],
)
def test_urls(raw, spoken):
    assert clean_for_speech(raw) == spoken


@pytest.mark.parametrize(
    "raw, spoken",
    [
        ("5V", "5 volts"),
        ("1 V", "1 volt"),
        ("1,5 V", "1,5 volts"),
        ("20 mA", "20 miliampères"),
        ("1 A", "1 ampère"),
        ("10 W", "10 watts"),
        ("10 kΩ", "10 quilo-ohms"),
        ("1 kΩ", "1 quilo-ohm"),
        ("220 Ω", "220 ohms"),
        ("100 Hz", "100 hertz"),
        ("2,4 GHz", "2,4 gigahertz"),
        ("25 °C", "25 graus Celsius"),
        ("1 °C", "1 grau Celsius"),
        ("5 cm e 3 mm", "5 centímetros e 3 milímetros"),
        ("2 kg", "2 quilogramas"),
        ("16 GB", "16 gigabytes"),
        ("50 km/h", "50 quilômetros por hora"),
        ("1.500 mAh", "1500 miliampères-hora"),
        ("Tem 3 Vezes", "Tem 3 Vezes"),
        ("Fica a 5 m daqui", "Fica a 5 metros daqui"),
    ],
)
def test_units(raw, spoken):
    assert clean_for_speech(raw) == spoken


@pytest.mark.parametrize(
    "raw, spoken",
    [
        ("R$ 10", "10 reais"),
        ("R$ 1", "1 real"),
        ("R$ 1,00", "1 real"),
        ("R$ 0,50", "50 centavos"),
        ("R$ 1.234,56", "1234 reais e 56 centavos"),
        ("R$10,5", "10 reais e 50 centavos"),
        ("US$ 5", "5 dólares"),
        ("US$ 1", "1 dólar"),
        ("US$ 5,25", "5 dólares e 25 centavos"),
        ("R$ 2 mil", "2 mil reais"),
        ("Custa R$ 10,50.", "Custa 10 reais e 50 centavos."),
    ],
)
def test_money(raw, spoken):
    assert clean_for_speech(raw) == spoken


@pytest.mark.parametrize(
    "raw, spoken",
    [
        ("12,5%", "12,5 por cento"),
        ("Às 19:30", "Às 19 e 30"),
        ("Às 19:00", "Às 19 horas"),
        ("Às 1:00", "Às uma hora"),
        ("Às 2:15", "Às duas e 15"),
        ("Às 9:05", "Às 9 e 5"),
        ("Às 8h", "Às 8 horas"),
        ("Às 8h30", "Às 8 e 30"),
        ("Razão 16:9", "Razão 16:9"),
        ("a & b", "a e b"),
        ("Versão 3.5 pronta", "Versão 3,5 pronta"),
        ("Versão 1.2.3", "Versão 1.2.3"),
        ("Tem 1.234 itens", "Tem 1234 itens"),
    ],
)
def test_numbers_symbols(raw, spoken):
    assert clean_for_speech(raw) == spoken


def test_empty_and_whitespace():
    assert clean_for_speech("") == ""
    assert clean_for_speech("  \n ") == ""
    assert clean_for_speech("😀") == ""
