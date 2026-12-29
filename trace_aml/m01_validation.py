"""M01. Проверка входного CSV: байты -> записи файла и список замечаний.

Файл принимается целиком или не принимается. Строки не удаляются, значения не исправляются.
Порядок ступеней: размер -> кодировка -> строение -> значения -> связи между строками. Если нельзя прочитать файл,
проверка останавливается. Если испорчены отдельные строки, остальные всё равно проверяются: человек видит все ошибки сразу.
"""
from __future__ import annotations

import csv
import io
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from . import parsing as p
from .contracts import ERROR, INFO, WARNING, Issue
from .identity import sha256

MODULE, VERSION = "M01", "1.0.0"
PARAMS = dict(max_bytes=20 * 1024 * 1024, max_rows=100_000, max_columns=50, max_id=64, max_text=100, max_cell=131_072, max_tenge=p.MAX_TENGE, max_age_days=p.MAX_AGE)

# код -> (серьёзность, что случилось, что сделать)
CATALOG: dict[str, tuple[str, str, str]] = {
    "IN-F01": (ERROR, "в файле нет операций", "загрузите файл с заголовком и хотя бы одной операцией"),
    "IN-F03": (ERROR, "файл не в кодировке UTF-8", "сохраните файл как «CSV UTF-8»"),
    "IN-F04": (ERROR, "файл в кодировке UTF-16", "сохраните файл как «CSV UTF-8»"),
    "IN-F05": (ERROR, "это книга Excel или архив, а не CSV", "откройте файл и сохраните как «CSV UTF-8»"),
    "IN-F06": (ERROR, "это не текстовый CSV-файл", "выгрузите таблицу заново в формате CSV"),
    "IN-F07": (ERROR, "файл больше допустимого", "разделите файл на части"),
    "IN-F08": (ERROR, "разделитель — точка с запятой, нужна запятая", "сохраните файл с разделителем «запятая»"),
    "IN-F09": (ERROR, "разделитель — табуляция, нужна запятая", "сохраните файл с разделителем «запятая»"),
    "IN-F10": (ERROR, "нет обязательной колонки или название повторяется", "нужны колонки: " + ", ".join(p.COLUMNS)),
    "IN-F11": (ERROR, "название колонки написано иначе", "переименуйте колонку точно как в образце"),
    "IN-F13": (WARNING, "лишняя колонка не используется", "удалите её или оставьте: на расчёт она не влияет"),
    "IN-F14": (ERROR, "строка повреждена: число значений или кавычки не сходятся", "проверьте запятые и кавычки в этой строке"),
    "IN-F16": (ERROR, "строки разделены только знаком CR", "сохраните файл с обычными переносами строк"),
    "IN-F17": (ERROR, "строка похожа на повтор заголовка или итог", "удалите служебную строку из файла"),
    "IN-F18": (ERROR, "ячейка длиннее 131 072 знаков", "проверьте, закрыты ли кавычки"),
    "IN-F19": (WARNING, "в файле одна операция", "для сравнения с историей данных недостаточно"),
    "IN-N01": (INFO, "по краям значения убраны пробелы", "исходное значение сохранено; при желании исправьте файл"),
    "IN-A01": (ERROR, "число слишком велико", "запишите сумму обычными цифрами, например 1000.50"),
    "IN-A02": (ERROR, "число слишком велико", "запишите сумму обычными цифрами, например 1000.50"),
    "IN-A03": (ERROR, "сумма больше 10^12 ₸", "проверьте число цифр"),
    "IN-A04": (ERROR, "сумма записана со степенью, цифры могли потеряться", "запишите сумму полностью, например 100000"),
    "IN-A05": (ERROR, "в сумме знак подчёркивания", "запишите сумму без разделителей, например 1000"),
    "IN-A06": (ERROR, "сумма записана не обычными цифрами", "используйте цифры 0–9"),
    "IN-A07": (ERROR, "перед суммой стоит плюс", "уберите знак, например 100"),
    "IN-A08": (ERROR, "сумма не является числом", "образец: 1000.50"),
    "IN-A09": (ERROR, "в сумме пробелы или запятая", "образец: 1000.50"),
    "IN-A10": (ERROR, "сумма не указана", "заполните сумму"),
    "IN-A11": (ERROR, "сумма должна быть больше нуля", "возврат запишите отдельным переводом в обратную сторону"),
    "IN-A12": (ERROR, "сумма точнее одного тиына", "оставьте не больше двух знаков после точки"),
    "IN-A13": (ERROR, "три и более знака после точки: запись двусмысленна", "запишите 100.10 или 100100"),
    "IN-T03": (ERROR, "время записано в сжатом виде", "образец: 2026-11-01 10:00:00"),
    "IN-T04": (WARNING, "время без секунд", "порядок операций внутри минуты неизвестен; добавьте секунды, если они есть"),
    "IN-T05": (ERROR, "указана только дата", "добавьте время: без него нельзя проверить шаги схем"),
    "IN-T07": (ERROR, "время не распознано", "образец: 2026-11-01 10:00:00; день и месяц не угадываются"),
    "IN-T08": (ERROR, "время указано с часовым поясом", "запишите местное время без пояса: от него зависит ночной признак"),
    "IN-T09": (ERROR, "такого времени не бывает или оно не указано", "проверьте дату и время"),
    "IN-T10": (ERROR, "год вне 2000–2100", "проверьте год"),
    "IN-T15": (ERROR, "в файле смешаны разные часовые пояса", "приведите все операции к одному местному времени без пояса"),
    "IN-I01": (ERROR, "ID операции повторяется", "дайте каждой операции свой ID или удалите повтор"),
    "IN-I02": (ERROR, "ID или счёт не указан", "заполните значение"),
    "IN-I03": (ERROR, "ID длиннее 64 знаков", "проверьте, та ли это колонка"),
    "IN-I04": (ERROR, "внутри ID перенос строки или управляющий знак", "удалите этот знак"),
    "IN-I05": (ERROR, "внутри ID невидимый знак", "удалите его: иначе одинаковые на вид счета станут разными"),
    "IN-I06": (WARNING, "ID операций почти одинаковы", "проверьте, не одна ли это операция; автоматически они не объединяются"),
    "IN-I07": (WARNING, "счета различаются только регистром или формой знаков", "проверьте, не один ли это счёт; автоматически они не объединяются"),
    "IN-I08": (WARNING, "в ID похожие буквы разных алфавитов", "проверьте написание; автоматически счета не объединяются"),
    "IN-I09": (ERROR, "вместо ID стоит отметка о пропуске", "укажите настоящий номер: иначе разные люди сольются в один счёт"),
    "IN-I10": (WARNING, "ID начинается со знака формулы", "не открывайте выгрузку в Excel без проверки: ячейка может выполниться"),
    "IN-I12": (WARNING, "перевод самому себе", "в потоках денег не участвует"),
    "IN-Y01": (WARNING, "возраст счёта не указан или не число", "укажите число дней; пока возраст считается неизвестным"),
    "IN-Y02": (WARNING, "возраст счёта записан со степенью", "укажите число дней; пока возраст считается неизвестным"),
    "IN-Y03": (WARNING, "возраст счёта больше 100 лет", "проверьте число; пока возраст считается неизвестным"),
    "IN-O01": (WARNING, "канал или город не указан", "заполните, если значение известно; на оценку не влияет"),
    "IN-O02": (WARNING, "неизвестный канал", "известны: " + ", ".join(p.CHANNELS)),
    "IN-O03": (ERROR, "канал или город длиннее 100 знаков", "проверьте, та ли это колонка"),
    "IN-O04": (WARNING, "текст начинается со знака формулы", "не открывайте выгрузку в Excel без проверки"),
    "IN-O05": (WARNING, "в тексте невидимый или управляющий знак", "удалите знак; на оценку не влияет"),
}


