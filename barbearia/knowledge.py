"""Base de conhecimento (a parte "RAG" do assistente).

1. Lê os arquivos Markdown de data/docs e quebra cada um em trechos por seção (##).
2. Gera trechos de preços e horários a partir do barbearia.json, a fonte única desses dados.
3. Busca os trechos mais parecidos com a pergunta usando BM25, um ranqueamento clássico
   de busca por palavras-chave.

Por que BM25 e não embeddings? A base é pequena (dezenas de trechos), BM25 roda local,
sem custo de API e sem modelo para baixar, e é fácil de testar. Trocar por embeddings
depois é só implementar outra classe com o mesmo método `search`.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from rank_bm25 import BM25Okapi

from .config import DATA_DIR, WEEKDAY_NAMES, BusinessConfig

# Palavras muito comuns que só atrapalham a busca.
STOPWORDS = {
    "a", "o", "as", "os", "um", "uma", "de", "da", "do", "das", "dos", "e", "em", "no",
    "na", "nos", "nas", "por", "para", "pra", "com", "que", "qual", "quais", "quanto",
    "quanta", "como", "se", "eu", "voce", "voces", "vcs", "me", "meu", "minha", "tem",
    "ter", "e", "ao", "aos", "isso", "esse", "essa", "ai", "la", "aqui", "ou", "mais",
    "muito", "sim", "nao", "oi", "ola", "bom", "boa", "dia", "tarde", "noite", "gostaria",
    "queria", "quero", "sobre", "posso", "pode", "vou", "ja",
}


@dataclass(frozen=True)
class Chunk:
    source: str
    title: str
    text: str


def normalize(text: str) -> str:
    """Minúsculas e sem acento, para 'preço' casar com 'preco'."""
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


# Jeitos diferentes de perguntar a mesma coisa viram uma palavra só.
SYNONYMS = {
    **dict.fromkeys(["custa", "custo", "custam", "valor", "valores", "cobra", "cobram"], "preco"),
    **dict.fromkeys(["abre", "abrem", "abrir", "aberto", "fecha", "fecham", "funciona",
                     "funcionam", "funcionamento", "expediente"], "horario"),
    **dict.fromkeys(["pagar", "paga", "pago", "pagamento", "cartao", "dinheiro"], "pagamento"),
    **dict.fromkeys(["infantil", "filho", "filha", "menino", "menina"], "crianca"),
    **dict.fromkeys(["onde", "fica", "localizacao", "local", "chegar", "rua"], "endereco"),
}


def tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", normalize(text))
    tokens = []
    for w in words:
        if w in STOPWORDS or len(w) < 2:
            continue
        w = SYNONYMS.get(w, w)
        # "Stemming" bem simples: corta o plural e fica com os 5 primeiros caracteres,
        # para 'cortes' casar com 'corte' e 'atrasar' com 'atraso'.
        if len(w) > 4 and w.endswith("s"):
            w = w[:-1]
        tokens.append(w[:5])
    return tokens


def split_markdown(source: str, markdown: str) -> list[Chunk]:
    """Quebra um Markdown em um trecho por seção '##'."""
    chunks: list[Chunk] = []
    title, lines = None, []
    for line in markdown.splitlines():
        if line.startswith("## "):
            if title and any(l.strip() for l in lines):
                chunks.append(Chunk(source, title, "\n".join(lines).strip()))
            title, lines = line[3:].strip(), []
        elif line.startswith("# "):
            continue
        else:
            lines.append(line)
    if title and any(l.strip() for l in lines):
        chunks.append(Chunk(source, title, "\n".join(lines).strip()))
    return chunks


def money(value: float) -> str:
    return f"R$ {value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def business_chunks(config: BusinessConfig) -> list[Chunk]:
    """Trechos gerados a partir do JSON: preços, duração e horário de funcionamento."""
    price_lines = [
        f"- {s.name}: {money(s.price)} (duração de {s.duration_minutes} minutos)"
        for s in config.services.values()
    ]
    hour_lines = []
    for weekday, name in enumerate(WEEKDAY_NAMES):
        hours = config.opening_hours[weekday]
        if hours is None:
            hour_lines.append(f"- {name.capitalize()}: fechado")
        else:
            hour_lines.append(
                f"- {name.capitalize()}: das {hours[0]:%H:%M} às {hours[1]:%H:%M}"
            )
    return [
        Chunk("barbearia.json", "Preços e valores dos serviços",
              "Tabela de preços, valor e duração de cada serviço:\n" + "\n".join(price_lines)),
        Chunk("barbearia.json", "Horário de funcionamento",
              "Dias e horários em que a barbearia abre e fecha:\n" + "\n".join(hour_lines)),
        Chunk("barbearia.json", "Endereço e contato",
              f"Endereço e localização: {config.address}. "
              f"WhatsApp da equipe para falar com uma pessoa: {config.human_contact}."),
    ]


class KnowledgeBase:
    def __init__(self, chunks: list[Chunk]):
        if not chunks:
            raise ValueError("A base de conhecimento está vazia.")
        self.chunks = chunks
        # O título entra duas vezes para pesar mais que o corpo do texto.
        corpus = [tokenize(f"{c.title} {c.title} {c.text}") for c in chunks]
        self._bm25 = BM25Okapi(corpus)

    @classmethod
    def from_directory(cls, config: BusinessConfig, docs_dir: Path | None = None) -> "KnowledgeBase":
        docs_dir = docs_dir or DATA_DIR / "docs"
        chunks = business_chunks(config)
        for path in sorted(Path(docs_dir).glob("*.md")):
            chunks.extend(split_markdown(path.name, path.read_text(encoding="utf-8")))
        return cls(chunks)

    def search(self, query: str, k: int = 3) -> list[Chunk]:
        tokens = tokenize(query)
        if not tokens:
            return []
        scores = self._bm25.get_scores(tokens)
        ranked = sorted(range(len(self.chunks)), key=lambda i: scores[i], reverse=True)
        return [self.chunks[i] for i in ranked[:k] if scores[i] > 0]

    @staticmethod
    def format(chunks: list[Chunk]) -> str:
        if not chunks:
            return "(nenhum trecho relevante encontrado)"
        return "\n\n".join(f"[{c.title}]\n{c.text}" for c in chunks)
