import csv
import io
import math
import re
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

from .model import ForgeError


SUPPORTED = {".txt", ".md", ".csv", ".pdf"}
STOP = set("a an the and or of to for from with in on at is are was were be by can could should would what when which who how i me my do does they their it its if please".split())


def words(text):
    terms = re.findall(r"[^\W_]+", text.casefold())
    return [term.removesuffix("s") if len(term) > 4 else term for term in terms if term not in STOP]


@dataclass(frozen=True)
class Passage:
    id: str
    document: str
    locator: str
    text: str

    def data(self):
        return asdict(self)


class Corpus:
    def __init__(self, root):
        root = Path(root)
        if not root.is_dir():
            raise ForgeError(f"Document folder does not exist: {root}")
        self.parts = []
        self.tables = {}
        self.warnings = []
        for file in sorted(root.rglob("*")):
            relative = file.relative_to(root)
            if any(part.startswith(".") for part in relative.parts) or file.is_symlink() or not file.is_file():
                continue
            source = relative.as_posix()
            if file.suffix.lower() not in SUPPORTED:
                self.warnings.append(f"Unsupported file type: {source}")
                continue
            try:
                if file.stat().st_size > 30_000_000:
                    raise ValueError("file exceeds the 30 MB input limit")
                entries = self.read(file, source)
                if not any(text.strip() for _, text in entries):
                    raise ValueError("no searchable text")
                self.parts.extend((source, locator, text) for locator, text in entries if text.strip())
            except Exception as error:
                self.warnings.append(f"Could not read {source}: {error}")
        if not self.parts:
            raise ForgeError("The document folder contains no readable text. " + " ".join(self.warnings))

    def read(self, file, source):
        if file.suffix.lower() == ".pdf":
            try:
                from pypdf import PdfReader
            except ImportError:
                raise ValueError("install pypdf from requirements.txt for text PDFs") from None
            return [(f"page {number}", page.extract_text() or "") for number, page in enumerate(PdfReader(file).pages, 1)]
        text = file.read_text(encoding="utf-8-sig")
        if file.suffix.lower() == ".csv":
            rows = list(csv.DictReader(io.StringIO(text)))
            self.tables[source] = rows
            return [(f"record {index}", " | ".join(f"{key}: {value}" for key, value in row.items() if key and value))
                    for index, row in enumerate(rows, 1)]
        paragraphs = re.split(r"\n\s*\n", text)
        return [(f"section {index}", part) for index, part in enumerate(paragraphs, 1)]

    def index(self, config):
        passages = []
        size, overlap = config["chunk_words"], config["overlap"]
        for source, locator, text in self.parts:
            tokens = text.split()
            for start in range(0, len(tokens), size - overlap):
                chunk = " ".join(tokens[start:start + size])
                passages.append(Passage(f"P{len(passages) + 1:05}", source, locator, chunk))
                if start + size >= len(tokens):
                    break
        return Index(passages)


class Index:
    def __init__(self, passages):
        self.passages = passages
        self.by_id = {passage.id: passage for passage in passages}
        self.counts = [Counter(words(passage.text + " " + passage.document)) for passage in passages]
        self.frequency = Counter(term for counts in self.counts for term in counts)
        self.lengths = [sum(counts.values()) for counts in self.counts]
        self.average_length = max(1, sum(self.lengths) / max(1, len(self.lengths)))

    def search(self, query, limit):
        terms = set(words(query))
        ranked = []
        for passage, counts, length in zip(self.passages, self.counts, self.lengths):
            score = 0
            for term in terms & counts.keys():
                df = self.frequency[term]
                weight = math.log(1 + (len(self.passages) - df + 0.5) / (df + 0.5))
                score += weight * counts[term] * 2.2 / (counts[term] + 1.2 * (0.25 + 0.75 * length / self.average_length))
            if score:
                ranked.append((score, passage))
        ranked.sort(key=lambda row: (-row[0], row[1].id))
        return [passage for _, passage in ranked[:limit]]