@dataclass(frozen=True, slots=True)
class SourceRecord:
    """Запись файла без изменений. line — физическая строка, где запись началась."""
    line: int
    raw: dict[str, str]
    flags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Validation:
    sha256: str
    size: int
    accepted: bool
    records: tuple[SourceRecord, ...]            # пусто, если файл отклонён
    issues: tuple[Issue, ...]
    columns: tuple[str, ...] = ()
    rows_read: int = 0
    rows_with_errors: int = 0
    format: dict = field(default_factory=dict)

    @property
    def status(self) -> str:
        return "rejected" if not self.accepted else "accepted_with_warnings" if any(i.severity == WARNING for i in self.issues) else "accepted"

    def counts(self) -> dict[str, int]:
        return dict(sorted(Counter(i.code for i in self.issues).items()))


class _Stop(Exception):
    """Дальше читать нечего: ошибка относится ко всему файлу."""


class _Checker:
    def __init__(self, raw: bytes, params: dict):
        self.raw, self.p, self.issues = raw, params, []
        self.format: dict = {}
        self.head_line = 1
        self.head: list[str] = []
        self.rows: list[tuple[int, list[str]]] = []
        self.broken: set[int] = set()
        self.flags: dict[int, list[str]] = defaultdict(list)

    def add(self, code, line=None, column=None, value=None, detail=""):
        severity, title, advice = CATALOG[code]
        self.issues.append(Issue(code, severity, title[0].upper() + title[1:] + (f": {detail}" if detail else ""), advice, line, column, None if value is None else p.show(value)))
        if line is not None:
            if severity == ERROR: self.broken.add(line)
            elif code not in self.flags[line]: self.flags[line].append(code)

    def stop(self, code, **where):
        self.add(code, **where)
        raise _Stop

    # --- файл
    def text(self) -> str:
        raw = self.raw
        if len(raw) > self.p["max_bytes"]:
            self.stop("IN-F07", detail=f"{len(raw)} байт, предел {self.p['max_bytes']}")
        if raw[:4] in (b"PK\x03\x04", b"PK\x05\x06") or raw[:4] == b"\xd0\xcf\x11\xe0": self.stop("IN-F05")
        if raw[:2] in (b"\xff\xfe", b"\xfe\xff") or raw[:200].count(b"\x00") > len(raw[:200]) // 4: self.stop("IN-F04")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as e:
            self.stop("IN-F03", line=raw[:e.start].count(b"\n") + 1)
        if not text.strip(): self.stop("IN-F01")
        if "\x00" in text or text.lstrip()[:1] == "<": self.stop("IN-F06")
        if "\r" in text and "\n" not in text: self.stop("IN-F16")
        self.format = dict(encoding="utf-8", bom=raw.startswith(b"\xef\xbb\xbf"), newline="CRLF" if "\r\n" in text else "LF", delimiter=",")
        return text

    def table(self, text: str):
        csv.field_size_limit(max(csv.field_size_limit(), self.p["max_cell"]))
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        start = 1
        while True:
            start = reader.line_num + 1
            try:
                row = next(reader)
            except StopIteration:
                return
            except csv.Error as e:                     # кавычка не закрыта: где кончается строка, уже неизвестно
                self.add("IN-F18" if "limit" in str(e) else "IN-F14", line=start, detail="" if "limit" in str(e) else "дальше этой строки файл не прочитан")
                return
            if not row: continue                       # пустая строка между записями
            if any(len(c) > self.p["max_cell"] for c in row):
                self.add("IN-F18", line=start); continue
            yield start, row

    def header(self, line: int, row: list[str]):
        self.head_line = line
        self.head = head = [p.trim(h) for h in row]
        if len(head) == 1 and ";" in head[0]: self.stop("IN-F08", line=line)
        if len(head) == 1 and "\t" in head[0]: self.stop("IN-F09", line=line)
        if len(head) > self.p["max_columns"]: self.stop("IN-F07", line=line, detail=f"колонок {len(head)}, предел {self.p['max_columns']}")
        missing = [c for c in p.COLUMNS if c not in head]
        alike = {}
        for h in head:
            if h not in p.COLUMNS:
                visible = "".join(c for c in h if not p.hidden(c))
                alike.setdefault(p.skeleton(visible).replace(" ", "_").replace("-", "_"), h)
        for c in missing:
            if c in alike: self.add("IN-F11", line=line, column=c, value=alike[c], detail=f"есть «{p.show(alike[c])}», нужно «{c}»")
            else: self.add("IN-F10", line=line, column=c, detail=f"нет «{c}»")
        for c, n in Counter(head).items():
            if n > 1: self.add("IN-F10", line=line, column=p.show(c), detail=f"«{p.show(c)}» встречается {n} раза")
        if self.broken: raise _Stop
        for c in head:
            if c not in p.COLUMNS: self.add("IN-F13", line=line, column=p.show(c))

    # --- значения одной строки
    def identifier(self, line, column, raw):
        v = p.trim(raw)
        if not v: return self.add("IN-I02", line, column, raw)
        if codes := p.hidden_codes(v):
            control = any(ord(c) < 32 or ord(c) == 127 for c in v)
            return self.add("IN-I04" if control else "IN-I05", line, column, v, ", ".join(codes))
        if len(v) > self.p["max_id"]: return self.add("IN-I03", line, column, v, f"{len(v)} знаков")
        if p.folded(v) in p.PLACEHOLDERS: return self.add("IN-I09", line, column, v)
        if v.startswith(p.FORMULA): self.add("IN-I10", line, column, v)
        if p.disguised(v): self.add("IN-I08", line, column, v, "в одном слове латиница и буквы-двойники")
        return None

    def label(self, line, column, raw):
        v = p.trim(raw)
        if not v: return self.add("IN-O01", line, column)
        if len(v) > self.p["max_text"]: return self.add("IN-O03", line, column, v, f"{len(v)} знаков")
        if codes := p.hidden_codes(v): self.add("IN-O05", line, column, v, ", ".join(codes))
        if v.startswith(p.FORMULA): self.add("IN-O04", line, column, v)
        if column == "channel" and v not in p.CHANNELS: self.add("IN-O02", line, column, v)
        return None

    def values(self, line, raw):
        for c in p.COLUMNS:
            if raw[c] != p.trim(raw[c]): self.add("IN-N01", line, c, raw[c])
        for c in ("transaction_id", "sender_account", "receiver_account"): self.identifier(line, c, raw[c])
        moment = p.trim(raw["timestamp"])
        _, precision, code = p.timestamp(moment)
        if code: self.add(code, line, "timestamp", moment)
        elif precision == "minute": self.add("IN-T04", line, "timestamp", moment)
        v = p.trim(raw["amount"])
        if code := p.amount(v)[1]: self.add(code, line, "amount", v)
        for c in ("channel", "city"): self.label(line, c, raw[c])
        v = p.trim(raw["sender_account_age_days"])
        if code := p.age(v)[1]: self.add(code, line, "sender_account_age_days", v)
        if p.trim(raw["sender_account"]) == p.trim(raw["receiver_account"]) and line not in self.broken:
            self.add("IN-I12", line, "receiver_account", raw["receiver_account"])

    # --- связи между строками
    def relations(self, records):
        zones = defaultdict(list)
        ids, tx, accounts = defaultdict(list), defaultdict(dict), defaultdict(dict)
        for line, raw in records:
            zones[p.zone(p.trim(raw["timestamp"]))].append(line)
            if i := p.trim(raw["transaction_id"]):
                ids[i].append(line); k = p.skeleton(i)
                tx[k.lstrip("0") or "0" if k.isascii() and k.isdigit() else k].setdefault(i, line)
            for c in ("sender_account", "receiver_account"):
                if a := p.trim(raw[c]): accounts[p.skeleton(a)].setdefault(a, []).append((line, c))
        if len(zones) > 1:
            names = ", ".join(sorted("без пояса" if z is None else z for z in zones))
            self.add("IN-T15", column="timestamp", detail=names)
        for i, lines in ids.items():
            if len(lines) > 1:
                for n in lines: self.add("IN-I01", n, "transaction_id", i, "строки " + ", ".join(map(str, lines[:5])) + (f" и ещё {len(lines) - 5}" if len(lines) > 5 else ""))
        for group in tx.values():
            if len(group) > 1:
                names = ", ".join(f"«{p.show(i)}»" for i in sorted(group)[:5])
                for i, n in group.items(): self.add("IN-I06", n, "transaction_id", i, names)
        for group in accounts.values():
            if len(group) > 1:
                code = "IN-I07" if len({p.folded(a) for a in group}) == 1 else "IN-I08"
                names = ", ".join(f"«{p.show(a)}»" for a in sorted(group)[:5])
                for a, places in group.items():
                    for n, c in places: self.add(code, n, c, a, names)

    def run(self) -> Validation:
        records: list[tuple[int, dict]] = []
        try:
            table = self.table(self.text())
            line, first = next(table, (1, None))
            if first is None: raise _Stop if self.broken else self._empty()
            self.header(line, first)
            for line, row in table:
                self.rows.append((line, row))
                if len(self.rows) > self.p["max_rows"]: self.stop("IN-F07", detail=f"больше {self.p['max_rows']} операций")
            if not self.rows and not self.broken: self.stop("IN-F01")
            total = {"итого", "всего", "total", "sum", "сумма"}
            for line, row in self.rows:
                cells = [p.trim(c) for c in row]
                if cells == self.head or cells[0].casefold().rstrip(":") in total: self.add("IN-F17", line)
                elif len(row) != len(self.head): self.add("IN-F14", line, detail=f"значений {len(row)}, нужно {len(self.head)}")
                else:
                    full = dict(zip(self.head, row)); raw = {c: full[c] for c in p.COLUMNS}
                    records.append((line, raw)); self.values(line, raw)
            self.relations(records)
            if len(self.rows) == 1: self.add("IN-F19")
        except _Stop:
            pass
        accepted = not any(i.severity == ERROR for i in self.issues)
        order = {ERROR: 0, WARNING: 1, INFO: 2}
        issues = tuple(sorted(self.issues, key=lambda i: (order[i.severity], i.line or 0, i.code, i.field or "")))
        kept = tuple(SourceRecord(n, raw, tuple(sorted(self.flags.get(n, ())))) for n, raw in records) if accepted else ()
        return Validation(sha256(self.raw), len(self.raw), accepted, kept, issues, tuple(p.show(h) for h in self.head), len(self.rows), len(self.broken - {self.head_line}), self.format)

    def _empty(self):
        self.add("IN-F01")
        return _Stop()


def validate(raw: bytes, params: dict | None = None) -> Validation:
    """Проверить файл. Ошибки данных возвращаются списком, исключений из-за содержимого файла нет."""
    return _Checker(bytes(raw), {**PARAMS, **(params or {})}).run()


def summary(issues, limit: int = 5) -> list[str]:
    """Сжатый текст для человека: одна строка на вид ошибки и колонку."""
    groups: dict[tuple, list[Issue]] = {}
    for i in issues: groups.setdefault((i.severity, i.code, i.field), []).append(i)
    names = {ERROR: "ОШИБКА", WARNING: "Предупреждение", INFO: "Сведения"}
    out = []
    for (severity, code, column), g in groups.items():
        lines = [str(i.line) for i in g if i.line is not None]
        where = f", строки: {', '.join(lines[:limit])}" + (f" и ещё {len(lines) - limit}" if len(lines) > limit else "") if lines else ""
        shown = f", значение «{g[0].value}»" if g[0].value else ""
        out.append(f"{names[severity]} {code}. {g[0].message}{f' (колонка {column})' if column else ''}{where}{shown}. Что сделать: {g[0].recommendation}.")
    return out
