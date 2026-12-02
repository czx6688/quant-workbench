"""Delimited exports with header aliases and strict per-row validation."""

import csv
import io
import re
import unicodedata
from datetime import date


def decode_csv(content: bytes | bytearray) -> str:
    if content.startswith((b'\xff\xfe', b'\xfe\xff')):
        try:
            return content.decode('utf-16')
        except UnicodeDecodeError:
            raise ValueError('CSV 编码无效，请以 UTF-8、GB18030 或带 BOM 的 UTF-16 保存') from None
    for encoding in ('utf-8-sig', 'gb18030'):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            pass
    raise ValueError('CSV 编码无效，请以 UTF-8、GB18030 或带 BOM 的 UTF-16 保存')


def normalized_header(name: str) -> str:
    text = unicodedata.normalize('NFKC', name).strip().casefold()
    return re.sub(r'[\s_\-]+', '_', text)


def columns_for(aliases: dict[str, tuple[str, ...]]) -> dict[str, str]:
    return {normalized_header(alias): key
            for key, names in aliases.items() for alias in (key, *names)}


class CsvTable:
    """Decode a known schema from comma, tab or semicolon separated fields."""

    def __init__(self, text: str, columns: dict[str, str]):
        stream = io.StringIO(text.lstrip('\ufeff'), newline='')
        self.leading = 0
        while True:
            start = stream.tell()
            line = stream.readline()
            if line.strip() or not line:
                break
            self.leading += 1
        if not line:
            raise ValueError('CSV 缺少表头')
        options = []
        for delimiter in (',', '\t', ';'):
            try:
                names = next(csv.reader([line], delimiter=delimiter, strict=True))
            except csv.Error:
                continue
            recognized = [columns.get(normalized_header(name)) for name in names]
            score = (sum(name is not None for name in recognized), len(names))
            options.append((score, delimiter, recognized))
        if not options:
            raise ValueError('表头引号或分隔符格式错误')
        _, delimiter, names = max(options, key=lambda item: item[0])
        self.columns = {name for name in names if name is not None}
        if len(self.columns) != sum(name is not None for name in names):
            raise ValueError(f'第 {self.leading + 1} 行含重复列名或同义列名')
        self.names = names
        stream.seek(start)
        self.reader = csv.reader(stream, delimiter=delimiter, strict=True)
        next(self.reader)

    def rows(self):
        try:
            for row in self.reader:
                if not row or (len(row) == 1 and not row[0].strip()):
                    continue
                line = self.leading + self.reader.line_num
                if len(row) != len(self.names):
                    raise ValueError(f'第 {line} 行：列数与表头不一致')
                yield line, {name: value.strip() for name, value in zip(self.names, row) if name is not None}
        except csv.Error as error:
            line = self.leading + self.reader.line_num
            raise ValueError(f'第 {line} 行：CSV 引号或分隔符格式错误') from error


def parse_day(value: str) -> date:
    value = value.strip()
    compact = re.fullmatch(r'([0-9]{4})([0-9]{2})([0-9]{2})', value)
    separated = re.fullmatch(r'([0-9]{4})([-/.])([0-9]{1,2})\2([0-9]{1,2})', value)
    if compact:
        return date(*map(int, compact.groups()))
    if separated:
        return date(*(int(separated[index]) for index in (1, 3, 4)))
    raise ValueError('日期须为 YYYY-MM-DD、YYYYMMDD 或以斜杠分隔的年月日')


def exchange_symbol(code: str) -> str:
    if code.startswith(('60', '688')):
        return 'SH.' + code
    if code.startswith(('00', '30')):
        return 'SZ.' + code
    if code.startswith(('4', '8', '92')):
        return 'BJ.' + code
    return ''


def parse_symbol(value: str) -> str:
    text = unicodedata.normalize('NFKC', value).strip().upper()
    prefix = re.fullmatch(r'(SH|SZ|BJ)[.\-_:]?([0-9]{6})', text)
    suffix = re.fullmatch(r'([0-9]{6})[.\-_:]?(SH|SZ|BJ)', text)
    if prefix:
        return f'{prefix[1]}.{prefix[2]}'
    if suffix:
        return f'{suffix[2]}.{suffix[1]}'
    if re.fullmatch(r'[0-9]{6}', text):
        if symbol := exchange_symbol(text):
            return symbol
    if re.fullmatch(r'SYN[0-9]{4}', text):
        return text
    raise ValueError('证券代码应写成 SH.600000、600000.SH 或可识别的 6 位代码（保留前导 0）')
