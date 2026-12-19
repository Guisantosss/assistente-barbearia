import pytest

from barbearia.knowledge import business_chunks, money, split_markdown, tokenize


@pytest.mark.parametrize(
    ("question", "expected_title"),
    [
        ("quanto custa a barba?", "Preços e valores dos serviços"),
        ("qual o preço do corte", "Preços e valores dos serviços"),
        ("vocês fazem luzes ou platinado?", "Química e coloração"),
        ("tem estacionamento por perto?", "Estacionamento"),
        ("que horas vocês abrem no sábado?", "Horário de funcionamento"),
        ("posso pagar com pix?", "Pagamento"),
        ("e se eu me atrasar?", "Atrasos"),
        ("atende criança?", "Crianças"),
        ("onde fica a barbearia?", "Endereço e contato"),
        ("tem wifi?", "Estrutura"),
    ],
)
def test_search_finds_the_right_section(knowledge, question, expected_title):
    titles = [c.title for c in knowledge.search(question, k=3)]
    assert expected_title in titles, titles


def test_search_with_only_stopwords_returns_nothing(knowledge):
    assert knowledge.search("oi, bom dia") == []


def test_tokenize_removes_accents_and_plural():
    assert tokenize("Preços dos Cortes") == ["preco", "corte"]


def test_tokenize_groups_synonyms_and_verb_forms():
    assert tokenize("quanto custa") == tokenize("qual o valor") == ["preco"]
    assert tokenize("atrasar") == tokenize("atraso")


def test_money_uses_brazilian_format():
    assert money(1234.5) == "R$ 1.234,50"


def test_business_chunks_come_from_json(config):
    text = "\n".join(c.text for c in business_chunks(config))
    assert "Corte de cabelo: R$ 45,00" in text
    assert "Segunda-feira: fechado" in text
    assert "Sábado: das 08:00 às 17:00" in text


def test_split_markdown_one_chunk_per_section():
    chunks = split_markdown("x.md", "# Título\n\n## A\ntexto a\n\n## B\ntexto b\n")
    assert [(c.title, c.text) for c in chunks] == [("A", "texto a"), ("B", "texto b")]
